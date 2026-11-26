"""Integração: migração real do Alembic cria as tabelas e o backup ocorre antes.

Evidência exigida por GEMINI 13 e 16.3 — estes testes rodam de verdade
(`uv run pytest`), com banco em diretório temporário.
"""

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def ambiente(tmp_path, monkeypatch):
    """Config do Alembic apontando para um banco novo em diretório temporário."""
    db = tmp_path / "banco.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    return cfg, db


def test_upgrade_cria_tabelas_com_wal_e_fts5(ambiente):
    cfg, db = ambiente

    command.upgrade(cfg, "head")

    con = sqlite3.connect(str(db))
    try:
        tabelas = {
            linha[0]
            for linha in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert {"alembic_version", "audit_log", "llm_usage"} <= tabelas
        assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        # FTS5 disponível para a busca textual da seção 6.1
        con.execute("CREATE VIRTUAL TABLE busca USING fts5(texto)")
        # schema audit_log aceita uma linha real
        con.execute(
            "INSERT INTO audit_log (ator, acao, reversivel, data, criado_em, atualizado_em) "
            "VALUES ('sistema', 'upgrade', 1, '2026-11-25', '2026-11-25', '2026-11-25')"
        )
        assert con.execute("SELECT acao FROM audit_log").fetchone() == ("upgrade",)
    finally:
        con.close()


def test_backup_e_gerado_antes_da_migracao(ambiente):
    cfg, db = ambiente

    command.upgrade(cfg, "head")
    assert not list((db.parent / "backups").glob("athenai-*.db"))  # 1ª vez: sem banco prévio

    command.downgrade(cfg, "base")  # migração de escrita com banco já existente

    backups = list((db.parent / "backups").glob("athenai-*.db"))
    assert backups, "nenhum backup criado antes da migração"
    con = sqlite3.connect(str(backups[0]))
    try:
        # o backup anterior à migração ainda tinha as tabelas
        tabelas = {
            linha[0]
            for linha in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "audit_log" in tabelas
    finally:
        con.close()
