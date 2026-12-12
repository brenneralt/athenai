"""Persistência do Coordenador (ADR-011, seção 4 — hipótese aprovada).

Duas tabelas apenas:

- ``coordinator_run``: uma linha por tick (gatilho, início/fim, resultado,
  resumo e erro sanitizado).
- ``coordinator_proposal``: propostas tipadas com evidências, ação,
  reversibilidade, chave de deduplicação, fingerprint do estado que a
  fundamenta e prazo de validade.

Estados possíveis de proposta (ADR-011 §4): ``pendente``, ``aplicada``,
``aprovada``, ``recusada``, ``desfeita``, ``expirada``, ``adiada``,
``falhou``, ``obsoleta``. A etapa 1 só produz ``pendente`` e
``obsoleta`` — executar exige etapa posterior aprovada.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from athenai.core.database import Base

# Allowlist fechada de tipos de proposta (ADR-011 §3.3 — tipo fora da
# lista não pode ser gravado nem executado).
TIPOS_PROPOSTA = ("revisao_vencida", "bloco_adiado", "lacuna_perfil", "edital_novo")

# Níveis de autonomia (ADR-011 §3.4). Classificação pelo efeito concreto.
NIVEIS_AUTONOMIA = ("1", "2", "3", "pergunta")

ESTADOS_PROPOSTA = (
    "pendente",
    "aplicada",
    "aprovada",
    "recusada",
    "desfeita",
    "expirada",
    "adiada",
    "falhou",
    "obsoleta",
)

# Estados em que a proposta continua "viva": bloqueia a criação de outra
# com a mesma chave de deduplicação e é o alvo da reavaliação/obsolescência.
ESTADOS_ATIVOS = ("pendente", "aprovada", "adiada")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class CoordinatorRun(Base):
    """Execução (tick) do Coordenador — ADR-011 §3.2 e §4."""

    __tablename__ = "coordinator_run"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    #: como o tick foi disparado: "cli" | "gui" | "agendamento"
    gatilho: Mapped[str] = mapped_column(String(30))
    #: dry-run não grava esta linha (flag presente por completude de contrato)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)

    iniciado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    terminado_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    #: "em_andamento" → "ok" | "falhou" (nunca indica sucesso sem evidência)
    resultado: Mapped[str] = mapped_column(String(20), default="em_andamento")
    #: {"propostas_novas": n, "atualizadas": n, "obsoletas": n, "pendentes": n}
    resumo: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    #: erro sanitizado (tipo + mensagem truncada; nunca segredos)
    erro: Mapped[str | None] = mapped_column(Text, nullable=True)

    propostas: Mapped[list["CoordinatorProposal"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class CoordinatorProposal(Base):
    """Proposta tipada do Coordenador — ADR-011 §3.3."""

    __tablename__ = "coordinator_proposal"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("coordinator_run.id", ondelete="CASCADE"), index=True
    )

    tipo: Mapped[str] = mapped_column(String(30))          # TIPOS_PROPOSTA
    nivel: Mapped[str] = mapped_column(String(10))         # NIVEIS_AUTONOMIA
    estado: Mapped[str] = mapped_column(String(20), default="pendente", index=True)

    titulo: Mapped[str] = mapped_column(String(300))
    justificativa: Mapped[str] = mapped_column(Text)

    #: [{"origem", "data", "resumo", "confianca", "amostra"?}] — proveniência
    evidencias: Mapped[list] = mapped_column(JSON)
    #: ação tipada e validável: {"tipo": ..., "params": {...}}
    acao: Mapped[dict] = mapped_column(JSON)
    reversivel: Mapped[bool] = mapped_column(Boolean, default=True)
    #: snapshot para desfazer (nível 2+) — null na etapa 1
    dados_desfazer: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    #: chave estável de deduplicação (ticks repetidos não duplicam)
    dedup_key: Mapped[str] = mapped_column(String(200), index=True)
    #: hash canônico das evidências — aprovação fica vinculada a ele (§3.4)
    fingerprint: Mapped[str] = mapped_column(String(64))

    #: proposta expira após este dia (ou se reavaliada como obsoleta)
    validade: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decidido_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    run: Mapped[CoordinatorRun] = relationship(back_populates="propostas")
