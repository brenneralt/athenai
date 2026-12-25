"""Testes da migration 0034 (diagnostic_item.attempt_id).

Banco temporário via ATHENAI_DB_PATH — nunca o banco real. Upgrade a
partir da 0033 preserva sessão/item/tentativa legados, cria coluna +
FK SET NULL + índice; downgrade remove só a coluna; re-upgrade recria.
"""

from pathlib import Path
import sqlite3

import pytest
from alembic import command
from alembic.config import Config

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    db_path = tmp_path / "migracao_diagnostic_attempt.db"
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
    rodar("upgrade", "0033_diagnostic_item_confianca")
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
        " VALUES (?, 'A', 1, 'avaliacao', 'diagnostico',"
        " '2026-01-02 00:00:00', '2026-01-02 00:00:00', '2026-01-02 00:00:00')",
        (qid,),
    )
    aid = _consultar(db_path, "SELECT id FROM attempt")[0][0]
    _executar(
        db_path,
        "INSERT INTO diagnostic_session (edital_chave, disciplinas,"
        " questoes_por_disciplina, estado, criado_em)"
        " VALUES ('ibge-teste', '[\"Matemática\"]', 5, 'concluido',"
        " '2026-01-02 00:00:00')",
    )
    sid = _consultar(db_path, "SELECT id FROM diagnostic_session")[0][0]
    _executar(
        db_path,
        "INSERT INTO diagnostic_item (sessao_id, question_id, disciplina,"
        " resposta, acerto, tempo_segundos, confianca, criado_em)"
        " VALUES (?, ?, 'Matemática', 'A', 1, 30, 'certeza',"
        " '2026-01-02 00:00:00')",
        (sid, qid),
    )
    return qid, aid, sid


class TestMigracaoDiagnosticAttempt:
    def test_upgrade_adiciona_coluna_fk_indice_preservando_legado(self, alembic_env):
        rodar, db_path = alembic_env
        qid, aid, sid = _semear(rodar, db_path)
        rodar("upgrade", "head")

        assert _consultar(db_path, "SELECT * FROM alembic_version") == [
            ("0034_diagnostic_item_attempt",)
        ]
        cols = {r[1]: r for r in _consultar(db_path, "PRAGMA table_info(diagnostic_item)")}
        assert "attempt_id" in cols
        assert cols["attempt_id"][3] == 0  # nullable
        indices = {r[1] for r in _consultar(db_path, "PRAGMA index_list(diagnostic_item)")}
        assert "ix_diagnostic_item_attempt_id" in indices
        fks = _consultar(db_path, "PRAGMA foreign_key_list(diagnostic_item)")
        assert any(
            fk[2] == "attempt" and fk[3] == "attempt_id" and fk[4] == "id"
            and fk[6] == "SET NULL"
            for fk in fks
        )
        # Legado preservado; vínculo nasce NULL (sem backfill).
        assert _consultar(
            db_path, "SELECT resposta, confianca, attempt_id FROM diagnostic_item"
        ) == [("A", "certeza", None)]
        assert _consultar(db_path, "SELECT count(*) FROM attempt")[0][0] == 1
        assert _consultar(db_path, "PRAGMA integrity_check")[0][0] == "ok"
        assert _consultar(db_path, "PRAGMA foreign_key_check") == []

    def test_fk_rejeita_attempt_inexistente(self, alembic_env):
        rodar, db_path = alembic_env
        _semear(rodar, db_path)
        rodar("upgrade", "head")

        con = sqlite3.connect(db_path)
        con.execute("PRAGMA foreign_keys=ON")
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("UPDATE diagnostic_item SET attempt_id = 999999")
        con.close()

    def test_downgrade_remove_coluna_e_reupgrade_recria(self, alembic_env):
        rodar, db_path = alembic_env
        _semear(rodar, db_path)
        rodar("upgrade", "head")
        rodar("downgrade", "0033_diagnostic_item_confianca")

        cols = {r[1] for r in _consultar(db_path, "PRAGMA table_info(diagnostic_item)")}
        assert "attempt_id" not in cols
        assert _consultar(db_path, "SELECT resposta FROM diagnostic_item") == [("A",)]
        assert _consultar(db_path, "PRAGMA integrity_check")[0][0] == "ok"

        rodar("upgrade", "head")
        cols = {r[1] for r in _consultar(db_path, "PRAGMA table_info(diagnostic_item)")}
        assert "attempt_id" in cols
