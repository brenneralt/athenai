"""Adiciona question.anulada (prompt 01, lote 2)

Revision ID: 0026_questao_anulada
Revises: 0025_coordinator_pergunta_resp
Create Date: 2026-12-13 00:00:00.000000

Até aqui, "anulada" e "sem gabarito divulgado" eram a mesma coisa
(`gabarito IS NULL`), o que confundia os dois estados: uma questão
anulada pela banca pode ter tido gabarito provisório, e uma questão
sem gabarito divulgado não foi necessariamente anulada.

Coluna aditiva `anulada` (boolean, NOT NULL, server_default 0): linhas
existentes nascem não-anuladas, nenhum gabarito é tocado e o histórico
de tentativas fica intacto. Reversível (downgrade remove só a coluna,
sem backfill reverso — o estado anterior era indistinguível mesmo).

Cadeia auditada antes de criar o arquivo: head real =
0025_coordinator_pergunta_resp. Número NÃO presumido. Testes usam
bancos temporários (AGENTS.md §4); nunca o banco real.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0026_questao_anulada'
down_revision: Union[str, Sequence[str], None] = '0025_coordinator_pergunta_resp'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Coluna anulada em question (aditivo, default não-anulada)."""
    with op.batch_alter_table('question') as batch_op:
        batch_op.add_column(
            sa.Column(
                'anulada',
                sa.Boolean(),
                nullable=False,
                server_default=sa.text('0'),
            )
        )


def downgrade() -> None:
    """Remove a coluna anulada."""
    with op.batch_alter_table('question') as batch_op:
        batch_op.drop_column('anulada')
