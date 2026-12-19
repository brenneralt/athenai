"""Mensagens amigáveis na importação e no resultado da GUI (R2, C1).

Defeito coberto: `athenai questoes importar` e `athenai conhecimento
importar` estouravam traceback (UnicodeDecodeError, IntegrityError) e a
GUI exibia stderr cru. Agora: falha vira mensagem de uso + rollback, e o
detalhe técnico (traceback, exit code) vai para o log do processo.
"""

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import IntegrityError

from athenai.cli import cmd_questoes_importar
from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory

import athenai.core.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.questions.simulados  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.focus.models  # noqa: F401
import athenai.coordenador.models  # noqa: F401


@pytest.fixture
def fabrica():
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    yield make_session_factory(engine)
    engine.dispose()


def _args_importar(caminho: str) -> SimpleNamespace:
    return SimpleNamespace(
        arquivo=caminho,
        origem="importado",
        banca_default=None,
        ano_default=None,
        orgao_default=None,
        cargo_default=None,
    )


# ===== cli.py: cmd_questoes_importar =====


def test_importar_questoes_arquivo_binario_mensagem_amigavel(fabrica, tmp_path):
    """Arquivo que não é UTF-8: mensagem de uso, exit 2, sem traceback."""
    binario = tmp_path / "questoes.json"
    binario.write_bytes(b"\xff\xfe\x00\x01\x80\x81\x82")

    linhas: list[str] = []
    codigo = cmd_questoes_importar(
        _args_importar(str(binario)), escrever=linhas.append, Sessao=fabrica
    )

    assert codigo == 2
    texto = "\n".join(linhas)
    assert "UTF-8" in texto
    assert "Traceback" not in texto


def test_importar_questoes_arquivo_inexistente_mensagem_amigavel(fabrica, tmp_path):
    """Arquivo ausente: OSError vira mensagem clara, não stacktrace."""
    linhas: list[str] = []
    codigo = cmd_questoes_importar(
        _args_importar(str(tmp_path / "nao_existe.json")),
        escrever=linhas.append,
        Sessao=fabrica,
    )

    assert codigo == 2
    texto = "\n".join(linhas)
    assert "não foi possível ler o arquivo" in texto
    assert "Traceback" not in texto


def test_importar_questoes_integrity_erro_rollback_e_mensagem(
    fabrica, tmp_path, monkeypatch
):
    """IntegrityError: rollback (nada parcial fica) + mensagem de uso."""
    arquivo = tmp_path / "questoes.json"
    arquivo.write_text("[]", encoding="utf-8")

    def _estoura(_db, _caminho, **_kwargs):
        raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))

    monkeypatch.setattr("athenai.cli.importar_questoes_json", _estoura)

    linhas: list[str] = []
    codigo = cmd_questoes_importar(
        _args_importar(str(arquivo)), escrever=linhas.append, Sessao=fabrica
    )

    assert codigo == 2
    texto = "\n".join(linhas)
    assert "integridade" in texto
    assert "Traceback" not in texto

    # rollback: a sessão continua utilizável e nada foi gravado
    with fabrica() as db:
        from athenai.questions.models import Question

        assert db.query(Question).count() == 0


# ===== knowledge/cli.py: cmd_importar =====


@pytest.fixture
def db_conhecimento(tmp_path, monkeypatch):
    """Banco temporário com tabelas, no ambiente do knowledge CLI."""
    db = tmp_path / "conhecimento.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db))
    engine = make_engine(db)
    Base.metadata.create_all(engine)
    engine.dispose()
    return db


def test_conhecimento_importar_leitura_ruim_mensagem_amigavel(
    db_conhecimento, tmp_path, monkeypatch, capsys
):
    """UnicodeDecodeError no ingest: mensagem clara, exit 1, sem traceback."""
    from athenai.knowledge import cli as kcli

    arquivo = tmp_path / "material.txt"
    arquivo.write_bytes(b"\xff\xfe\x80\x81")

    def _estoura(*_args, **_kwargs):
        raise UnicodeDecodeError("utf-8", b"\x80", 0, 1, "invalid start byte")

    monkeypatch.setattr(kcli, "ingest_file", _estoura)

    args = SimpleNamespace(
        caminho=str(arquivo), oportunidade=None, edital=None, recursivo=False
    )
    codigo = kcli.cmd_importar(args)

    assert codigo == 1
    saida = capsys.readouterr()
    assert "UTF-8" in saida.err
    assert "Traceback" not in saida.err


def test_conhecimento_importar_integrity_erro_rollback(
    db_conhecimento, tmp_path, monkeypatch, capsys
):
    """IntegrityError no ingest: rollback + mensagem de uso, exit 1."""
    from athenai.knowledge import cli as kcli

    arquivo = tmp_path / "material.txt"
    arquivo.write_text("conteúdo", encoding="utf-8")

    def _estoura(*_args, **_kwargs):
        raise IntegrityError("INSERT", {}, Exception("FOREIGN KEY constraint failed"))

    monkeypatch.setattr(kcli, "ingest_file", _estoura)

    args = SimpleNamespace(
        caminho=str(arquivo), oportunidade=None, edital=None, recursivo=False
    )
    codigo = kcli.cmd_importar(args)

    assert codigo == 1
    saida = capsys.readouterr()
    assert "integridade" in saida.err
    assert "Traceback" not in saida.err


def test_conhecimento_importar_erro_generico_vai_para_log(
    db_conhecimento, tmp_path, monkeypatch, capsys, caplog
):
    """Erro inesperado: usuário vê motivo resumido; traceback vai ao log."""
    from athenai.knowledge import cli as kcli

    arquivo = tmp_path / "material.txt"
    arquivo.write_text("conteúdo", encoding="utf-8")

    def _estoura(*_args, **_kwargs):
        raise RuntimeError("falha interna simulada")

    monkeypatch.setattr(kcli, "ingest_file", _estoura)

    args = SimpleNamespace(
        caminho=str(arquivo), oportunidade=None, edital=None, recursivo=False
    )
    # Padrão do repositório (test_knowledge_fase3, test_professor_chat): o
    # fileConfig do Alembic em testes anteriores (disable_existing_loggers)
    # desliga este logger para o resto da sessão — reabilitar no teste.
    logging.getLogger("athenai.knowledge.cli").disabled = False
    with caplog.at_level(logging.ERROR, logger="athenai.knowledge.cli"):
        codigo = kcli.cmd_importar(args)

    assert codigo == 1
    saida = capsys.readouterr()
    assert "Erro ao importar: falha interna simulada" in saida.err
    assert "Traceback" not in saida.err
    # o traceback (com a causa raiz) ficou no log, não na tela
    assert "falha interna simulada" in caplog.text
    assert "RuntimeError" in caplog.text


# ===== gui/main.py: cmd_result =====


def test_cmd_result_traceback_vira_mensagem_amigavel(caplog):
    """stderr com traceback: a tela mostra mensagem amigável; log leva o detalhe."""
    from athenai.gui.main import cmd_result

    traceback_completo = (
        "Traceback (most recent call last):\n"
        "  File \"cli.py\", line 1, in <module>\n"
        "UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff\n"
    )
    # Padrão do repositório (test_knowledge_fase3, test_professor_chat): o
    # fileConfig do Alembic em testes anteriores (disable_existing_loggers)
    # desliga este logger para o resto da sessão — reabilitar no teste.
    logging.getLogger("athenai.gui.main").disabled = False
    with caplog.at_level(logging.ERROR, logger="athenai.gui.main"):
        resposta = cmd_result(
            {
                "exit_code": 1,
                "stdout": "",
                "stderr": traceback_completo,
                "success": False,
            }
        )

    corpo = resposta.body.decode() if isinstance(resposta.body, bytes) else resposta.body
    principal, _, detalhes = corpo.partition("<details")
    # mensagem principal: amigável, sem jargão de desenvolvedor
    assert "Traceback" not in principal
    assert "erro inesperado" in principal
    assert "falhou" in principal
    assert "exit" not in principal  # sem jargão (validação 13/12)
    # P0-2 (ADR-013): detalhe técnico acessível em "ver detalhes"
    assert detalhes  # o <details> existe na falha
    assert "ver detalhes" in detalhes
    assert "Traceback" in detalhes
    # o detalhe técnico também ficou no log
    assert any("UnicodeDecodeError" in r.getMessage() for r in caplog.records)


def test_cmd_result_falha_comum_mantem_texto_do_cli():
    """Falha sem traceback segue mostrando o motivo dito pelo CLI (sem regressão)."""
    from athenai.gui.main import cmd_result

    resposta = cmd_result(
        {
            "exit_code": 1,
            "stdout": "",
            "stderr": "Sem dados para exibir",
            "success": False,
        }
    )
    corpo = resposta.body.decode() if isinstance(resposta.body, bytes) else resposta.body
    assert "Sem dados para exibir" in corpo
    assert "falhou" in corpo
