"""ADR-015 Etapa 2: entidade learning_journey + preparation_plan.journey_id

Revision ID: 0029_jornadas
Revises: 0028_add_document_disciplina_assunto
Create Date: 2026-12-20 00:00:00.000000

Casca multi-jornadas do ADR-015 (Etapa 2, aprovada pelo usuário em
20/12/2026):

- tabela nova `learning_journey` (tipo, prazo, estado, prioridade
  declarada, critério de sucesso e âncoras opcionais goal/position/
  opportunity com ON DELETE SET NULL — apagar a âncora não apaga a
  jornada);
- `preparation_plan.journey_id` nullable: SQLite não aceita FK em ALTER
  TABLE → batch_alter_table (copy-and-move, padrão da 0013etapa2/0027),
  FK → learning_journey.id com ON DELETE SET NULL;
- backfill: UMA jornada de concurso para os planos legados (o ADR fala em
  "jornada IBGE única") — âncora = posição do plano mais recente que
  está ativo (ou o mais antigo, se nenhum está ativo), nome = cargo,
  prazo = data da prova; TODOS os planos existentes apontam para ela.
  Banco sem plano não ganha jornada (nada a ligar).

Downgrade remove só o novo (coluna journey_id em batch + tabela
learning_journey); os dados do plano permanecem intactos.

Cadeia auditada antes de criar o arquivo: head real =
0028_add_document_disciplina_assunto. Número NÃO presumido. Testes de
migration usam bancos temporários (AGENTS.md §4); nunca
storage/athenai.db.
"""
from datetime import datetime, timezone
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0029_jornadas'
down_revision: Union[str, Sequence[str], None] = '0028_add_document_disciplina_assunto'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Tabela learning_journey + journey_id no plano + backfill IBGE."""
    op.create_table(
        'learning_journey',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('tipo', sa.String(20), nullable=False),
        sa.Column('nome', sa.String(200), nullable=False),
        sa.Column('prazo', sa.Date(), nullable=True),
        sa.Column('estado', sa.String(20), nullable=False),
        sa.Column('prioridade_declarada', sa.Integer(), nullable=False),
        sa.Column('criterio_sucesso', sa.Text(), nullable=True),
        sa.Column('goal_id', sa.Integer(),
                  sa.ForeignKey('goal.id', ondelete='SET NULL'), nullable=True),
        sa.Column('position_id', sa.Integer(),
                  sa.ForeignKey('position.id', ondelete='SET NULL'), nullable=True),
        sa.Column('opportunity_id', sa.Integer(),
                  sa.ForeignKey('opportunity.id', ondelete='SET NULL'),
                  nullable=True),
        sa.Column('criado_em', sa.DateTime(timezone=True), nullable=False),
        sa.Column('atualizado_em', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_learning_journey_goal_id', 'learning_journey', ['goal_id'])
    op.create_index('ix_learning_journey_position_id', 'learning_journey',
                    ['position_id'])
    op.create_index('ix_learning_journey_opportunity_id', 'learning_journey',
                    ['opportunity_id'])

    # mesma restrição da 0013etapa2: FK nova em tabela existente exige
    # recriação (copy-and-move) preservando dados e constraints legados.
    # PRAGMA foreign_keys=OFF é OBRIGATÓRIO aqui: sem ele, o DROP TABLE
    # implícito do batch dispara ON DELETE CASCADE de preparation_plan
    # (→ study_block → study_session) e apagaria o histórico do ciclo.
    # O pragma funciona dentro da transação do Alembic (verificado); é
    # religado no fim para não deixar a conexão sem FK.
    conn = op.get_bind()
    conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    try:
        with op.batch_alter_table('preparation_plan') as batch_op:
            batch_op.add_column(sa.Column('journey_id', sa.Integer(),
                                          nullable=True))
            batch_op.create_foreign_key(
                'fk_preparation_plan_journey_id',
                'learning_journey',
                ['journey_id'],
                ['id'],
                ondelete='SET NULL',
            )
    finally:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    op.create_index('ix_preparation_plan_journey_id', 'preparation_plan',
                    ['journey_id'])

    # Backfill: jornada única para os planos legados (jornada IBGE).
    # Ativo primeiro, depois o mais antigo — mesma "âncora" que o
    # plano_ativo legado escolhia.
    linha = conn.execute(sa.text(
        """
        SELECT pl.position_id AS position_id,
               pl.data_prova AS data_prova,
               p.nome AS nome
        FROM preparation_plan AS pl
        JOIN position AS p ON p.id = pl.position_id
        ORDER BY (pl.estado = 'ativo') DESC, pl.id ASC
        LIMIT 1
        """
    )).mappings().first()
    if linha is not None:
        agora = datetime.now(timezone.utc).isoformat(sep=' ')
        conn.execute(
            sa.text(
                """
                INSERT INTO learning_journey
                    (tipo, nome, prazo, estado, prioridade_declarada,
                     position_id, criado_em, atualizado_em)
                VALUES
                    ('concurso', :nome, :prazo, 'ativa', 1,
                     :position_id, :agora, :agora)
                """
            ),
            {"nome": linha["nome"], "prazo": linha["data_prova"],
             "position_id": linha["position_id"], "agora": agora},
        )
        jornada_id = conn.execute(
            sa.text("SELECT last_insert_rowid()")
        ).scalar()
        conn.execute(
            sa.text("UPDATE preparation_plan SET journey_id = :jid"),
            {"jid": jornada_id},
        )


def downgrade() -> None:
    """Remove só o novo: coluna journey_id e tabela learning_journey."""
    op.drop_index('ix_preparation_plan_journey_id', table_name='preparation_plan')
    # mesma restrição do upgrade: remover coluna com FK exige recriação —
    # e o mesmo PRAGMA, senão o DROP implícito apagaria study_block em
    # cascata (histórico do ciclo).
    conn = op.get_bind()
    conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
    try:
        with op.batch_alter_table('preparation_plan') as batch_op:
            batch_op.drop_constraint('fk_preparation_plan_journey_id',
                                     type_='foreignkey')
            batch_op.drop_column('journey_id')
    finally:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    op.drop_index('ix_learning_journey_opportunity_id', table_name='learning_journey')
    op.drop_index('ix_learning_journey_position_id', table_name='learning_journey')
    op.drop_index('ix_learning_journey_goal_id', table_name='learning_journey')
    op.drop_table('learning_journey')
