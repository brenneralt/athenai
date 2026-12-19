"""Correção: topic.estado_pedagogico adiciona 'nao_avaliado' e backfill de tópicos legados

Revision ID: 0014etapa2_estado_nao_avaliado
Revises: 0013etapa2
Create Date: 2026-12-07 00:00:00.000000

Ajuste semântico (Etapa 2):
- Estados válidos: 'novo', 'nao_avaliado', 'em_desenvolvimento', 'consolidado'
- 'novo': tópico ainda não iniciado no AthenAI (default para inserts futuros)
- 'nao_avaliado': evidências insuficientes para estimar o domínio (tópicos legados)
- 'em_desenvolvimento': aprendizagem iniciada por estudo ou dificuldade registrada
- 'consolidado': domínio sustentado por evidências suficientes (Etapa 3)

Backfill: tópicos com criado_em < '2026-12-06' (data da migration 0013)
que ainda estejam 'novo' → 'nao_avaliado'. Preserva 'em_desenvolvimento' e
outros estados válidos já definidos após a 0013.

Downgrade: reverte APENAS os registros atingidos pelo backfill
(criado_em < '2026-12-06' E estado_pedagogico == 'nao_avaliado').
Não toca em tópicos que tenham avançado para 'em_desenvolvimento' ou
'consolidado' após a migration 0014.
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = '0014etapa2_estado_nao_avaliado'
down_revision: str = '0013etapa2'
branch_labels = None
depends_on = None

# Data de corte: quando a migration 0013 foi aplicada no banco real
DATA_CORTE_MIGRATION_0013 = '2026-12-06'

# Estados válidos (documentação; validação real está na camada Python)
ESTADOS_VALIDOS = ("novo", "nao_avaliado", "em_desenvolvimento", "consolidado")


def upgrade() -> None:
    """Aplica backfill: tópicos legados 'novo' → 'nao_avaliado'."""
    # O server_default continua 'novo' (correto para tópicos realmente novos).
    # Apenas atualizamos os legados que ainda estão no default.
    op.execute(
        sa.text("""
            UPDATE topic
            SET estado_pedagogico = 'nao_avaliado'
            WHERE estado_pedagogico = 'novo'
              AND criado_em < :data_corte
        """).bindparams(data_corte=DATA_CORTE_MIGRATION_0013)
    )


def downgrade() -> None:
    """Reverte APENAS o backfill da migration 0014.
    
    Critério: tópicos com criado_em < data_corte E estado == 'nao_avaliado'.
    Isso preserva:
    - Tópicos que já estavam 'em_desenvolvimento' ou 'consolidado' (não foram tocados pelo backfill)
    - Tópicos criados após a data_corte que por algum motivo tenham 'nao_avaliado'
      (embora o default seja 'novo', a aplicação pode ter definido manualmente)
    
    Limitação: se um tópico legítimo 'nao_avaliado' (criado pós-migration por decisão
    do usuário) tiver criado_em < data_corte, ele seria revertido incorretamente.
    No banco real atual, não há tópicos criados entre 2026-11-29 e 2026-12-06.
    """
    op.execute(
        sa.text("""
            UPDATE topic
            SET estado_pedagogico = 'novo'
            WHERE estado_pedagogico = 'nao_avaliado'
              AND criado_em < :data_corte
        """).bindparams(data_corte=DATA_CORTE_MIGRATION_0013)
    )