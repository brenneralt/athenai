"""Modelos de oportunidades (GEMINI 8 e 9.1 — Opportunity Monitor).

- `opportunity`: órgão, cargo, localidade, situação, banca e datas importantes.
  Situação é conjunto fechado com ordem total (avance apenas para frente).
- `opportunity_source`: URL, tipo, data da verificação e confiabilidade.
  `tipo` inclui os rótulos explícitos da 9.1 — rumor/previsão/especulação/
  não confirmado NÃO são oportunidade séria.
- `opportunity_update`: histórico de mudanças de situação e retificações.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from sqlalchemy import Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from athenai.core.database import Base

# ordem total: só se avança para frente (regra determinística, testada)
SITUACOES: tuple[str, ...] = (
    "previsto",
    "autorizado",
    "edital_publicado",
    "inscricoes_abertas",
    "encerrado",
)
Situacao = Literal[
    "previsto", "autorizado", "edital_publicado", "inscricoes_abertas", "encerrado"
]

TIPOS_FONTE: tuple[str, ...] = (
    "oficial",
    "secundario",
    "previsao",
    "especulacao",
    "nao_confirmado",
)
TipoFonte = Literal[
    "oficial", "secundario", "previsao", "especulacao", "nao_confirmado"
]

# fontes cuja informação é séria (9.1: rumor não é oportunidade)
FONTES_SERIAS: frozenset[str] = frozenset({"oficial", "secundario"})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Opportunity(Base):
    """Oportunidade de concurso acompanhada."""

    __tablename__ = "opportunity"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    orgao: Mapped[str] = mapped_column(String(200))
    cargo: Mapped[str | None] = mapped_column(String(200), nullable=True)
    localidade: Mapped[str | None] = mapped_column(String(120), nullable=True)
    situacao: Mapped[str] = mapped_column(String(30))      # Situacao
    banca: Mapped[str | None] = mapped_column(String(120), nullable=True)
    datas: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # nome → ISO
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    fontes: Mapped[list["OpportunitySource"]] = relationship(
        back_populates="oportunidade", cascade="all, delete-orphan"
    )
    historico: Mapped[list["OpportunityUpdate"]] = relationship(
        back_populates="oportunidade", cascade="all, delete-orphan"
    )


class OpportunitySource(Base):
    """Fonte de uma oportunidade: URL, tipo, verificação e confiabilidade."""

    __tablename__ = "opportunity_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    oportunidade_id: Mapped[int] = mapped_column(
        ForeignKey("opportunity.id", ondelete="CASCADE"), index=True
    )
    url: Mapped[str] = mapped_column(Text)
    tipo: Mapped[str] = mapped_column(String(30))          # TipoFonte
    data_verificacao: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    confiabilidade: Mapped[float | None] = mapped_column(Float, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    oportunidade: Mapped[Opportunity] = relationship(back_populates="fontes")


class OpportunityUpdate(Base):
    """Mudança de situação ou retificação — histórico imutável."""

    __tablename__ = "opportunity_update"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    oportunidade_id: Mapped[int] = mapped_column(
        ForeignKey("opportunity.id", ondelete="CASCADE"), index=True
    )
    situacao_anterior: Mapped[str | None] = mapped_column(String(30), nullable=True)
    situacao_nova: Mapped[str] = mapped_column(String(30))
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    data: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    oportunidade: Mapped[Opportunity] = relationship(back_populates="historico")
