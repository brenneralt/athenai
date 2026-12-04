"""add professor and professor_document tables (ADR-007)

Revision ID: 0010professores
Revises: 0009revisoes
Create Date: 2026-12-03 22:30:00.000000

ADR-007: Professores configuráveis por matéria + menções @ expandidas.
Cria tabelas:
- professor: perfil pedagógico (nome, matéria, instruções, profundidade, estilo)
- professor_document: vinculação N:M professor ↔ document
Seed: "Professor Geral" (matéria = "Geral") para compatibilidade.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import JSON


# revision identifiers, used by Alembic.
revision: str = '0010professores'
down_revision: Union[str, Sequence[str], None] = '0009revisoes'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Tabela professor
    op.create_table(
        'professor',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('nome', sa.String(200), nullable=False),
        sa.Column('materia', sa.String(200), nullable=False),
        sa.Column('instrucoes_pedagogicas', JSON(), nullable=True),
        sa.Column('profundidade', sa.String(20), nullable=False, server_default='medio'),
        sa.Column('estilo_explicacao', sa.String(20), nullable=False, server_default='direto'),
        sa.Column('ativo', sa.Boolean(), nullable=False, server_default='1'),
        sa.Column('limit_chunks', sa.Integer(), nullable=False, server_default='8'),
        sa.Column('max_tokens', sa.Integer(), nullable=False, server_default='3000'),
        sa.Column('criado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('atualizado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_professor_materia_ativo', 'professor', ['materia', 'ativo'])
    op.create_index('ix_professor_nome', 'professor', ['nome'])

    # Tabela professor_document (N:M)
    op.create_table(
        'professor_document',
        sa.Column('professor_id', sa.Integer(), sa.ForeignKey('professor.id', ondelete='CASCADE'), primary_key=True, nullable=False),
        sa.Column('document_id', sa.Integer(), sa.ForeignKey('document.id', ondelete='CASCADE'), primary_key=True, nullable=False),
        sa.Column('criado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    # Seed: Professor Geral (compatibilidade com chat existente)
    op.execute(
        """
        INSERT INTO professor (nome, materia, profundidade, estilo_explicacao, ativo, limit_chunks, max_tokens, criado_em, atualizado_em)
        VALUES ('Professor Geral', 'Geral', 'medio', 'direto', 1, 8, 3000, datetime('now'), datetime('now'))
        """
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('professor_document')
    op.drop_index('ix_professor_nome', table_name='professor')
    op.drop_index('ix_professor_materia_ativo', table_name='professor')
    op.drop_table('professor')