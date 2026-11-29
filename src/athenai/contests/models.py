"""Modelos de oportunidades e editais (GEMINI 8, 9.1 e 9.2).

Oportunidade Monitor (9.1):
- `opportunity`: órgão, cargo, localidade, situação, banca e datas importantes.
  Situação é conjunto fechado com ordem total (avance apenas para frente).
- `opportunity_source`: URL, tipo, data da verificação e confiabilidade.
  `tipo` inclui os rótulos explícitos da 9.1 — rumor/previsão/especulação/
  não confirmado NÃO são oportunidade séria.
- `opportunity_update`: histórico de mudanças de situação e retificações.

Edital Analyzer (9.2):
- `notice_version`: arquivo original (hash), versão, data e texto processado
  por página. Retificação = nova linha com versão maior; a anterior fica
  preservada. `extracao` guarda o JSON do Apêndice B validado por Pydantic e
  `extracao_estado` controla a revisão humana (pendente → extraido →
  conferido): sem "conferido", nada alimenta elegibilidade ou ranking.
  `correcoes` é o overlay humano da revisão: {caminho_do_campo: valor} — a
  extração bruta do modelo nunca é sobrescrita (evidência, 4.4); valores
  corrigidos têm origem "declarado e conferido" (9.2).
- `position`: cargo com vagas, escolaridade, remuneração, jornada e
  localidade — materializado APÓS a revisão humana.
- `requirement`: texto literal do edital com categoria, página e seção —
  também materializado só após a revisão; origem "declarado e conferido"
  (9.2: confirmações viram essa origem).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Literal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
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

# estados da extração de edital (9.2: revisão humana antes de alimentar
# elegibilidade e ranking — só "conferido" libera o uso)
EXTRACAO_ESTADOS: tuple[str, ...] = ("pendente", "extraido", "conferido")
ExtracaoEstado = Literal["pendente", "extraido", "conferido"]

# categorias de requisito (GEMINI 8 — armazenadas sem acento, como TIPOS_FONTE)
# Inclui categorias para requisitos_adicionais e conteudo_programatico (tarefa 4, revisão 9.2)
CATEGORIAS_REQUISITO: tuple[str, ...] = (
    "escolaridade",
    "formacao_especifica",
    "registro",
    "experiencia",
    "outros",
    "requisito",          # requisitos_adicionais do cargo
    "conteudo_programatico",  # itens do conteúdo programático
)
CategoriaRequisito = Literal[
    "escolaridade", "formacao_especifica", "registro", "experiencia", "outros",
    "requisito", "conteudo_programatico"
]

# origem de valor revisado lado a lado pelo usuário (9.2)
ORIGEM_CONFERIDO = "declarado e conferido"

# estados de revisão por linha materializada
ESTADOS_REVISAO: tuple[str, ...] = ("confirmado", "corrigido")
EstadoRevisao = Literal["confirmado", "corrigido"]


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


class NoticeVersion(Base):
    """Versão de um edital importado (GEMINI 8 e 9.2).

    - `chave` agrupa retificações: mesmo edital publicado de novo gera nova
      linha com `versao` maior; a anterior é preservada (9.2).
    - `hash_sha256` garante idempotência: reimportar o mesmo arquivo não
      duplica linha.
    - `texto_por_pagina` é JSON na forma [{"pagina": 1, "texto": "..."}].
    - `escaneado` sinaliza baixa confiança (9.2: OCR em lote fica para
      quando um edital escaneado real exigir — 6.1).
    """

    __tablename__ = "notice_version"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    chave: Mapped[str] = mapped_column(String(120), index=True)
    arquivo: Mapped[str] = mapped_column(String(255))
    hash_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    versao: Mapped[int] = mapped_column(Integer)
    data_publicacao: Mapped[date | None] = mapped_column(Date, nullable=True)
    escaneado: Mapped[bool] = mapped_column(Boolean, default=False)
    texto_por_pagina: Mapped[list] = mapped_column(JSON)  # [{pagina, texto}]
    extracao: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # Apêndice B
    correcoes: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # overlay 9.2
    extracao_estado: Mapped[str] = mapped_column(String(20), default="pendente")
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    posicoes: Mapped[list["Position"]] = relationship(
        back_populates="edital", cascade="all, delete-orphan"
    )


class Position(Base):
    """Cargo de um edital, materializado após a revisão humana (9.2)."""

    __tablename__ = "position"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    notice_version_id: Mapped[int] = mapped_column(
        ForeignKey("notice_version.id", ondelete="CASCADE"), index=True
    )
    nome: Mapped[str] = mapped_column(String(200))
    escolaridade_exigida: Mapped[str | None] = mapped_column(String(300), nullable=True)
    formacao_especifica: Mapped[str | None] = mapped_column(Text, nullable=True)
    remuneracao: Mapped[str | None] = mapped_column(String(120), nullable=True)
    jornada: Mapped[str | None] = mapped_column(String(120), nullable=True)
    localidade: Mapped[str | None] = mapped_column(String(120), nullable=True)
    vagas_ampla: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vagas_pcd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vagas_outras_reservas: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cadastro_reserva: Mapped[str | None] = mapped_column(String(120), nullable=True)
    origem: Mapped[str] = mapped_column(String(40))       # ORIGEM_CONFERIDO
    estado_revisao: Mapped[str] = mapped_column(String(20))  # EstadoRevisao
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    edital: Mapped[NoticeVersion] = relationship(back_populates="posicoes")
    requisitos: Mapped[list["Requirement"]] = relationship(
        back_populates="posicao", cascade="all, delete-orphan"
    )
    disciplinas: Mapped[list["Discipline"]] = relationship(
        back_populates="posicao", cascade="all, delete-orphan"
    )


class Requirement(Base):
    """Requisito literal do edital com categoria e referência (GEMINI 8, 9.2)."""

    __tablename__ = "requirement"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_id: Mapped[int] = mapped_column(
        ForeignKey("position.id", ondelete="CASCADE"), index=True
    )
    texto: Mapped[str] = mapped_column(Text)
    categoria: Mapped[str] = mapped_column(String(30))    # CategoriaRequisito
    pagina: Mapped[int | None] = mapped_column(Integer, nullable=True)
    secao: Mapped[str | None] = mapped_column(String(300), nullable=True)
    confianca: Mapped[float | None] = mapped_column(Float, nullable=True)
    origem: Mapped[str] = mapped_column(String(40))       # ORIGEM_CONFERIDO
    estado_revisao: Mapped[str] = mapped_column(String(20))  # EstadoRevisao
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    posicao: Mapped[Position] = relationship(back_populates="requisitos")


class Discipline(Base):
    """Disciplina de um cargo com peso e quantidade de questões (GEMINI 9.2, tarefa 6).

    Materializada após a revisão humana, a partir da extração validada.
    """

    __tablename__ = "discipline"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_id: Mapped[int] = mapped_column(
        ForeignKey("position.id", ondelete="CASCADE"), index=True
    )
    nome: Mapped[str] = mapped_column(String(200))
    quantidade_questoes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    peso: Mapped[float | None] = mapped_column(Float, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    posicao: Mapped[Position] = relationship(back_populates="disciplinas")
    topicos: Mapped[list["Topic"]] = relationship(
        back_populates="disciplina", cascade="all, delete-orphan"
    )


class Topic(Base):
    """Tópico do conteúdo programático de uma disciplina (GEMINI 9.2, tarefa 6).

    Um item individual do conteúdo programático, ligado à disciplina.
    """

    __tablename__ = "topic"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    discipline_id: Mapped[int] = mapped_column(
        ForeignKey("discipline.id", ondelete="CASCADE"), index=True
    )
    texto: Mapped[str] = mapped_column(Text)
    pagina: Mapped[int | None] = mapped_column(Integer, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    disciplina: Mapped[Discipline] = relationship(back_populates="topicos")
