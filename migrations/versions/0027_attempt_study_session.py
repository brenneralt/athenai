"""Adiciona attempt.study_session_id (prompt 02, lote 2)

Revision ID: 0027_attempt_study_session
Revises: 0026_questao_anulada
Create Date: 2026-12-14 00:00:00.000000

Decisão registrada em ADR-010 §7 (14/12/2026): a tentativa ganha
`study_session_id` como CONTEXTO DE EXECUÇÃO opcional, para responder
"quantas questões foram resolvidas nesta sessão?" e produzir resumo por
execução sem misturar histórico. A tentativa continua sendo a fonte de
verdade da resposta; ErrorAnalysis e SM-2 não mudam. Nenhuma tabela nova.

Coluna nullable (tentativas antigas ficam NULL — nunca há inferência
retroativa), FK → study_session.id com ON DELETE SET NULL. SQLite não
aceita FK em ALTER TABLE, então usa batch_alter_table (copy-and-move,
mesmo padrão da 0013etapa2), preservando dados, índices e a FK legada
attempt.question_id. Downgrade remove só a coluna.

Cadeia auditada antes de criar o arquivo: head real = 0026_questao_anulada.
Número NÃO presumido. Testes usam bancos temporários (AGENTS.md §4);
nunca o banco real.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0027_attempt_study_session'
down_revision: Union[str, Sequence[str], None] = '0026_questao_anulada'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Coluna opcional attempt.study_session_id + FK SET NULL (aditivo)."""
    with op.batch_alter_table('attempt') as batch_op:
        batch_op.add_column(
            sa.Column('study_session_id', sa.Integer(), nullable=True)
        )
        batch_op.create_foreign_key(
            'fk_attempt_study_session_id',
            'study_session',
            ['study_session_id'],
            ['id'],
            ondelete='SET NULL',
        )
    op.create_index(
        'ix_attempt_study_session_id', 'attempt', ['study_session_id']
    )


def downgrade() -> None:
    """Remove só a coluna (tentativas ficam como antes — sem vínculo)."""
    op.drop_index('ix_attempt_study_session_id', table_name='attempt')
    with op.batch_alter_table('attempt') as batch_op:
        batch_op.drop_constraint(
            'fk_attempt_study_session_id', type_='foreignkey'
        )
        batch_op.drop_column('study_session_id')
