"""cria Professor IBGE e vincula documentos existentes (ADR-007 fase 7.7)

Revision ID: 0011professor_ibge
Revises: 0010professores
Create Date: 2026-12-03 23:00:00.000000

ADR-007 fase 7.7: Migração opcional para dados existentes.
- Cria "Professor IBGE - Geral" (matéria = "Geral") se não existir
- Vincula todos os documentos existentes a este professor
- Opcionalmente cria professores por subject detectada nos tópicos do edital

Nota: Esta migração é idempotente — pode ser executada múltiplas vezes sem duplicar dados.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0011professor_ibge'
down_revision: Union[str, Sequence[str], None] = '0010professores'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    conn = op.get_bind()

    # 1. Criar "Professor IBGE - Geral" se não existir
    # (idempotente: verifica antes de inserir)
    result = conn.execute(
        sa.text("SELECT id FROM professor WHERE nome = 'Professor IBGE - Geral'")
    ).fetchone()

    if result is None:
        conn.execute(
            sa.text("""
                INSERT INTO professor (nome, materia, profundidade, estilo_explicacao, ativo, limit_chunks, max_tokens, criado_em, atualizado_em)
                VALUES ('Professor IBGE - Geral', 'Geral', 'medio', 'direto', 1, 8, 3000, datetime('now'), datetime('now'))
            """)
        )

    # Obter o ID do Professor IBGE
    prof_ibge_id = conn.execute(
        sa.text("SELECT id FROM professor WHERE nome = 'Professor IBGE - Geral'")
    ).scalar()

    if prof_ibge_id is None:
        # Não deveria acontecer, mas por segurança
        return

    # 2. Vincular todos os documentos existentes ao Professor IBGE
    # (idempotente: só insere se não existir a vinculação)
    conn.execute(
        sa.text(f"""
            INSERT OR IGNORE INTO professor_document (professor_id, document_id, criado_em)
            SELECT {prof_ibge_id}, id, datetime('now')
            FROM document
            WHERE id NOT IN (
                SELECT document_id FROM professor_document WHERE professor_id = {prof_ibge_id}
            )
        """)
    )

    # 3. Opcional: Criar professores por subject detectada nos tópicos do edital
    # (Esta parte é opcional e depende da existência de tópicos com subjects)
    # Por simplicidade, vamos verificar se há tópicos com subjects e criar professores
    try:
        # Verificar se a tabela topic existe e tem campos de subject
        result = conn.execute(
            sa.text("""
                SELECT DISTINCT subject_name 
                FROM topic 
                WHERE subject_name IS NOT NULL AND subject_name != ''
                LIMIT 10
            """)
        ).fetchall()

        if result:
            for row in result:
                subject_name = row[0]
                # Criar professor para cada subject se não existir
                prof_nome = f"Professor {subject_name}"
                result_prof = conn.execute(
                    sa.text("SELECT id FROM professor WHERE nome = :nome"),
                    {"nome": prof_nome}
                ).fetchone()

                if result_prof is None:
                    conn.execute(
                        sa.text("""
                            INSERT INTO professor (nome, materia, profundidade, estilo_explicacao, ativo, limit_chunks, max_tokens, criado_em, atualizado_em)
                            VALUES (:nome, :materia, 'medio', 'direto', 1, 8, 3000, datetime('now'), datetime('now'))
                        """),
                        {"nome": prof_nome, "materia": subject_name}
                    )
    except Exception:
        # Se a tabela topic não existir ou não tiver subject_name, ignora
        pass


def downgrade() -> None:
    """Downgrade schema."""
    conn = op.get_bind()

    # Remover vínculos do Professor IBGE
    conn.execute(
        sa.text("""
            DELETE FROM professor_document 
            WHERE professor_id IN (
                SELECT id FROM professor WHERE nome = 'Professor IBGE - Geral'
            )
        """)
    )

    # Remover professores criados por subject (opcional)
    conn.execute(
        sa.text("""
            DELETE FROM professor 
            WHERE nome LIKE 'Professor %' 
            AND nome != 'Professor Geral'
            AND nome != 'Professor IBGE - Geral'
        """)
    )

    # Remover Professor IBGE - Geral
    conn.execute(
        sa.text("DELETE FROM professor WHERE nome = 'Professor IBGE - Geral'")
    )