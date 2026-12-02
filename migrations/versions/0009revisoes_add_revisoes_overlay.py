"""add notice_version.revisoes (overlay da revisão humana campo a campo)

Revision ID: 0009revisoes
Revises: 0008cargotrack
Create Date: 2026-12-02 00:45:00.000000

ADR-006 / GEMINI 9.2: a revisão humana precisa de estado por campo para a
interface mostrar progresso ("12 de 37 conferidos") e para a materialização
exigir que os campos críticos tenham sido revisados. `extracao` continua
sendo a evidência bruta do modelo (nunca alterada) e `correcoes` continua
sendo só o overlay de valores; `revisoes` guarda {caminho: confirmado|corrigido}.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0009revisoes'
down_revision: Union[str, Sequence[str], None] = '0008cargotrack'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'notice_version',
        sa.Column('revisoes', sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('notice_version', 'revisoes')
