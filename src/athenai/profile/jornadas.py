"""Jornadas de aprendizagem (ADR-015, Etapa 2 — casca multi-jornadas).

Consultas puras sobre `learning_journey`: quem resolve política de escopo
(ambiguidade, erros) é `contests.ciclo.plano_ativo` — este módulo não
importa concursos nem ciclos (sem ciclo de importação).

Sem commit — o chamador controla a transação (mesma convenção de
`profile/metas.py`).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.profile.models import LearningJourney


def jornadas_ativas(db: Session) -> list[LearningJourney]:
    """Jornadas em estado "ativa", por prioridade declarada e prazo.

    Mesma convenção de ordenação de `metas_ativas`: prioridade primeiro,
    prazo sem data por último.
    """
    return list(
        db.scalars(
            select(LearningJourney)
            .where(LearningJourney.estado == "ativa")
            .order_by(
                LearningJourney.prioridade_declarada,
                LearningJourney.prazo.is_(None),
                LearningJourney.prazo,
            )
        ).all()
    )


def jornada_de_position(db: Session, position_id: int) -> LearningJourney | None:
    """Jornada ancorada neste cargo (`position_id`), a ativa primeiro."""
    stmt = (
        select(LearningJourney)
        .where(LearningJourney.position_id == position_id)
        .order_by(
            LearningJourney.estado != "ativa",
            LearningJourney.id,
        )
    )
    return db.execute(stmt).scalars().first()


def criar_jornada_concurso(
    db: Session,
    *,
    nome: str,
    prazo: date | None,
    position_id: int,
    prioridade_declarada: int = 1,
) -> LearningJourney:
    """Cria a jornada de concurso ancorada no cargo (sem commit).

    `criar_ciclo` usa esta rotina na mesma transação do plano — jornada e
    plano nascem juntos ou nada é gravado.
    """
    jornada = LearningJourney(
        tipo="concurso",
        nome=nome,
        prazo=prazo,
        estado="ativa",
        prioridade_declarada=prioridade_declarada,
        position_id=position_id,
    )
    db.add(jornada)
    db.flush()
    return jornada
