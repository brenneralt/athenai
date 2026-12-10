"""Cria tabela outbox para sincronização automática do cofre Obsidian (Lote A)

Revision ID: 0016_add_vault_sync_outbox
Revises: 0015_add_topic_pre_requisitos
Create Date: 2026-12-10 00:00:00.000000

Sincronização automática mão-única (AthenAI → Obsidian) com:
- Outbox table para operações pendentes (upsert | delete);
- Idempotência por `idempotency_key` UNIQUE (evita duplicação);
- Retry com limite de tentativas (`attempts`), registrado em `last_error`;
- Status: pending | processing | done | failed;
- Worker acionado por CLI `vault sincronizar` (gatilho manual) ou
  agendado (automation) — nunca um serviço residente.

Entidades suportadas: questao, erro, conceito_fraco, material, revisao,
simulado, ciclo, historico, assunto.

Índices:
- `ix_vault_sync_outbox_pending` — parcial (só `pending`), que é o que o
  worker consulta; mantém a fila pequena e a busca barata;
- `ix_vault_sync_outbox_entity` — composto (entity_type, entity_id), o
  prefixo `entity_type` também atende consultas por tipo.

O modelo em `athenai/core/models.py` declara os MESMOS nomes de índice
(via `Index`) para que `create_all` nos testes reproduza este schema.
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0016_add_vault_sync_outbox'
down_revision: str = '0015_add_topic_pre_requisitos'
branch_labels = None
depends_on = None

PENDENTE = sa.text("status = 'pending'")


def upgrade() -> None:
    """Cria tabela vault_sync_outbox."""
    op.create_table(
        'vault_sync_outbox',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('entity_type', sa.String(50), nullable=False),
        sa.Column('entity_id', sa.Integer(), nullable=False),
        sa.Column('operation', sa.String(20), nullable=False),  # upsert | delete
        sa.Column('payload', sa.JSON(), nullable=False),
        sa.Column('idempotency_key', sa.String(100), nullable=False, unique=True),
        sa.Column('status', sa.String(20), nullable=False, server_default='pending'),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('processed_at', sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'done', 'failed')",
            name='ck_vault_sync_outbox_status',
        ),
        sa.CheckConstraint(
            "operation IN ('upsert', 'delete')",
            name='ck_vault_sync_outbox_operation',
        ),
        sa.CheckConstraint('attempts >= 0', name='ck_vault_sync_outbox_attempts'),
    )
    op.create_index(
        'ix_vault_sync_outbox_entity',
        'vault_sync_outbox',
        ['entity_type', 'entity_id'],
    )
    op.create_index(
        'ix_vault_sync_outbox_pending',
        'vault_sync_outbox',
        ['status'],
        postgresql_where=PENDENTE,
        sqlite_where=PENDENTE,
    )


def downgrade() -> None:
    """Remove tabela vault_sync_outbox."""
    op.drop_index('ix_vault_sync_outbox_pending', table_name='vault_sync_outbox')
    op.drop_index('ix_vault_sync_outbox_entity', table_name='vault_sync_outbox')
    op.drop_table('vault_sync_outbox')