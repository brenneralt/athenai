"""Erros visíveis nos formulários da GUI (R1, auditoria C1).

Cobre as três camadas da correção:
1. região de aviso `#avisoHtmx` presente no HTML de todas as páginas;
2. `app.js` ligando `htmx:responseError`/`htmx:sendError` ao aviso
   (422/5xx/sem conexão nunca ficam silenciosos);
3. campos obrigatórios marcados com `required` (o navegador avisa antes
   de disparar a requisição que daria 422).
"""

import importlib
import os
import re
from pathlib import Path

import pytest

from athenai.core.database import Base, make_engine

# modelos registrados no metadata (create_all do banco temporário da GUI)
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
    db = tmp_path / "gui_erros.db"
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


def _arquivo_static(nome: str) -> str:
    from athenai.gui import main as m

    return (Path(m.__file__).parent / "static" / nome).read_text(encoding="utf-8")


def _arquivo_template(nome: str) -> str:
    from athenai.gui import main as m

    return (Path(m.__file__).parent / "templates" / nome).read_text(encoding="utf-8")


# ===== 1. Região de aviso no HTML =====


def test_dashboard_traz_regiao_de_aviso(gui):
    _m, cliente = gui
    resposta = cliente.get("/")
    assert resposta.status_code == 200
    assert 'id="avisoHtmx"' in resposta.text
    assert 'role="alert"' in resposta.text


@pytest.mark.parametrize(
    "rota", ["/professor", "/questoes", "/conhecimento", "/plano", "/simulado"]
)
def test_paginas_trazem_regiao_de_aviso(gui, rota):
    _m, cliente = gui
    resposta = cliente.get(rota)
    assert resposta.status_code == 200
    assert 'id="avisoHtmx"' in resposta.text


# ===== 2. app.js liga falha de requisição ao aviso =====


def test_app_js_mostra_aviso_em_response_error():
    js = _arquivo_static("app.js")
    # a falha de resposta (422/5xx) e a falha de rede alimentam o aviso
    assert 'addEventListener("htmx:responseError"' in js
    assert 'addEventListener("htmx:sendError"' in js
    assert 'getElementById("avisoHtmx")' in js
    # detalhe técnico vai só para o console, nunca para a mensagem visível
    assert "console.error" in js
    # mensagens amigáveis por classe de status
    assert "422" in js
    assert "Falha de conexão" in js


def test_app_js_nao_mantem_estado_de_digitando_apos_falha():
    """Após falha, o indicador de 'digitando' é limpo (não fica preso)."""
    js = _arquivo_static("app.js")
    bloco = js.split("htmx:responseError", 1)[1]
    assert 'classList.remove("ativo")' in bloco


# ===== 3. required nos campos obrigatórios =====


def test_questoes_importar_arquivo_e_obrigatorio():
    html = _arquivo_template("questoes.html")
    linha = next(l for l in html.splitlines() if 'id="q-arquivo"' in l)
    assert "required" in linha


def test_conhecimento_campos_obrigatorios_e_ids_opcionais():
    html = _arquivo_template("conhecimento.html")
    for campo in ('id="c-arquivo"', 'id="c-query"', 'id="c-pergunta"'):
        linha = next(l for l in html.splitlines() if campo in l)
        assert "required" in linha, f"{campo} sem required"
    # R3 no mesmo formulário: IDs de oportunidade/edital opcionais, sem
    # value="1" fixo (importava sempre na primeira oportunidade/edital)
    for campo in ('id="c-oportunidade"', 'id="c-edital"'):
        linha = next(l for l in html.splitlines() if campo in l)
        assert 'value="1"' not in linha


def test_plano_edital_chave_e_obrigatorio():
    html = _arquivo_template("plano.html")
    tag = re.search(r"<input[^>]*id=\"plano-edital\"[^>]*>", html, re.S)
    assert tag is not None
    assert "required" in tag.group(0)
