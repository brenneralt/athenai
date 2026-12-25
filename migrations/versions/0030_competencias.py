"""Fatia 1 revisada — memória de aprendizagem: evidências, assertivas, snapshots.

Revision ID: 0030_competencias
Revises: 0029_jornadas
Create Date: 2026-12-20 00:00:00.000000

(REVISÃO pós-auditoria: esta migration nunca foi aplicada ao banco real —
só em bancos temporários de teste — por isso substitui livremente o desenho
anterior, em vez de empilhar migrations corretivas.)

Invariante: nenhuma informação necessária para reconstruir uma interpretação
é perdida ou sobrescrita. Sem event sourcing completo — histórico aditivo
apenas onde a reconstrução exige:

- `concept` / `competency`: identidades estáveis de conhecimento.
- `competency_concept` / `competency_prerequisite`: estrutura, com
  proveniência; pré-requisito entre COMPETÊNCIAS (cruza conceitos).
- `journey_competency`: alvo/contexto por jornada (não duplica evidência).
- `question_version`: versão imutável de enunciado/alternativas/gabarito.
  Correto/incorreto é interpretação SEGUNDO uma versão do gabarito.
- `learning_intervention`: ocorrência temporal (explicação, pista, revisão)
  com sessão/alvo opcionais. Sequência registrada; efeito causal NÃO é
  afirmado pelo registro.
- `evidence_classification`: assertiva append-only tentativa↔competência
  COM DIREÇÃO (sustenta/contradiz/contextualiza), proveniência, confiança
  e duas temporalidades (registrado_em; aplica_de/até; superseded_by).
  Várias assertivas por par coexistem; corrigir supersede, nunca edita.
- `competency_assessment_snapshot` + `..._result` + `..._input`:
  interpretação como execução imutável (regra, contexto, parâmetros) com
  entradas exatas (acontecimentos, assertivas, versões, gabarito usado)
  e exclusões motivadas. Estado atual = snapshot mais recente (projeção).
  Sem nota única de domínio: uma linha por dimensão por execução.

Conjuntos fechados e faixas são impostos por CHECK no banco.
Aditiva e sem backfill: as tabelas nascem vazias. Downgrade remove só as
tabelas novas, em ordem reversa de dependência.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0030_competencias"
down_revision: Union[str, Sequence[str], None] = "0029_jornadas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ck_in(coluna: str, valores: tuple[str, ...], nome: str) -> sa.CheckConstraint:
    lista = ", ".join(f"'{v}'" for v in valores)
    return sa.CheckConstraint(f"{coluna} IN ({lista})", name=nome)


ORIGEM_ESTRUTURA = ("proposta_llm", "proposta_documento", "proposta_usuario", "validada")
ESTADO_ESTRUTURA = ("proposta", "ativa", "revisada", "deprecada")
DIMENSOES = ("desempenho", "retencao", "transferencia", "compreensao", "processo", "contexto")
INTERPRETACOES = (
    "evidencia_consistente",
    "evidencia_limitada",
    "dificuldade_recorrente",
    "nao_avaliada",
)


def upgrade() -> None:
    # 1. Concept
    op.create_table(
        "concept",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("nome", sa.String(300), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("origem", sa.String(30), nullable=False),
        sa.Column("estado", sa.String(20), nullable=False, server_default="proposta"),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
        _ck_in("origem", ORIGEM_ESTRUTURA, "ck_concept_origem"),
        _ck_in("estado", ESTADO_ESTRUTURA, "ck_concept_estado"),
    )
    op.create_index("ix_concept_nome", "concept", ["nome"])

    # 2. Competency
    op.create_table(
        "competency",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("nome", sa.String(300), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=False),
        sa.Column("condicoes", sa.Text(), nullable=True),
        sa.Column("criterio", sa.Text(), nullable=True),
        sa.Column("origem", sa.String(30), nullable=False),
        sa.Column("estado", sa.String(20), nullable=False, server_default="proposta"),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
        _ck_in("origem", ORIGEM_ESTRUTURA, "ck_competency_origem"),
        _ck_in("estado", ESTADO_ESTRUTURA, "ck_competency_estado"),
    )
    op.create_index("ix_competency_nome", "competency", ["nome"])

    # 3. CompetencyConcept
    op.create_table(
        "competency_concept",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("competency_id", sa.Integer(), nullable=False),
        sa.Column("concept_id", sa.Integer(), nullable=False),
        sa.Column("papel", sa.String(20), nullable=False, server_default="mobilizado"),
        sa.Column("origem", sa.String(30), nullable=False, server_default="proposta_llm"),
        sa.Column("estado", sa.String(20), nullable=False, server_default="proposta"),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["competency_id"], ["competency.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["concept_id"], ["concept.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("competency_id", "concept_id", "papel", name="uq_competency_concept"),
        _ck_in("papel", ("principal", "mobilizado"), "ck_competency_concept_papel"),
        _ck_in("origem", ORIGEM_ESTRUTURA, "ck_competency_concept_origem"),
        _ck_in("estado", ESTADO_ESTRUTURA, "ck_competency_concept_estado"),
    )
    op.create_index("ix_competency_concept_competency_id", "competency_concept", ["competency_id"])
    op.create_index("ix_competency_concept_concept_id", "competency_concept", ["concept_id"])

    # 4. CompetencyPrerequisite
    op.create_table(
        "competency_prerequisite",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("competency_id", sa.Integer(), nullable=False),
        sa.Column("prerequisite_id", sa.Integer(), nullable=False),
        sa.Column("tipo", sa.String(20), nullable=False, server_default="total"),
        sa.Column("origem", sa.String(30), nullable=False, server_default="proposta_llm"),
        sa.Column("estado", sa.String(20), nullable=False, server_default="proposta"),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["competency_id"], ["competency.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["prerequisite_id"], ["competency.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("competency_id", "prerequisite_id", name="uq_competency_prerequisite"),
        sa.CheckConstraint("competency_id != prerequisite_id", name="ck_no_self_prerequisite"),
        _ck_in("tipo", ("total", "parcial"), "ck_competency_prerequisite_tipo"),
        _ck_in("origem", ORIGEM_ESTRUTURA, "ck_competency_prerequisite_origem"),
        _ck_in("estado", ESTADO_ESTRUTURA, "ck_competency_prerequisite_estado"),
    )
    op.create_index(
        "ix_competency_prerequisite_competency_id", "competency_prerequisite", ["competency_id"]
    )
    op.create_index(
        "ix_competency_prerequisite_prerequisite_id", "competency_prerequisite", ["prerequisite_id"]
    )

    # 5. JourneyCompetency
    op.create_table(
        "journey_competency",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("journey_id", sa.Integer(), nullable=False),
        sa.Column("competency_id", sa.Integer(), nullable=False),
        sa.Column("nivel_esperado", sa.Float(), nullable=True),
        sa.Column("obrigatorio", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("estado", sa.String(20), nullable=False, server_default="pendente"),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("atualizado_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["journey_id"], ["learning_journey.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["competency_id"], ["competency.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("journey_id", "competency_id", name="uq_journey_competency"),
        _ck_in(
            "estado",
            ("pendente", "em_avaliacao", "atingido", "ignorado"),
            "ck_journey_competency_estado",
        ),
        sa.CheckConstraint(
            "nivel_esperado IS NULL OR (nivel_esperado >= 0 AND nivel_esperado <= 1)",
            name="ck_journey_competency_nivel",
        ),
    )
    op.create_index("ix_journey_competency_journey_id", "journey_competency", ["journey_id"])
    op.create_index("ix_journey_competency_competency_id", "journey_competency", ["competency_id"])

    # 6. QuestionVersion
    op.create_table(
        "question_version",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("question_id", sa.Integer(), nullable=False),
        sa.Column("versao", sa.Integer(), nullable=False),
        sa.Column("enunciado", sa.Text(), nullable=False),
        sa.Column("alternativas", sa.JSON(), nullable=True),
        sa.Column("gabarito", sa.String(10), nullable=True),
        sa.Column("texto_apoio", sa.Text(), nullable=True),
        sa.Column("origem", sa.String(30), nullable=False),
        sa.Column("motivo", sa.Text(), nullable=True),
        sa.Column("registrado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("question_id", "versao", name="uq_question_version"),
        sa.CheckConstraint("versao >= 1", name="ck_question_version_numero"),
        _ck_in(
            "origem",
            ("importacao", "correcao", "edicao_conteudo", "anulacao"),
            "ck_question_version_origem",
        ),
    )
    op.create_index("ix_question_version_question_id", "question_version", ["question_id"])

    # 7. LearningIntervention
    op.create_table(
        "learning_intervention",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tipo", sa.String(20), nullable=False),
        sa.Column("origem", sa.String(20), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("ocorrido_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("concluido_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("session_id", sa.Integer(), nullable=True),
        sa.Column("target_attempt_id", sa.Integer(), nullable=True),
        sa.Column("target_question_id", sa.Integer(), nullable=True),
        sa.Column("competency_id", sa.Integer(), nullable=True),
        sa.Column("registrado_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["study_session.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["target_attempt_id"], ["attempt.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["target_question_id"], ["question.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["competency_id"], ["competency.id"], ondelete="SET NULL"),
        _ck_in(
            "tipo",
            (
                "explicacao",
                "pista",
                "revisao",
                "demonstracao",
                "feedback",
                "orientacao",
                "material",
            ),
            "ck_learning_intervention_tipo",
        ),
        _ck_in(
            "origem",
            ("professor", "sistema", "usuario", "material"),
            "ck_learning_intervention_origem",
        ),
        sa.CheckConstraint(
            "concluido_em IS NULL OR concluido_em >= ocorrido_em",
            name="ck_learning_intervention_janela",
        ),
    )
    op.create_index("ix_learning_intervention_session_id", "learning_intervention", ["session_id"])
    op.create_index(
        "ix_learning_intervention_target_attempt_id", "learning_intervention", ["target_attempt_id"]
    )
    op.create_index(
        "ix_learning_intervention_target_question_id",
        "learning_intervention",
        ["target_question_id"],
    )
    op.create_index(
        "ix_learning_intervention_competency_id", "learning_intervention", ["competency_id"]
    )

    # 8. EvidenceClassification (append-only, bitemporal, com direção)
    op.create_table(
        "evidence_classification",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("attempt_id", sa.Integer(), nullable=False),
        sa.Column("competency_id", sa.Integer(), nullable=False),
        sa.Column("direcao", sa.String(20), nullable=False),
        sa.Column(
            "origem_classificacao", sa.String(20), nullable=False, server_default="automatica"
        ),
        sa.Column("justificativa", sa.Text(), nullable=True),
        sa.Column("confianca", sa.Float(), nullable=True),
        sa.Column("aplica_de", sa.DateTime(timezone=True), nullable=True),
        sa.Column("aplica_ate", sa.DateTime(timezone=True), nullable=True),
        sa.Column("registrado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("substituido_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempt.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["competency_id"], ["competency.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["superseded_by_id"], ["evidence_classification.id"], ondelete="SET NULL"
        ),
        _ck_in(
            "direcao",
            ("sustenta", "contradiz", "contextualiza"),
            "ck_evidence_classification_direcao",
        ),
        _ck_in(
            "origem_classificacao",
            ("automatica", "usuario", "professor"),
            "ck_evidence_classification_origem",
        ),
        sa.CheckConstraint(
            "confianca IS NULL OR (confianca >= 0 AND confianca <= 1)",
            name="ck_evidence_classification_confianca",
        ),
        sa.CheckConstraint(
            "aplica_de IS NULL OR aplica_ate IS NULL OR aplica_ate >= aplica_de",
            name="ck_evidence_classification_vigencia",
        ),
        sa.CheckConstraint(
            "superseded_by_id IS NULL OR superseded_by_id != id",
            name="ck_evidence_classification_nao_autossubstitui",
        ),
    )
    op.create_index(
        "ix_evidence_classification_attempt_id", "evidence_classification", ["attempt_id"]
    )
    op.create_index(
        "ix_evidence_classification_competency_id", "evidence_classification", ["competency_id"]
    )
    op.create_index(
        "ix_evidence_classification_superseded_by_id",
        "evidence_classification",
        ["superseded_by_id"],
    )

    # 9. CompetencyAssessmentSnapshot
    op.create_table(
        "competency_assessment_snapshot",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("competency_id", sa.Integer(), nullable=False),
        sa.Column("versao_regra", sa.String(20), nullable=False, server_default="v1"),
        sa.Column("contexto", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("parametros", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("calculado_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["competency_id"], ["competency.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_competency_assessment_snapshot_competency_id",
        "competency_assessment_snapshot",
        ["competency_id"],
    )

    # 10. CompetencyAssessmentResult
    op.create_table(
        "competency_assessment_result",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("competency_id", sa.Integer(), nullable=False),
        sa.Column("dimensao", sa.String(30), nullable=False),
        sa.Column("valor", sa.Float(), nullable=True),
        sa.Column("interpretacao", sa.String(30), nullable=False, server_default="nao_avaliada"),
        sa.Column("amostra", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("limitacoes", sa.Text(), nullable=True),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["snapshot_id"], ["competency_assessment_snapshot.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["competency_id"], ["competency.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("snapshot_id", "dimensao", name="uq_assessment_result_snapshot_dim"),
        _ck_in("dimensao", DIMENSOES, "ck_assessment_result_dimensao"),
        _ck_in("interpretacao", INTERPRETACOES, "ck_assessment_result_interpretacao"),
        sa.CheckConstraint(
            "valor IS NULL OR (valor >= 0 AND valor <= 1)",
            name="ck_assessment_result_valor",
        ),
        sa.CheckConstraint("amostra >= 0", name="ck_assessment_result_amostra"),
    )
    op.create_index(
        "ix_competency_assessment_result_snapshot_id",
        "competency_assessment_result",
        ["snapshot_id"],
    )
    op.create_index(
        "ix_competency_assessment_result_competency_id",
        "competency_assessment_result",
        ["competency_id"],
    )

    # 11. CompetencyAssessmentInput
    op.create_table(
        "competency_assessment_input",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("result_id", sa.Integer(), nullable=False),
        sa.Column("attempt_id", sa.Integer(), nullable=True),
        sa.Column("classification_id", sa.Integer(), nullable=True),
        sa.Column("question_id", sa.Integer(), nullable=True),
        sa.Column("question_version_id", sa.Integer(), nullable=True),
        sa.Column("uso", sa.String(20), nullable=False, server_default="incluido"),
        sa.Column("papel", sa.String(20), nullable=True),
        sa.Column("gabarito_utilizado", sa.String(10), nullable=True),
        sa.Column("motivo_exclusao", sa.Text(), nullable=True),
        sa.Column("dados_snapshot", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("criado_em", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["result_id"], ["competency_assessment_result.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["attempt_id"], ["attempt.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["classification_id"], ["evidence_classification.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["question_id"], ["question.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["question_version_id"], ["question_version.id"], ondelete="SET NULL"
        ),
        _ck_in("uso", ("incluido", "excluido"), "ck_assessment_input_uso"),
        sa.CheckConstraint(
            "papel IS NULL OR papel IN ('suporte', 'contraria', 'neutro', 'contexto')",
            name="ck_assessment_input_papel",
        ),
        sa.CheckConstraint(
            "uso = 'incluido' OR (motivo_exclusao IS NOT NULL AND length(trim(motivo_exclusao)) > 0)",
            name="ck_assessment_input_exclusao_motivada",
        ),
    )
    op.create_index(
        "ix_competency_assessment_input_result_id", "competency_assessment_input", ["result_id"]
    )
    op.create_index(
        "ix_competency_assessment_input_attempt_id", "competency_assessment_input", ["attempt_id"]
    )
    op.create_index(
        "ix_competency_assessment_input_classification_id",
        "competency_assessment_input",
        ["classification_id"],
    )
    op.create_index(
        "ix_competency_assessment_input_question_id", "competency_assessment_input", ["question_id"]
    )
    op.create_index(
        "ix_competency_assessment_input_question_version_id",
        "competency_assessment_input",
        ["question_version_id"],
    )


def downgrade() -> None:
    """Remove as 11 tabelas novas em ordem reversa de dependência."""
    for tabela, indices in (
        (
            "competency_assessment_input",
            [
                "ix_competency_assessment_input_question_version_id",
                "ix_competency_assessment_input_question_id",
                "ix_competency_assessment_input_classification_id",
                "ix_competency_assessment_input_attempt_id",
                "ix_competency_assessment_input_result_id",
            ],
        ),
        (
            "competency_assessment_result",
            [
                "ix_competency_assessment_result_competency_id",
                "ix_competency_assessment_result_snapshot_id",
            ],
        ),
        (
            "competency_assessment_snapshot",
            [
                "ix_competency_assessment_snapshot_competency_id",
            ],
        ),
        (
            "evidence_classification",
            [
                "ix_evidence_classification_superseded_by_id",
                "ix_evidence_classification_competency_id",
                "ix_evidence_classification_attempt_id",
            ],
        ),
        (
            "learning_intervention",
            [
                "ix_learning_intervention_competency_id",
                "ix_learning_intervention_target_question_id",
                "ix_learning_intervention_target_attempt_id",
                "ix_learning_intervention_session_id",
            ],
        ),
        ("question_version", ["ix_question_version_question_id"]),
        (
            "journey_competency",
            [
                "ix_journey_competency_competency_id",
                "ix_journey_competency_journey_id",
            ],
        ),
        (
            "competency_prerequisite",
            [
                "ix_competency_prerequisite_prerequisite_id",
                "ix_competency_prerequisite_competency_id",
            ],
        ),
        (
            "competency_concept",
            [
                "ix_competency_concept_concept_id",
                "ix_competency_concept_competency_id",
            ],
        ),
        ("competency", ["ix_competency_nome"]),
        ("concept", ["ix_concept_nome"]),
    ):
        for indice in indices:
            op.drop_index(indice, table_name=tabela)
        op.drop_table(tabela)
