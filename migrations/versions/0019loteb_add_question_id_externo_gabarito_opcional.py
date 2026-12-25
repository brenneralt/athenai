"""add question.id_externo, question.alternativas; gabarito nullable (Lote B)

Revision ID: 0019loteb
Revises: 0018etapa3
Create Date: 2026-12-10 00:00:00.000000

Auditoria funcional — o contrato de importação perdia dados:

- question.id_externo: ID estável no sistema de origem (ex.: ID do catálogo
  Concursando). Nullable; índice ÚNICO PARCIAL (só indexa valores não nulos —
  SQLite não admite unicidade com várias NULL). Mesmo id_externo = mesma
  questão; é a chave de dedup primária do importador.
- question.alternativas: JSON ``{"A": "texto", ...}``. A coluna existia no
  modelo ORM desde a Etapa 3 (commit 4f79cbd) mas NUNCA ganhou migração —
  derivação silenciosa: os testes usam ``create_all`` (modelo = verdade) e o
  banco real ficou sem a coluna. Reprodução: ``simulado gerar`` quebrava com
  ``no such column: question.alternativas`` na primeira SELECT de questões
  (a GUI mostrava "falhou (exit 1)" após imprimir a composição). Corrigido
  aqui; o teste ``tests/unit/test_schema_drift.py`` impede repetição.
- question.gabarito: passa a aceitar NULL (questão anulada / sem gabarito
  divulgado). SQLite não aceita ALTER COLUMN direto → `batch_alter_table`
  (mesma técnica da 0013: recria a tabela preservando dados e constraints).
- simulado_item.gabarito: cópia em cascata de question.gabarito — se
  continuasse NOT NULL, gerar simulado com questão sem gabarito quebraria no
  INSERT. Mesma técnica (batch_alter_table).

Somente aditivo (novas colunas + índice) e relaxamento de NOT NULL; nada é
removido.

Limitação conhecida do `downgrade`: restaurar `gabarito` como NOT NULL exige
que NENHUMA linha tenha gabarito NULL. O `downgrade` verifica isso antes de
qualquer DDL e falha com mensagem explícita (nada é apagado nem alterado);
nesse caso, resolva as questões sem gabarito antes de rebaixar.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0019loteb'
down_revision: Union[str, Sequence[str], None] = '0018etapa3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # 1. ID externo estável (coluna nova, sempre nullable)
    op.add_column(
        'question',
        sa.Column('id_externo', sa.String(length=255), nullable=True),
    )

    # 1b. Alternativas do enunciado — DERIVAÇÃO CORRIGIDA: existia no modelo
    #     desde a Etapa 3 sem migração (ver docstring). Adicionada ANTES do
    #     batch_alter_table para que a reflection da recriação já a preserve.
    op.add_column(
        'question',
        sa.Column('alternativas', sa.JSON(), nullable=True),
    )

    # 2. gabarito opcional — question e a cópia em simulado_item.
    #    `batch_alter_table` recria a tabela (SQLite não tem ALTER COLUMN);
    #    a reflection preserva PK, UniqueConstraint uq_questao_prova e FKs.
    with op.batch_alter_table('question') as batch_op:
        batch_op.alter_column(
            'gabarito',
            existing_type=sa.String(length=10),
            nullable=True,
        )
    with op.batch_alter_table('simulado_item') as batch_op:
        batch_op.alter_column(
            'gabarito',
            existing_type=sa.String(length=10),
            nullable=True,
        )

    # 3. Índice único parcial DEPOIS do batch: a recriação das tabelas derruba
    #    os índices existentes sobre elas.
    op.create_index(
        'uq_question_id_externo',
        'question',
        ['id_externo'],
        unique=True,
        sqlite_where=sa.text('id_externo IS NOT NULL'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # Guarda determinística: restaurar NOT NULL exige que nenhuma linha tenha
    # gabarito NULL. Checa ANTES de qualquer DDL — assim não sobra estado
    # parcial (tabelas temporárias do batch) nem perda silenciosa de dado.
    bind = op.get_bind()
    pendentes = bind.execute(sa.text(
        "SELECT (SELECT COUNT(*) FROM question WHERE gabarito IS NULL)"
        " + (SELECT COUNT(*) FROM simulado_item WHERE gabarito IS NULL)"
    )).scalar()
    if pendentes:
        raise RuntimeError(
            f"downgrade 0019loteb bloqueado: {pendentes} registro(s) com gabarito "
            "NULL (questão anulada/sem gabarito). Resolva essas questões antes "
            "de rebaixar; nada foi alterado."
        )

    op.drop_index('uq_question_id_externo', table_name='question')
    # Ordem inversa; mesma técnica do upgrade. Falha (de forma visível) se
    # existir questão com gabarito NULL — ver limitação no docstring.
    with op.batch_alter_table('simulado_item') as batch_op:
        batch_op.alter_column(
            'gabarito',
            existing_type=sa.String(length=10),
            nullable=False,
        )
    with op.batch_alter_table('question') as batch_op:
        batch_op.alter_column(
            'gabarito',
            existing_type=sa.String(length=10),
            nullable=False,
        )
    op.drop_column('question', 'alternativas')
    op.drop_column('question', 'id_externo')
