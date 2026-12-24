"""Migration 0033: confiança textual opcional no diagnóstico."""

from __future__ import annotations

import sqlite3

from alembic import command
from alembic.config import Config


def test_upgrade_head_adiciona_confianca_e_downgrade_remove(tmp_path, monkeypatch):
    db_path = tmp_path / "diagnostico_confianca.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))

    cfg = Config("alembic.ini")

    command.upgrade(cfg, "head")

    conn = sqlite3.connect(db_path)
    colunas_depois = {row[1] for row in conn.execute("PRAGMA table_info(diagnostic_item)")}
    assert "confianca" in colunas_depois
    conn.close()

    command.downgrade(cfg, "0032_attempt_tipo_transferencia")

    conn = sqlite3.connect(db_path)
    colunas_downgrade = {row[1] for row in conn.execute("PRAGMA table_info(diagnostic_item)")}
    assert "confianca" not in colunas_downgrade

    integridade = conn.execute("PRAGMA integrity_check").fetchone()[0]
    assert integridade == "ok"
    conn.close()
