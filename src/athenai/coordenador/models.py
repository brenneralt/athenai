"""Persistência do Coordenador (ADR-011, seção 4 — hipótese aprovada).

Três tabelas:

- ``coordinator_run``: uma linha por tick (gatilho, início/fim, resultado,
  resumo e erro sanitizado).
- ``coordinator_proposal``: propostas tipadas com evidências, ação,
  reversibilidade, chave de deduplicação, fingerprint do estado que a
  fundamenta e prazo de validade.
- ``coordinator_config``: configuração global (singleton) — hoje só a
  pausa global (ADR-011 §3.2 item 2 e §10.4), etapa 2.

Estados possíveis de proposta (ADR-011 §4): ``pendente``, ``aplicada``,
``aprovada``, ``recusada``, ``desfeita``, ``expirada``, ``adiada``,
``falhou``, ``obsoleta``. A etapa 1 produzia ``pendente`` e ``obsoleta``;
a etapa 2 acrescenta ``aplicada`` (executor nível 1), ``expirada``
(validade vencida) e ``falhou`` (falha honesta de ação — §10.14).

A etapa 3 acrescenta a resposta às propostas ``nivel="pergunta"``
(§3.5): ``resposta_tipo`` (``substantiva`` | ``nao_sei`` | ``pulada``) e
``resposta_texto`` na própria linha da proposta — a resposta em si segue
o caminho de escrita existente do motor de entrevista quando a pergunta
é de perfil; aqui fica só o registro da decisão sobre a pergunta.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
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

#: Janela de deduplicação avançada (etapa 2): uma proposta ``aplicada``
#: com a mesma ``dedup_key`` dentro desta janela suprime a recriação —
#: dois ticks consecutivos não repetem o efeito do alerta (§10.2).
JANELA_REAPLICACAO_HORAS = 24

# --- Orçamento de perguntas (ADR-011 §3.5, etapa 3) ---
#: máximo de perguntas NOVAS por dia (ticks do mesmo dia não estouram)
PERGUNTAS_POR_DIA = 3
#: dias até uma pergunta sem resposta expirar (validade já é 7 nos detectores)
PERGUNTA_EXPIRA_DIAS = 7
#: após ignorada/expirada/recusada, a mesma pergunta (mesmo fingerprint)
#: não reaparece por este prazo — salvo mudança material das evidências
SUPRESSAO_PERGUNTA_DIAS = 14

#: tipos de resposta a uma pergunta (§3.5): substantiva cria fato/efeito;
#: "nao_sei" é ausência de conhecimento (sem fato); "pulada" não é negativa
RESPOSTA_SUBSTANTIVA = "substantiva"
RESPOSTA_NAO_SEI = "nao_sei"
RESPOSTA_PULADA = "pulada"
TIPOS_RESPOSTA = (RESPOSTA_SUBSTANTIVA, RESPOSTA_NAO_SEI, RESPOSTA_PULADA)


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

    #: "em_andamento" → "ok" | "falhou" | "pausada" (nunca sucesso sem
    #: evidência; "pausada" = pausa global ativa, §10.4)
    resultado: Mapped[str] = mapped_column(String(20), default="em_andamento")
    #: {"propostas_novas", "atualizadas", "obsoletas", "expiradas",
    #:  "suprimidas", "executadas", "falharam", "pendentes"} ou {"pausada"}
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

    #: resposta a proposta ``nivel="pergunta"`` (etapa 3, §3.5): tipo
    #: (substantiva|nao_sei|pulada) e texto livre declarado pelo usuário.
    #: Null enquanto a pergunta está pendente.
    resposta_tipo: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resposta_texto: Mapped[str | None] = mapped_column(Text, nullable=True)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    run: Mapped[CoordinatorRun] = relationship(back_populates="propostas")


class CoordinatorConfig(Base):
    """Configuração global do Coordenador (singleton) — ADR-011 §3.2/§10.4.

    Hoje guarda apenas a **pausa global**: com ``pausada=True`` o tick
    registra uma execução ``pausada`` e encerra sem ações (nenhuma ação
    autônoma é executada). Persistente, visível na CLI e na GUI e
    respeitada antes de cada ação (§6).
    """

    __tablename__ = "coordinator_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    # Apenas uma linha permitida (id=1), como em focus_config.
    __table_args__ = (UniqueConstraint("id", name="uq_coordinator_config_singleton"),)

    #: pausa global ativa — impede ações autônomas do tick
    pausada: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pausada_em: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    #: quem pausou ("usuario") — o produto nunca pausa sozinho na etapa 2
    pausada_por: Mapped[str | None] = mapped_column(String(30), nullable=True)
    #: motivo declarado no momento da pausa (opcional, exibido no painel)
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)

    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    def __repr__(self) -> str:
        return f"<CoordinatorConfig(pausada={self.pausada})>"
