"""Fase 3.4: tipo de transferência persistido na tentativa.

Revision ID: 0032_attempt_tipo_transferencia
Revises: 0031_questao_academica
Create Date: 2026-12-23

Adiciona `attempt.tipo_transferencia` (nullable): classificação
derivável da tentativa — 0 = mesma questão repetida (T0), 1 = acerto
independente anterior em questão distinta do mesmo assunto (T1).
NULL = primeiro contato ou não classificado (T2/T3 não são derivados
automaticamente; a dimensão de transferência os ignora declarando a
limitação). Sem backfill: tentativas históricas ficam NULL (honesto:
não foram classificadas na época).

ADD/DROP COLUMN direto no SQLite (3.35+ suporta DROP COLUMN); sem
recriação de tabela, sem cascades. Testes em bancos temporários.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0032_attempt_tipo_transferencia'
down_revision: Union[str, Sequence[str], None] = '0031_questao_academica'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """attempt.tipo_transferencia nullable."""
    op.add_column(
        'attempt',
        sa.Column('tipo_transferencia', sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    """Remove a coluna (valores classificados se perdem; tentativas intactas)."""
    op.drop_column('attempt', 'tipo_transferencia')
