"""Testes de migration ADR-015 Etapa 2: learning_journey + journey_id.

Banco temporário via `ATHENAI_DB_PATH` — nunca `storage/athenai.db`
(AGENTS.md §4).
"""

from datetime import datetime
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    db_path = tmp_path / "migracao_jornadas.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))

    def rodar(comando, *args):
        getattr(command, comando)(cfg, *args)

    yield rodar, db_path


def _consultar(db_path, sql, **params):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    try:
        return con.execute(sql, params).fetchall()
    finally:
        con.close()


def _semear_legado(rodar, db_path):
    """Cria dois planos legados em 0028, antes da 0029 existir.

    Edital/cargo via ORM (modelo igual ao schema em 0028); os planos em
    SQL cru porque `preparation_plan` em 0028 ainda não tem `journey_id`.
    """
    rodar("upgrade", "0028_add_document_disciplina_assunto")

    from athenai.contests.models import NoticeVersion, Position
    from athenai.core.database import make_engine, make_session_factory
    from athenai.questions.models import StudyBlock, StudySession
    from sqlalchemy import select

    engine = make_engine(db_path)
    fabrica = make_session_factory(engine)
    with fabrica() as db:
        edital = NoticeVersion(
            chave="mig-jornadas-teste",
            arquivo="edital.pdf",
            hash_sha256="cd" * 32,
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
        for estado in ("ativo", "arquivado"):
            db.execute(
                text(
                    "INSERT INTO preparation_plan "
                    "(position_id, estado, data_inicio, data_prova, "
                    " dias_restantes, horas_liquidas_total, horas_estudo_novo, "
                    " horas_revisao, horas_simulados, horas_folga, "
                    " deficit_horas, versao_parametros, "
                    " criado_em, atualizado_em) "
                    "VALUES (:p, :e, '2026-12-01', '2027-01-10', "
                    " 40, 120.0, 100.0, 15.0, 5.0, 0.0, 0, 'v1', "
                    " '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
                ),
                {"p": pos.id, "e": estado},
            )
        plano_id = db.execute(
            text("SELECT id FROM preparation_plan WHERE estado = 'ativo'")
        ).scalar_one()
        # histórico do ciclo: o batch_alter da 0029 recria preparation_plan
        # e, sem PRAGMA foreign_keys=OFF, o DROP apagaria estes filhos em
        # cascada (regressão coberta por este seed).
        db.add(
            StudyBlock(
                plano_id=plano_id,
                ordem=1,
                tipo="estudo",
                disciplina_nome="Língua Portuguesa",
                topico_texto="Concordância verbal",
                duracao_planejada_min=45,
                duracao_realizada_min=0,
                estado="em_andamento",
            )
        )
        db.flush()
        db.add(
            StudySession(
                block_id=db.scalars(select(StudyBlock.id)).first(),
                inicio=datetime(2026, 12, 1, 9, 0, 0),
                estado="em_andamento",
            )
        )
        db.commit()


def test_upgrade_0029_cria_jornada_e_liga_planos_legados(alembic_env):
    rodar, db_path = alembic_env
    _semear_legado(rodar, db_path)
    rodar("upgrade", "head")

    colunas = _consultar(db_path, "PRAGMA table_info(preparation_plan)")
    assert "journey_id" in [c["name"] for c in colunas]
    assert next(c for c in colunas if c["name"] == "journey_id")["notnull"] == 0

    fks = _consultar(
        db_path, "PRAGMA foreign_key_list(preparation_plan)"
    )
    nova = [f for f in fks if f["table"] == "learning_journey"]
    assert nova and nova[0]["on_delete"] == "SET NULL"

    # uma única jornada de concurso, âncora no cargo legado
    jornadas = _consultar(
        db_path, "SELECT tipo, nome, estado, position_id FROM learning_journey"
    )
    assert len(jornadas) == 1
    assert jornadas[0]["tipo"] == "concurso"
    assert jornadas[0]["nome"] == "Recenseador"
    assert jornadas[0]["estado"] == "ativa"

    # TODOS os planos apontam para a jornada backfilled
    ligados = _consultar(
        db_path,
        "SELECT COUNT(*) AS n, COUNT(DISTINCT journey_id) AS d "
        "FROM preparation_plan",
    )
    assert ligados[0]["n"] == 2 and ligados[0]["d"] == 1

    # índice novo
    idx = _consultar(
        db_path, "PRAGMA index_list(preparation_plan)"
    )
    assert any(i["name"] == "ix_preparation_plan_journey_id" for i in idx)

    # histórico do ciclo intacto (batch_alter sem PRAGMA apagaria em cascata)
    assert _consultar(db_path, "SELECT COUNT(*) FROM study_block")[0][0] == 1
    assert _consultar(db_path, "SELECT COUNT(*) FROM study_session")[0][0] == 1


def test_upgrade_0029_banco_vazio_sem_plano_sem_jornada(alembic_env):
    rodar, db_path = alembic_env
    rodar("upgrade", "head")
    assert _consultar(db_path, "SELECT COUNT(*) FROM learning_journey")[0][0] == 0


def test_downgrade_remove_somente_o_novo(alembic_env):
    rodar, db_path = alembic_env
    _semear_legado(rodar, db_path)
    rodar("upgrade", "head")
    rodar("downgrade", "0028_add_document_disciplina_assunto")

    colunas = _consultar(db_path, "PRAGMA table_info(preparation_plan)")
    assert "journey_id" not in [c["name"] for c in colunas]
    with pytest.raises(Exception):
        _consultar(db_path, "SELECT COUNT(*) FROM learning_journey")

    # legado intacto: os dois planos continuam lá
    planos = _consultar(db_path, "SELECT COUNT(*) FROM preparation_plan")
    assert planos[0][0] == 2
    # histórico do ciclo também (downgrade recria a tabela em batch)
    assert _consultar(db_path, "SELECT COUNT(*) FROM study_block")[0][0] == 1
    assert _consultar(db_path, "SELECT COUNT(*) FROM study_session")[0][0] == 1

    # re-upgrade é estável (ciclo upgrade→downgrade→upgrade)
    rodar("upgrade", "head")
    assert _consultar(
        db_path,
        "SELECT COUNT(*) FROM preparation_plan WHERE journey_id IS NOT NULL",
    )[0][0] == 2
