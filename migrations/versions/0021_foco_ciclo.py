"""Adiciona focus_config.foco_automatico_no_ciclo (integração foco ↔ ciclo)

Revision ID: 0021_foco_ciclo
Revises: 0020_foco
Create Date: 2026-12-11 00:00:00.000000

Quando ligado, o foco é ativado automaticamente ao `bloco-iniciar` e
desativado ao `bloco-encerrar`/`adiar`/`pular` (ADR-010, ciclo de estudos).

Somente aditivo: coluna nova com default false (comportamento inalterado).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0021_foco_ciclo'
down_revision: Union[str, Sequence[str], None] = '0020_foco'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Adiciona coluna foco_automatico_no_ciclo (default false)."""
    op.add_column(
        'focus_config',
        sa.Column('foco_automatico_no_ciclo', sa.Boolean(), nullable=False,
                  server_default=sa.false()),
    )


def downgrade() -> None:
    """Remove coluna foco_automatico_no_ciclo."""
    op.drop_column('focus_config', 'foco_automatico_no_ciclo')
