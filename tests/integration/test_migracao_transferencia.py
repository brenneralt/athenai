"""Testes da migration 0032 (attempt.tipo_transferencia, Fase 3.4).

Banco temporário via ATHENAI_DB_PATH — nunca o banco real. Upgrade
preserva tentativas (coluna nasce NULL), downgrade remove só a coluna,
re-upgrade recria.
"""

from pathlib import Path
import sqlite3

import pytest
from alembic import command
from alembic.config import Config

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    db_path = tmp_path / "migracao_transferencia.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))

    def rodar(comando, *args):
        getattr(command, comando)(cfg, *args)

    return rodar, db_path


def _consultar(db_path, sql, params=()):
    con = sqlite3.connect(db_path)
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _executar(db_path, sql, params=()):
    con = sqlite3.connect(db_path)
    try:
        con.execute(sql, params)
        con.commit()
    finally:
        con.close()


def _semear(rodar, db_path):
    rodar("upgrade", "0031_questao_academica")
    _executar(
        db_path,
        "INSERT INTO question (banca, ano, orgao, cargo, disciplina, assunto,"
        " enunciado, gabarito, anulada, origem, criado_em, atualizado_em)"
        " VALUES ('Cebraspe', 2026, 'IBGE', 'Recenseador', 'Matemática',"
        " 'Porcentagem', '10% de 100 = ?', 'A', 0, 'oficial',"
        " '2026-01-01 00:00:00', '2026-01-01 00:00:00')",
    )
    qid = _consultar(db_path, "SELECT id FROM question")[0][0]
    _executar(
        db_path,
        "INSERT INTO attempt (question_id, resposta, acerto, nivel_assistencia,"
        " tipo_sessao, data, criado_em, atualizado_em)"
        " VALUES (?, 'A', 1, 'independente', 'estudo',"
        " '2026-01-02 00:00:00', '2026-01-02 00:00:00', '2026-01-02 00:00:00')",
        (qid,),
    )
    return qid


class TestMigracaoTransferencia:
    def test_upgrade_adiciona_coluna_preservando_tentativas(self, alembic_env):
        rodar, db_path = alembic_env
        _semear(rodar, db_path)
        rodar("upgrade", "head")

        assert _consultar(db_path, "SELECT * FROM alembic_version") == [
            ("0033_diagnostic_item_confianca",)
        ]
        cols = {r[1]: r for r in _consultar(db_path, "PRAGMA table_info(attempt)")}
        assert "tipo_transferencia" in cols
        assert cols["tipo_transferencia"][3] == 0  # nullable
        assert _consultar(db_path, "SELECT tipo_transferencia FROM attempt") == [(None,)]

    def test_downgrade_remove_coluna_e_reupgrade_recria(self, alembic_env):
        rodar, db_path = alembic_env
        _semear(rodar, db_path)
        rodar("upgrade", "head")
        _executar(db_path, "UPDATE attempt SET tipo_transferencia = 1")

        rodar("downgrade", "0031_questao_academica")
        cols = {r[1] for r in _consultar(db_path, "PRAGMA table_info(attempt)")}
        assert "tipo_transferencia" not in cols
        assert _consultar(db_path, "SELECT count(*) FROM attempt")[0][0] == 1

        rodar("upgrade", "head")
        cols = {r[1] for r in _consultar(db_path, "PRAGMA table_info(attempt)")}
        assert "tipo_transferencia" in cols
