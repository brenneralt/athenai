"""Adiciona pré-requisitos estruturados entre tópicos (Lote A - Knowledge Graph)

Revision ID: 0015_add_topic_pre_requisitos
Revises: 0014etapa2_estado_nao_avaliado
Create Date: 2026-12-10 00:00:00.000000

Substitui a heurística alfabética (_inferir_pre_requisitos em grafo.py)
por evidência estruturada: tabela de relacionamento N:N entre tópicos.

A tabela `topic_pre_requisito` permite:
- Múltiplos pré-requisitos por tópico (e vice-versa);
- Confiança explícita (0–1) baseada em evidência;
- Estado da aresta: confirmado | inferido | hipotese;
- Origem da evidência: edital | usuario | analise_curricular.

Garantias de integridade embutidas (CHECKs):
- proíbe autorreferência (tópico não é pré-requisito de si mesmo);
- confiança limitada ao intervalo [0, 1];
- domínios fechados para `estado` e `origem`.

Índices:
- PK composta (topico_id, pre_requisito_id) já indexa o prefixo
  `topico_id` — não duplicamos. Mantém-se índice apenas em
  `pre_requisito_id` (consulta reversa: "de quem este tópico é pré-requisito?").

A remoção da lógica alfabética do código Python (grafo.py) é feita
em commit separado, nesta mesma fase A1.
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0015_add_topic_pre_requisitos'
down_revision: str = '0014etapa2_estado_nao_avaliado'
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Cria tabela de pré-requisitos entre tópicos."""
    op.create_table(
        'topic_pre_requisito',
        sa.Column('topico_id', sa.Integer(),
                  sa.ForeignKey('topic.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('pre_requisito_id', sa.Integer(),
                  sa.ForeignKey('topic.id', ondelete='CASCADE'),
                  nullable=False),
        sa.Column('confianca', sa.Float(), nullable=False, server_default='0.8'),
        sa.Column('estado', sa.String(20), nullable=False, server_default='confirmado'),
        sa.Column('origem', sa.String(40), nullable=False, server_default='edital'),
        sa.Column('evidencia', sa.Text(), nullable=True),
        sa.Column('criado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('atualizado_em', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint('topico_id', 'pre_requisito_id', name='pk_topic_pre_requisito'),
        sa.CheckConstraint('topico_id <> pre_requisito_id',
                           name='ck_topic_pre_requisito_sem_autorreferencia'),
        sa.CheckConstraint('confianca >= 0.0 AND confianca <= 1.0',
                           name='ck_topic_pre_requisito_confianca'),
        sa.CheckConstraint(
            "estado IN ('confirmado', 'inferido', 'hipotese')",
            name='ck_topic_pre_requisito_estado',
        ),
        sa.CheckConstraint(
            "origem IN ('edital', 'usuario', 'analise_curricular')",
            name='ck_topic_pre_requisito_origem',
        ),
    )
    # Só a consulta reversa precisa de índice próprio (o prefixo `topico_id`
    # já é atendido pela PK composta).
    op.create_index(
        'ix_topic_pre_requisito_pre_requisito_id',
        'topic_pre_requisito',
        ['pre_requisito_id'],
    )


def downgrade() -> None:
    """Remove tabela de pré-requisitos."""
    op.drop_index('ix_topic_pre_requisito_pre_requisito_id', table_name='topic_pre_requisito')
    op.drop_table('topic_pre_requisito')