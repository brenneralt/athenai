"""Testes da migration 0031 (questão acadêmica sem banca/órgão/cargo).

Banco temporário via ATHENAI_DB_PATH — nunca `storage/athenai.db`.
Cobre upgrade com dados legados + tentativa vinculada (a recriação da
tabela não pode disparar cascades), inserção acadêmica com NULLs,
downgrade com backfill honesto e re-upgrade.
"""

from pathlib import Path
import sqlite3

import pytest
from alembic import command
from alembic.config import Config

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    db_path = tmp_path / "migracao_academica.db"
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


def _semear_legado(rodar, db_path):
    """Questão completa + tentativa vinculada, já na 0030."""
    rodar("upgrade", "0030_competencias")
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


class TestMigracaoQuestaoAcademica:
    def test_upgrade_preserva_legado_e_tentativa(self, alembic_env):
        rodar, db_path = alembic_env
        qid = _semear_legado(rodar, db_path)

        rodar("upgrade", "0031_questao_academica")

        assert _consultar(db_path, "SELECT * FROM alembic_version") == [
            ("0031_questao_academica",)
        ]
        linha = _consultar(
            db_path,
            "SELECT banca, ano, orgao, cargo FROM question WHERE id = ?",
            (qid,),
        )[0]
        assert linha == ("Cebraspe", 2026, "IBGE", "Recenseador")
        # a recriação da tabela question não apagou a tentativa (FK OFF)
        assert _consultar(db_path, "SELECT count(*) FROM attempt")[0][0] == 1

    def test_insert_academico_com_nulos_apos_upgrade(self, alembic_env):
        rodar, db_path = alembic_env
        _semear_legado(rodar, db_path)
        rodar("upgrade", "head")

        _executar(
            db_path,
            "INSERT INTO question (banca, ano, orgao, cargo, disciplina, assunto,"
            " enunciado, gabarito, anulada, origem, criado_em, atualizado_em)"
            " VALUES (NULL, NULL, NULL, NULL, 'Probabilidade', 'Teorema de Bayes',"
            " 'Se P(A)=0.5...', 'B', 0, 'academica',"
            " '2026-01-03 00:00:00', '2026-01-03 00:00:00')",
        )
        assert _consultar(
            db_path, "SELECT banca, origem FROM question WHERE assunto='Teorema de Bayes'"
        ) == [(None, "academica")]

    def test_downgrade_backfill_e_reupgrade(self, alembic_env):
        rodar, db_path = alembic_env
        qid = _semear_legado(rodar, db_path)
        rodar("upgrade", "head")
        _executar(
            db_path,
            "INSERT INTO question (banca, ano, orgao, cargo, disciplina, assunto,"
            " enunciado, gabarito, anulada, origem, criado_em, atualizado_em)"
            " VALUES (NULL, NULL, NULL, NULL, 'Probabilidade', 'Bayes',"
            " 'Q?', 'B', 0, 'academica', '2026-01-03 00:00:00', '2026-01-03 00:00:00')",
        )

        rodar("downgrade", "0030_competencias")

        assert _consultar(db_path, "SELECT * FROM alembic_version") == [
            ("0030_competencias",)
        ]
        # legado intacto; acadêmica com backfill ''/0 (nunca apagada)
        assert _consultar(
            db_path, "SELECT banca FROM question WHERE id = ?", (qid,)
        ) == [("Cebraspe",)]
        assert _consultar(
            db_path, "SELECT banca, ano FROM question WHERE assunto='Bayes'"
        ) == [("", 0)]
        assert _consultar(db_path, "SELECT count(*) FROM attempt")[0][0] == 1

        rodar("upgrade", "head")
        assert _consultar(db_path, "SELECT count(*) FROM question")[0][0] == 2
