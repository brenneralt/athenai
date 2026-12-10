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

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    text,
)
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


class VaultConfig(Base):
    """Configuração do cofre Obsidian (Lote A).

    Singleton: apenas uma linha com id=1.
    Persiste no banco além do .env para uso pelo worker de sincronização.
    """

    __tablename__ = "vault_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    vault_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    auto_sync: Mapped[bool] = mapped_column(Boolean, default=False)
    sync_interval_minutes: Mapped[int] = mapped_column(Integer, default=60)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_vault_config_singleton"),
        CheckConstraint("sync_interval_minutes > 0", name="ck_vault_config_intervalo"),
    )


class VaultSyncOutbox(Base):
    """Outbox para sincronização automática do cofre Obsidian (Lote A).

    Operações pendentes (upsert/delete) para entidades exportadas.
    Idempotência garantida por idempotency_key única.
    """

    __tablename__ = "vault_sync_outbox"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    operation: Mapped[str] = mapped_column(String(20), nullable=False)  # upsert, delete
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'done', 'failed')",
            name="ck_vault_sync_outbox_status",
        ),
        CheckConstraint(
            "operation IN ('upsert', 'delete')",
            name="ck_vault_sync_outbox_operation",
        ),
        CheckConstraint("attempts >= 0", name="ck_vault_sync_outbox_attempts"),
        Index("ix_vault_sync_outbox_entity", "entity_type", "entity_id"),
        Index(
            "ix_vault_sync_outbox_pending",
            "status",
            sqlite_where=text("status = 'pending'"),
        ),
    )
