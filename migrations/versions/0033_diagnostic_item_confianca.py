"""Fase 4: confiança em 3 opções na resolução do diagnóstico.

Revision ID: 0033_diagnostic_item_confianca
Revises: 0032_attempt_tipo_transferencia
Create Date: 2026-12-23

Adiciona `diagnostic_item.confianca` (String(20), nullable): opção
declarada pelo usuário na tela de questão QConcurso-style —
"chutei" | "acho" | "certeza". NULL = não declarada (opcional).
Conserva `confianca_declarada` (int 0-100) como legado.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0033_diagnostic_item_confianca'
down_revision: Union[str, Sequence[str], None] = '0032_attempt_tipo_transferencia'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Adiciona confianca (nullable) a diagnostic_item."""
    op.add_column(
        'diagnostic_item',
        sa.Column('confianca', sa.String(20), nullable=True),
    )


def downgrade() -> None:
    """Remove a coluna."""
    op.drop_column('diagnostic_item', 'confianca')
