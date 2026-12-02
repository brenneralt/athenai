"""add cargo tracks, topic equivalences and notice_version.nome_original

Revision ID: 0008cargotrack
Revises: 9fdf554d5554
Create Date: 2026-12-01 09:15:00.000000

ADR-006: Trilhas de Cargo (association object com Position), equivalências
sugestivas de tópico na comparação histórica e nome de exibição do PDF.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0008cargotrack'
down_revision: Union[str, Sequence[str], None] = '9fdf554d5554'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'cargo_track',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('nome', sa.String(length=200), nullable=False),
        sa.Column('escolaridade', sa.String(length=300), nullable=True),
        sa.Column('arquivada', sa.Boolean(), nullable=False),
        sa.Column('criado_em', sa.DateTime(timezone=True), nullable=False),
        sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_cargo_track_nome'), 'cargo_track', ['nome'], unique=False)

    op.create_table(
        'cargo_track_position',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('track_id', sa.Integer(), nullable=False),
        sa.Column('position_id', sa.Integer(), nullable=False),
        sa.Column('papel', sa.String(length=20), nullable=False),
        sa.Column('estado', sa.String(length=20), nullable=False),
        sa.Column('observacao', sa.Text(), nullable=True),
        sa.Column('origem', sa.String(length=40), nullable=False),
        sa.Column('data_associacao', sa.DateTime(timezone=True), nullable=False),
        sa.Column('criado_em', sa.DateTime(timezone=True), nullable=False),
        sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['track_id'], ['cargo_track.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['position_id'], ['position.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('track_id', 'position_id', name='uq_cargo_track_position'),
    )
    op.create_index(op.f('ix_cargo_track_position_track_id'), 'cargo_track_position', ['track_id'], unique=False)
    op.create_index(op.f('ix_cargo_track_position_position_id'), 'cargo_track_position', ['position_id'], unique=False)

    op.create_table(
        'topic_equivalence',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('track_id', sa.Integer(), nullable=False),
        sa.Column('topico_a_id', sa.Integer(), nullable=False),
        sa.Column('topico_b_id', sa.Integer(), nullable=False),
        sa.Column('estado', sa.String(length=20), nullable=False),
        sa.Column('origem', sa.String(length=40), nullable=False),
        sa.Column('criado_em', sa.DateTime(timezone=True), nullable=False),
        sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['track_id'], ['cargo_track.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['topico_a_id'], ['topic.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['topico_b_id'], ['topic.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('track_id', 'topico_a_id', 'topico_b_id', name='uq_topic_equivalence'),
    )
    op.create_index(op.f('ix_topic_equivalence_track_id'), 'topic_equivalence', ['track_id'], unique=False)

    op.add_column('notice_version', sa.Column('nome_original', sa.String(length=255), nullable=True))
    op.add_column('notice_version', sa.Column('identificacao', sa.String(length=200), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('notice_version', 'identificacao')
    op.drop_column('notice_version', 'nome_original')
    op.drop_index(op.f('ix_topic_equivalence_track_id'), table_name='topic_equivalence')
    op.drop_table('topic_equivalence')
    op.drop_index(op.f('ix_cargo_track_position_position_id'), table_name='cargo_track_position')
    op.drop_index(op.f('ix_cargo_track_position_track_id'), table_name='cargo_track_position')
    op.drop_table('cargo_track_position')
    op.drop_index(op.f('ix_cargo_track_nome'), table_name='cargo_track')
    op.drop_table('cargo_track')
