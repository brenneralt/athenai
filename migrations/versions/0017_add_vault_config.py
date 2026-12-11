"""Cria tabela de configuração do cofre Obsidian (Lote A)

Revision ID: 0017_add_vault_config
Revises: 0016_add_vault_sync_outbox
Create Date: 2026-12-10 00:00:00.000000

Persiste a configuração do cofre no banco (além do `.env`) para uso do
worker de sincronização e da GUI:
- `vault_path`: caminho do cofre (validado na GUI, em cofre temporário);
- `auto_sync`: ativa a sincronização automática;
- `sync_interval_minutes`: intervalo entre sincronizações agendadas;
- `last_sync_at`: última sincronização bem-sucedida (mostrado na GUI).

Singleton com CHECK `id = 1`: configuração global, uma linha só.
A linha padrão é inserida aqui; `downgrade` remove a tabela inteira.

Convenção de nomes do projeto: `atualizado_em` (não `updated_at`).
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0017_add_vault_config'
down_revision: str = '0016_add_vault_sync_outbox'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Cria tabela vault_config (singleton) e insere a linha padrão."""
    op.create_table(
        'vault_config',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('vault_path', sa.String(500), nullable=True),
        sa.Column('auto_sync', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('sync_interval_minutes', sa.Integer(), nullable=False, server_default='60'),
        sa.Column('last_sync_at', sa.DateTime(), nullable=True),
        sa.Column('atualizado_em', sa.DateTime(),
                  nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint('id = 1', name='ck_vault_config_singleton'),
        sa.CheckConstraint('sync_interval_minutes > 0',
                           name='ck_vault_config_intervalo'),
    )
    op.execute(
        sa.text("""
            INSERT INTO vault_config (id, vault_path, auto_sync, sync_interval_minutes)
            VALUES (1, NULL, 0, 60)
            ON CONFLICT(id) DO NOTHING
        """)
    )


def downgrade() -> None:
    """Remove tabela vault_config (configuração global)."""
    op.drop_table('vault_config')