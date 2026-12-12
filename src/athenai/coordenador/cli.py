"""CLI do Coordenador (ADR-011 §5.2) — etapas 2–3: `rodar`, `caixa`,
`pausar`, `retomar` e `responder` (perguntas, §3.5).

GUI e CLI chamam os mesmos serviços (`tick.executar_tick`,
`tick.caixa_de_entrada` e `pausa.pausar/retomar`); nenhuma regra é
duplicada aqui. Sempre que possível a saída tem `--json` para a GUI
consumir sem parse de texto.
"""

from __future__ import annotations

import json
from typing import Callable

from sqlalchemy.exc import SQLAlchemyError

from athenai.core.config import Settings
from athenai.core.database import make_engine, make_session_factory
from athenai.coordenador import execucao, pausa, perguntas
from athenai.coordenador.tick import (
    ErroCoordenador,
    caixa_de_entrada,
    executar_tick,
)

#: rótulos legíveis dos níveis de autonomia (exibição — a regra é do modelo)
_ROTULOS_NIVEL = {
    "1": "1 — rotina segura",
    "2": "2 — alteração reversível",
    "3": "3 — decisão do usuário",
    "pergunta": "Pergunta",
}


def _abrir_db():
    settings = Settings.from_env()
    engine = make_engine(settings.db_path)
    return make_session_factory(engine)


def executar_coordenador(
    args,
    escrever: Callable[[str], None] = print,
    *,
    Sessao=None,
) -> int:
    """Despacha os subcomandos do Coordenador. Devolve 0 = sucesso."""
    Sessao = Sessao or _abrir_db()
    try:
        if args.subcomando == "rodar":
            return _rodar(args, escrever, Sessao)
        if args.subcomando == "caixa":
            return _caixa(args, escrever, Sessao)
        if args.subcomando == "pausar":
            return _pausar(args, escrever, Sessao)
        if args.subcomando == "retomar":
            return _retomar(args, escrever, Sessao)
        if args.subcomando == "responder":
            return _responder(args, escrever, Sessao)
        if args.subcomando == "desfazer":
            return _desfazer(args, escrever, Sessao)
    except SQLAlchemyError as exc:
        # mensagem limpa (nunca traceback): a GUI exibe o stdout na banner
        causa = str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__
        escrever(f"✗ falha de banco de dados: {causa}")
        escrever(
            "  (as tabelas do Coordenador existem? a migration 0023 cria "
            "coordinator_run/coordinator_proposal e exige autorização)"
        )
        return 1
    escrever(f"subcomando desconhecido: {args.subcomando}")
    return 2


def _rodar(args, escrever, Sessao) -> int:
    """Executa um tick — `--dry-run` não grava nada (ADR-011 §6)."""
    dry_run = bool(getattr(args, "dry_run", False))
    with Sessao() as db:
        try:
            resultado = executar_tick(db, gatilho="cli", dry_run=dry_run)
        except ErroCoordenador as exc:
            if getattr(args, "json", False):
                escrever(json.dumps(
                    {"resultado": "bloqueada", "erro": str(exc)},
                    ensure_ascii=False,
                ))
            else:
                escrever(f"✗ {exc}")
            return 1

    payload = {
        "resultado": resultado.resultado,
        "dry_run": resultado.dry_run,
        "run_id": resultado.run_id,
        "propostas_novas": len(resultado.propostas_novas),
        "atualizadas": resultado.atualizadas,
        "obsoletas": resultado.obsoletas,
        "expiradas": resultado.expiradas,
        "suprimidas": resultado.suprimidas,
        "perguntas_suprimidas": resultado.perguntas_suprimidas,
        "executadas": resultado.executadas,
        "executadas_nivel_2": resultado.executadas_nivel_2,
        "falharam": resultado.falharam,
        "pendentes": resultado.pendentes,
        "erro": resultado.erro,
        "propostas": [
            {
                "tipo": p.tipo,
                "nivel": p.nivel,
                "titulo": p.titulo,
                "dedup_key": p.dedup_key,
                "fingerprint": p.fingerprint,
                "persistida": p.persistida,
            }
            for p in resultado.propostas_novas
        ],
    }

    if getattr(args, "json", False):
        escrever(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if resultado.resultado != "falhou" else 1

    if resultado.resultado == "falhou":
        escrever(f"✗ tick falhou: {resultado.erro}")
        return 1

    if resultado.resultado == "pausada":
        escrever(
            "Coordenador pausado — nenhuma ação autônoma foi executada "
            "(retome com `athenai coordenador retomar`)"
        )
        return 0

    if dry_run:
        escrever(
            f"[dry-run] nada foi gravado — {len(resultado.propostas_novas)} "
            f"proposta(s) seria(m) criada(s), {resultado.pendentes} "
            f"pendente(s) na simulação"
        )
    else:
        escrever(
            f"tick {resultado.resultado}: "
            f"{len(resultado.propostas_novas)} proposta(s) nova(s), "
            f"{resultado.atualizadas} reavaliada(s), "
            f"{resultado.obsoletas} obsoleta(s), "
            f"{resultado.expiradas} expirada(s), "
            f"{resultado.suprimidas} suprimida(s), "
            f"{resultado.executadas} ação(ões) nível 1 executada(s), "
            f"{resultado.executadas_nivel_2} nível 2, "
            f"{resultado.falharam} falhada(s), "
            f"{resultado.pendentes} pendente(s) no total"
        )
    for p in resultado.propostas_novas:
        escrever(f"  • [{_ROTULOS_NIVEL.get(p.nivel, p.nivel)}] {p.titulo}")
    return 0


def _pausar(args, escrever, Sessao) -> int:
    """Ativa a pausa global (idempotente, auditada — ADR-011 §10.4)."""
    motivo = (getattr(args, "motivo", None) or "").strip() or None
    with Sessao() as db:
        pausa.pausar(db, motivo=motivo)
        dados = pausa.resumo_pausa(db)
        db.commit()
    if getattr(args, "json", False):
        escrever(json.dumps(dados, ensure_ascii=False))
        return 0
    escrever("Coordenador pausado — ações autônomas ficam suspensas.")
    if dados.get("motivo"):
        escrever(f"  motivo: {dados['motivo']}")
    escrever("  retome com `athenai coordenador retomar`.")
    return 0


def _retomar(args, escrever, Sessao) -> int:
    """Desativa a pausa global (idempotente, auditada)."""
    with Sessao() as db:
        pausa.retomar(db)
        dados = pausa.resumo_pausa(db)
        db.commit()
    if getattr(args, "json", False):
        escrever(json.dumps(dados, ensure_ascii=False))
        return 0
    escrever("Coordenador retomado — o tick volta a executar ações nível 1.")
    return 0


def _responder(args, escrever, Sessao) -> int:
    """Responde a uma pergunta pendente (ADR-011 §3.5) — mesma regra da GUI."""
    with Sessao() as db:
        try:
            dados = perguntas.responder(
                db,
                args.id,
                texto=getattr(args, "resposta", None),
                nao_sei=bool(getattr(args, "nao_sei", False)),
                pular=bool(getattr(args, "pular", False)),
            )
        except perguntas.ErroPergunta as exc:
            db.rollback()
            if getattr(args, "json", False):
                escrever(json.dumps({"erro": str(exc)}, ensure_ascii=False))
            else:
                escrever(f"✗ {exc}")
            return 2
        db.commit()
    if getattr(args, "json", False):
        escrever(json.dumps(dados, ensure_ascii=False))
        return 0
    escrever(f"Pergunta #{dados['proposta_id']} respondida ({dados['resposta_tipo']}): {dados['efeito']}")
    return 0


def _desfazer(args, escrever, Sessao) -> int:
    """Desfaz proposta nível 2 aplicada, se o estado não tiver mudado (§10.6)."""
    with Sessao() as db:
        try:
            dados = execucao.desfazer(db, args.id)
        except execucao.ErroDesfazer as exc:
            db.rollback()
            if getattr(args, "json", False):
                escrever(json.dumps({"erro": str(exc)}, ensure_ascii=False))
            else:
                escrever(f"✗ {exc}")
            return 2
        db.commit()
    if getattr(args, "json", False):
        escrever(json.dumps(dados, ensure_ascii=False))
        return 0
    escrever(
        f"Proposta #{dados['proposta_id']} desfeita — bloco #{dados['bloco_id']} "
        f"voltou para '{dados['estado_restaurado']}'."
    )
    return 0


def _caixa(args, escrever, Sessao) -> int:
    """Lista a caixa de entrada (propostas + painel de saúde)."""
    estado = getattr(args, "estado", None) or "pendente"
    with Sessao() as db:
        dados = caixa_de_entrada(db, estado=estado)

    if getattr(args, "json", False):
        escrever(json.dumps(dados, ensure_ascii=False, indent=2))
        return 0

    saude = dados["saude"]
    ultima = saude["ultima_execucao"]
    pausa_dados = saude.get("pausa") or {}
    if ultima is None:
        escrever("Coordenador: nenhuma execução registrada ainda.")
        escrever("Rode `athenai coordenador rodar` para gerar as propostas.")
    else:
        escrever(
            f"Última execução: #{ultima['id']} ({ultima['gatilho']}) — "
            f"{ultima['resultado']} em {ultima['iniciado_em']}"
        )
        if ultima.get("erro"):
            escrever(f"  erro: {ultima['erro']}")
    if pausa_dados.get("pausada"):
        escrever("⏸ PAUSADO — nenhuma ação autônoma será executada.")
        if pausa_dados.get("pausada_em"):
            escrever(f"  desde {pausa_dados['pausada_em']}")
        if pausa_dados.get("motivo"):
            escrever(f"  motivo: {pausa_dados['motivo']}")
        escrever("  retome com `athenai coordenador retomar`.")
    escrever(f"Pendentes: {saude['pendentes']}")
    if saude["erros_recentes"]:
        escrever("Erros recentes:")
        for erro in saude["erros_recentes"]:
            escrever(f"  ✗ {erro['iniciado_em']}: {erro['erro']}")

    propostas = dados["propostas"]
    if not propostas:
        escrever(f"(nenhuma proposta com estado '{estado}')")
        return 0

    for p in propostas:
        escrever("")
        escrever(f"#{p['id']} [{_ROTULOS_NIVEL.get(p['nivel'], p['nivel'])}] {p['titulo']}")
        escrever(f"  estado: {p['estado']}  tipo: {p['tipo']}")
        escrever(f"  por que: {p['justificativa']}")
        for ev in p["evidencias"]:
            amostra = f" (amostra {ev['amostra']})" if ev.get("amostra") else ""
            escrever(
                f"  evidência: {ev['resumo']} — {ev['origem']}, "
                f"{ev['data']}, confiança {ev['confianca']}{amostra}"
            )
        acao_tipo = p["acao"].get("tipo")
        if p.get("resposta_tipo"):
            escrever(f"  resposta: {p['resposta_tipo']} — {p.get('resposta_texto') or '(sem texto)'}")
        elif p["estado"] == "aplicada" and p["nivel"] == "1":
            escrever(
                f"  ação: {acao_tipo} — executada automaticamente "
                "(nível 1, auditada)"
            )
        elif p["estado"] == "aplicada" and p["nivel"] == "2":
            escrever(
                f"  ação: {acao_tipo} — executada automaticamente "
                f"(nível 2, reversível: `athenai coordenador desfazer {p['id']}`)"
            )
        elif p["nivel"] == "pergunta" and p["estado"] == "pendente":
            escrever(
                f"  ação proposta: {acao_tipo} — NÃO executada (aguarda sua resposta)"
            )
            escrever(
                f"  responda com: athenai coordenador responder {p['id']} "
                "\"<sua resposta>\" | --nao-sei | --pular"
            )
        else:
            escrever(
                f"  ação proposta: {acao_tipo} — NÃO executada "
                "(aguarda decisão do usuário)"
            )
    return 0
