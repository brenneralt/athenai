"""add topic.dominio, topic.retencao, topic.transferencia, topic.prioridade_evidencia (ADR-010, Etapa 3)

Revision ID: 0018etapa3
Revises: 0017_add_vault_config
Create Date: 2026-12-10 00:00:00.000000

Ciclo de estudos adaptativo — Etapa 3 (domínio, retenção, transferência, priorização por evidência):

- topic.dominio: score 0-1 baseado em evidências (acertos independentes + retenção + transferência).
  Ausência de dados = None (não 0.5). Este é o risco conhecido do DOMINIO_PADRAO.
- topic.retencao: score 0-1 medido por reaplicação após intervalo (cenário 12).
- topic.transferencia: score 0-1 medido por acerto em variação de questão (cenário 13).
- topic.prioridade_evidencia: prioridade calculada = (1 - dominio) * peso * urgencia (cenário 11).
  Urgência = dias restantes até a prova / horizonte total.

Somente aditivo: nada é removido nem alterado. Defaults são NULL para indicar
ausência de evidência (não "domínio 50%").
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0018etapa3'
down_revision: Union[str, Sequence[str], None] = '0017_add_vault_config'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Domínio: score 0-1 baseado em evidências (None = sem evidência)
    op.add_column(
        'topic',
        sa.Column('dominio', sa.Float(), nullable=True),
    )
    op.create_index('ix_topic_dominio', 'topic', ['dominio'])

    # Retenção: score 0-1 medido por reaplicação após intervalo
    op.add_column(
        'topic',
        sa.Column('retencao', sa.Float(), nullable=True),
    )
    op.create_index('ix_topic_retencao', 'topic', ['retencao'])

    # Transferência: score 0-1 medido por acerto em variação
    op.add_column(
        'topic',
        sa.Column('transferencia', sa.Float(), nullable=True),
    )
    op.create_index('ix_topic_transferencia', 'topic', ['transferencia'])

    # Prioridade por evidência: gap * peso * urgência (calculada, não armazenada no usuário)
    op.add_column(
        'topic',
        sa.Column('prioridade_evidencia', sa.Float(), nullable=True),
    )
    op.create_index('ix_topic_prioridade_evidencia', 'topic', ['prioridade_evidencia'])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_topic_prioridade_evidencia', table_name='topic')
    op.drop_column('topic', 'prioridade_evidencia')
    op.drop_index('ix_topic_transferencia', table_name='topic')
    op.drop_column('topic', 'transferencia')
    op.drop_index('ix_topic_retencao', table_name='topic')
    op.drop_column('topic', 'retencao')
    op.drop_index('ix_topic_dominio', table_name='topic')
    op.drop_column('topic', 'dominio')