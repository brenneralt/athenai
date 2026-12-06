"""add study_block and study_session tables (ADR-010, Etapa 1)

Revision ID: 0012ciclo
Revises: 0011professor_ibge
Create Date: 2026-12-06 00:00:00.000000

Ciclo de estudos adaptativo — Etapa 1 (ciclo contínuo persistente):

- study_block: bloco ordenado da sequência (disciplina + tópico + tipo de
  atividade + duração planejada/realizada + estado + justificativa);
- study_session: sessão de estudo de um bloco (início, fim, resultado,
  minutos) — é ela que decide se o ciclo avança ou não;
- preparation_plan.bloco_atual_id: ponteiro para o bloco recomendado agora,
  o que permite retomar exatamente de onde o estudante parou depois de
  reiniciar a aplicação.

Nada é removido nem alterado: as tabelas existentes (preparation_plan,
plan_block) continuam iguais e os planos já gravados permanecem válidos.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0012ciclo'
down_revision: Union[str, Sequence[str], None] = '0011professor_ibge'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'study_block',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('plano_id', sa.Integer(),
                  sa.ForeignKey('preparation_plan.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('ordem', sa.Integer(), nullable=False),
        sa.Column('tipo', sa.String(20), nullable=False, server_default='estudo'),
        sa.Column('disciplina_nome', sa.String(200), nullable=False),
        sa.Column('topico_texto', sa.Text(), nullable=True),
        # SET NULL: revisar um edital recria discipline/topic e não pode
        # apagar o histórico do ciclo (os nomes ficam desnormalizados acima)
        sa.Column('discipline_id', sa.Integer(),
                  sa.ForeignKey('discipline.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('topico_id', sa.Integer(),
                  sa.ForeignKey('topic.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('duracao_planejada_min', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('duracao_realizada_min', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('estado', sa.String(20), nullable=False, server_default='pendente'),
        sa.Column('justificativa', sa.Text(), nullable=True),
        sa.Column('criado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('atualizado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_study_block_plano_id', 'study_block', ['plano_id'])
    op.create_index('ix_study_block_ordem', 'study_block', ['ordem'])
    op.create_index('ix_study_block_discipline_id', 'study_block', ['discipline_id'])
    op.create_index('ix_study_block_topico_id', 'study_block', ['topico_id'])

    op.create_table(
        'study_session',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('block_id', sa.Integer(),
                  sa.ForeignKey('study_block.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('inicio', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('fim', sa.DateTime(), nullable=True),
        sa.Column('estado', sa.String(20), nullable=False, server_default='em_andamento'),
        sa.Column('resultado', sa.String(20), nullable=True),
        sa.Column('motivo', sa.Text(), nullable=True),
        sa.Column('minutos', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('criado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('atualizado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_study_session_block_id', 'study_session', ['block_id'])

    # Ponteiro de posição do ciclo: coluna simples, sem FK (mesma migração)
    op.add_column('preparation_plan',
                  sa.Column('bloco_atual_id', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('preparation_plan', 'bloco_atual_id')
    op.drop_index('ix_study_session_block_id', table_name='study_session')
    op.drop_table('study_session')
    op.drop_index('ix_study_block_topico_id', table_name='study_block')
    op.drop_index('ix_study_block_discipline_id', table_name='study_block')
    op.drop_index('ix_study_block_ordem', table_name='study_block')
    op.drop_index('ix_study_block_plano_id', table_name='study_block')
    op.drop_table('study_block')
