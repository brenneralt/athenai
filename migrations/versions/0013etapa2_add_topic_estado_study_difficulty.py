"""add topic.estado_pedagogico, study_difficulty and study_block.card_id (ADR-010, Etapa 2)

Revision ID: 0013etapa2
Revises: 0012ciclo
Create Date: 2026-12-06 00:00:00.000000

Ciclo de estudos adaptativo — Etapa 2 (estados pedagógicos + revisões):

- topic.estado_pedagogico: `novo` (padrão) → `em_desenvolvimento` quando
  há estudo/dificuldade; `consolidado` NUNCA é definido por estudar
  (só por evidência de domínio — Etapa 3);
- study_difficulty: dificuldade registrada numa sessão, ligada ao bloco,
  à sessão e ao tópico — é histórico e nada a apaga;
- study_block.card_id: ligação do bloco de REVISÃO ao cartão SM-2 que o
  originou (reaproveita o mecanismo de revisão existente, sem duplicar).

Somente aditivo: nada é removido nem alterado; dados legados continuam
válidos (`estado_pedagogico` recebe o default 'novo' via server_default).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0013etapa2'
down_revision: Union[str, Sequence[str], None] = '0012ciclo'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'topic',
        sa.Column('estado_pedagogico', sa.String(30),
                  nullable=False, server_default='novo'),
    )

    op.create_table(
        'study_difficulty',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('block_id', sa.Integer(),
                  sa.ForeignKey('study_block.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('session_id', sa.Integer(),
                  sa.ForeignKey('study_session.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('topico_id', sa.Integer(),
                  sa.ForeignKey('topic.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('disciplina_nome', sa.String(200), nullable=False),
        sa.Column('topico_texto', sa.Text(), nullable=True),
        sa.Column('motivo', sa.Text(), nullable=False),
        sa.Column('criado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('atualizado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_study_difficulty_block_id', 'study_difficulty', ['block_id'])
    op.create_index('ix_study_difficulty_session_id', 'study_difficulty', ['session_id'])
    op.create_index('ix_study_difficulty_topico_id', 'study_difficulty', ['topico_id'])

    # SQLite não aceita FK em ALTER TABLE — batch_alter_table recria a
    # tabela (copy-and-move) preservando dados e constraints existentes.
    with op.batch_alter_table('study_block') as batch_op:
        batch_op.add_column(
            sa.Column('card_id', sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            'fk_study_block_card_id',
            'spaced_repetition_card',
            ['card_id'],
            ['id'],
            ondelete='SET NULL',
        )
    op.create_index('ix_study_block_card_id', 'study_block', ['card_id'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_study_block_card_id', table_name='study_block')
    # mesma restrição do upgrade: remover coluna com FK exige recriação
    with op.batch_alter_table('study_block') as batch_op:
        batch_op.drop_constraint('fk_study_block_card_id', type_='foreignkey')
        batch_op.drop_column('card_id')
    op.drop_index('ix_study_difficulty_topico_id', table_name='study_difficulty')
    op.drop_index('ix_study_difficulty_session_id', table_name='study_difficulty')
    op.drop_index('ix_study_difficulty_block_id', table_name='study_difficulty')
    op.drop_table('study_difficulty')
    op.drop_column('topic', 'estado_pedagogico')
