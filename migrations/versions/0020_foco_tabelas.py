"""Cria tabelas do sistema de Foco (perfis, sessões, config)

Revision ID: 0020_foco
Revises: 0019loteb
Create Date: 2026-12-11 00:00:00.000000

Sistema de bloqueio de distrações (inspirado no open-turkey):
- `focus_profiles`: perfis de bloqueio (domínios, processos, navegadores);
- `focus_sessions`: sessões de foco ativas e históricas, vinculáveis a
  study_block/study_session (ciclo de estudos);
- `focus_config`: configuração global singleton (perfil padrão, daemon,
  whitelist de domínios que nunca são bloqueados).

Snapshot do perfil é gravado em JSON na sessão (auditoria): desativar o foco
usa o snapshot, não o estado atual do perfil — remover um domínio do perfil
enquanto o foco está ativo não libera o acesso antes de desativar.

Convenção de nomes do projeto: `atualizado_em` (não `updated_at`).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0020_foco'
down_revision: Union[str, Sequence[str], None] = '0019loteb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Cria tabelas focus_profiles, focus_sessions e focus_config."""
    op.create_table(
        'focus_profiles',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('nome', sa.String(100), nullable=False),
        sa.Column('descricao', sa.Text(), nullable=True),
        sa.Column('dominios', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('processos', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('bloquear_chrome', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('bloquear_firefox', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('status', sa.Enum('ativo', 'inativo', name='focusprofilestatus'),
                  nullable=False, server_default='ativo'),
        sa.Column('criado_em', sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.UniqueConstraint('nome', name='uq_focus_profiles_nome'),
    )

    op.create_table(
        'focus_sessions',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('perfil_id', sa.Integer(),
                  sa.ForeignKey('focus_profiles.id', ondelete='SET NULL'), nullable=True),
        sa.Column('study_block_id', sa.Integer(),
                  sa.ForeignKey('study_block.id', ondelete='SET NULL'), nullable=True),
        sa.Column('study_session_id', sa.Integer(),
                  sa.ForeignKey('study_session.id', ondelete='SET NULL'), nullable=True),
        sa.Column('iniciada_em', sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column('prevista_terminar_em', sa.DateTime(timezone=True), nullable=True),
        sa.Column('terminada_em', sa.DateTime(timezone=True), nullable=True),
        sa.Column('status', sa.Enum('ativa', 'concluida', 'interrompida', 'expirada',
                                    name='focussessionstatus'),
                  nullable=False, server_default='ativa'),
        sa.Column('perfil_snapshot', sa.JSON(), nullable=False, server_default='{}'),
    )
    op.create_index('ix_focus_sessions_status', 'focus_sessions', ['status'])
    op.create_index('ix_focus_sessions_perfil_id', 'focus_sessions', ['perfil_id'])

    op.create_table(
        'focus_config',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('perfil_padrao_id', sa.Integer(),
                  sa.ForeignKey('focus_profiles.id', ondelete='SET NULL'), nullable=True),
        sa.Column('daemon_ativo', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('daemon_intervalo_segundos', sa.Integer(), nullable=False, server_default='5'),
        sa.Column('whitelist_dominios', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.CheckConstraint('id = 1', name='ck_focus_config_singleton'),
        sa.CheckConstraint('daemon_intervalo_segundos > 0', name='ck_focus_config_intervalo'),
    )
    op.execute(sa.text("""
        INSERT INTO focus_config (id, perfil_padrao_id, daemon_ativo, daemon_intervalo_segundos, whitelist_dominios)
        VALUES (1, NULL, 0, 5, '[]')
        ON CONFLICT(id) DO NOTHING
    """))


def downgrade() -> None:
    """Remove tabelas do foco (sessões históricas são perdidas)."""
    op.drop_table('focus_config')
    op.drop_index('ix_focus_sessions_perfil_id', table_name='focus_sessions')
    op.drop_index('ix_focus_sessions_status', table_name='focus_sessions')
    op.drop_table('focus_sessions')
    op.drop_table('focus_profiles')
    op.execute(sa.text("DROP INDEX IF EXISTS ix_focus_sessions_status"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_focus_sessions_perfil_id"))
