"""Conceitos, competências e memória de aprendizagem (fundação revisada).

Invariante arquitetural: nenhuma informação necessária para reconstruir uma
interpretação pode ser perdida ou sobrescrita. Isto NÃO é event sourcing
completo — é histórico aditivo apenas onde a reconstrução exige:

- `Concept` / `Competency`: identidades estáveis de conhecimento. Não
  guardam nota — avaliação mora nos snapshots.
- `CompetencyConcept` / `CompetencyPrerequisite`: relações da estrutura,
  com proveniência e estado. Pré-requisito é entre COMPETÊNCIAS e pode
  cruzar conceitos.
- `LearningIntervention`: ocorrência temporal (o que foi apresentado,
  quando, em que sessão, com qual alvo opcional). Registrar a sequência
  NÃO afirma causalidade — efeito é interpretação posterior.
- `EvidenceClassification`: assertiva append-only que liga uma tentativa a
  uma competência COM DIREÇÃO (sustenta/contradiz/contextualiza),
  proveniência, justificativa, confiança e duas temporalidades:
  `registrado_em` (quando foi registrada) e a vigência (`aplica_de/até`,
  `superseded_by_id`/`substituido_em`). Corrigir = nova assertiva que
  supersede; a anterior permanece. Várias assertivas por par coexistem.
- `QuestionVersion`: versão imutável de enunciado/alternativas/gabarito.
  A resposta do estudante é acontecimento; correto/incorreto é
  interpretação SEGUNDO uma versão do gabarito.
- `CompetencyAssessmentSnapshot` + `...Result` + `...Input`: interpretação
  como snapshot imutável por execução — regra, contexto, entradas exatas
  (acontecimentos, classificações, versões de questão/gabarito, papel e
  gabarito utilizado) e exclusões com motivo. O "estado atual" é o
  snapshot mais recente (projeção), nunca a única linha.
- `JourneyCompetency`: alvo/contexto por jornada (nível esperado, estado).
  A evidência é global; a jornada não duplica conhecimento.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from athenai.core.database import Base

# --- Conjuntos fechados (impostos também por CHECK no banco) ---
ORIGEM_ESTRUTURA: tuple[str, ...] = (
    "proposta_llm",
    "proposta_documento",
    "proposta_usuario",
    "validada",
)
OrigemEstrutura = Literal["proposta_llm", "proposta_documento", "proposta_usuario", "validada"]

ESTADO_ESTRUTURA: tuple[str, ...] = ("proposta", "ativa", "revisada", "deprecada")
EstadoEstrutura = Literal["proposta", "ativa", "revisada", "deprecada"]

DIMENSOES_AVALIACAO: tuple[str, ...] = (
    "desempenho",
    "retencao",
    "transferencia",
    "compreensao",
    "processo",
    "contexto",
)
DimensaoAvaliacao = Literal[
    "desempenho",
    "retencao",
    "transferencia",
    "compreensao",
    "processo",
    "contexto",
]

INTERPRETACOES: tuple[str, ...] = (
    "evidencia_consistente",
    "evidencia_limitada",
    "dificuldade_recorrente",
    "nao_avaliada",
)
Interpretacao = Literal[
    "evidencia_consistente",
    "evidencia_limitada",
    "dificuldade_recorrente",
    "nao_avaliada",
]

PAPEL_CONCEITO: tuple[str, ...] = ("principal", "mobilizado")
PapelConceito = Literal["principal", "mobilizado"]

TIPO_PREREQUISITO: tuple[str, ...] = ("total", "parcial")

ORIGEM_CLASSIFICACAO: tuple[str, ...] = ("automatica", "usuario", "professor")
OrigemClassificacao = Literal["automatica", "usuario", "professor"]

# Direção da assertiva evidência→competência (o acerto/erro é o
# acontecimento; a DIREÇÃO da relevância é interpretação)
DIRECOES_EVIDENCIA: tuple[str, ...] = ("sustenta", "contradiz", "contextualiza")
DirecaoEvidencia = Literal["sustenta", "contradiz", "contextualiza"]

ESTADO_JORNADA_COMPETENCIA: tuple[str, ...] = (
    "pendente",
    "em_avaliacao",
    "atingido",
    "ignorado",
)
EstadoJornadaCompetencia = Literal["pendente", "em_avaliacao", "atingido", "ignorado"]

TIPOS_INTERVENCAO: tuple[str, ...] = (
    "explicacao",
    "pista",
    "revisao",
    "demonstracao",
    "feedback",
    "orientacao",
    "material",
)
TipoIntervencao = Literal[
    "explicacao",
    "pista",
    "revisao",
    "demonstracao",
    "feedback",
    "orientacao",
    "material",
]

ORIGENS_INTERVENCAO: tuple[str, ...] = ("professor", "sistema", "usuario", "material")
OrigemIntervencao = Literal["professor", "sistema", "usuario", "material"]

ORIGENS_VERSAO_QUESTAO: tuple[str, ...] = (
    "importacao",
    "correcao",
    "edicao_conteudo",
    "anulacao",
)

USOS_ENTRADA: tuple[str, ...] = ("incluido", "excluido")
PAPÉIS_ENTRADA = ("suporte", "contraria", "neutro", "contexto")
PapelEntrada = Literal["suporte", "contraria", "neutro", "contexto"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ck_in(coluna: str, valores: tuple[str, ...], nome: str) -> CheckConstraint:
    lista = ", ".join(f"'{v}'" for v in valores)
    return CheckConstraint(f"{coluna} IN ({lista})", name=nome)


def _ck_faixa(coluna: str, nome: str) -> CheckConstraint:
    return CheckConstraint(f"{coluna} >= 0 AND {coluna} <= 1", name=nome)


class Concept(Base):
    """Unidade de conhecimento reutilizável entre jornadas (identidade)."""

    __tablename__ = "concept"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(300), index=True)
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    origem: Mapped[str] = mapped_column(String(30))
    estado: Mapped[str] = mapped_column(String(20), default="proposta")

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    competencias: Mapped[list["CompetencyConcept"]] = relationship(
        back_populates="conceito", cascade="all, delete-orphan"
    )

    __table_args__ = (
        _ck_in("origem", ORIGEM_ESTRUTURA, "ck_concept_origem"),
        _ck_in("estado", ESTADO_ESTRUTURA, "ck_concept_estado"),
    )


class Competency(Base):
    """Capacidade demonstrável de mobilizar conceito(s) sob condições."""

    __tablename__ = "competency"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nome: Mapped[str] = mapped_column(String(300), index=True)
    descricao: Mapped[str] = mapped_column(Text)
    condicoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    criterio: Mapped[str | None] = mapped_column(Text, nullable=True)
    origem: Mapped[str] = mapped_column(String(30))
    estado: Mapped[str] = mapped_column(String(20), default="proposta")

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    conceitos: Mapped[list["CompetencyConcept"]] = relationship(
        back_populates="competencia", cascade="all, delete-orphan"
    )
    classificacoes: Mapped[list["EvidenceClassification"]] = relationship(
        back_populates="competencia",
        foreign_keys="EvidenceClassification.competency_id",
        cascade="all, delete-orphan",
    )
    snapshots: Mapped[list["CompetencyAssessmentSnapshot"]] = relationship(
        back_populates="competencia", cascade="all, delete-orphan"
    )
    prerequisitos: Mapped[list["CompetencyPrerequisite"]] = relationship(
        "CompetencyPrerequisite",
        back_populates="competencia",
        foreign_keys="CompetencyPrerequisite.competency_id",
        cascade="all, delete-orphan",
    )
    dependentes: Mapped[list["CompetencyPrerequisite"]] = relationship(
        "CompetencyPrerequisite",
        back_populates="pre_requisito",
        foreign_keys="CompetencyPrerequisite.prerequisite_id",
        cascade="all, delete-orphan",
    )
    jornadas: Mapped[list["JourneyCompetency"]] = relationship(
        back_populates="competencia", cascade="all, delete-orphan"
    )

    __table_args__ = (
        _ck_in("origem", ORIGEM_ESTRUTURA, "ck_competency_origem"),
        _ck_in("estado", ESTADO_ESTRUTURA, "ck_competency_estado"),
    )


class CompetencyConcept(Base):
    """Relação estrutura competência↔conceitos, com proveniência/estado."""

    __tablename__ = "competency_concept"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    competency_id: Mapped[int] = mapped_column(
        ForeignKey("competency.id", ondelete="CASCADE"), index=True
    )
    concept_id: Mapped[int] = mapped_column(
        ForeignKey("concept.id", ondelete="CASCADE"), index=True
    )
    papel: Mapped[str] = mapped_column(String(20), default="mobilizado")
    origem: Mapped[str] = mapped_column(String(30), default="proposta_llm")
    estado: Mapped[str] = mapped_column(String(20), default="proposta")

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    competencia: Mapped[Competency] = relationship(back_populates="conceitos")
    conceito: Mapped[Concept] = relationship(back_populates="competencias")

    __table_args__ = (
        UniqueConstraint("competency_id", "concept_id", "papel", name="uq_competency_concept"),
        _ck_in("papel", PAPEL_CONCEITO, "ck_competency_concept_papel"),
        _ck_in("origem", ORIGEM_ESTRUTURA, "ck_competency_concept_origem"),
        _ck_in("estado", ESTADO_ESTRUTURA, "ck_competency_concept_estado"),
    )


class CompetencyPrerequisite(Base):
    """Pré-requisito entre competências — pode cruzar conceitos."""

    __tablename__ = "competency_prerequisite"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    competency_id: Mapped[int] = mapped_column(
        ForeignKey("competency.id", ondelete="CASCADE"), index=True
    )
    prerequisite_id: Mapped[int] = mapped_column(
        ForeignKey("competency.id", ondelete="CASCADE"), index=True
    )
    tipo: Mapped[str] = mapped_column(String(20), default="total")
    origem: Mapped[str] = mapped_column(String(30), default="proposta_llm")
    estado: Mapped[str] = mapped_column(String(20), default="proposta")

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    competencia: Mapped[Competency] = relationship(
        "Competency",
        back_populates="prerequisitos",
        foreign_keys=[competency_id],
    )
    pre_requisito: Mapped[Competency] = relationship(
        "Competency",
        back_populates="dependentes",
        foreign_keys=[prerequisite_id],
    )

    __table_args__ = (
        UniqueConstraint("competency_id", "prerequisite_id", name="uq_competency_prerequisite"),
        CheckConstraint("competency_id != prerequisite_id", name="ck_no_self_prerequisite"),
        _ck_in("tipo", TIPO_PREREQUISITO, "ck_competency_prerequisite_tipo"),
        _ck_in("origem", ORIGEM_ESTRUTURA, "ck_competency_prerequisite_origem"),
        _ck_in("estado", ESTADO_ESTRUTURA, "ck_competency_prerequisite_estado"),
    )


class JourneyCompetency(Base):
    """Alvo/contexto de uma competência numa jornada (não duplica evidência)."""

    __tablename__ = "journey_competency"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    journey_id: Mapped[int] = mapped_column(
        ForeignKey("learning_journey.id", ondelete="CASCADE"), index=True
    )
    competency_id: Mapped[int] = mapped_column(
        ForeignKey("competency.id", ondelete="CASCADE"), index=True
    )
    nivel_esperado: Mapped[float | None] = mapped_column(Float, nullable=True)
    obrigatorio: Mapped[bool] = mapped_column(Boolean, default=False)
    estado: Mapped[str] = mapped_column(String(20), default="pendente")

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    competencia: Mapped[Competency] = relationship(back_populates="jornadas")
    jornada = relationship("LearningJourney", foreign_keys=[journey_id])

    __table_args__ = (
        UniqueConstraint("journey_id", "competency_id", name="uq_journey_competency"),
        _ck_in("estado", ESTADO_JORNADA_COMPETENCIA, "ck_journey_competency_estado"),
        CheckConstraint(
            "nivel_esperado IS NULL OR (nivel_esperado >= 0 AND nivel_esperado <= 1)",
            name="ck_journey_competency_nivel",
        ),
    )


class QuestionVersion(Base):
    """Versão imutável de uma questão (enunciado/alternativas/gabarito).

    A interpretação "correto segundo o gabarito V1" só é reconstruível se a
    V1 permanecer gravada. `Question` guarda a cópia corrente operacional;
    correções de conteúdo/gabarito geram nova linha aqui.
    """

    __tablename__ = "question_version"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question.id", ondelete="CASCADE"), index=True
    )
    versao: Mapped[int] = mapped_column(Integer)
    enunciado: Mapped[str] = mapped_column(Text)
    alternativas: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    gabarito: Mapped[str | None] = mapped_column(String(10), nullable=True)
    texto_apoio: Mapped[str | None] = mapped_column(Text, nullable=True)
    origem: Mapped[str] = mapped_column(String(30))
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    registrado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    questao = relationship("Question", foreign_keys=[question_id])

    __table_args__ = (
        UniqueConstraint("question_id", "versao", name="uq_question_version"),
        CheckConstraint("versao >= 1", name="ck_question_version_numero"),
        _ck_in("origem", ORIGENS_VERSAO_QUESTAO, "ck_question_version_origem"),
    )


class LearningIntervention(Base):
    """Ocorrência temporal de intervenção (explicação, pista, revisão...).

    Registra QUE houve, QUANDO e COM QUAL ALVO — não afirma efeito causal.
    Alvo é opcional e pode ser sessão, tentativa, questão e/ou competência.
    """

    __tablename__ = "learning_intervention"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tipo: Mapped[str] = mapped_column(String(20))
    origem: Mapped[str] = mapped_column(String(20))
    descricao: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocorrido_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    session_id: Mapped[int | None] = mapped_column(
        ForeignKey("study_session.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    target_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("attempt.id", ondelete="SET NULL"), nullable=True, index=True
    )
    target_question_id: Mapped[int | None] = mapped_column(
        ForeignKey("question.id", ondelete="SET NULL"), nullable=True, index=True
    )
    competency_id: Mapped[int | None] = mapped_column(
        ForeignKey("competency.id", ondelete="SET NULL"), nullable=True, index=True
    )
    registrado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    sessao = relationship("StudySession", foreign_keys=[session_id])
    tentativa_alvo = relationship("Attempt", foreign_keys=[target_attempt_id])
    questao_alvo = relationship("Question", foreign_keys=[target_question_id])
    competencia = relationship("Competency", foreign_keys=[competency_id])

    __table_args__ = (
        _ck_in("tipo", TIPOS_INTERVENCAO, "ck_learning_intervention_tipo"),
        _ck_in("origem", ORIGENS_INTERVENCAO, "ck_learning_intervention_origem"),
        CheckConstraint(
            "concluido_em IS NULL OR concluido_em >= ocorrido_em",
            name="ck_learning_intervention_janela",
        ),
    )


class EvidenceClassification(Base):
    """Assertiva append-only: esta tentativa evidencia (de que modo) esta competência.

    Correções NUNCA atualizam a assertiva anterior: criam nova linha e
    apontam `superseded_by_id`/`substituido_em` na antiga. Múltiplas
    assertivas por par (autores distintos) coexistem; "vigente" = sem
    supersessão. Duas temporalidades: `registrado_em` (quando registrada)
    e `aplica_de/até` (a que período se aplica; nulo = a tentativa).
    """

    __tablename__ = "evidence_classification"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("attempt.id", ondelete="CASCADE"), index=True
    )
    competency_id: Mapped[int] = mapped_column(
        ForeignKey("competency.id", ondelete="CASCADE"), index=True
    )
    direcao: Mapped[str] = mapped_column(String(20))  # DirecaoEvidencia
    origem_classificacao: Mapped[str] = mapped_column(String(20), default="automatica")
    justificativa: Mapped[str | None] = mapped_column(Text, nullable=True)
    confianca: Mapped[float | None] = mapped_column(Float, nullable=True)

    aplica_de: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    aplica_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    registrado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    substituido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidence_classification.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    competencia: Mapped[Competency] = relationship(back_populates="classificacoes")
    tentativa = relationship("Attempt", foreign_keys=[attempt_id])
    superseded_by = relationship(
        "EvidenceClassification",
        remote_side=[id],
        foreign_keys=[superseded_by_id],
    )

    __table_args__ = (
        _ck_in("direcao", DIRECOES_EVIDENCIA, "ck_evidence_classification_direcao"),
        _ck_in(
            "origem_classificacao",
            ORIGEM_CLASSIFICACAO,
            "ck_evidence_classification_origem",
        ),
        CheckConstraint(
            "confianca IS NULL OR (confianca >= 0 AND confianca <= 1)",
            name="ck_evidence_classification_confianca",
        ),
        CheckConstraint(
            "aplica_de IS NULL OR aplica_ate IS NULL OR aplica_ate >= aplica_de",
            name="ck_evidence_classification_vigencia",
        ),
        CheckConstraint(
            "superseded_by_id IS NULL OR superseded_by_id != id",
            name="ck_evidence_classification_nao_autossubstitui",
        ),
    )


class CompetencyAssessmentSnapshot(Base):
    """Execução imutável de avaliação (cabeçalho). Não é sobrescrita."""

    __tablename__ = "competency_assessment_snapshot"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    competency_id: Mapped[int] = mapped_column(
        ForeignKey("competency.id", ondelete="CASCADE"), index=True
    )
    versao_regra: Mapped[str] = mapped_column(String(20), default="v1")
    # Contexto do cálculo: {"as_of": ..., "journey_id": ..., "titulo": ...}
    contexto: Mapped[dict] = mapped_column(JSON, default=dict)
    # Limiares/parâmetros efetivamente usados nesta execução.
    parametros: Mapped[dict] = mapped_column(JSON, default=dict)
    calculado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    competencia: Mapped[Competency] = relationship(back_populates="snapshots")
    resultados: Mapped[list["CompetencyAssessmentResult"]] = relationship(
        back_populates="snapshot", cascade="all, delete-orphan"
    )


class CompetencyAssessmentResult(Base):
    """Resultado de UMA dimensão dentro de um snapshot (nunca somado)."""

    __tablename__ = "competency_assessment_result"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("competency_assessment_snapshot.id", ondelete="CASCADE"), index=True
    )
    competency_id: Mapped[int] = mapped_column(
        ForeignKey("competency.id", ondelete="CASCADE"), index=True
    )
    dimensao: Mapped[str] = mapped_column(String(30))
    valor: Mapped[float | None] = mapped_column(Float, nullable=True)
    interpretacao: Mapped[str] = mapped_column(String(30), default="nao_avaliada")
    amostra: Mapped[int] = mapped_column(Integer, default=0)
    limitacoes: Mapped[str | None] = mapped_column(Text, nullable=True)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    snapshot: Mapped[CompetencyAssessmentSnapshot] = relationship(back_populates="resultados")
    entradas: Mapped[list["CompetencyAssessmentInput"]] = relationship(
        back_populates="resultado", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("snapshot_id", "dimensao", name="uq_assessment_result_snapshot_dim"),
        _ck_in("dimensao", DIMENSOES_AVALIACAO, "ck_assessment_result_dimensao"),
        _ck_in("interpretacao", INTERPRETACOES, "ck_assessment_result_interpretacao"),
        CheckConstraint(
            "valor IS NULL OR (valor >= 0 AND valor <= 1)",
            name="ck_assessment_result_valor",
        ),
        CheckConstraint("amostra >= 0", name="ck_assessment_result_amostra"),
    )


class CompetencyAssessmentInput(Base):
    """Entrada exata de um resultado: usada ou excluída (com motivo).

    É o que torna o snapshot reconstruível: acontecimentos, assertivas de
    classificação, versões de questão e gabarito utilizado — ou a razão da
    exclusão. `dados_snapshot` congela os campos do acontecimento que
    fundamentaram a decisão (resposta, acerto, assistência...).
    """

    __tablename__ = "competency_assessment_input"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    result_id: Mapped[int] = mapped_column(
        ForeignKey("competency_assessment_result.id", ondelete="CASCADE"), index=True
    )
    attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("attempt.id", ondelete="SET NULL"), nullable=True, index=True
    )
    classification_id: Mapped[int | None] = mapped_column(
        ForeignKey("evidence_classification.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    question_id: Mapped[int | None] = mapped_column(
        ForeignKey("question.id", ondelete="SET NULL"), nullable=True, index=True
    )
    question_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("question_version.id", ondelete="SET NULL"), nullable=True, index=True
    )
    uso: Mapped[str] = mapped_column(String(20), default="incluido")
    papel: Mapped[str | None] = mapped_column(String(20), nullable=True)
    gabarito_utilizado: Mapped[str | None] = mapped_column(String(10), nullable=True)
    motivo_exclusao: Mapped[str | None] = mapped_column(Text, nullable=True)
    dados_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    resultado: Mapped[CompetencyAssessmentResult] = relationship(back_populates="entradas")
    tentativa = relationship("Attempt", foreign_keys=[attempt_id])
    classificacao = relationship("EvidenceClassification", foreign_keys=[classification_id])
    questao = relationship("Question", foreign_keys=[question_id])
    versao_questao = relationship("QuestionVersion", foreign_keys=[question_version_id])

    __table_args__ = (
        _ck_in("uso", USOS_ENTRADA, "ck_assessment_input_uso"),
        CheckConstraint(
            "papel IS NULL OR papel IN ('suporte', 'contraria', 'neutro', 'contexto')",
            name="ck_assessment_input_papel",
        ),
        CheckConstraint(
            "uso = 'incluido' OR (motivo_exclusao IS NOT NULL AND length(trim(motivo_exclusao)) > 0)",
            name="ck_assessment_input_exclusao_motivada",
        ),
    )
