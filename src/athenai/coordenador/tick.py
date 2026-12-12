"""Tick do Coordenador (ADR-011 §3.2) — função curta, sem daemon, sem LLM.

Ordem do tick (§3.2): trava → retrato somente-leitura → detectores puros →
propostas tipadas com fingerprint → deduplicação/reavaliação → registro da
execução → auditoria. A política de autonomia e as ações são etapas
posteriores (2+); aqui **nenhuma ação é executada**.

Dry-run (§6): ``dry_run=True`` não escreve nada em banco — nem run, nem
proposta, nem auditoria — e devolve o que seria proposto.

Idempotência (§6): dois ticks seguidos não duplicam propostas — a chave de
deduplicação é verificada contra propostas ativas; evidências mudadas
atualizam a proposta pendente (reavaliação, §3.4) e a ausência da situação
atual a marca como ``obsoleta`` (cenário 8: nada é executado silenciosamente
com evidências velhas).

Concorrência: uma execução por vez via trava em processo (GUI e CLI são
processos separados — para a etapa 1 isso basta; controle otimista em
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
from athenai.coordenador.detectores import (
    PropostaSugerida,
    Retrato,
    construir_retrato,
    detectar_tudo,
)
from athenai.coordenador.models import (
    ESTADOS_ATIVOS,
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
    resultado: str                 # "ok" | "dry_run" | "falhou"
    dry_run: bool
    run_id: int | None = None
    propostas_novas: list[PropostaOut] = field(default_factory=list)
    atualizadas: int = 0
    obsoletas: int = 0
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
    # 1–2. (pausa global é etapa 2 — hoje não existe; tick segue)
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

    # dry-run: devolve sem gravar nada (§6 — sem escrita, nem registro)
    if dry_run:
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
                for s in sugeridas
            ],
            pendentes=len(sugeridas),
        )

    # registro da execução (falhas parciais nunca aparecem como sucesso)
    run = CoordinatorRun(gatilho=gatilho, dry_run=False)
    db.add(run)
    db.flush()

    try:
        novas, atualizadas, obsoletas = _aplicar_propostas(db, run, sugeridas)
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
            pendentes=pendentes,
        )
    except Exception as exc:  # noqa: BLE001 — toda falha é registrada e relatada
        return _registrar_falha(db, gatilho, exc)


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
) -> tuple[list[CoordinatorProposal], int, int]:
    """Grava propostas novas, reavalia as pendentes e obsoleta as que sumiram.

    Returns:
        (propostas novas, reavaliadas/atualizadas, marcadas como obsoletas)
    """
    ativas = db.scalars(
        select(CoordinatorProposal).where(
            CoordinatorProposal.estado.in_(ESTADOS_ATIVOS)
        )
    ).all()
    por_chave = {p.dedup_key: p for p in ativas}
    chaves_atuais = {s.dedup_key for s in sugeridas}

    novas: list[CoordinatorProposal] = []
    atualizadas = 0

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

    return novas, atualizadas, obsoletas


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
            "pendentes": len(pendentes),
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
            }
            for p in propostas
        ],
    }
