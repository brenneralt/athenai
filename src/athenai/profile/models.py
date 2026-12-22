"""Modelos do perfil do usuário (GEMINI 8, seção 8).

- `profile_fact`: base do modelo do usuário — cada dado tem origem, data e a
  pergunta/fonte que o gerou; estado permite substituir e contestar.
- `goal`: metas declaradas na entrevista (5.2).
- `availability_slot`: disponibilidade semanal base (5.2 bloco C).
- `learning_journey`: jornada de aprendizagem simultânea (ADR-015) —
  objetivo de estudo com prazo, estado e critério de sucesso próprios;
  a evidência (tentativas/domínio) continua comum, vista por jornada.

Origem e estado são conjuntos fechados (GEMINI 9.3). Valores em ASCII
("secundario", "substituido") para comparação estável em código.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from athenai.core.database import Base

OrigemFato = Literal[
    "declarado", "medido", "oficial", "secundario", "inferido", "importado"
]
EstadoFato = Literal["ativo", "substituido", "contestado"]
EstadoMeta = Literal["ativa", "concluida", "cancelada"]
TipoSlot = Literal["fixo", "flexivel", "descanso"]
# ADR-015: jornadas simultâneas do usuário (concurso IBGE, universidade,
# base de concursos 2027). Estado segue a convenção de ASCII em código.
TipoJornada = Literal["concurso", "academico", "base"]
EstadoJornada = Literal["ativa", "pausada", "concluida"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ProfileFact(Base):
    """Um fato sobre o usuário: chave, valor, origem, confiança, data, fonte, estado."""

    __tablename__ = "profile_fact"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chave: Mapped[str] = mapped_column(String(80), index=True)
    valor: Mapped[object] = mapped_column(JSON)  # texto, número ou lista
    origem: Mapped[str] = mapped_column(String(20))          # OrigemFato
    confianca: Mapped[float | None] = mapped_column(Float, nullable=True)
    data: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # momento do fato
    pergunta_ou_fonte: Mapped[str | None] = mapped_column(String(300), nullable=True)
    estado: Mapped[str] = mapped_column(String(20), default="ativo")  # EstadoFato
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class Goal(Base):
    """Meta: descrição, alvo, prazo, prioridade, estado."""

    __tablename__ = "goal"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    descricao: Mapped[str] = mapped_column(String(300))
    cargo_ou_area: Mapped[str | None] = mapped_column(String(200), nullable=True)
    prazo: Mapped[date | None] = mapped_column(Date, nullable=True)
    prioridade: Mapped[int] = mapped_column(Integer, default=1)
    estado: Mapped[str] = mapped_column(String(20), default="ativa")  # EstadoMeta
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class LearningJourney(Base):
    """Jornada de aprendizagem simultânea (ADR-015, alternativa C).

    Um objetivo de estudo com prazo, estado e critério de sucesso próprios
    (ex.: concurso IBGE jan/2027; Cálculo I na universidade; base de
    concursos 2027). A evidência de aprendizagem NÃO é por jornada —
    tentativas e domínio são comuns; o que muda é o escopo, o critério de
    sucesso e o prazo.

    Âncoras opcionais (`goal`/`position`/`opportunity`): a jornada pode
    nascer de uma meta declarada, de um cargo de edital ou de uma
    oportunidade acompanhada — `SET NULL` porque apagar a âncora não
    apaga o histórico da jornada.
    """

    __tablename__ = "learning_journey"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tipo: Mapped[str] = mapped_column(String(20))  # TipoJornada
    nome: Mapped[str] = mapped_column(String(200))
    prazo: Mapped[date | None] = mapped_column(Date, nullable=True)
    estado: Mapped[str] = mapped_column(String(20), default="ativa")  # EstadoJornada
    prioridade_declarada: Mapped[int] = mapped_column(Integer, default=1)
    criterio_sucesso: Mapped[str | None] = mapped_column(Text, nullable=True)

    goal_id: Mapped[int | None] = mapped_column(
        ForeignKey("goal.id", ondelete="SET NULL"), nullable=True, index=True
    )
    position_id: Mapped[int | None] = mapped_column(
        ForeignKey("position.id", ondelete="SET NULL"), nullable=True, index=True
    )
    opportunity_id: Mapped[int | None] = mapped_column(
        ForeignKey("opportunity.id", ondelete="SET NULL"), nullable=True, index=True
    )

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class AvailabilitySlot(Base):
    """Janela de disponibilidade: dia da semana, horário, tipo e energia.

    `dia_semana`: 0=segunda … 6=domingo (convenção `date.weekday()`).
    """

    __tablename__ = "availability_slot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dia_semana: Mapped[int] = mapped_column(Integer)  # 0=seg … 6=dom
    janela: Mapped[str] = mapped_column(String(80))   # ex.: "manhã", "08:00-10:00"
    tipo: Mapped[str] = mapped_column(String(20))     # TipoSlot
    energia: Mapped[str | None] = mapped_column(String(40), nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
