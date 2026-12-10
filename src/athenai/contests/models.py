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
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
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

# --- Trilhas de Cargo (ADR-006) ---
# Papel de uma posição dentro da trilha: principal = edital-alvo, historico =
# edital anterior do mesmo cargo, semelhante = cargo parecido de outro órgão.
PAPIS_TRILHA: tuple[str, ...] = ("principal", "historico", "semelhante")
PapelTrilha = Literal["principal", "historico", "semelhante"]

# Estado da associação: a IA pode sugerir, mas a confirmação é humana.
ESTADOS_TRILHA: tuple[str, ...] = ("pendente", "confirmado")
EstadoTrilha = Literal["pendente", "confirmado"]

# Origem da associação: criada pelo usuário ou sugerida pela classificação.
ORIGEM_TRILHA_USUARIO = "usuario"
ORIGEM_TRILHA_IA = "ia"

# Estados de uma equivalência de tópico na comparação histórica (ADR-006):
# nunca é certeza — é sugestão até o usuário confirmar.
ESTADOS_EQUIVALENCIA: tuple[str, ...] = ("sugerida", "confirmada", "rejeitada")
EstadoEquivalencia = Literal["sugerida", "confirmada", "rejeitada"]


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
    # Nome do arquivo como o usuário o enviou (exibição). O PDF fica em
    # storage/editais/<sha256>.pdf; `arquivo` é o nome interno, nunca caminho.
    nome_original: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Identificação legível dada pelo usuário na interface (ex.: "IBGE —
    # Recenseador — 2026"). Herdada da versão anterior quando omitida numa
    # retificação; é o nome exibido — nunca um ID numérico (ADR-006).
    identificacao: Mapped[str | None] = mapped_column(String(200), nullable=True)
    hash_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    versao: Mapped[int] = mapped_column(Integer)
    data_publicacao: Mapped[date | None] = mapped_column(Date, nullable=True)
    escaneado: Mapped[bool] = mapped_column(Boolean, default=False)
    texto_por_pagina: Mapped[list] = mapped_column(JSON)  # [{pagina, texto}]
    extracao: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # Apêndice B
    correcoes: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # overlay 9.2
    # Estado da revisão humana por campo crítico: {caminho: "confirmado" |
    # "corrigido"} (ADR-006). Sem ele a interface não mostra progresso nem a
    # materialização sabe se a revisão aconteceu; `extracao` continua intacta.
    revisoes: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=dict)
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


# Estados pedagógicos de um TÓPICO (ADR-010, Etapa 2): estado do estudo,
# não do edital. `consolidado` não vem de "estudou" nem de "não errou" —
# só de evidência de domínio (Etapa 3). Nunca é inferido por ausência de dados.
# 
# Semântica:
# - `novo`: tópico ainda não iniciado no AthenAI (default para inserts futuros).
# - `nao_avaliado`: evidências insuficientes para estimar o domínio (tópicos legados
#   sem sessões, tentativas ou cartões SM-2 vinculados). Não implica que o
#   estudante nunca estudou o assunto fora do AthenAI.
# - `em_desenvolvimento`: aprendizagem iniciada por estudo (sessão concluída)
#   ou dificuldade registrada no sistema.
# - `consolidado`: domínio sustentado por evidências suficientes (Etapa 3).
ESTADOS_PEDAGOGICOS: tuple[str, ...] = (
    "novo", "nao_avaliado", "em_desenvolvimento", "consolidado"
)
EstadoPedagogico = Literal["novo", "nao_avaliado", "em_desenvolvimento", "consolidado"]


class Topic(Base):
    """Tópico do conteúdo programático de uma disciplina (GEMINI 9.2, tarefa 6).

    Um item individual do conteúdo programático, ligado à disciplina.

    `estado_pedagogico` (ADR-010, Etapa 2) é **estado do estudo**, não do
    edital. Semântica dos estados:
    - `novo`: tópico ainda não iniciado no AthenAI (default para inserts futuros).
    - `nao_avaliado`: evidências insuficientes para estimar o domínio (tópicos
      legados sem sessões, tentativas ou cartões SM-2 vinculados). Não implica
      que o estudante nunca estudou o assunto fora do AthenAI.
    - `em_desenvolvimento`: aprendizagem iniciada por estudo (sessão concluída)
      ou dificuldade registrada no sistema.
    - `consolidado`: domínio sustentado por evidências suficientes (Etapa 3).
    `consolidado` NUNCA é definido por ter estudado ou por não ter erros —
    só por evidência de domínio (Etapa 3).
    """

    __tablename__ = "topic"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    discipline_id: Mapped[int] = mapped_column(
        ForeignKey("discipline.id", ondelete="CASCADE"), index=True
    )
    texto: Mapped[str] = mapped_column(Text)
    pagina: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estado_pedagogico: Mapped[str] = mapped_column(String(30), default="novo")  # EstadoPedagogico
    # Etapa 3 (ADR-010): domínio, retenção, transferência, prioridade por evidência
    dominio: Mapped[float | None] = mapped_column(Float, nullable=True)
    retencao: Mapped[float | None] = mapped_column(Float, nullable=True)
    transferencia: Mapped[float | None] = mapped_column(Float, nullable=True)
    prioridade_evidencia: Mapped[float | None] = mapped_column(Float, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    disciplina: Mapped[Discipline] = relationship(back_populates="topicos")

    # Pré-requisitos estruturados (Lote A - Knowledge Graph)
    # Tabela de associação N:N com metadados (confiança, estado, origem, evidência)
    pre_requisitos: Mapped[list["TopicPreRequisito"]] = relationship(
        back_populates="topico",
        foreign_keys="TopicPreRequisito.topico_id",
        cascade="all, delete-orphan",
    )
    # Reverso: tópicos que têm este como pré-requisito
    e_pre_requisito_de: Mapped[list["TopicPreRequisito"]] = relationship(
        back_populates="pre_requisito",
        foreign_keys="TopicPreRequisito.pre_requisito_id",
        cascade="all, delete-orphan",
    )


class TopicPreRequisito(Base):
    """Pré-requisito entre tópicos (Lote A - Knowledge Graph).

    Substitui a heurística alfabética por evidência estruturada.
    Cada aresta carrega confiança, estado e evidência verificável.
    """

    __tablename__ = "topic_pre_requisito"

    topico_id: Mapped[int] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"), nullable=False
    )
    pre_requisito_id: Mapped[int] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"), nullable=False
    )
    confianca: Mapped[float] = mapped_column(Float, default=0.8)
    estado: Mapped[str] = mapped_column(String(20), default="confirmado")  # confirmado, inferido, hipotese
    origem: Mapped[str] = mapped_column(String(40), default="edital")  # edital, usuario, analise_curricular
    evidencia: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    topico: Mapped[Topic] = relationship(
        back_populates="pre_requisitos", foreign_keys=[topico_id]
    )
    pre_requisito: Mapped[Topic] = relationship(
        back_populates="e_pre_requisito_de", foreign_keys=[pre_requisito_id]
    )

    __table_args__ = (
        # Nomeada igual à da migration 0015: sem isso Alembic (produção) e
        # `create_all` (testes) gerariam schemas distintos.
        PrimaryKeyConstraint(
            "topico_id", "pre_requisito_id", name="pk_topic_pre_requisito"
        ),
        CheckConstraint("topico_id <> pre_requisito_id",
                        name="ck_topic_pre_requisito_sem_autorreferencia"),
        CheckConstraint("confianca >= 0.0 AND confianca <= 1.0",
                        name="ck_topic_pre_requisito_confianca"),
        CheckConstraint("estado IN ('confirmado', 'inferido', 'hipotese')",
                        name="ck_topic_pre_requisito_estado"),
        CheckConstraint("origem IN ('edital', 'usuario', 'analise_curricular')",
                        name="ck_topic_pre_requisito_origem"),
        # Prefixo `topico_id` é coberto pela PK composta; falta o índice da
        # consulta reversa ("de quem este tópico é pré-requisito?").
        Index("ix_topic_pre_requisito_pre_requisito_id", "pre_requisito_id"),
    )


class CargoTrack(Base):
    """Trilha de Cargo: o cargo que o usuário pretende estudar (ADR-006).

    Uma trilha reúne `Position`s de editais diferentes (órgãos, bancas e anos)
    mantendo cada cargo associado ao seu edital de origem. Apagar/arquivar a
    trilha não remove `Position`, `Document`, `DocumentChunk` nem tentativas.
    """

    __tablename__ = "cargo_track"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(200), index=True)
    escolaridade: Mapped[str | None] = mapped_column(String(300), nullable=True)
    arquivada: Mapped[bool] = mapped_column(Boolean, default=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    posicoes: Mapped[list["CargoTrackPosition"]] = relationship(
        back_populates="trilha", cascade="all, delete-orphan"
    )
    equivalencias: Mapped[list["TopicEquivalence"]] = relationship(
        back_populates="trilha", cascade="all, delete-orphan"
    )


class CargoTrackPosition(Base):
    """Associação trilha ↔ cargo (association object — ADR-006).

    `papel` diz o que a posição representa na trilha; `estado` separa a
    sugestão (IA) da confirmação humana. Não há associação automática
    definitiva só porque os nomes parecem iguais.
    """

    __tablename__ = "cargo_track_position"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_id: Mapped[int] = mapped_column(
        ForeignKey("cargo_track.id", ondelete="CASCADE"), index=True
    )
    position_id: Mapped[int] = mapped_column(
        ForeignKey("position.id", ondelete="CASCADE"), index=True
    )
    papel: Mapped[str] = mapped_column(String(20))                 # PapelTrilha
    estado: Mapped[str] = mapped_column(String(20))                # EstadoTrilha
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    origem: Mapped[str] = mapped_column(String(40))                # usuario | ia
    data_associacao: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    trilha: Mapped[CargoTrack] = relationship(back_populates="posicoes")
    posicao: Mapped[Position] = relationship()

    __table_args__ = (
        UniqueConstraint("track_id", "position_id", name="uq_cargo_track_position"),
    )


class TopicEquivalence(Base):
    """Equivalência de tópico entre dois editais, sugerida na comparação (ADR-006).

    Normalização textual aproximada gera **sugestões**; só o usuário
    confirma. Nunca é usada como certeza nem como previsão de prova.
    """

    __tablename__ = "topic_equivalence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    track_id: Mapped[int] = mapped_column(
        ForeignKey("cargo_track.id", ondelete="CASCADE"), index=True
    )
    topico_a_id: Mapped[int] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE")
    )
    topico_b_id: Mapped[int] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE")
    )
    estado: Mapped[str] = mapped_column(String(20))                # EstadoEquivalencia
    origem: Mapped[str] = mapped_column(String(40))                # comparacao
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    trilha: Mapped[CargoTrack] = relationship(back_populates="equivalencias")

    __table_args__ = (
        UniqueConstraint("track_id", "topico_a_id", "topico_b_id", name="uq_topic_equivalence"),
    )
