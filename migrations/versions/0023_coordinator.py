"""Cria as tabelas do Coordenador: coordinator_run e coordinator_proposal

Revision ID: 0023_coordinator
Revises: 0022_diagnostic_item_resposta_nullable
Create Date: 2026-12-12 00:00:00.000000

ADR-011, seção 4 (etapa 1 aprovada em 12/12/2026). Duas tabelas novas,
puramente aditivas: nenhuma tabela existente é alterada e nenhum dado é
retroalimentado (backfill). Cadeia auditada antes de criar o arquivo:
head real = 0022_diagnostic_item_resposta_nullable (inclui migrations não
rastreadas do working tree). Número NÃO presumido.

Testes de migration usam bancos temporários (AGENTS.md §4) — nunca
storage/athenai.db.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0023_coordinator'
down_revision: Union[str, Sequence[str], None] = '0022_diagnostic_item_resposta_nullable'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Cria coordinator_run e coordinator_proposal (aditivo, sem backfill)."""
    op.create_table(
        'coordinator_run',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('gatilho', sa.String(length=30), nullable=False),
        sa.Column('dry_run', sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.Column('iniciado_em', sa.DateTime(timezone=True), nullable=False),
        sa.Column('terminado_em', sa.DateTime(timezone=True), nullable=True),
        sa.Column('resultado', sa.String(length=20), nullable=False,
                  server_default='em_andamento'),
        sa.Column('resumo', sa.JSON(), nullable=True),
        sa.Column('erro', sa.Text(), nullable=True),
    )

    op.create_table(
        'coordinator_proposal',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('run_id', sa.Integer(), nullable=False),
        sa.Column('tipo', sa.String(length=30), nullable=False),
        sa.Column('nivel', sa.String(length=10), nullable=False),
        sa.Column('estado', sa.String(length=20), nullable=False,
                  server_default='pendente'),
        sa.Column('titulo', sa.String(length=300), nullable=False),
        sa.Column('justificativa', sa.Text(), nullable=False),
        sa.Column('evidencias', sa.JSON(), nullable=False),
        sa.Column('acao', sa.JSON(), nullable=False),
        sa.Column('reversivel', sa.Boolean(), nullable=False,
                  server_default=sa.true()),
        sa.Column('dados_desfazer', sa.JSON(), nullable=True),
        sa.Column('dedup_key', sa.String(length=200), nullable=False),
        sa.Column('fingerprint', sa.String(length=64), nullable=False),
        sa.Column('validade', sa.DateTime(timezone=True), nullable=True),
        sa.Column('decidido_em', sa.DateTime(timezone=True), nullable=True),
        sa.Column('criado_em', sa.DateTime(timezone=True), nullable=False),
        sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['run_id'], ['coordinator_run.id'],
                                ondelete='CASCADE'),
    )
    op.create_index('ix_coordinator_proposal_run_id',
                    'coordinator_proposal', ['run_id'])
    op.create_index('ix_coordinator_proposal_estado',
                    'coordinator_proposal', ['estado'])
    op.create_index('ix_coordinator_proposal_dedup_key',
                    'coordinator_proposal', ['dedup_key'])


def downgrade() -> None:
    """Remove as tabelas do Coordenador (nenhum dado pré-existente é afetado)."""
    op.drop_index('ix_coordinator_proposal_dedup_key',
                  table_name='coordinator_proposal')
    op.drop_index('ix_coordinator_proposal_estado',
                  table_name='coordinator_proposal')
    op.drop_index('ix_coordinator_proposal_run_id',
                  table_name='coordinator_proposal')
    op.drop_table('coordinator_proposal')
    op.drop_table('coordinator_run')
