"""Modelos do núcleo (Fase 1, tarefa 1a).

GEMINI 8: só as tabelas necessárias agora; as demais entram por migração
quando o módulo correspondente começar. Toda tabela tem chave, data de
criação e de atualização.

Tabelas aqui:
- `audit_log`: auditoria de ações (GEMINI 8 e 12.2).
- `llm_usage`: registro de uso do Model Gateway (GEMINI 8) — populada na 1b.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import JSON, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from athenai.core.database import Base

Ator = Literal["usuario", "humano", "sistema", "agente"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AuditLog(Base):
    """Uma linha por ação relevante: quem, o quê, com qual resultado, se é reversível."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ator: Mapped[str] = mapped_column(String(16))          # usuario | humano | sistema | agente
    acao: Mapped[str] = mapped_column(String(120))
    entrada: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    resultado: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reversivel: Mapped[bool] = mapped_column(Boolean)
    data: Mapped[datetime] = mapped_column(DateTime(timezone=True))  # momento da ação
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class LlmUsage(Base):
    """Consumo do Model Gateway por chamada (tokens, custo estimado, latência)."""

    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provedor: Mapped[str] = mapped_column(String(40))
    modelo: Mapped[str] = mapped_column(String(80))
    tarefa: Mapped[str] = mapped_column(String(80))
    tokens: Mapped[int] = mapped_column(Integer, default=0)
    custo_estimado: Mapped[float | None] = mapped_column(nullable=True)
    latencia_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
