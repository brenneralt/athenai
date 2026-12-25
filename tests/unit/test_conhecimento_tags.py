"""Tags de estudo disciplina/assunto no material importado (ADR-014, Decisão 1).

Defeitos cobertos:
- `cmd_importar --disciplina/--assunto` levantava `TypeError:
  ingest_file() got an unexpected keyword argument 'disciplina_nome'`
  (flag existia na CLI mas o pipeline não aceitava a tag);
- formulário vazio virava tag string vazia em vez de NULL;
- reimport do mesmo PDF (dedup por hash) perdia a tag ou a atualizava
  errado: tag informada atualiza, tag ausente preserva.

O schema vem da cadeia Alembic (migration 0028 + FTS5) — `create_all`
não cria a tabela virtual `document_chunk_fts`, então ingestão real
exige a migração. Banco sempre em tmp_path; `storage/athenai.db` não é
tocado.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config

from athenai.core.database import Base, make_engine, make_session_factory
from athenai.knowledge import cli as kcli
from athenai.knowledge.ingestion import ingest_file
from athenai.knowledge.models import Document, DocumentStatus

import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """Banco temporário migrado até o head (inclui colunas 0028 + FTS5)."""
    db_path = tmp_path / "tags.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(cfg, "head")
    engine = make_engine(db_path)
    factory = make_session_factory(engine)
    yield factory
    engine.dispose()


def _material(tmp_path: Path, nome: str = "material.txt", texto: str = "conteúdo") -> Path:
    arquivo = tmp_path / nome
    arquivo.write_text(texto, encoding="utf-8")
    return arquivo


# ===== Ingestão real =====


def test_ingest_file_grava_tag_de_disciplina_e_assunto(db, tmp_path):
    arquivo = _material(tmp_path)
    with db() as s:
        doc = ingest_file(
            s,
            str(arquivo),
            disciplina_nome="Cálculo I",
            assunto_texto="Funções",
        )
        assert doc.status == DocumentStatus.READY
        assert doc.disciplina_nome == "Cálculo I"
        assert doc.assunto_texto == "Funções"
        # persistido (commit interno do ingest_file)
        s.expire_all()
        salvo = s.get(Document, doc.id)
        assert salvo.disciplina_nome == "Cálculo I"


def test_tag_em_branco_vira_none_nunca_string_vazia(db, tmp_path):
    arquivo = _material(tmp_path, "vazio.txt", "outro conteúdo")
    with db() as s:
        doc = ingest_file(
            s,
            str(arquivo),
            disciplina_nome="   ",
            assunto_texto="",
        )
        assert doc.disciplina_nome is None
        assert doc.assunto_texto is None


def test_material_sem_tag_fica_null(db, tmp_path):
    arquivo = _material(tmp_path, "sem_tag.txt", "sem tag nenhuma")
    with db() as s:
        doc = ingest_file(s, str(arquivo))
        assert doc.disciplina_nome is None
        assert doc.assunto_texto is None


def test_reimport_atualiza_tag_informada_e_preserva_a_nao_informada(db, tmp_path):
    """Mesmo arquivo (dedup por hash): tag nova sobrescreve; ausente preserva."""
    arquivo = _material(tmp_path, "reimport.txt", "conteúdo estável")
    with db() as s:
        ingest_file(s, str(arquivo), disciplina_nome="Português", assunto_texto="Sintaxe")
        # reimport com tag nova: atualiza as duas
        doc = ingest_file(
            s, str(arquivo), disciplina_nome="Redação", assunto_texto="Crase"
        )
        assert doc.disciplina_nome == "Redação"
        assert doc.assunto_texto == "Crase"
        # reimport sem tag: preserva o que está lá
        doc = ingest_file(s, str(arquivo))
        assert doc.disciplina_nome == "Redação"
        assert doc.assunto_texto == "Crase"
        # reimport só com assunto: disciplina permanece
        doc = ingest_file(s, str(arquivo), assunto_texto="Concordância")
        assert doc.disciplina_nome == "Redação"
        assert doc.assunto_texto == "Concordância"


def test_reimport_commita_tag_em_doc_ja_ready(db, tmp_path):
    """Doc READY não reprocessa, mas a tag atualizada é commitada (sessão
    do CLI não commita sozinha no exit)."""
    arquivo = _material(tmp_path, "ready.txt", "já indexado")
    with db() as s:
        ingest_file(s, str(arquivo), disciplina_nome="Antiga")
    # sessão nova: reimport com tag nova e fechamento sem commit manual
    with db() as s:
        doc = ingest_file(s, str(arquivo), disciplina_nome="Nova")
        assert doc.status == DocumentStatus.READY
        file_hash = doc.file_hash
    with db() as s:
        salvo = s.query(Document).filter_by(file_hash=file_hash).one()
        assert salvo.disciplina_nome == "Nova"


# ===== CLI (fonte de verdade) =====


def test_cli_importar_com_tag_nao_estoura_typeerror(db, tmp_path, capsys):
    """Regressão: `--disciplina/--assunto` existiam no parser mas derrubavam
    ingest_file com TypeError (exit 1 + traceback)."""
    arquivo = _material(tmp_path, "cli_tag.txt", "material do cálculo")
    args = SimpleNamespace(
        caminho=str(arquivo),
        oportunidade=None,
        edital=None,
        recursivo=False,
        disciplina="Cálculo I",
        assunto="Funções",
    )
    codigo = kcli.cmd_importar(args)
    assert codigo == 0
    assert "Documento importado" in capsys.readouterr().out
    with db() as s:
        doc = s.query(Document).filter_by(filename="cli_tag.txt").one()
        assert doc.disciplina_nome == "Cálculo I"
        assert doc.assunto_texto == "Funções"


def test_cli_importar_tag_em_branco_nao_vai_para_ingestao(db, tmp_path, monkeypatch):
    """Flag chegando vazia (formulário): kwargs sem chave de tag."""
    arquivo = _material(tmp_path, "cli_branco.txt", "conteúdo")
    recebidos: dict = {}

    def _falso_ingest(db_, caminho, **kwargs):
        recebidos.update(kwargs)
        return SimpleNamespace(filename="cli_branco.txt", id=1, total_chunks=1)

    monkeypatch.setattr(kcli, "ingest_file", _falso_ingest)
    args = SimpleNamespace(
        caminho=str(arquivo),
        oportunidade=None,
        edital=None,
        recursivo=False,
        disciplina="   ",
        assunto="",
    )
    assert kcli.cmd_importar(args) == 0
    assert "disciplina_nome" not in recebidos
    assert "assunto_texto" not in recebidos
