"""Integração diagnóstico → tentativa persistente (fundação 0030).

Revision ID: 0034_diagnostic_item_attempt
Revises: 0033_diagnostic_item_confianca
Create Date: 2026-12-25

Adiciona `diagnostic_item.attempt_id` (nullable, FK → attempt.id
SET NULL, índice): vínculo 1:1 entre o item respondido do diagnóstico
e a `Attempt` persistente criada na conclusão. É a chave de
idempotência da reconciliação (`reconciliar_diagnostico_para_tentativas`):
item com `attempt_id` preenchido nunca gera segunda tentativa.

Sem backfill: itens antigos ficam NULL até a reconciliação rodar
(con/pelo usuário); a migração em si não cria tentativas. SQLite não
aceita FK em ALTER TABLE — batch_alter_table (copy-and-move, mesmo
padrão da 0027), preservando as FKs/índices legados de
`diagnostic_item`. Downgrade remove só a coluna (tentativas criadas
permanecem, sem vínculo de volta). Testes em bancos temporários.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0034_diagnostic_item_attempt'
down_revision: Union[str, Sequence[str], None] = '0033_diagnostic_item_confianca'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """diagnostic_item.attempt_id nullable + FK SET NULL + índice."""
    with op.batch_alter_table('diagnostic_item') as batch_op:
        batch_op.add_column(sa.Column('attempt_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            'fk_diagnostic_item_attempt_id',
            'attempt',
            ['attempt_id'],
            ['id'],
            ondelete='SET NULL',
        )
    op.create_index(
        'ix_diagnostic_item_attempt_id', 'diagnostic_item', ['attempt_id']
    )


def downgrade() -> None:
    """Remove só a coluna (tentativas ficam como antes — sem vínculo)."""
    op.drop_index('ix_diagnostic_item_attempt_id', table_name='diagnostic_item')
    with op.batch_alter_table('diagnostic_item') as batch_op:
        batch_op.drop_constraint(
            'fk_diagnostic_item_attempt_id', type_='foreignkey'
        )
        batch_op.drop_column('attempt_id')
