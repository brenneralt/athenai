"""Integração Foco ↔ Ciclo: ativa/desativa o modo foco junto aos blocos de estudo.

Regra (GEMINI 4.3 — regras em código): o foco segue o bloco quando o usuário
pediu isso (config `foco_automatico_no_ciclo`). Falha ao aplicar bloqueio NUNCA
bloqueia o estudo — o bloqueio é apoio, não requisito.

Uso a partir do CLI/GUI:
    ativar_foco_no_bloco(db, bloco_id)   → ao `bloco-iniciar`
    desativar_foco_no_bloco(db)          → ao `bloco-encerrar`/`adiar`/`pular`
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.focus.cli import _obter_config, _sessao_foco_aberta
from athenai.questions.models import StudySession
from athenai.focus.models import (
    FocusProfile,
    FocusProfileStatus,
    FocusSession,
    FocusSessionStatus,
)


def foco_automatico_ativo(db: Session) -> bool:
    """O foco deve seguir o ciclo automaticamente? (config singleton)."""
    config = _obter_config(db)
    return bool(getattr(config, "foco_automatico_no_ciclo", False))


def ativar_foco_no_bloco(db: Session, bloco_id: int | None) -> dict[str, Any]:
    """Ativa o foco vinculado a um bloco de estudo. Retorna resumo (nunca levanta)."""
    resumo: dict[str, Any] = {"ativado": False}
    try:
        if not foco_automatico_ativo(db):
            resumo["motivo"] = "foco_automatico_desligado"
            return resumo
        if _sessao_foco_aberta(db) is not None:
            resumo["motivo"] = "ja_ativo"
            return resumo

        config = _obter_config(db)
        perfil: FocusProfile | None = None
        if config.perfil_padrao_id:
            perfil = db.get(FocusProfile, config.perfil_padrao_id)
        if perfil is None or perfil.status != FocusProfileStatus.ATIVO:
            perfil = (
                db.query(FocusProfile)
                .filter(FocusProfile.status == FocusProfileStatus.ATIVO)
                .first()
            )
        if perfil is None:
            resumo["motivo"] = "sem_perfil"
            return resumo

        # Pega whitelist da config global
        whitelist = config.whitelist_dominios or []

        # Import local: evita ciclo focus → blocker no import do módulo
        from athenai.focus.blocker import FocusBlocker

        # Vínculo com a sessão de estudo aberta do bloco (prompt 02,
        # lote 6): o foco automático nasce junto da sessão (`bloco-
        # iniciar` abre a sessão antes de ativar o foco), então a
        # FocusSession guarda as duas FKs — bloco e sessão. Sem sessão
        # aberta neste instante, fica NULL honestamente (nunca chuta).
        study_session_id = None
        if bloco_id is not None:
            sessao_bloco = db.execute(
                select(StudySession).where(
                    StudySession.block_id == bloco_id,
                    StudySession.estado == "em_andamento",
                )
            ).scalars().first()
            if sessao_bloco is not None:
                study_session_id = sessao_bloco.id

        sessao = FocusSession(
            perfil_id=perfil.id,
            study_block_id=bloco_id,
            study_session_id=study_session_id,
            perfil_snapshot={
                "id": perfil.id,
                "nome": perfil.nome,
                "dominios": perfil.dominios,
                "processos": perfil.processos,
                "bloquear_chrome": perfil.bloquear_chrome,
                "bloquear_firefox": perfil.bloquear_firefox,
                "whitelist": whitelist,
            },
        )
        db.add(sessao)
        db.flush()

        blocker = FocusBlocker(perfil, whitelist=whitelist)
        resultados = blocker.aplicar()
        # Reatribuir o snapshot: mutação in-place de coluna JSON não é
        # rastreada pelo SQLAlchemy e o resultado se perderia no banco.
        snapshot = dict(sessao.perfil_snapshot or {})
        snapshot["aplicacao"] = resultados
        sessao.perfil_snapshot = snapshot
        db.flush()

        resumo.update({"ativado": True, "sessao_id": sessao.id, "perfil": perfil.nome,
                       "study_session_id": study_session_id,
                       "aplicacao": resultados})
        return resumo
    except Exception as erro:  # noqa: BLE001 — foco não pode derrubar o estudo
        resumo["erro"] = str(erro)
        return resumo


def desativar_foco_no_bloco(db: Session) -> dict[str, Any]:
    """Desativa o foco ativo (fim do bloco, adiar, pular). Nunca levanta."""
    resumo: dict[str, Any] = {"desativado": False}
    try:
        sessao = _sessao_foco_aberta(db)
        if sessao is None:
            return resumo

        snap = sessao.perfil_snapshot or {}
        whitelist = snap.get("whitelist", [])
        from datetime import datetime, timezone

        from athenai.focus.blocker import FocusBlocker
        from athenai.focus.models import FocusProfile as FP

        perfil_temp = FP(
            id=snap.get("id"),
            nome=snap.get("nome", ""),
            dominios=snap.get("dominios", []),
            processos=snap.get("processos", []),
            bloquear_chrome=snap.get("bloquear_chrome", True),
            bloquear_firefox=snap.get("bloquear_firefox", True),
        )
        blocker = FocusBlocker(perfil_temp, whitelist=whitelist)
        resultados = blocker.remover()

        sessao.status = FocusSessionStatus.CONCLUIDA
        sessao.terminada_em = datetime.now(timezone.utc)
        # Reatribuir o snapshot: mutação in-place de coluna JSON não é
        # rastreada pelo SQLAlchemy e o resultado se perderia no banco.
        snapshot = dict(sessao.perfil_snapshot or {})
        snapshot["remocao"] = resultados
        sessao.perfil_snapshot = snapshot
        db.flush()

        resumo.update({"desativado": True, "sessao_id": sessao.id, "remocao": resultados})
        return resumo
    except Exception as erro:  # noqa: BLE001
        resumo["erro"] = str(erro)
        return resumo


def _msg_aplicacao(resumo: dict[str, Any]) -> str:
    """Linha curta de status para mostrar após iniciar/encerrar bloco."""
    if not resumo.get("ativado") and not resumo.get("desativado"):
        motivo = resumo.get("motivo") or resumo.get("erro")
        return f" [foco: {motivo}]" if motivo else ""
    partes = []
    if resumo.get("ativado"):
        partes.append(f"foco ativado ({resumo.get('perfil', '?')})")
    if resumo.get("desativado"):
        # `remocao` vem camada a camada do FocusBlocker.remover(); dizer
        # "foco desativado" quando hosts/policies continuam de pé é mentira
        # (validação de uso real 13/12/2026 — a falha de permissão era
        # engolida pela mensagem).
        falhas = sorted(
            nome
            for nome, camada in (resumo.get("remocao") or {}).items()
            if isinstance(camada, dict) and camada.get("ok") is False
        )
        if falhas:
            partes.append(
                "sessão de foco encerrada, mas o bloqueio permanece ("
                + ", ".join(falhas)
                + ") — rode `athenai foco desativar` no terminal"
            )
        else:
            partes.append("foco desativado")
    return f" [{'; '.join(partes)}]"
