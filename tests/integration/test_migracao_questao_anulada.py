"""Migration 0026_questao_anulada (prompt 01, lote 2) — upgrade/downgrade.

Bancos temporários em tmp_path (AGENTS.md §4); nunca o banco real.
Cobre: questão legada (sem a coluna) preservada no upgrade com
`anulada=0`, gabarito intacto, downgrade remove só a coluna e
re-upgrade volta sem perder a linha.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    db_path = tmp_path / "migracao_anulada.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))

    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))

    def rodar(comando, *args):
        getattr(command, comando)(cfg, *args)

    yield rodar, db_path


def _conectar(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    return con


def _colunas(con: sqlite3.Connection, tabela: str) -> set[str]:
    return {r["name"] for r in con.execute(f"PRAGMA table_info({tabela})")}


def _inserir_legada(db_path: Path) -> None:
    con = _conectar(db_path)
    try:
        con.execute(
            "INSERT INTO question (banca, ano, orgao, cargo, disciplina, assunto,"
            " enunciado, gabarito, origem, questao_numero, criado_em, atualizado_em)"
            " VALUES ('Cebraspe', 2026, 'IBGE', 'Recenseador', 'Língua Portuguesa',"
            " 'Concordância', 'Questão legada?', 'B', 'importado', 1,"
            " '2026-12-13 00:00:00', '2026-12-13 00:00:00')"
        )
        con.commit()
    finally:
        con.close()


def test_upgrade_preserva_legada_como_nao_anulada(alembic_env):
    rodar, db_path = alembic_env
    rodar("upgrade", "0025_coordinator_pergunta_resp")
    _inserir_legada(db_path)

    rodar("upgrade", "head")

    con = _conectar(db_path)
    try:
        assert "anulada" in _colunas(con, "question")
        linha = con.execute("SELECT gabarito, anulada FROM question").fetchone()
        assert linha["gabarito"] == "B"  # gabarito legado não é tocado
        assert linha["anulada"] == 0
    finally:
        con.close()


def test_downgrade_remove_coluna_e_preserva_linha(alembic_env):
    rodar, db_path = alembic_env
    rodar("upgrade", "head")
    _inserir_legada(db_path)
    con = _conectar(db_path)
    con.execute("UPDATE question SET anulada = 1")
    con.commit()
    con.close()

    rodar("downgrade", "0025_coordinator_pergunta_resp")

    con = _conectar(db_path)
    try:
        assert "anulada" not in _colunas(con, "question")
        linha = con.execute("SELECT gabarito FROM question").fetchone()
        assert linha["gabarito"] == "B"
    finally:
        con.close()

    # re-upgrade: a linha volta como não-anulada (estado anterior era indistinguível)
    rodar("upgrade", "head")
    con = _conectar(db_path)
    try:
        linha = con.execute("SELECT anulada FROM question").fetchone()
        assert linha["anulada"] == 0
    finally:
        con.close()
