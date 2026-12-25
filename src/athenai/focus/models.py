"""Modelos de dados para o sistema de Foco (Focus/Blocking)."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum as SQLEnum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from athenai.core.database import Base


class FocusProfileStatus(str, Enum):
    """Status de um perfil de foco."""
    ATIVO = "ativo"
    INATIVO = "inativo"


class FocusSessionStatus(str, Enum):
    """Status de uma sessão de foco."""
    ATIVA = "ativa"
    CONCLUIDA = "concluida"
    INTERROMPIDA = "interrompida"
    EXPIRADA = "expirada"


class FocusProfile(Base):
    """Perfil de bloqueio: define o que bloquear (domínios, processos, navegadores)."""

    __tablename__ = "focus_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nome: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    descricao: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Domínios a bloquear (ex: ["facebook.com", "youtube.com"])
    dominios: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    # Nomes de processos a matar (ex: ["steam", "discord", "lutris"])
    processos: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    # Configuração de políticas de navegador
    bloquear_chrome: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    bloquear_firefox: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Metadados
    status: Mapped[FocusProfileStatus] = mapped_column(
        SQLEnum(FocusProfileStatus), default=FocusProfileStatus.ATIVO, nullable=False
    )
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    # Relacionamentos
    sessoes: Mapped[list["FocusSession"]] = relationship(
        "FocusSession", back_populates="perfil", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<FocusProfile(id={self.id}, nome='{self.nome}', dominios={len(self.dominios)})>"


class FocusSession(Base):
    """Sessão de foco ativa ou histórica: vincula perfil + tempo + estudo opcional."""

    __tablename__ = "focus_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    perfil_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("focus_profiles.id", ondelete="SET NULL"), nullable=True
    )

    # Vinculação opcional com bloco de estudo (ciclo)
    study_block_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("study_block.id", ondelete="SET NULL"), nullable=True
    )
    study_session_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("study_session.id", ondelete="SET NULL"), nullable=True
    )

    # Timing
    iniciada_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    prevista_terminar_em: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    terminada_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # Estado
    status: Mapped[FocusSessionStatus] = mapped_column(
        SQLEnum(FocusSessionStatus), default=FocusSessionStatus.ATIVA, nullable=False
    )

    # Snapshot do perfil no momento da ativação (para auditoria)
    perfil_snapshot: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)

    # Relacionamentos
    perfil: Mapped[Optional["FocusProfile"]] = relationship(
        "FocusProfile", back_populates="sessoes"
    )

    def __repr__(self) -> str:
        return f"<FocusSession(id={self.id}, perfil_id={self.perfil_id}, status={self.status})>"


class FocusConfig(Base):
    """Configuração global do sistema de foco (singleton)."""

    __tablename__ = "focus_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    # Apenas uma linha permitida (id=1)
    __table_args__ = (UniqueConstraint("id", name="uq_focus_config_singleton"),)

    # Perfil padrão para ativação rápida
    perfil_padrao_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("focus_profiles.id", ondelete="SET NULL"), nullable=True
    )

    # Daemon
    daemon_ativo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    daemon_intervalo_segundos: Mapped[int] = mapped_column(Integer, default=5, nullable=False)

    # Integração com o ciclo: ativar foco ao iniciar bloco, desativar ao encerrar
    foco_automatico_no_ciclo: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Segurança: domínios que NUNCA devem ser bloqueados (whitelist)
    whitelist_dominios: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)

    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<FocusConfig(daemon_ativo={self.daemon_ativo}, perfil_padrao_id={self.perfil_padrao_id})>"