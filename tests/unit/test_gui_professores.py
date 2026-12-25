"""Testes da página de gerenciamento de professores — Fase 3 (Lote 3 T3).

Cobrem: CRUD de professores (criar, editar, remover, vincular/desvincular doc),
listagem com filtro, e a regra de a GUI não consultar o banco (tudo vem do CLI).
Sem subprocesso real e sem rede: o CLI é substituído.
"""

import importlib
import json

import pytest


@pytest.fixture()
def gui(tmp_path, monkeypatch):
    """Módulo da GUI apontando para um banco temporário vazio + TestClient."""
    import os

    original = os.environ.get("ATHENAI_DB_PATH")
    db = tmp_path / "gui_professores.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db))

    from athenai.core.database import Base, make_engine

    # registra todos os modelos antes do create_all
    import athenai.core.models  # noqa: F401
    import athenai.profile.models  # noqa: F401
    import athenai.interview.models  # noqa: F401
    import athenai.contests.models  # noqa: F401
    import athenai.questions.models  # noqa: F401
    import athenai.questions.simulados  # noqa: F401
    import athenai.knowledge.models  # noqa: F401

    engine = make_engine(db)
    Base.metadata.create_all(engine)
    engine.dispose()

    import athenai.gui.main as m

    importlib.reload(m)

    from fastapi.testclient import TestClient

    yield m, TestClient(m.app), tmp_path

    if original is None:
        os.environ.pop("ATHENAI_DB_PATH", None)
    else:
        os.environ["ATHENAI_DB_PATH"] = original
    importlib.reload(m)


PROFESSOR_FIXTURE = {
    "id": 1,
    "nome": "Prof. Direito Civil",
    "materia": "Direito Civil",
    "profundidade": "medio",
    "estilo_explicacao": "direto",
    "limit_chunks": 8,
    "max_tokens": 3000,
    "instrucoes_pedagogicas": "Explique com exemplos práticos.",
    "ativo": True,
    "documentos_vinculados": [],
}

PROFESSORES_LISTA = [PROFESSOR_FIXTURE]


def _falso_cli_professores(monkeypatch, m, *,
                           listar=None, mostrar=None, criar=None, editar=None,
                           remover=None, vincular_doc=None, desvincular_doc=None,
                           listar_docs=None,
                           exit_code=0, stderr=""):
    """Substitui o subprocesso do CLI por respostas fixas para professores."""
    chamadas: list[list[str]] = []

    def fake(args, timeout=120):
        chamadas.append(list(args))
        if exit_code != 0:
            corpo = ""
        elif args[:3] == ["conhecimento", "professor", "listar"]:
            corpo = json.dumps(listar or [], ensure_ascii=False)
        elif args[:3] == ["conhecimento", "professor", "mostrar"]:
            corpo = json.dumps(mostrar or {}, ensure_ascii=False)
        elif args[:3] == ["conhecimento", "professor", "criar"]:
            corpo = json.dumps(criar or {}, ensure_ascii=False)
        elif args[:3] == ["conhecimento", "professor", "editar"]:
            corpo = json.dumps(editar or {}, ensure_ascii=False)
        elif args[:3] == ["conhecimento", "professor", "remover"]:
            corpo = json.dumps(remover or {}, ensure_ascii=False)
        elif args[:3] == ["conhecimento", "professor", "vincular-doc"]:
            corpo = json.dumps(vincular_doc or {}, ensure_ascii=False)
        elif args[:3] == ["conhecimento", "professor", "desvincular-doc"]:
            corpo = json.dumps(desvincular_doc or {}, ensure_ascii=False)
        elif args[:2] == ["conhecimento", "listar"]:
            corpo = json.dumps(listar_docs or [], ensure_ascii=False)
        else:
            corpo = ""
        return {
            "exit_code": exit_code,
            "stdout": corpo,
            "stderr": stderr,
            "success": exit_code == 0,
        }

    monkeypatch.setattr(m, "run_cli", fake)
    return chamadas


# ===== GET /professores (listagem) =====


def test_pagina_professores_carrega_lista(gui, monkeypatch):
    """GET /professores carrega a página com lista de professores."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, listar=PROFESSORES_LISTA, listar_docs=[])

    html = cliente.get("/professores").text

    # Template mostra chip "Professores" no topo
    assert "Professores" in html
    assert "Prof. Direito Civil" in html
    assert "Direito Civil" in html
    assert "ativo" in html.lower() or "Sim" in html


def test_pagina_professores_estado_vazio(gui, monkeypatch):
    """Sem professores, página mostra estado vazio honesto."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, listar=[], listar_docs=[])

    html = cliente.get("/professores").text

    assert "Nenhum professor configurado" in html


def test_pagina_professores_filtro_materia(gui, monkeypatch):
    """Filtro de matéria é aplicado no servidor (HTMX partial)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(monkeypatch, m, listar=PROFESSORES_LISTA, listar_docs=[])

    # HTMX request com filtro
    resposta = cliente.get("/professores", params={"materia_filtro": "Direito"})

    assert resposta.status_code == 200
    assert "Prof. Direito Civil" in resposta.text
    # Deve ter chamado CLI com --so-ativos (já é padrão)


def test_pagina_professores_cli_falha_mostra_lista_vazia(gui, monkeypatch):
    """Falha do CLI ao listar não quebra a página: mostra lista vazia."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, exit_code=1, stderr="banco indisponível", listar=[], listar_docs=[])

    html = cliente.get("/professores").text

    # A página carrega (não 500) e mostra estado vazio (lista vazia)
    assert "Professores" in html  # página carrega
    assert "Nenhum professor configurado" in html


# ===== POST /professores (criar) =====


def test_professor_criar_campos_obrigatorios_vazios_retorna_422(gui, monkeypatch):
    """Campos obrigatórios (nome, materia) vazios retornam 422."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(monkeypatch, m)

    # nome vazio
    resposta = cliente.post("/professores", data={"nome": "", "materia": "Direito"})
    assert resposta.status_code == 422

    # materia vazio
    resposta = cliente.post("/professores", data={"nome": "Prof. Teste", "materia": ""})
    assert resposta.status_code == 422

    assert not any(c[:3] == ["conhecimento", "professor", "criar"] for c in chamadas)


def test_professor_criar_com_dados_validos_chama_cli(gui, monkeypatch):
    """Com dados válidos, o CLI recebe o comando correto."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(
        monkeypatch, m,
        criar={"id": 2, "nome": "Novo Prof", "materia": "Direito Penal"},
        listar=[{"id": 2, "nome": "Novo Prof", "materia": "Direito Penal", "ativo": True}],
        listar_docs=[],
    )

    resposta = cliente.post(
        "/professores",
        data={
            "nome": "Novo Prof",
            "materia": "Direito Penal",
            "profundidade": "avancado",
            "estilo_explicacao": "didatico",
            "limit_chunks": "10",
            "max_tokens": "4000",
            "instrucoes_pedagogicas": "Use exemplos do STJ.",
        },
    )

    assert resposta.status_code == 200
    # Verifica se o CLI foi chamado com os argumentos corretos
    chamada = [c for c in chamadas if c[:3] == ["conhecimento", "professor", "criar"]][0]
    assert chamada[3] == "Novo Prof"
    assert chamada[4] == "Direito Penal"
    assert "--profundidade" in chamada
    assert "avancado" in chamada
    assert "--estilo" in chamada
    assert "didatico" in chamada
    assert "--limit-chunks" in chamada
    assert "10" in chamada
    assert "--max-tokens" in chamada
    assert "4000" in chamada
    assert "--instrucoes" in chamada
    assert "Use exemplos do STJ" in " ".join(chamada)
    # Resposta deve conter a lista atualizada
    assert "Novo Prof" in resposta.text


def test_professor_criar_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI ao criar aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, exit_code=1, stderr="Nome duplicado", criar={}, listar=[], listar_docs=[])

    resposta = cliente.post(
        "/professores",
        data={"nome": "Existente", "materia": "Direito"},
    )

    assert resposta.status_code == 200
    assert "Nome duplicado" in resposta.text
    assert "alert-danger" in resposta.text


# ===== GET /professores/{id}/_form-editar =====


def test_professor_form_editar_carrega(gui, monkeypatch):
    """GET /professores/{id}/_form-editar carrega o formulário preenchido."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, mostrar=PROFESSOR_FIXTURE)

    html = cliente.get("/professores/1/_form-editar").text

    assert "Prof. Direito Civil" in html
    assert "Direito Civil" in html
    assert 'name="nome"' in html
    assert 'name="materia"' in html


def test_professor_form_editar_nao_encontrado(gui, monkeypatch):
    """Professor inexistente retorna erro 404/erro amigável."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, mostrar=None)

    html = cliente.get("/professores/999/_form-editar").text

    assert "Professor não encontrado" in html


# ===== POST /professores/{id}/editar =====


def test_professor_editar_apenas_nome_chama_cli(gui, monkeypatch):
    """Editar apenas o nome chama CLI com --nome."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(monkeypatch, m, editar={"success": True, "stdout": "OK"})

    resposta = cliente.post("/professores/1/editar", data={"nome": "Novo Nome"})

    assert resposta.status_code == 200
    chamada = [c for c in chamadas if c[:3] == ["conhecimento", "professor", "editar"]][0]
    assert "--nome" in chamada
    assert "Novo Nome" in chamada
    # Outros campos não devem estar presentes
    assert "--materia" not in chamada
    assert "--profundidade" not in chamada


def test_professor_editar_todos_campos_chama_cli(gui, monkeypatch):
    """Editar todos os campos chama CLI com todos os argumentos."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(monkeypatch, m, editar={"success": True, "stdout": "OK"})

    resposta = cliente.post(
        "/professores/1/editar",
        data={
            "nome": "Nome Atualizado",
            "materia": "Direito Penal",
            "profundidade": "basico",
            "estilo_explicacao": "formal",
            "ativo": "true",
            "limit_chunks": "5",
            "max_tokens": "2000",
            "instrucoes_pedagogicas": "Novas instruções",
        },
    )

    assert resposta.status_code == 200
    chamada = [c for c in chamadas if c[:3] == ["conhecimento", "professor", "editar"]][0]
    assert "--nome" in chamada and "Nome Atualizado" in chamada
    assert "--materia" in chamada and "Direito Penal" in chamada
    assert "--profundidade" in chamada and "basico" in chamada
    assert "--estilo" in chamada and "formal" in chamada
    assert "--ativo" in chamada and "true" in chamada
    assert "--limit-chunks" in chamada and "5" in chamada
    assert "--max-tokens" in chamada and "2000" in chamada
    assert "--instrucoes" in chamada and "Novas instruções" in " ".join(chamada)


def test_professor_editar_cli_falha_retorna_erro(gui, monkeypatch):
    """Erro do CLI ao editar retorna erro na resposta JSON."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, exit_code=1, stderr="Professor não encontrado", editar={})

    resposta = cliente.post("/professores/999/editar", data={"nome": "Teste"})

    assert resposta.status_code == 200
    assert "Professor não encontrado" in resposta.text


# ===== DELETE /professores/{id} =====


def test_professor_remover_chama_cli(gui, monkeypatch):
    """DELETE /professores/{id} chama CLI remover."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(monkeypatch, m, remover={"success": True, "stdout": "OK"})

    resposta = cliente.delete("/professores/1")

    assert resposta.status_code == 200
    assert ["conhecimento", "professor", "remover", "1"] in chamadas


def test_professor_remover_cli_falha_retorna_erro(gui, monkeypatch):
    """Erro do CLI ao remover retorna erro na resposta."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, exit_code=1, stderr="Professor tem dependências", remover={})

    resposta = cliente.delete("/professores/1")

    assert resposta.status_code == 200
    assert "Professor tem dependências" in resposta.text


# ===== POST /professores/{id}/vincular-doc =====


def test_professor_vincular_doc_chama_cli(gui, monkeypatch):
    """POST /professores/{id}/vincular-doc chama CLI vincular-doc."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(monkeypatch, m, vincular_doc={"success": True, "stdout": "OK"})

    resposta = cliente.post("/professores/1/vincular-doc", data={"document_id": "5"})

    assert resposta.status_code == 200
    assert ["conhecimento", "professor", "vincular-doc", "1", "5"] in chamadas


def test_professor_vincular_doc_sem_id_retorna_422(gui, monkeypatch):
    """document_id vazio retorna 422."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(monkeypatch, m)

    resposta = cliente.post("/professores/1/vincular-doc", data={"document_id": ""})

    assert resposta.status_code == 422
    assert not any(c[:3] == ["conhecimento", "professor", "vincular-doc"] for c in chamadas)


def test_professor_vincular_doc_cli_falha_retorna_erro(gui, monkeypatch):
    """Erro do CLI ao vincular retorna erro."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, exit_code=1, stderr="Documento não existe", vincular_doc={})

    resposta = cliente.post("/professores/1/vincular-doc", data={"document_id": "999"})

    assert resposta.status_code == 200
    assert "Documento não existe" in resposta.text


# ===== DELETE /professores/{id}/desvincular-doc/{doc_id} =====


def test_professor_desvincular_doc_chama_cli(gui, monkeypatch):
    """DELETE /professores/{id}/desvincular-doc/{doc_id} chama CLI."""
    m, cliente, _ = gui
    chamadas = _falso_cli_professores(monkeypatch, m, desvincular_doc={"success": True, "stdout": "OK"})

    resposta = cliente.delete("/professores/1/desvincular-doc/5")

    assert resposta.status_code == 200
    assert ["conhecimento", "professor", "desvincular-doc", "1", "5"] in chamadas


def test_professor_desvincular_doc_cli_falha_retorna_erro(gui, monkeypatch):
    """Erro do CLI ao desvincular retorna erro."""
    m, cliente, _ = gui
    _falso_cli_professores(monkeypatch, m, exit_code=1, stderr="Vínculo não encontrado", desvincular_doc={})

    resposta = cliente.delete("/professores/1/desvincular-doc/999")

    assert resposta.status_code == 200
    assert "Vínculo não encontrado" in resposta.text