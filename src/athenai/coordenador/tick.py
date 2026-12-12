"""Tick do Coordenador (ADR-011 §3.2) — função curta, sem daemon, sem LLM.

Ordem do tick (§3.2): trava → **pausa global** → retrato somente-leitura →
detectores puros → propostas tipadas com fingerprint → deduplicação/
reavaliação/expiração → **execução das ações nível 1** → registro da
execução → auditoria.

Pausa global (§3.2 item 2, §10.4): com a pausa ativa, o tick de verdade
registra uma execução ``pausada`` e encerra sem ações — nenhuma ação
autônoma acontece. O dry-run é somente leitura e continua disponível
mesmo pausado.

Execução nível 1 (§3.4): propostas pendentes nível 1 com ação na
allowlist fechada (``execucao.ACOES_NIVEL_1``) são executadas e
auditadas com evidências e resultado (§10.5). Falha de ação vira estado
``falhou`` com erro sanitizado e não derruba o tick (§10.14). Propostas
nível 2 (etapa 4) executam com snapshot e desfazer condicional; nível 3
e perguntas continuam apenas pendentes na caixa.

Dry-run (§6): ``dry_run=True`` não escreve nada em banco — nem run, nem
proposta, nem auditoria — e devolve o que seria proposto.

Idempotência (§6): dois ticks seguidos não duplicam propostas, perguntas
nem efeitos (§10.2) — a chave de deduplicação é verificada contra
propostas ativas **e** contra ``aplicada`` dentro da janela
``JANELA_REAPLICACAO_HORAS``; evidências mudadas atualizam a proposta
pendente (reavaliação, §3.4) e a ausência da situação atual a marca como
``obsoleta`` (cenário 8). Pendentes com ``validade`` vencida viram
``expirada`` no início do tick.

Concorrência: uma execução por vez via trava em processo (GUI e CLI são
processos separados — para a etapa 2 isso basta; controle otimista em
banco fica para quando houver agendamento concorrente).
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from athenai.core.audit import registrar_auditoria
from athenai.coordenador import execucao, pausa, perguntas
from athenai.coordenador.detectores import (
    PropostaSugerida,
    Retrato,
    construir_retrato,
    detectar_tudo,
)
from athenai.coordenador.models import (
    ESTADOS_ATIVOS,
    JANELA_REAPLICACAO_HORAS,
    TIPOS_PROPOSTA,
    CoordinatorProposal,
    CoordinatorRun,
)

#: trava única de execução em processo
_TRAVA = threading.Lock()


class ErroCoordenador(Exception):
    """Falha de execução do tick (mensagem segura para usuário)."""


@dataclass
class PropostaOut:
    """Proposta devolvida pelo tick (persistida ou sugerida em dry-run)."""

    tipo: str
    nivel: str
    titulo: str
    dedup_key: str
    fingerprint: str
    persistida: bool = True
    id: int | None = None


@dataclass
class ResultadoTick:
    resultado: str                 # "ok" | "dry_run" | "pausada" | "falhou"
    dry_run: bool
    run_id: int | None = None
    propostas_novas: list[PropostaOut] = field(default_factory=list)
    atualizadas: int = 0
    obsoletas: int = 0
    expiradas: int = 0
    suprimidas: int = 0
    perguntas_suprimidas: int = 0  # orçamento/supressão de perguntas (etapa 3)
    executadas: int = 0
    executadas_nivel_2: int = 0  # reversíveis com desfazer (etapa 4)
    falharam: int = 0
    pendentes: int = 0
    erro: str | None = None


def fingerprint_evidencias(evidencias: list[dict]) -> str:
    """Hash canônico das evidências — versão à qual aprovações se vinculam (§3.4)."""
    canônico = json.dumps(
        evidencias, sort_keys=True, ensure_ascii=False, default=str
    ).encode("utf-8")
    return hashlib.sha256(canônico).hexdigest()[:32]


def _sanificar_erro(exc: BaseException) -> str:
    """Erro sem segredos: tipo + mensagem truncada (§6 — erro sanitizado)."""
    texto = f"{type(exc).__name__}: {exc}"
    return texto[:300]


def _desde_ultima_execucao(db: Session) -> datetime | None:
    """Momento do último tick concluído com sucesso (corte do detector de editais)."""
    ultima = db.scalars(
        select(CoordinatorRun)
        .where(CoordinatorRun.resultado == "ok")
        .order_by(desc(CoordinatorRun.terminado_em))
        .limit(1)
    ).first()
    if ultima is None or ultima.terminado_em is None:
        return None
    # margem de 1 s para não perder a própria execução anterior por relógio
    return ultima.terminado_em - timedelta(seconds=1)


def executar_tick(
    db: Session,
    *,
    gatilho: str,
    dry_run: bool = False,
    hoje=None,
) -> ResultadoTick:
    """Executa um tick completo. Lança ``ErroCoordenador`` se houver outra execução."""
    if not _TRAVA.acquire(blocking=False):
        raise ErroCoordenador("já existe uma execução do Coordenador em andamento")
    try:
        return _executar(db, gatilho=gatilho, dry_run=dry_run, hoje=hoje)
    finally:
        _TRAVA.release()


def _executar(
    db: Session, *, gatilho: str, dry_run: bool, hoje
) -> ResultadoTick:
    # 2. pausa global (§3.2 item 2): execução real registra "pausada" e
    #    encerra sem ações; dry-run é somente leitura e continua disponível.
    if not dry_run and pausa.esta_pausado(db):
        return _registrar_pausada(db, gatilho)

    # 3–4. retrato somente leitura + detectores puros
    try:
        desde = _desde_ultima_execucao(db)
        retrato: Retrato = construir_retrato(db, hoje=hoje, desde=desde)
        sugeridas = detectar_tudo(retrato)
    except Exception as exc:  # noqa: BLE001 — falha na leitura nunca vira sucesso
        if dry_run:
            # dry-run não grava nada, nem registro de falha (§6)
            raise ErroCoordenador(_sanificar_erro(exc)) from exc
        return _registrar_falha(db, gatilho, exc)

    # dry-run: devolve sem gravar nada (§6 — sem escrita, nem registro).
    # O orçamento de perguntas (§3.5) já vale na simulação: pergunta além
    # do limite diário ou suprimida há <14 dias não aparece nem aqui.
    if dry_run:
        visiveis, suprimidas_dry = _filtrar_orcamento_perguntas(db, sugeridas)
        return ResultadoTick(
            resultado="dry_run",
            dry_run=True,
            propostas_novas=[
                PropostaOut(
                    tipo=s.tipo,
                    nivel=s.nivel,
                    titulo=s.titulo,
                    dedup_key=s.dedup_key,
                    fingerprint=fingerprint_evidencias(
                        [e.para_dict() for e in s.evidencias]
                    ),
                    persistida=False,
                )
                for s in visiveis
            ],
            perguntas_suprimidas=suprimidas_dry,
            pendentes=len(visiveis),
        )

    # registro da execução (falhas parciais nunca aparecem como sucesso)
    run = CoordinatorRun(gatilho=gatilho, dry_run=False)
    db.add(run)
    db.flush()

    try:
        # expiração (§4): pendente com validade vencida vira "expirada"
        # antes da reavaliação — sai de ESTADOS_ATIVOS e pode ser recriada
        # com evidências novas.
        expiradas = _expirar_vencidas(db)

        chaves_atuais = {s.dedup_key for s in sugeridas}
        novas, atualizadas, obsoletas, suprimidas, perg_suprimidas = _aplicar_propostas(
            db, run, sugeridas
        )

        # execução nível 1 (§3.4): pendentes com ação na allowlist,
        # revalidadas; falha honesta por proposta (§10.14)
        rodada = execucao.executar_pendentes_nivel_1(db, chaves_atuais)

        # execução nível 2 (etapa 4, §3.4): reversível com snapshot +
        # desfazer condicional; pausa já barrada acima (§6)
        rodada2 = execucao.executar_pendentes_nivel_2(db, chaves_atuais)

        pendentes = len(
            db.scalars(
                select(CoordinatorProposal).where(
                    CoordinatorProposal.estado == "pendente"
                )
            ).all()
        )
        resumo = {
            "propostas_novas": len(novas),
            "atualizadas": atualizadas,
            "obsoletas": obsoletas,
            "expiradas": expiradas,
            "suprimidas": suprimidas,
            "perguntas_suprimidas": perg_suprimidas,
            "executadas": rodada.executadas,
            "executadas_nivel_2": rodada2.executadas,
            "falharam": rodada.falhadas + rodada2.falhadas,
            "pendentes": pendentes,
        }
        run.terminado_em = datetime.now(timezone.utc)
        run.resultado = "ok"
        run.resumo = resumo

        registrar_auditoria(
            db,
            ator="sistema",
            acao="coordenador_tick",
            entrada={"gatilho": gatilho, "detectores": len(sugeridas)},
            resultado=resumo,
            reversivel=True,
        )
        db.commit()

        return ResultadoTick(
            resultado="ok",
            dry_run=False,
            run_id=run.id,
            propostas_novas=[
                PropostaOut(
                    tipo=p.tipo,
                    nivel=p.nivel,
                    titulo=p.titulo,
                    dedup_key=p.dedup_key,
                    fingerprint=p.fingerprint,
                    persistida=True,
                    id=p.id,
                )
                for p in novas
            ],
            atualizadas=atualizadas,
            obsoletas=obsoletas,
            expiradas=expiradas,
            suprimidas=suprimidas,
            perguntas_suprimidas=perg_suprimidas,
            executadas=rodada.executadas,
            executadas_nivel_2=rodada2.executadas,
            falharam=rodada.falhadas + rodada2.falhadas,
            pendentes=pendentes,
        )
    except Exception as exc:  # noqa: BLE001 — toda falha é registrada e relatada
        return _registrar_falha(db, gatilho, exc)


def _registrar_pausada(db: Session, gatilho: str) -> ResultadoTick:
    """Pausa ativa (§3.2 item 2, §10.4): execução 'pausada', sem ações."""
    agora = datetime.now(timezone.utc)
    run = CoordinatorRun(
        gatilho=gatilho,
        dry_run=False,
        iniciado_em=agora,
        terminado_em=agora,
        resultado="pausada",
        resumo={"pausada": True, "propostas_novas": 0},
    )
    db.add(run)
    db.flush()
    registrar_auditoria(
        db,
        ator="sistema",
        acao="coordenador_tick",
        entrada={"gatilho": gatilho},
        resultado={"pausada": True},
        reversivel=True,
    )
    db.commit()
    return ResultadoTick(resultado="pausada", dry_run=False, run_id=run.id)


def _expirar_vencidas(db: Session) -> int:
    """Marca ``expirada`` pendentes/adiadas cuja ``validade`` já passou (§4).

    Adiadas entram porque "pular" uma pergunta (etapa 3) a adia com
    validade de 14 dias: vencida, expira e a supressão de 14 dias passa
    a valer a partir da decisão — a pergunta só então pode voltar.
    """
    agora = datetime.now(timezone.utc)
    vencidas = db.scalars(
        select(CoordinatorProposal).where(
            CoordinatorProposal.estado.in_(("pendente", "adiada")),
            CoordinatorProposal.validade.is_not(None),
            CoordinatorProposal.validade < agora,
        )
    ).all()
    for proposta in vencidas:
        proposta.estado = "expirada"
        proposta.decidido_em = agora
    db.flush()
    return len(vencidas)


def _filtrar_orcamento_perguntas(
    db: Session, sugeridas: list[PropostaSugerida]
) -> tuple[list[PropostaSugerida], int]:
    """Dry-run: aplica o orçamento de perguntas (§3.5) só com leitura.

    Devolve (visíveis, suprimidas): pergunta fora do limite diário ou
    suprimida há <14 dias (mesmo fingerprint) fica de fora da simulação.
    """
    visiveis: list[PropostaSugerida] = []
    suprimidas = 0
    novas_perguntas = 0
    for sug in sugeridas:
        if sug.nivel == "pergunta":
            fp = fingerprint_evidencias([e.para_dict() for e in sug.evidencias])
            if perguntas.deve_suprimir(db, dedup_key=sug.dedup_key, fingerprint=fp) or not perguntas.cabe_no_orcamento(
                db, novas_hoje_ate_agora=novas_perguntas
            ):
                suprimidas += 1
                continue
            novas_perguntas += 1
        visiveis.append(sug)
    return visiveis, suprimidas


def _registrar_falha(db: Session, gatilho: str, exc: BaseException) -> ResultadoTick:
    """Registra a execução como ``falhou`` com erro sanitizado (§6) e retorna.

    O ``rollback`` descarta o run parcial (e qualquer escrita do tick); a
    linha ``falhou`` nova é a evidência honesta da falha.
    """
    erro = _sanificar_erro(exc)
    db.rollback()
    falho = CoordinatorRun(
        gatilho=gatilho,
        dry_run=False,
        terminado_em=datetime.now(timezone.utc),
        resultado="falhou",
        erro=erro,
    )
    db.add(falho)
    db.commit()
    return ResultadoTick(
        resultado="falhou", dry_run=False, run_id=falho.id, erro=erro
    )


def _aplicar_propostas(
    db: Session, run: CoordinatorRun, sugeridas: list[PropostaSugerida]
) -> tuple[list[CoordinatorProposal], int, int, int, int]:
    """Grava propostas novas, reavalia as pendentes e obsoleta as que sumiram.

    Dedup avançada (etapa 2, §10.2): além das chaves ativas, uma proposta
    ``aplicada`` com a mesma ``dedup_key`` dentro da janela
    ``JANELA_REAPLICACAO_HORAS`` suprime a recriação — dois ticks
    consecutivos não repetem o efeito do alerta.

    Orçamento de perguntas (etapa 3, §3.5/§10.10): pergunta nova só é
    criada dentro do limite diário e fora da supressão de 14 dias após
    ignorada/expirada/recusada com o mesmo fingerprint.

    Returns:
        (propostas novas, reavaliadas/atualizadas, marcadas como obsoletas,
        criações suprimidas pela janela de reaplicação,
        perguntas suprimidas pelo orçamento/supressão)
    """
    ativas = db.scalars(
        select(CoordinatorProposal).where(
            CoordinatorProposal.estado.in_(ESTADOS_ATIVOS)
        )
    ).all()
    por_chave = {p.dedup_key: p for p in ativas}

    # janela de reaplicação: "aplicada" recente com a mesma chave
    agora = datetime.now(timezone.utc)
    corte = agora - timedelta(hours=JANELA_REAPLICACAO_HORAS)
    aplicadas_recentes = set(
        db.scalars(
            select(CoordinatorProposal.dedup_key).where(
                CoordinatorProposal.estado == "aplicada",
                CoordinatorProposal.decidido_em.is_not(None),
                CoordinatorProposal.decidido_em >= corte,
            )
        ).all()
    )

    novas: list[CoordinatorProposal] = []
    atualizadas = 0
    suprimidas = 0
    perguntas_suprimidas = 0
    novas_perguntas_neste_tick = 0

    for sug in sugeridas:
        evidencias = [e.para_dict() for e in sug.evidencias]
        fp = fingerprint_evidencias(evidencias)
        existente = por_chave.get(sug.dedup_key)
        if existente is not None:
            # reavaliação (§3.4/cenário 8): evidências mudaram → atualiza a
            # pendente; aprovação antiga ficaria vinculada ao fingerprint velho
            if existente.estado == "pendente" and existente.fingerprint != fp:
                existente.evidencias = evidencias
                existente.fingerprint = fp
                existente.titulo = sug.titulo
                existente.justificativa = sug.justificativa
                existente.acao = sug.acao
                atualizadas += 1
            continue  # deduplicação: nada novo com chave já ativa

        if sug.dedup_key in aplicadas_recentes:
            # reaplicação dentro da janela: o alerta já vale; não recria
            suprimidas += 1
            continue

        if sug.nivel == "pergunta":
            # orçamento §3.5: limite diário + supressão pós-ignorar (§10.10)
            if perguntas.deve_suprimir(db, dedup_key=sug.dedup_key, fingerprint=fp) or not perguntas.cabe_no_orcamento(
                db, novas_hoje_ate_agora=novas_perguntas_neste_tick
            ):
                perguntas_suprimidas += 1
                continue
            novas_perguntas_neste_tick += 1

        proposta = CoordinatorProposal(
            run=run,
            tipo=sug.tipo,
            nivel=sug.nivel,
            estado="pendente",
            titulo=sug.titulo,
            justificativa=sug.justificativa,
            evidencias=evidencias,
            acao=sug.acao,
            reversivel=sug.reversivel,
            dedup_key=sug.dedup_key,
            fingerprint=fp,
            validade=datetime.now(timezone.utc)
            + timedelta(days=sug.dias_validade),
        )
        db.add(proposta)
        novas.append(proposta)

    db.flush()

    # obsolescência (cenário 8): pendente cuja situação não existe mais
    chaves_atuais = {s.dedup_key for s in sugeridas}
    pendentes = db.scalars(
        select(CoordinatorProposal).where(
            CoordinatorProposal.estado == "pendente",
            CoordinatorProposal.tipo.in_(TIPOS_PROPOSTA),
        )
    ).all()
    obsoletas = 0
    for p in pendentes:
        if p.dedup_key not in chaves_atuais:
            p.estado = "obsoleta"
            p.decidido_em = datetime.now(timezone.utc)
            obsoletas += 1

    return novas, atualizadas, obsoletas, suprimidas, perguntas_suprimidas


def caixa_de_entrada(db: Session, *, estado: str | None = "pendente") -> dict:
    """Estado para a caixa de entrada (CLI e GUI leem isto; sem regra duplicada)."""
    consulta = select(CoordinatorProposal).order_by(
        CoordinatorProposal.estado, desc(CoordinatorProposal.criado_em)
    )
    if estado and estado != "todos":
        consulta = consulta.where(CoordinatorProposal.estado == estado)
    propostas = db.scalars(consulta).all()

    ultima = db.scalars(
        select(CoordinatorRun).order_by(desc(CoordinatorRun.iniciado_em)).limit(1)
    ).first()
    erros = db.scalars(
        select(CoordinatorRun)
        .where(CoordinatorRun.resultado == "falhou")
        .order_by(desc(CoordinatorRun.iniciado_em))
        .limit(5)
    ).all()
    pendentes = db.scalars(
        select(CoordinatorProposal).where(
            CoordinatorProposal.estado == "pendente"
        )
    ).all()

    return {
        "saude": {
            "ultima_execucao": (
                {
                    "id": ultima.id,
                    "gatilho": ultima.gatilho,
                    "iniciado_em": ultima.iniciado_em.isoformat(),
                    "terminado_em": (ultima.terminado_em.isoformat()
                                     if ultima.terminado_em else None),
                    "resultado": ultima.resultado,
                    "resumo": ultima.resumo,
                    "erro": ultima.erro,
                }
                if ultima
                else None
            ),
            "pausa": pausa.resumo_pausa(db),
            "pendentes": len(pendentes),
            "perguntas_abertas": sum(1 for p in pendentes if p.nivel == "pergunta"),
            "perguntas_hoje": perguntas.contar_perguntas_hoje(db),
            "erros_recentes": [
                {"iniciado_em": r.iniciado_em.isoformat(), "erro": r.erro}
                for r in erros
            ],
        },
        "propostas": [
            {
                "id": p.id,
                "tipo": p.tipo,
                "nivel": p.nivel,
                "estado": p.estado,
                "titulo": p.titulo,
                "justificativa": p.justificativa,
                "evidencias": p.evidencias,
                "acao": p.acao,
                "reversivel": p.reversivel,
                "fingerprint": p.fingerprint,
                "validade": p.validade.isoformat() if p.validade else None,
                "criado_em": p.criado_em.isoformat(),
                "decidido_em": p.decidido_em.isoformat() if p.decidido_em else None,
                "resposta_tipo": p.resposta_tipo,
                "resposta_texto": p.resposta_texto,
            }
            for p in propostas
        ],
    }
