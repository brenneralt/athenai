"""Testes das migrations do Lote A (0015–0017) em banco temporário.

Regras respeitadas:
- NUNCA toca no banco real: cada teste aponta `ATHENAI_DB_PATH` para um
  arquivo novo em `tmp_path`;
- valida upgrade, downgrade e re-upgrade (o ciclo completo é reversível);
- valida as garantias de integridade declaradas nas migrations
  (CHECKs, unicidade, singleton) — elas valem no SQLite do banco real,
  então precisam estar corretas desde já;
- compara o schema gerado pelo Alembic com o do `Base.metadata.create_all`
  para garantir que testes e produção usem a MESMA estrutura.
"""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

import pytest
from alembic import command as alembic_command
from alembic import config as alembic_config

REPO = Path(__file__).resolve().parents[2]
TABELAS_LOTE_A = ("topic_pre_requisito", "vault_sync_outbox", "vault_config")
REVISAO_0014 = "0014etapa2_estado_nao_avaliado"


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    """Prepara um banco novo em tmp_path e devolve um runner do Alembic."""
    db_path = tmp_path / "migracoes.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))

    cfg = alembic_config.Config(str(REPO / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO / "migrations"))

    def rodar(comando, *args):
        getattr(alembic_command, comando)(cfg, *args)

    yield rodar, db_path


def _conectar(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _tabelas(db_path: Path) -> set[str]:
    with _conectar(db_path) as conn:
        return {
            linha[0]
            for linha in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }


def _semear_topicos(conn: sqlite3.Connection, *ids: int) -> None:
    """Cria a cadeia notice_version → position → discipline → topic.

    As FKs estão ligadas (`PRAGMA foreign_keys = ON`), então os pais têm de
    existir — é exatamente o que acontece no banco real. Uso nos testes de
    CHECK de `topic_pre_requisito`.
    """
    conn.execute(
        "INSERT INTO notice_version (chave, arquivo, hash_sha256, versao,"
        " texto_por_pagina, extracao_estado, escaneado, criado_em, atualizado_em)"
        " VALUES ('edital-teste', 'edital.pdf', 'hash-teste', 1, '[]',"
        " 'conferido', 0, '2026-01-01', '2026-01-01')"
    )
    edital_id = conn.execute(
        "SELECT id FROM notice_version WHERE chave = 'edital-teste'"
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO position (notice_version_id, nome, origem, estado_revisao,"
        " criado_em, atualizado_em)"
        " VALUES (?, 'Recenseador', 'declarado', 'conferido',"
        " '2026-01-01', '2026-01-01')",
        (edital_id,),
    )
    pos_id = conn.execute(
        "SELECT id FROM position WHERE notice_version_id = ?", (edital_id,)
    ).fetchone()[0]
    conn.execute(
        "INSERT INTO discipline (position_id, nome, criado_em, atualizado_em)"
        " VALUES (?, 'Português', '2026-01-01', '2026-01-01')",
        (pos_id,),
    )
    disc_id = conn.execute(
        "SELECT id FROM discipline WHERE position_id = ?", (pos_id,)
    ).fetchone()[0]
    for topico_id in ids:
        conn.execute(
            "INSERT INTO topic (id, discipline_id, texto, estado_pedagogico,"
            " criado_em, atualizado_em)"
            " VALUES (?, ?, ?, 'novo', '2026-01-01', '2026-01-01')",
            (topico_id, disc_id, f"Tópico {topico_id}"),
        )


class TestUpgrade:
    def test_upgrade_head_cria_as_tabelas_do_lote_a(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        tabelas = _tabelas(db_path)
        for tabela in TABELAS_LOTE_A:
            assert tabela in tabelas, f"migration não criou {tabela}"

    def test_linha_padrao_de_vault_config_ja_existe(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            linhas = conn.execute(
                "SELECT id, vault_path, auto_sync, sync_interval_minutes FROM vault_config"
            ).fetchall()
        assert linhas == [(1, None, 0, 60)]


class TestGarantiasDeIntegridade:
    def test_topic_pre_requisito_aceita_evidencia_valida(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            # tópicos fictícios só para satisfazer as FKs
            _semear_topicos(conn, 1, 2)
            conn.execute(
                "INSERT INTO topic_pre_requisito"
                " (topico_id, pre_requisito_id, confianca, estado, origem,"
                " evidencia, criado_em, atualizado_em)"
                " VALUES (2, 1, 0.9, 'confirmado', 'edital', 'item 4.1',"
                " '2026-01-01', '2026-01-01')"
            )
            total = conn.execute(
                "SELECT COUNT(*) FROM topic_pre_requisito"
            ).fetchone()[0]
        assert total == 1

    def test_topic_pre_requisito_rejeita_autorreferencia(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            _semear_topicos(conn, 1)
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO topic_pre_requisito"
                    " (topico_id, pre_requisito_id, confianca, estado, origem,"
                    " criado_em, atualizado_em)"
                    " VALUES (1, 1, 0.9, 'confirmado', 'edital',"
                    " '2026-01-01', '2026-01-01')"
                )

    @pytest.mark.parametrize("confianca", [-0.1, 1.5])
    def test_topic_pre_requisito_rejeita_confianca_fora_do_intervalo(
        self, alembic_env, confianca
    ):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            _semear_topicos(conn, 1, 2)
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO topic_pre_requisito"
                    " (topico_id, pre_requisito_id, confianca, estado, origem,"
                    " criado_em, atualizado_em)"
                    " VALUES (2, 1, ?, 'confirmado', 'edital',"
                    " '2026-01-01', '2026-01-01')",
                    (confianca,),
                )

    @pytest.mark.parametrize(
        "coluna, valor",
        [("estado", "chutado"), ("origem", "telepatia")],
    )
    def test_topic_pre_requisito_rejeita_dominio_invalido(
        self, alembic_env, coluna, valor
    ):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            _semear_topicos(conn, 1, 2)
            # monta a lista de colunas fixas e a de valores conforme o alvo
            if coluna == "estado":
                sql = (
                    "INSERT INTO topic_pre_requisito"
                    " (topico_id, pre_requisito_id, confianca, estado, origem,"
                    " criado_em, atualizado_em)"
                    " VALUES (2, 1, 0.9, ?, 'edital', '2026-01-01', '2026-01-01')"
                )
            else:
                sql = (
                    "INSERT INTO topic_pre_requisito"
                    " (topico_id, pre_requisito_id, confianca, estado, origem,"
                    " criado_em, atualizado_em)"
                    " VALUES (2, 1, 0.9, 'confirmado', ?, '2026-01-01', '2026-01-01')"
                )
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(sql, (valor,))

    def test_vault_config_e_singleton(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO vault_config (id, vault_path, auto_sync,"
                    " sync_interval_minutes, atualizado_em)"
                    " VALUES (2, '/outro', 0, 60, '2026-01-01')"
                )

    def test_vault_config_rejeita_intervalo_nao_positivo(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "UPDATE vault_config SET sync_interval_minutes = 0 WHERE id = 1"
                )

    @pytest.mark.parametrize(
        "status", ["pending", "processing", "done", "failed"]
    )
    def test_vault_sync_outbox_aceita_status_validos(self, alembic_env, status):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            conn.execute(
                "INSERT INTO vault_sync_outbox"
                " (entity_type, entity_id, operation, payload, idempotency_key,"
                " status, attempts, created_at)"
                " VALUES ('questao', 1, 'upsert', '{}', ?, ?, 0, '2026-01-01')",
                (f"chave-{status}", status),
            )
        # sem erro de CHECK

    def test_vault_sync_outbox_rejeita_status_invalido(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO vault_sync_outbox"
                    " (entity_type, entity_id, operation, payload,"
                    " idempotency_key, status, attempts, created_at)"
                    " VALUES ('questao', 1, 'upsert', '{}', 'k1',"
                    " 'qualquer', 0, '2026-01-01')"
                )

    def test_vault_sync_outbox_rejeita_operacao_invalida(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO vault_sync_outbox"
                    " (entity_type, entity_id, operation, payload,"
                    " idempotency_key, status, attempts, created_at)"
                    " VALUES ('questao', 1, 'update', '{}', 'k2',"
                    " 'pending', 0, '2026-01-01')"
                )

    def test_vault_sync_outbox_rejeita_tentativas_negativas(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO vault_sync_outbox"
                    " (entity_type, entity_id, operation, payload,"
                    " idempotency_key, status, attempts, created_at)"
                    " VALUES ('questao', 1, 'upsert', '{}', 'k3',"
                    " 'pending', -1, '2026-01-01')"
                )

    def test_vault_sync_outbox_chave_de_idempotencia_e_unica(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        with _conectar(db_path) as conn:
            insert = (
                "INSERT INTO vault_sync_outbox"
                " (entity_type, entity_id, operation, payload, idempotency_key,"
                " status, attempts, created_at)"
                " VALUES ('questao', 1, 'upsert', '{}', 'mesma-chave',"
                " 'pending', 0, '2026-01-01')"
            )
            conn.execute(insert)
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(insert)


class TestDowngrade:
    def test_downgrade_para_0014_remove_as_tabelas(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        assert all(t in _tabelas(db_path) for t in TABELAS_LOTE_A)

        rodar("downgrade", REVISAO_0014)
        tabelas = _tabelas(db_path)
        for tabela in TABELAS_LOTE_A:
            assert tabela not in tabelas, f"downgrade não removeu {tabela}"

    def test_ciclo_completo_upgrade_downgrade_upgrade(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        rodar("downgrade", REVISAO_0014)
        rodar("upgrade", "head")

        tabelas = _tabelas(db_path)
        for tabela in TABELAS_LOTE_A:
            assert tabela in tabelas


class TestParidadeDeSchema:
    """Alembic (produção) e `create_all` (testes) precisam gerar o MESMO schema.

    Sem isso, um teste verde não prova nada sobre o banco real.
    """

    @staticmethod
    def _ddl(db_path: Path, tabela: str) -> str:
        with _conectar(db_path) as conn:
            linha = conn.execute(
                "SELECT sql FROM sqlite_master WHERE name = ?", (tabela,)
            ).fetchone()
        return re.sub(r"\s+", " ", linha[0]).strip().lower() if linha else ""

    @staticmethod
    def _sem_defaults(sql: str) -> str:
        """Remove cláusulas DEFAULT (o modelo define default em Python)."""
        return re.sub(r"\s+default\s+[^,\s)]+", "", sql)

    def test_tabelas_do_lote_a_sao_identicas(self, alembic_env, tmp_path):
        import athenai.contests.models  # noqa: F401
        import athenai.core.models  # noqa: F401
        import athenai.interview.models  # noqa: F401
        import athenai.knowledge.models  # noqa: F401
        import athenai.profile.models  # noqa: F401
        import athenai.questions.models  # noqa: F401
        from athenai.core.database import Base, make_engine

        rodar, db_alembic = alembic_env
        rodar("upgrade", "head")

        db_create_all = tmp_path / "create_all.db"
        engine = make_engine(db_create_all)
        Base.metadata.create_all(engine)
        engine.dispose()

        for tabela in TABELAS_LOTE_A:
            # Diferem em `server_default` (o modelo usa default em Python, que o
            # Alembic materializa como DEFAULT) e no nome da PK; strip apenas do
            # DEFAULT — o restante (colunas, NOT NULL, PK, CHECKs, FKs) tem de
            # ser idêntico.
            ddl_alembic = self._ddl(db_alembic, tabela)
            ddl_create = self._ddl(db_create_all, tabela)
            ddl_alembic = self._sem_defaults(ddl_alembic)
            ddl_create = self._sem_defaults(ddl_create)
            assert ddl_alembic == ddl_create, (
                f"schema divergente para {tabela}:\n"
                f"  alembic: {ddl_alembic}\n"
                f"  create_all: {ddl_create}"
            )

    def test_indices_do_lote_a_sao_identicos(self, alembic_env, tmp_path):
        import athenai.contests.models  # noqa: F401
        import athenai.core.models  # noqa: F401
        import athenai.interview.models  # noqa: F401
        import athenai.knowledge.models  # noqa: F401
        import athenai.profile.models  # noqa: F401
        import athenai.questions.models  # noqa: F401
        from athenai.core.database import Base, make_engine

        rodar, db_alembic = alembic_env
        rodar("upgrade", "head")

        db_create_all = tmp_path / "create_all.db"
        engine = make_engine(db_create_all)
        Base.metadata.create_all(engine)
        engine.dispose()

        def indices(db_path: Path, tabela: str) -> list[str]:
            with _conectar(db_path) as conn:
                return sorted(
                    linha[0]
                    for linha in conn.execute(
                        "SELECT name FROM sqlite_master"
                        " WHERE type = 'index' AND tbl_name = ?",
                        (tabela,),
                    )
                )

        for tabela in TABELAS_LOTE_A:
            assert indices(db_alembic, tabela) == indices(db_create_all, tabela), (
                f"índices divergentes para {tabela}:\n"
                f"  alembic: {indices(db_alembic, tabela)}\n"
                f"  create_all: {indices(db_create_all, tabela)}"
            )
