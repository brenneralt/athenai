"""Adiciona resposta às propostas-pergunta do Coordenador (ADR-011 etapa 3)

Revision ID: 0025_coordinator_pergunta_resp
Revises: 0024_coordinator_config
Create Date: 2026-12-12 00:00:00.000000

ADR-011 §3.5/§4 (etapa 3 aprovada em 12/12/2026): colunas aditivas
``resposta_tipo``/``resposta_texto`` em ``coordinator_proposal`` para
registrar a resposta do usuário a uma pergunta (substantiva, "não sei"
ou "pular") sem tabela nova — a resposta de entrevista em si continua
seguindo o caminho de escrita existente do motor de entrevista (§4).

Aditivo e reversível: colunas nullable, sem backfill, propostas
existentes ficam com resposta nula (perguntas continuam pendentes).

Cadeia auditada antes de criar o arquivo: head real = 0024_coordinator_config.
Número NÃO presumido. Testes usam bancos temporários (AGENTS.md §4).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0025_coordinator_pergunta_resp'
down_revision: Union[str, Sequence[str], None] = '0024_coordinator_config'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Colunas de resposta em coordinator_proposal (aditivo)."""
    with op.batch_alter_table('coordinator_proposal') as batch_op:
        batch_op.add_column(sa.Column('resposta_tipo', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('resposta_texto', sa.Text(), nullable=True))


def downgrade() -> None:
    """Remove as colunas de resposta."""
    with op.batch_alter_table('coordinator_proposal') as batch_op:
        batch_op.drop_column('resposta_texto')
        batch_op.drop_column('resposta_tipo')
