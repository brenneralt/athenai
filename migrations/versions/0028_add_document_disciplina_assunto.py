"""ADR-014: Add disciplina/assunto metadata to Documents for study materials.

Revision ID: 0028
Revises: 0027_attempt_study_session
Create Date: 2026-12-19 22:30:00.000000

This migration adds facultative `disciplina_nome` and `assunto_texto` columns
to the `document` table, enabling study materials (PDFs) to be tagged with
discipline and subject information when imported outside an edital context,
as described in ADR-014 Decision 1.

The columns are nullable (optional), so existing documents are not affected.
"""

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "0028_add_document_disciplina_assunto"
down_revision = "0027_attempt_study_session"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add disciplina_nome and assunto_texto columns to document table."""
    op.add_column(
        "document",
        sa.Column(
            "disciplina_nome",
            sa.String(200),
            nullable=True,
            comment="Disciplina associada ao material de estudo (ex.: Cálculo I)",
        ),
    )
    op.add_column(
        "document",
        sa.Column(
            "assunto_texto",
            sa.String(200),
            nullable=True,
            comment="Assunto/tópico do material de estudo (ex.: Funções)",
        ),
    )


def downgrade() -> None:
    """Remove disciplina_nome and assunto_texto columns from document table."""
    op.drop_column("document", "assunto_texto")
    op.drop_column("document", "disciplina_nome")
