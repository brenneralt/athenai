"""Professor sem congelar o servidor + espera explícita (R5, auditoria C1).

Defeito coberto: `/professor/conversar` e `/questoes/professor` chamavam o
CLI (subprocesso + LLM) direto dentro do handler `async`, bloqueando o
event loop — o servidor inteiro parava durante a resposta do modelo.

Correção: chamadas síncronas passam por `run_in_threadpool` (padrão já
usado em `/estudar` e `/ciclo`) e a tela mostra "aguardando" enquanto a
requisição está em voo (`hx-indicator`).
"""

import importlib
import json
import os

import pytest

from athenai.core.database import Base, make_engine

import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.questions.simulados  # noqa: F401
import athenai.knowledge.models  # noqa: F401


@pytest.fixture()
def gui(tmp_path, monkeypatch):
    """Módulo da GUI apontando para um banco temporário vazio + TestClient."""
    original = os.environ.get("ATHENAI_DB_PATH")
    db = tmp_path / "gui_r5.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db))
    engine = make_engine(db)
    Base.metadata.create_all(engine)
    engine.dispose()

    import athenai.gui.main as m

    importlib.reload(m)

    from fastapi.testclient import TestClient

    yield m, TestClient(m.app)

    if original is None:
        os.environ.pop("ATHENAI_DB_PATH", None)
    else:
        os.environ["ATHENAI_DB_PATH"] = original
    importlib.reload(m)


def _payload_professor() -> dict:
    return {
        "pergunta": "O que é concordância verbal?",
        "resposta": "Concordância é a adequação do verbo ao sujeito.",
        "status": "sem_documentos",
        "consultou_documentos": False,
        "detalhe": None,
        "provedor": "freellmapi",
        "modelo": "auto",
        "tokens": 120,
        "latencia_ms": 800,
        "fontes": [],
    }


def _espiona_threadpool(monkeypatch, m) -> list:
    """Substitui run_in_threadpool por um espelho síncrono que registra quem passou."""
    registros: list = []

    async def espelho(fn, *args, **kwargs):
        registros.append(fn)
        return fn(*args, **kwargs)

    monkeypatch.setattr(m, "run_in_threadpool", espelho)
    return registros


def _falso_cli(monkeypatch, m, payload: dict, exit_code: int = 0) -> list[list[str]]:
    chamadas: list[list[str]] = []

    def fake(args, *a, **k):
        chamadas.append(list(args))
        return {
            "exit_code": exit_code,
            "stdout": json.dumps(payload, ensure_ascii=False) if payload else "",
            "stderr": "",
            "success": exit_code == 0,
        }

    monkeypatch.setattr(m, "run_cli", fake)
    return chamadas


# ===== 1. Rota do Professor em thread =====


def test_conversar_executa_cli_em_thread(gui, monkeypatch):
    """A conversa passa por run_in_threadpool — o event loop não trava."""
    m, cliente = gui
    registros = _espiona_threadpool(monkeypatch, m)
    _falso_cli(monkeypatch, m, _payload_professor())

    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "O que é concordância verbal?"},
    )

    assert resposta.status_code == 200
    # as duas etapas síncronas da rota rodaram em thread
    assert m._resolver_fontes_json in registros
    assert m.run_cli in registros


def test_conversar_resposta_continua_integra(gui, monkeypatch):
    """A resposta em fragmento continua vindo normalmente (sem regressão)."""
    m, cliente = gui
    _espiona_threadpool(monkeypatch, m)
    _falso_cli(monkeypatch, m, _payload_professor())

    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "O que é concordância verbal?"},
    )

    assert resposta.status_code == 200
    html = resposta.text
    assert "<html" not in html  # fragmento para o HTMX
    assert "msg msg-professor" in html
    assert "freellmapi" in html


def test_questoes_professor_executa_cli_em_thread(gui, monkeypatch):
    """`/questoes/professor` (geração por LLM) também roda em thread."""
    m, cliente = gui
    registros = _espiona_threadpool(monkeypatch, m)
    _falso_cli(monkeypatch, m, {"resposta": "resposta", "fontes": []})

    resposta = cliente.post(
        "/questoes/professor",
        data={"tipo": "duvida", "disciplina": "Português"},
    )

    assert resposta.status_code == 200
    assert m.run_cli in registros


def test_conversar_ainda_valida_mencao_sem_llm(gui, monkeypatch):
    """Menção inválida responde sem chamar o modelo (caminho não muda).

    A validação da menção é a única chamada de CLI do fluxo — em thread.
    """
    m, cliente = gui
    registros = _espiona_threadpool(monkeypatch, m)
    chamadas: list[list[str]] = []

    def fake(args, *a, **k):
        chamadas.append(list(args))
        # "professor mostrar 9999" falha → menção inválida → resposta sem LLM
        return {"exit_code": 1, "stdout": "", "stderr": "não encontrado", "success": False}

    monkeypatch.setattr(m, "run_cli", fake)

    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "@Professor 9999 o que é?"},
    )

    assert resposta.status_code == 200
    assert chamadas == [
        ["conhecimento", "professor", "mostrar", "9999", "--json"]
    ]  # validação da menção; nenhum `professor conversar` (sem LLM)
    assert sum(1 for f in registros if f is m.run_cli) == 1  # em thread
    assert m._resolver_fontes_json not in registros
    assert "não foi encontrado" in resposta.text


# ===== 2. Espera explícita na tela =====


def test_professor_traz_indicador_de_espera(gui):
    _m, cliente = gui
    html = cliente.get("/professor").text
    assert 'id="aguardeProfessor"' in html
    assert 'hx-indicator="#aguardeProfessor"' in html
    assert "Aguardando resposta do Professor" in html


def test_css_tem_estado_de_espera():
    """O indicador só aparece enquanto a requisição está em voo (.htmx-request)."""
    from pathlib import Path

    from athenai.gui import main as m

    css = (Path(m.__file__).parent / "static" / "app.css").read_text(encoding="utf-8")
    assert ".aguarde" in css
    assert ".aguarde.htmx-request" in css
    assert "display: none" in css.split(".aguarde {", 1)[1].split("}", 1)[0]
