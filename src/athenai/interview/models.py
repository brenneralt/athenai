"""Modelos da entrevista de entrada (GEMINI 5.2 e 8).

- `interview_session`: uma execução da entrevista; estado salvo a cada
  resposta, pode ser interrompida e retomada.
- `interview_answer`: bloco, pergunta, resposta, origem, data, estado
  (respondida, pulada, pendente).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from athenai.core.database import Base

EstadoSessao = Literal["em_andamento", "concluida"]
EstadoResposta = Literal["respondida", "pulada", "pendente"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class InterviewSession(Base):
    """Uma sessão da entrevista; `bloco_atual` marca a posição (retomável)."""

    __tablename__ = "interview_session"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    estado: Mapped[str] = mapped_column(String(20), default="em_andamento")
    bloco_atual: Mapped[str] = mapped_column(String(2), default="A")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    respostas: Mapped[list["InterviewAnswer"]] = relationship(
        back_populates="sessao", cascade="all, delete-orphan"
    )


class InterviewAnswer(Base):
    """Resposta (ou pulo) de uma pergunta da entrevista."""

    __tablename__ = "interview_answer"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sessao_id: Mapped[int] = mapped_column(
        ForeignKey("interview_session.id", ondelete="CASCADE"), index=True
    )
    bloco: Mapped[str] = mapped_column(String(2))
    pergunta_id: Mapped[str] = mapped_column(String(10))   # ex.: "A1"
    pergunta_texto: Mapped[str] = mapped_column(Text)
    resposta: Mapped[str | None] = mapped_column(Text, nullable=True)
    origem: Mapped[str] = mapped_column(String(20), default="declarado")
    estado: Mapped[str] = mapped_column(String(20))        # EstadoResposta
    data: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # momento da resposta
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    sessao: Mapped[InterviewSession] = relationship(back_populates="respostas")
