"""Fase 2 (ADR-014 Decisão 2): questão acadêmica sem banca/órgão/cargo.

Revision ID: 0031_questao_academica
Revises: 0030_competencias
Create Date: 2026-12-22

Autorizada pelo usuário em 22/12/2026 (decisão sobre o item 2.5 da
Fase 2). Relaxa `question.banca/ano/orgao/cargo` para nullable —
questões de lista de faculdade (Cálculo, Probabilidade) não têm prova
de banca; a identificação delas é disciplina/assunto. Sem backfill no
upgrade: linhas legadas preservadas como estão.

SQLite não relaxa NOT NULL via ALTER simples: batch_alter_table
(copy-and-move, mesmo padrão da 0029) com PRAGMA foreign_keys=OFF
obrigatório — sem ele, o DROP implícito do batch dispararia cascades
de `attempt`/`error_analysis`/etc. e apagaria histórico.

Downgrade: volta NOT NULL após backfill honesto das linhas acadêmicas
(banca/orgao/cargo='' e ano=0) — perda apenas dos NULLs, nunca de
linhas; documentado aqui porque o downgrade é destrutivo de metadado.

Testes de migration usam bancos temporários; nunca `storage/athenai.db`
sem autorização explícita (a aplicação ao banco pessoal é etapa separada).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0031_questao_academica'
down_revision: Union[str, Sequence[str], None] = '0030_competencias'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """banca/ano/orgao/cargo nullable (questão acadêmica)."""
    conn = op.get_bind()
    conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    try:
        with op.batch_alter_table('question') as batch_op:
            batch_op.alter_column(
                'banca', existing_type=sa.String(length=120), nullable=True
            )
            batch_op.alter_column(
                'ano', existing_type=sa.Integer(), nullable=True
            )
            batch_op.alter_column(
                'orgao', existing_type=sa.String(length=200), nullable=True
            )
            batch_op.alter_column(
                'cargo', existing_type=sa.String(length=200), nullable=True
            )
    finally:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")


def downgrade() -> None:
    """Volta NOT NULL; linhas acadêmicas recebem backfill ''/0 (ver docstring)."""
    conn = op.get_bind()
    # PRIMEIRO comando: PRAGMA foreign_keys é no-op dentro de transação
    # aberta — os UPDATEs abaixo abririam uma e o DROP TABLE do batch
    # dispararia ON DELETE CASCADE em attempt. Por isso OFF antes de tudo.
    conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    try:
        conn.exec_driver_sql(
            "UPDATE question SET banca = '' WHERE banca IS NULL"
        )
        conn.exec_driver_sql(
            "UPDATE question SET orgao = '' WHERE orgao IS NULL"
        )
        conn.exec_driver_sql(
            "UPDATE question SET cargo = '' WHERE cargo IS NULL"
        )
        conn.exec_driver_sql("UPDATE question SET ano = 0 WHERE ano IS NULL")
        with op.batch_alter_table('question') as batch_op:
            batch_op.alter_column(
                'banca', existing_type=sa.String(length=120), nullable=False
            )
            batch_op.alter_column(
                'ano', existing_type=sa.Integer(), nullable=False
            )
            batch_op.alter_column(
                'orgao', existing_type=sa.String(length=200), nullable=False
            )
            batch_op.alter_column(
                'cargo', existing_type=sa.String(length=200), nullable=False
            )
    finally:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
