"""Testes de migration 0030 revisada: 11 tabelas da memória de aprendizagem.

Banco temporário via `ATHENAI_DB_PATH` — nunca `storage/athenai.db`
(AGENTS.md §4). Conexões cruas ligam `PRAGMA foreign_keys=ON` para que as
FKs sejam exercitadas de verdade.
"""

from pathlib import Path
import sqlite3

import pytest
from alembic import command
from alembic.config import Config

RAIZ = Path(__file__).resolve().parents[2]

TABELAS_NOVAS = (
    "concept",
    "competency",
    "competency_concept",
    "competency_prerequisite",
    "journey_competency",
    "question_version",
    "learning_intervention",
    "evidence_classification",
    "competency_assessment_snapshot",
    "competency_assessment_result",
    "competency_assessment_input",
)


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    db_path = tmp_path / "migracao_competencias.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))

    def rodar(comando, *args):
        getattr(command, comando)(cfg, *args)

    yield rodar, db_path


def _conectar(db_path):
    con = sqlite3.connect(db_path)
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _consultar(db_path, sql, **params):
    con = _conectar(db_path)
    con.row_factory = sqlite3.Row
    try:
        if params:
            return con.execute(sql, params).fetchall()
        return con.execute(sql).fetchall()
    finally:
        con.close()


def _inserir_competency(con, nome="test"):
    now = "2026-01-01 12:00:00"
    con.execute(
        "INSERT INTO competency (nome, descricao, origem, estado, criado_em, atualizado_em) "
        "VALUES (?, 'test', 'validada', 'ativa', ?, ?)",
        (nome, now, now),
    )
    return con.execute("SELECT last_insert_rowid()").fetchone()[0]


class TestMigracaoCompetencias:
    def test_upgrade_cria_todas_tabelas(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        for tabela in TABELAS_NOVAS:
            rows = _consultar(
                db_path,
                "SELECT name FROM sqlite_master WHERE type='table' AND name=:name",
                name=tabela,
            )
            assert rows, f"tabela {tabela} não criada"

    def test_colunas_principais(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        esperadas_por_tabela = {
            "evidence_classification": {
                "id",
                "attempt_id",
                "competency_id",
                "direcao",
                "origem_classificacao",
                "justificativa",
                "confianca",
                "aplica_de",
                "aplica_ate",
                "registrado_em",
                "substituido_em",
                "superseded_by_id",
            },
            "learning_intervention": {
                "id",
                "tipo",
                "origem",
                "descricao",
                "ocorrido_em",
                "concluido_em",
                "session_id",
                "target_attempt_id",
                "target_question_id",
                "competency_id",
                "registrado_em",
            },
            "question_version": {
                "id",
                "question_id",
                "versao",
                "enunciado",
                "alternativas",
                "gabarito",
                "origem",
                "motivo",
                "registrado_em",
            },
            "competency_assessment_snapshot": {
                "id",
                "competency_id",
                "versao_regra",
                "contexto",
                "parametros",
                "calculado_em",
            },
            "competency_assessment_result": {
                "id",
                "snapshot_id",
                "competency_id",
                "dimensao",
                "valor",
                "interpretacao",
                "amostra",
                "limitacoes",
            },
            "competency_assessment_input": {
                "id",
                "result_id",
                "attempt_id",
                "classification_id",
                "question_id",
                "question_version_id",
                "uso",
                "papel",
                "gabarito_utilizado",
                "motivo_exclusao",
                "dados_snapshot",
            },
        }
        for tabela, esperadas in esperadas_por_tabela.items():
            cols = {r["name"] for r in _consultar(db_path, f"PRAGMA table_info({tabela})")}
            assert esperadas.issubset(cols), f"{tabela}: faltam {esperadas - cols}"

    def test_direcao_invalida_rejeitada_pelo_banco(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        with pytest.raises(sqlite3.IntegrityError):
            con = _conectar(db_path)
            try:
                cid = _inserir_competency(con)
                now = "2026-01-01 12:00:00"
                con.execute("PRAGMA foreign_keys=OFF")  # attempt não importa aqui
                con.execute(
                    "INSERT INTO evidence_classification "
                    "(attempt_id, competency_id, direcao, registrado_em) "
                    "VALUES (1, ?, 'talvez', ?)",
                    (cid, now),
                )
            finally:
                con.close()

    def test_valor_fora_da_faixa_rejeitado(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        with pytest.raises(sqlite3.IntegrityError):
            con = _conectar(db_path)
            try:
                cid = _inserir_competency(con)
                now = "2026-01-01 12:00:00"
                con.execute(
                    "INSERT INTO competency_assessment_snapshot "
                    "(competency_id, contexto, parametros, calculado_em, criado_em) "
                    "VALUES (?, '{}', '{}', ?, ?)",
                    (cid, now, now),
                )
                sid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
                con.execute(
                    "INSERT INTO competency_assessment_result "
                    "(snapshot_id, competency_id, dimensao, valor, criado_em) "
                    "VALUES (?, ?, 'desempenho', 1.5, ?)",
                    (sid, cid, now),
                )
            finally:
                con.close()

    def test_resultado_unico_por_snapshot_e_dimensao(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        with pytest.raises(sqlite3.IntegrityError):
            con = _conectar(db_path)
            try:
                cid = _inserir_competency(con)
                now = "2026-01-01 12:00:00"
                con.execute(
                    "INSERT INTO competency_assessment_snapshot "
                    "(competency_id, contexto, parametros, calculado_em, criado_em) "
                    "VALUES (?, '{}', '{}', ?, ?)",
                    (cid, now, now),
                )
                sid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
                for _ in range(2):
                    con.execute(
                        "INSERT INTO competency_assessment_result "
                        "(snapshot_id, competency_id, dimensao, valor, criado_em) "
                        "VALUES (?, ?, 'desempenho', 0.5, ?)",
                        (sid, cid, now),
                    )
            finally:
                con.close()

    def test_exclusao_sem_motivo_rejeitada(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        with pytest.raises(sqlite3.IntegrityError):
            con = _conectar(db_path)
            try:
                cid = _inserir_competency(con)
                now = "2026-01-01 12:00:00"
                con.execute(
                    "INSERT INTO competency_assessment_snapshot "
                    "(competency_id, contexto, parametros, calculado_em, criado_em) "
                    "VALUES (?, '{}', '{}', ?, ?)",
                    (cid, now, now),
                )
                sid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
                con.execute(
                    "INSERT INTO competency_assessment_result "
                    "(snapshot_id, competency_id, dimensao, valor, criado_em) "
                    "VALUES (?, ?, 'desempenho', 0.5, ?)",
                    (sid, cid, now),
                )
                rid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
                con.execute(
                    "INSERT INTO competency_assessment_input "
                    "(result_id, uso, criado_em) VALUES (?, 'excluido', ?)",
                    (rid, now),
                )
            finally:
                con.close()

    def test_no_self_prerequisite(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        with pytest.raises(sqlite3.IntegrityError):
            con = _conectar(db_path)
            try:
                cid = _inserir_competency(con)
                con.execute(
                    "INSERT INTO competency_prerequisite "
                    "(competency_id, prerequisite_id, tipo, origem, estado, criado_em) "
                    "VALUES (?, ?, 'total', 'proposta_llm', 'proposta', '2026-01-01')",
                    (cid, cid),
                )
            finally:
                con.close()

    def test_downgrade_remove_tabelas(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        rodar("downgrade", "base")
        for tabela in TABELAS_NOVAS:
            rows = _consultar(
                db_path,
                "SELECT name FROM sqlite_master WHERE type='table' AND name=:name",
                name=tabela,
            )
            assert not rows, f"tabela {tabela} não removida no downgrade"

    def test_upgrade_downgrade_reupgrade(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        rodar("downgrade", "base")
        rodar("upgrade", "head")
        for tabela in TABELAS_NOVAS:
            rows = _consultar(
                db_path,
                "SELECT name FROM sqlite_master WHERE type='table' AND name=:name",
                name=tabela,
            )
            assert rows, f"tabela {tabela} não recriada no re-upgrade"

    def test_dados_legados_preservados_por_passo(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        con = _conectar(db_path)
        now = "2026-01-01 12:00:00"
        con.execute(
            "INSERT INTO question (banca, ano, orgao, cargo, "
            "disciplina, assunto, enunciado, gabarito, origem, "
            "criado_em, atualizado_em) "
            "VALUES ('cesgranrio', 2026, 'IBGE', 'Recenseador', "
            "'Matemática', 'Frações', 'enunciado', 'A', 'oficial', "
            "?, ?)",
            (now, now),
        )
        qid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
        con.execute(
            "INSERT INTO attempt (question_id, resposta, acerto, "
            "nivel_assistencia, tipo_sessao, data, criado_em, "
            "atualizado_em) "
            "VALUES (?, 'A', 1, 'independente', 'estudo', "
            "?, ?, ?)",
            (qid, now, now, now),
        )
        con.commit()
        con.close()

        # Só 0030 → 0029: legados intactos (base desfaria a própria tabela).
        rodar("downgrade", "0029_jornadas")
        rodar("upgrade", "head")

        rows = _consultar(
            db_path,
            "SELECT resposta, acerto FROM attempt WHERE question_id=:qid",
            qid=qid,
        )
        assert len(rows) == 1
        assert rows[0]["resposta"] == "A"
        assert rows[0]["acerto"] == 1
