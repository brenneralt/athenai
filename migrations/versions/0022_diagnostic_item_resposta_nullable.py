"""diagnostic_item.resposta nullable para permitir itens pré-criados

Revision ID: 0022_diagnostic_item_resposta_nullable
Revises: 0021_foco_ciclo
Create Date: 2026-12-12 10:38:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0022_diagnostic_item_resposta_nullable'
down_revision: Union[str, Sequence[str], None] = '0021_foco_ciclo'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('diagnostic_item') as batch_op:
        batch_op.alter_column('resposta',
            existing_type=sa.String(10),
            nullable=True,
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('diagnostic_item') as batch_op:
        batch_op.alter_column('resposta',
            existing_type=sa.String(10),
            nullable=False,
        )