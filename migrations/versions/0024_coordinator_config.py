"""Cria a tabela coordinator_config (singleton da pausa global do Coordenador)

Revision ID: 0024_coordinator_config
Revises: 0023_coordinator
Create Date: 2026-12-12 00:00:00.000000

ADR-011, seções 3.2 (item 2), 6 e 10.4 (etapa 2 aprovada em 12/12/2026).
Tabela nova, puramente aditiva: nenhuma tabela existente é alterada e
nenhum dado é retroalimentado (backfill). A linha singleton (id=1) é
criada de forma preguiçosa pelo serviço de pausa; upgrade e downgrade são
reversíveis e não tocam em dados.

Cadeia auditada antes de criar o arquivo: head real = 0023_coordinator.
Número NÃO presumido.

Testes de migration usam bancos temporários (AGENTS.md §4) — nunca
storage/athenai.db.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0024_coordinator_config'
down_revision: Union[str, Sequence[str], None] = '0023_coordinator'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Cria coordinator_config (aditivo, sem backfill)."""
    op.create_table(
        'coordinator_config',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('pausada', sa.Boolean(), nullable=False,
                  server_default=sa.false()),
        sa.Column('pausada_em', sa.DateTime(timezone=True), nullable=True),
        sa.Column('pausada_por', sa.String(length=30), nullable=True),
        sa.Column('motivo', sa.Text(), nullable=True),
        sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('id', name='uq_coordinator_config_singleton'),
    )


def downgrade() -> None:
    """Remove coordinator_config (nenhum dado pré-existente é afetado)."""
    op.drop_table('coordinator_config')
