"""Migration 0027_attempt_study_session (prompt 02, lote 2) — upgrade/downgrade.

Bancos temporários em tmp_path (AGENTS.md §4); nunca o banco real.
Cobre: banco legado em 0026 ganha `attempt.study_session_id` com FK
`SET NULL`, tentativas antigas ficam NULL, insert com vínculo respeita a
FK, downgrade remove só a coluna sem perder dados e re-upgrade volta.

O head da cadeia foi auditado antes de criar a migration: 0026.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    db_path = tmp_path / "migracao_vinculo.db"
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


def _semear_legado(rodar, db_path: Path) -> None:
    """Banco em 0026 com bloco, sessão e duas tentativas sem vínculo.

    Tabelas legadas são semeadas via ORM (defaults do modelo valem; a
    coluna study_session_id ainda não existe em 0026, então as tentativas
    são gravadas em SQL cru sem ela).
    """
    rodar("upgrade", "0026_questao_anulada")

    from athenai.core.database import make_engine, make_session_factory
    from athenai.contests.models import (
        Discipline,
        NoticeVersion,
        Position,
        Topic,
    )
    from athenai.questions.models import (
        Question,
        StudyBlock,
        StudySession,
    )

    engine = make_engine(db_path)
    # sem create_all: o schema legado vem das próprias migrations até 0026
    # (create_all hoje incluiria learning_journey, da 0029, e anteciparia
    # a tabela antes do upgrade).
    fabrica = make_session_factory(engine)
    try:
        with fabrica() as db:
            edital = NoticeVersion(
                chave="mig-teste",
                arquivo="edital.pdf",
                hash_sha256="ab" * 32,
                versao=1,
                texto_por_pagina=[],
                extracao_estado="conferido",
                extracao={},
                identificacao="IBGE — Teste",
            )
            db.add(edital)
            db.flush()
            pos = Position(
                notice_version_id=edital.id,
                nome="Recenseador",
                origem="declarado e conferido",
                estado_revisao="confirmado",
            )
            db.add(pos)
            db.flush()
            # plano em SQL cru: em 0026 `preparation_plan` ainda não tem
            # `journey_id` (coluna nova da 0029) e o ORM o incluiria no INSERT.
            db.execute(
                text(
                    "INSERT INTO preparation_plan "
                    "(position_id, estado, data_inicio, data_prova, "
                    " dias_restantes, horas_liquidas_total, horas_estudo_novo, "
                    " horas_revisao, horas_simulados, horas_folga, "
                    " deficit_horas, versao_parametros, "
                    " criado_em, atualizado_em) "
                    "VALUES (:p, 'ativo', '2026-01-01', '2026-03-01', "
                    " 60, 120.0, 100.0, 15.0, 5.0, 0.0, 0, 'v1', "
                    " '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                ),
                {"p": pos.id},
            )
            plano_id = db.execute(
                text("SELECT last_insert_rowid()")
            ).scalar_one()
            bloco = StudyBlock(
                plano_id=plano_id,
                ordem=1,
                tipo="estudo",
                disciplina_nome="Língua Portuguesa",
                topico_texto="Concordância verbal",
                duracao_planejada_min=45,
                duracao_realizada_min=0,
                estado="em_andamento",
            )
            db.add(bloco)
            db.flush()
            db.add(
                StudySession(
                    block_id=bloco.id,
                    inicio=datetime(2026, 1, 1, 9, 0, 0),
                    estado="em_andamento",
                )
            )
            db.flush()
            ids_questoes = []
            for resposta in ("B", "A"):
                q = Question(
                    banca="Cebraspe",
                    ano=2026,
                    orgao="IBGE",
                    cargo="Recenseador",
                    disciplina="Língua Portuguesa",
                    assunto="Concordância verbal",
                    enunciado=f"Questão {resposta}?",
                    gabarito="B",
                    origem="importado",
                )
                db.add(q)
                db.flush()
                ids_questoes.append(q.id)
            # tentativas em SQL cru: a coluna study_session_id ainda não
            # existe em 0026 (o ORM a conhece, o banco não)
            db.commit()
    finally:
        engine.dispose()

    con = _conectar(db_path)
    try:
        for question_id, resposta in zip(ids_questoes, ("B", "A")):
            con.execute(
                "INSERT INTO attempt (question_id, resposta, acerto, "
                "nivel_assistencia, tipo_sessao, data, criado_em, "
                "atualizado_em) VALUES (?,?,?,?,?,?,?,?)",
                (question_id, resposta, resposta == "B", "independente",
                 "estudo", "2026-01-01 10:00:00", "2026-01-01 10:00:00",
                 "2026-01-01 10:00:00"),
            )
        con.commit()
    finally:
        con.close()


def test_upgrade_0027_adiciona_coluna_e_preserva_legado(alembic_env):
    rodar, db_path = alembic_env
    _semear_legado(rodar, db_path)

    rodar("upgrade", "head")

    con = _conectar(db_path)
    try:
        cols = {
            r["name"]: dict(r)
            for r in con.execute("PRAGMA table_info(attempt)")
        }
        assert "study_session_id" in cols
        assert cols["study_session_id"]["notnull"] == 0  # nullable
        # FK nova → study_session com SET NULL
        fks = list(con.execute("PRAGMA foreign_key_list(attempt)"))
        nova = [f for f in fks if f["table"] == "study_session"]
        assert nova and nova[0]["on_delete"] == "SET NULL"
        # legadas preservadas (question_id CASCADE continua lá)
        antigas = [f for f in fks if f["table"] == "question"]
        assert antigas and antigas[0]["on_delete"] == "CASCADE"
        # tentativas antigas continuam sem vínculo (nunca inferido)
        linhas = list(con.execute("SELECT study_session_id FROM attempt"))
        assert len(linhas) == 2
        assert all(r["study_session_id"] is None for r in linhas)
        # índice novo existe
        idx = [
            r["name"]
            for r in con.execute("PRAGMA index_list(attempt)")
        ]
        assert "ix_attempt_study_session_id" in idx
        # tentativa nova com vínculo respeita a FK
        question_id = con.execute(
            "SELECT id FROM question ORDER BY id LIMIT 1"
        ).fetchone()[0]
        session_id = con.execute(
            "SELECT id FROM study_session ORDER BY id LIMIT 1"
        ).fetchone()[0]
        con.execute(
            "INSERT INTO attempt (question_id, resposta, acerto, "
            "nivel_assistencia, tipo_sessao, study_session_id, data, "
            "criado_em, atualizado_em) VALUES (?,?,?,?,?,?,?,?,?)",
            (question_id, "B", 1, "independente", "estudo", session_id,
             "2026-01-01 11:00:00", "2026-01-01 11:00:00",
             "2026-01-01 11:00:00"),
        )
        con.commit()
    finally:
        con.close()


def test_downgrade_remove_somente_a_coluna(alembic_env):
    rodar, db_path = alembic_env
    _semear_legado(rodar, db_path)
    rodar("upgrade", "head")

    rodar("downgrade", "0026_questao_anulada")

    con = _conectar(db_path)
    try:
        cols = {
            r["name"] for r in con.execute("PRAGMA table_info(attempt)")
        }
        assert "study_session_id" not in cols
        # dados legados intactos
        assert con.execute("SELECT COUNT(*) FROM attempt").fetchone()[0] == 2
        # FK legada preservada
        fks = [f["table"] for f in con.execute("PRAGMA foreign_key_list(attempt)")]
        assert "question" in fks
        # re-upgrade volta sem perder a linha
        rodar("upgrade", "head")
        cols2 = {
            r["name"] for r in con.execute("PRAGMA table_info(attempt)")
        }
        assert "study_session_id" in cols2
        assert con.execute("SELECT COUNT(*) FROM attempt").fetchone()[0] == 2
    finally:
        con.close()
