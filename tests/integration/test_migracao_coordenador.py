"""Migration 0023_coordinator (ADR-011 §4.1) — cenário §10.17.

Testes de migration usam bancos temporários em tmp_path (AGENTS.md §4);
nunca `storage/athenai.db`. Cobrem upgrade, downgrade, re-upgrade e a
preservação da cadeia Alembic existente.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    """Banco novo em tmp_path + runner do Alembic (padrão do repositório)."""
    db_path = tmp_path / "migracao.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))

    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))

    def rodar(comando, *args):
        getattr(command, comando)(cfg, *args)

    yield rodar, db_path


def _tabelas(db_path: Path) -> set[str]:
    con = sqlite3.connect(db_path)
    try:
        linhas = con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    finally:
        con.close()
    return {linha[0] for linha in linhas}


def test_cadeia_atual_e_0032():
    """A cadeia real termina em 0033 (confiança do diagnóstico) sobre a 0032
    (transferência, Fase 3.4), a 0031 (questão acadêmica, ADR-014), a 0030
    (competências), a 0029 (jornadas, ADR-015) e a 0028 (tags de matéria)."""
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_current_head() == "0034_diagnostic_item_attempt"
    tentativa = script.get_revision("0034_diagnostic_item_attempt")
    assert tentativa.down_revision == "0033_diagnostic_item_confianca"
    confianca = script.get_revision("0033_diagnostic_item_confianca")
    assert confianca.down_revision == "0032_attempt_tipo_transferencia"
    revisao = script.get_revision("0032_attempt_tipo_transferencia")
    assert revisao.down_revision == "0031_questao_academica"
    academica = script.get_revision("0031_questao_academica")
    assert academica.down_revision == "0030_competencias"
    competencias = script.get_revision("0030_competencias")
    assert competencias.down_revision == "0029_jornadas"
    jornadas = script.get_revision("0029_jornadas")
    assert jornadas.down_revision == "0028_add_document_disciplina_assunto"
    anterior = script.get_revision("0028_add_document_disciplina_assunto")
    assert anterior.down_revision == "0027_attempt_study_session"


def test_upgrade_cria_tabelas_do_coordenador(alembic_env):
    rodar, db_path = alembic_env
    rodar("upgrade", "head")

    tabelas = _tabelas(db_path)
    assert {"coordinator_run", "coordinator_proposal",
            "coordinator_config"} <= tabelas
    # tabelas pré-existentes continuam presentes (nada foi removido)
    assert "question" in tabelas
    assert "study_block" in tabelas


def test_downgrade_remove_somente_as_novas_e_recria(alembic_env):
    rodar, db_path = alembic_env
    rodar("upgrade", "head")
    rodar("downgrade", "-1")              # 0034 → 0033: vínculo diagnóstico→tentativa some
    assert "attempt_id" not in _cols(db_path, "diagnostic_item")
    rodar("downgrade", "-1")              # 0033 → 0032: confiança do diagnóstico some
    assert "confianca" not in _cols(db_path, "diagnostic_item")
    assert "competency" in _tabelas(db_path)
    rodar("downgrade", "-1")              # 0032 → 0031: coluna de transferência some
    assert "competency" in _tabelas(db_path)
    rodar("downgrade", "-1")              # 0031 → 0030: NOT NULL volta; competências seguem
    assert "competency" in _tabelas(db_path)
    rodar("downgrade", "-1")              # 0030 → 0029: tabelas de competências somem
    assert "competency" not in _tabelas(db_path)
    rodar("downgrade", "-1")              # 0029 → 0028: jornadas somem
    assert "learning_journey" not in _tabelas(db_path)
    rodar("downgrade", "-1")              # 0028 → 0027: só as tags ADR-014 somem
    assert "disciplina_nome" not in _cols(db_path, "document")
    assert "question" in _tabelas(db_path)
    rodar("downgrade", "-1")              # 0027 → 0026: vínculo some (tentativas seguem)
    assert "question" in _tabelas(db_path)
    rodar("downgrade", "-1")              # 0026 → 0025: só a coluna anulada some
    assert "question" in _tabelas(db_path)
    rodar("downgrade", "-1")              # 0025 → 0024: só as colunas somem

    tabelas = _tabelas(db_path)
    assert "coordinator_config" in tabelas
    assert "coordinator_run" in tabelas       # etapa 1 intacta
    assert "coordinator_proposal" in tabelas
    assert "question" in tabelas              # pré-existente intacta
    assert "focus_config" in tabelas          # migrations anteriores intactas

    rodar("downgrade", "-1")              # 0024 → 0023: só a config some
    tabelas = _tabelas(db_path)
    assert "coordinator_config" not in tabelas
    assert "coordinator_proposal" in tabelas

    rodar("downgrade", "-1")              # 0023 → 0022: tabelas da etapa 1
    tabelas = _tabelas(db_path)
    assert "coordinator_run" not in tabelas
    assert "coordinator_proposal" not in tabelas
    assert "focus_config" in tabelas

    rodar("upgrade", "head")
    assert {"coordinator_run", "coordinator_proposal",
            "coordinator_config"} <= _tabelas(db_path)


def test_colunas_e_defaults_da_proposta(alembic_env):
    """Schema bate com o modelo: colunas, FK e índices essenciais."""
    rodar, db_path = alembic_env
    rodar("upgrade", "head")

    con = sqlite3.connect(db_path)
    try:
        cols_proposta = {
            linha[1]: linha for linha in con.execute(
                "PRAGMA table_info(coordinator_proposal)"
            ).fetchall()
        }
        cols_run = {
            linha[1] for linha in con.execute(
                "PRAGMA table_info(coordinator_run)"
            ).fetchall()
        }
        indices = {
            linha[1] for linha in con.execute(
                "PRAGMA index_list(coordinator_proposal)"
            ).fetchall()
        }
        fk = con.execute(
            "PRAGMA foreign_key_list(coordinator_proposal)"
        ).fetchall()
    finally:
        con.close()

    assert {"id", "run_id", "tipo", "nivel", "estado", "titulo", "justificativa",
            "evidencias", "acao", "reversivel", "dedup_key", "fingerprint",
            "validade", "decidido_em", "criado_em", "atualizado_em",
            "resposta_tipo", "resposta_texto"} <= set(cols_proposta)
    assert cols_proposta["resposta_tipo"][3] == 0     # nullable (etapa 3)
    assert cols_proposta["resposta_texto"][3] == 0    # nullable (etapa 3)
    assert cols_proposta["estado"][3] == 1       # NOT NULL
    assert {"id", "gatilho", "dry_run", "iniciado_em", "terminado_em",
            "resultado", "resumo", "erro"} <= cols_run
    assert {"ix_coordinator_proposal_run_id",
            "ix_coordinator_proposal_estado",
            "ix_coordinator_proposal_dedup_key"} <= indices
    assert fk and fk[0][2] == "coordinator_run"  # FK run_id → coordinator_run


def test_0024_coordinator_config_schema_e_defaults(alembic_env):
    """§10.4 — coordinator_config: singleton aditivo, defaults seguros.

    Upgrade cria a tabela (vazia: linha singleton é lazy); downgrade remove
    apenas ela; re-upgrade recria. Nenhum backfill de dados.
    """
    rodar, db_path = alembic_env
    rodar("upgrade", "0023_coordinator")     # estado pré-etapa-2
    assert "coordinator_config" not in _tabelas(db_path)

    rodar("upgrade", "head")
    con = sqlite3.connect(db_path)
    try:
        cols = {
            linha[1]: linha for linha in con.execute(
                "PRAGMA table_info(coordinator_config)"
            ).fetchall()
        }
        linhas = con.execute(
            "SELECT COUNT(*) FROM coordinator_config"
        ).fetchone()[0]
        indices = {
            linha[1] for linha in con.execute(
                "PRAGMA index_list(coordinator_config)"
            ).fetchall()
        }
    finally:
        con.close()

    assert {"id", "pausada", "pausada_em", "pausada_por", "motivo",
            "atualizado_em"} <= set(cols)
    assert cols["pausada"][3] == 1               # NOT NULL
    assert cols["pausada"][4] == "0"             # server_default false
    assert cols["atualizado_em"][3] == 1         # NOT NULL
    assert linhas == 0                           # sem backfill: linha é lazy
    # UNIQUE(id) vira autoindex no SQLite (índice único presente)
    assert any(nome.startswith("sqlite_autoindex_coordinator_config")
               for nome in indices)

    # downgrade da 0024 remove só a tabela nova; re-upgrade recria.
    # (head atual é a 0034: -1 volta à 0033, -2 à 0032, -3 à 0031,
    #  -4 à 0030, -5 à 0029, -6 à 0028, -7 à 0027, -8 à 0026, -9 à 0025,
    #  -10 à 0024 e -11 sai da etapa 2)
    rodar("downgrade", "-1")                        # 0034 → 0033 (vínculo diagnóstico)
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0033 → 0032 (confiança)
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0032 → 0031 (transferência)
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0031 → 0030 (questão acadêmica)
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0030 → 0029 (competências)
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0029 → 0028 (jornadas)
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0028 → 0027 (tags ADR-014)
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0027 → 0026
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0026 → 0025
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0025 → 0024
    assert "coordinator_config" in _tabelas(db_path)
    rodar("downgrade", "-1")                        # 0024 → 0023
    assert "coordinator_config" not in _tabelas(db_path)
    assert "coordinator_proposal" in _tabelas(db_path)   # 0023 intacta
    rodar("upgrade", "head")
    assert "coordinator_config" in _tabelas(db_path)


def _cols(db_path: Path, tabela: str) -> set[str]:
    con = sqlite3.connect(db_path)
    try:
        return {linha[1] for linha in con.execute(f"PRAGMA table_info({tabela})")}
    finally:
        con.close()


def test_0025_resposta_pergunta_aditiva_e_reversivel(alembic_env):
    """§3.5 (etapa 3) — colunas de resposta nullable, sem backfill.

    Upgrade a partir da 0024 adiciona resposta_tipo/resposta_texto;
    downgrade as remove sem tocar nas tabelas; re-upgrade as recria.
    """
    rodar, db_path = alembic_env
    rodar("upgrade", "0024_coordinator_config")     # estado pré-etapa-3
    cols = _cols(db_path, "coordinator_proposal")
    assert "resposta_tipo" not in cols and "resposta_texto" not in cols

    rodar("upgrade", "head")
    cols = _cols(db_path, "coordinator_proposal")
    assert {"resposta_tipo", "resposta_texto"} <= cols

    rodar("downgrade", "0024_coordinator_config")   # volta à 0024 (alvo explícito)
    cols = _cols(db_path, "coordinator_proposal")
    assert "resposta_tipo" not in cols and "resposta_texto" not in cols
    assert "coordinator_config" in _tabelas(db_path)   # etapas 1–2 intactas

    rodar("upgrade", "head")
    assert {"resposta_tipo", "resposta_texto"} <= _cols(db_path, "coordinator_proposal")
