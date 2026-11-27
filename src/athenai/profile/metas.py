"""Metas do usuário (GEMINI 8 — `goal`; saída da entrevista, 5.2).

Sem commit — o chamador controla a transação.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.profile.models import Goal


def criar_ou_atualizar_meta(
    db: Session,
    *,
    descricao: str,
    prazo: date | None = None,
    cargo_ou_area: str | None = None,
    prioridade: int = 1,
) -> Goal:
    """Cria a meta, ou atualiza o prazo se já existir a mesma descrição.

    Evita duplicar a mesma meta quando o usuário refaz um bloco ou repete a
    entrevista (a fonte oficial continua sendo uma linha por meta).
    """
    existente = db.scalars(
        select(Goal).where(Goal.descricao == descricao).order_by(Goal.id.desc())
    ).first()
    if existente is not None:
        if prazo is not None:
            existente.prazo = prazo
        if cargo_ou_area is not None:
            existente.cargo_ou_area = cargo_ou_area
        return existente

    meta = Goal(
        descricao=descricao,
        prazo=prazo,
        cargo_ou_area=cargo_ou_area,
        prioridade=prioridade,
        estado="ativa",
    )
    db.add(meta)
    return meta


def metas_ativas(db: Session) -> list[Goal]:
    """Metas em estado "ativa", por prioridade e prazo."""
    return list(
        db.scalars(
            select(Goal)
            .where(Goal.estado == "ativa")
            .order_by(Goal.prioridade, Goal.prazo.is_(None), Goal.prazo)
        ).all()
    )
