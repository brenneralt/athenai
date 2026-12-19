"""Testes da página de trilhas (CargoTrack) — ADR-006.

Cobrem: lista honesta, criação via formulário HTMX, associar/remover posições,
detalhe por nome e ausência de recursos remotos.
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
    db = tmp_path / "gui_trilhas.db"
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


def _falso_cli_trilhas(monkeypatch, m, *, lista=None, detalhe=None, criar=False,
                       associar=False, remover=False, editar=False, add_posicoes=True, exit_code=0, saida=""):
    """Substitui o subprocesso do CLI por respostas fixas para trilhas."""
    chamadas: list[dict] = []

    def fake(args, timeout=120):
        chamadas.append({"args": list(args), "timeout": timeout})
        if args[:2] == ["trilha", "listar"]:
            if "--json" in args:
                corpo = json.dumps(lista or [], ensure_ascii=False)
            else:
                corpo = ""
        elif args[:2] == ["trilha", "mostrar"]:
            corpo = json.dumps(detalhe, ensure_ascii=False) if detalhe else ""
        elif args[:2] == ["trilha", "criar"]:
            corpo = saida or f"Trilha '{args[2]}' criada com sucesso"
            if add_posicoes:
                # Adicionar posições automáticas se especificado
                if "--add-posicoes" in args:
                    corpo += "\nPosições adicionadas automaticamente"
        elif args[:2] == ["trilha", "adicionar-posicao"]:
            corpo = saida or "Posição associada com sucesso"
        elif args[:2] == ["trilha", "remover-posicao"]:
            corpo = "Posição removida com sucesso" if remover else saida or "Removido"
        elif args[:2] == ["trilha", "editar"]:
            corpo = saida or f"Trilha editada: {args[2]}"
        else:
            corpo = saida
        return {
            "exit_code": exit_code,
            "stdout": corpo,
            "stderr": "" if exit_code == 0 else "falhou de verdade",
            "success": exit_code == 0,
        }

    monkeypatch.setattr(m, "run_cli", fake)
    return chamadas


TRILHA_FIXTURE = {
    "nome": "BR Cidadã",
    "escolaridade": "Superior",
    "arquivada": False,
    "criado_em": "2024-01-15T10:00:00Z",
    "atualizado_em": "2024-01-15T10:00:00Z",
    "posicoes": [
        {
            "id": 1,
            "nome": "Analista",
            "edital": "brazil-2024-v1",
            "papel": "principal",
            "estado": "confirmado",
            "observacao": None,
            "criado_em": "2024-01-15T10:00:00Z",
        }
    ],
}


# ===== Páginas =====


def test_pagina_trilhas_mostra_estado_vazio(gui, monkeypatch):
    """Página de trilhas mostra estado honesto quando não há dados."""
    m, cliente, _ = gui
    _falso_cli_trilhas(monkeypatch, m, lista=[])
    html = cliente.get("/trilhas").text
    # Quando não há trilhas, o template deve mostrar mensagem vazia específica
    assert "Nenhuma trilha criada" in html


def test_pagina_trilhas_sem_recurso_remoto(gui, monkeypatch):
    """Página não carrega recursos de CDN."""
    m, cliente, _ = gui
    _falso_cli_trilhas(monkeypatch, m, lista=[])
    html = cliente.get("/trilhas").text
    externos = [
        alvo
        for alvo in __import__("re").findall(r'(?:src|href)="(https?://[^"]+)"', html)
    ]
    assert externos == [], f"recursos externos: {externos}"


def test_lista_mostra_o_que_o_cli_devolve(gui, monkeypatch):
    """A lista de trilhas exibe os dados reais do CLI."""
    m, cliente, _ = gui
    _falso_cli_trilhas(
        monkeypatch,
        m,
        lista=[
            {
                "nome": "BR Cidadã",
                "escolaridade": "Superior",
                "arquivada": False,
                "criado_em": "2024-01-15T10:00:00Z",
                "atualizado_em": "2024-01-15T10:00:00Z",
                "posicoes": [
                    {
                        "id": 1,
                        "nome": "Analista",
                        "edital": "brazil-2024-v1",
                        "papel": "principal",
                        "estado": "confirmado",
                        "observacao": None,
                        "criado_em": "2024-01-15T10:00:00Z",
                    }
                ],
            }
        ],
    )

    html = cliente.get("/trilhas").text
    assert "BR Cidadã" in html
    assert "Superior" in html


def test_formulario_criar_carregado_via_htmx(gui, monkeypatch):
    """O formulário de criação é carregado via HTMX."""
    m, cliente, _ = gui
    _falso_cli_trilhas(monkeypatch, m, lista=[])

    resposta = cliente.get("/trilhas/_form-criar")
    assert resposta.status_code == 200
    html = resposta.text
    # Verificar se o formulário tem o endpoint correto
    assert 'action="/trilhas"' in html or 'hx-post="/trilhas"' in html
    assert 'name="nome"' in html


def test_criar_trilha_chama_cli_corretamente(gui, monkeypatch):
    """POST de criação de trilha chama o CLI com argumentos corretos."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(monkeypatch, m, lista=[])

    resposta = cliente.post(
        "/trilhas",
        data={"nome": "Teste Trilha", "escolaridade": "Médio", "arquivada": "true"},
    )
    assert resposta.status_code == 200

    criar = [c for c in chamadas if c["args"][:2] == ["trilha", "criar"]]
    assert len(criar) == 1
    args = criar[0]["args"]
    assert args[2] == "Teste Trilha"
    assert "--escolaridade" in args
    assert "Médio" in args
    assert "--arquivada" in args


def test_detalhe_trilha_mostra_posicoes(gui, monkeypatch):
    """Página de detalhe mostra as posições da trilha."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(
        monkeypatch,
        m,
        lista=[TRILHA_FIXTURE],
        detalhe=TRILHA_FIXTURE,
    )

    resposta = cliente.get("/trilhas/BR Cidadã")
    assert resposta.status_code == 200
    html = resposta.text
    # Verificar se os dados da trilha e posições aparecem
    assert "BR Cidadã" in html
    assert "Analista" in html
    assert "confirmado" in html


# ===== Associar/Remover Posições =====


def test_associar_posicao_chama_cli_corretamente(gui, monkeypatch):
    """POST de associar posição chama o CLI com argumentos corretos."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(monkeypatch, m, lista=[])

    resposta = cliente.post(
        "/trilhas/Teste Trilha/posicoes/associar",
        data={"posicao_id": "42", "papel": "principal", "estado": "pendente"},
    )
    assert resposta.status_code == 200

    # Verificar se o CLI foi chamado com os argumentos corretos
    associar = [c for c in chamadas if c["args"][:2] == ["trilha", "adicionar-posicao"]]
    assert len(associar) == 1
    args = associar[0]["args"]
    assert args[2] == "Teste Trilha"
    assert args[3] == "42"
    assert "--papel" in args
    assert "principal" in args
    assert "--estado" in args
    assert "pendente" in args


def test_remover_posicao_chama_cli_corretamente(gui, monkeypatch):
    """DELETE de remover posição chama o CLI com argumentos corretos."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(monkeypatch, m, lista=[], remover=True)

    resposta = cliente.delete("/trilhas/Teste Trilha/1/remover")
    assert resposta.status_code == 200

    # Verificar se o CLI foi chamado com os argumentos corretos
    remover = [c for c in chamadas if c["args"][:2] == ["trilha", "remover-posicao"]]
    assert len(remover) == 1
    args = remover[0]["args"]
    assert args[2] == "Teste Trilha"
    assert args[3] == "1"


# ===== Erros =====


def test_detalhe_trilha_inexistente_mostra_erro(gui, monkeypatch):
    """Detalhe de trilha inexistente mostra erro honesto."""
    m, cliente, _ = gui
    _falso_cli_trilhas(monkeypatch, m, lista=[], exit_code=2, saida="")

    resposta = cliente.get("/trilhas/Trilha Inexistente")
    assert resposta.status_code == 200
    # Deve mostrar mensagem de erro do CLI (stderr)
    html = resposta.text
    assert "falhou de verdade" in html.lower() or "erro" in html.lower()
    # Deve conter o elemento de erro
    assert "saida-status erro" in html


def test_formulario_criar_sem_nome_retorna_erro(gui, monkeypatch):
    """Formulário rejeita criação sem nome."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(monkeypatch, m, lista=[])

    resposta = cliente.post(
        "/trilhas",
        data={"nome": "", "escolaridade": ""},
    )
    # Deve retornar 422 (validação) ou 200 com erro no HTML
    assert resposta.status_code in [200, 422]
    # CLI não deve ser chamado quando validação falha
    criar = [c for c in chamadas if c["args"][:2] == ["trilha", "criar"]]
    assert len(criar) == 0


# ===== API de Posições =====


def test_api_posicoes_disponiveis_retorna_json(gui, monkeypatch):
    """API de posições disponíveis retorna JSON."""
    m, cliente, _ = gui

    # Mock do acesso direto ao banco - substituir _posicoes_disponiveis
    import athenai.gui.main as gui_main
    monkeypatch.setattr(
        gui_main,
        "_posicoes_disponiveis",
        lambda: (
            [
                {
                    "id": 1,
                    "nome": "Analista",
                    "edital": "brazil-2024-v1",
                    "orgao": "Ministério da Educação",
                    "versao": "v1",
                    "escolaridade_exigida": "Superior",
                }
            ],
            None,
        ),
    )

    resposta = cliente.get("/trilhas/posicoes")
    assert resposta.status_code == 200
    dados = resposta.json()
    assert "posicoes" in dados
    assert dados["total"] == 1
    assert dados["posicoes"][0]["nome"] == "Analista"


def test_api_busca_posicoes_com_filtro(gui, monkeypatch):
    """API de busca filtra posições por query."""
    m, cliente, _ = gui

    posicoes = [
        {
            "id": 1,
            "nome": "Analista de Sistemas",
            "edital": "brazil-2024-v1",
            "orgao": "Ministério da Educação",
            "versao": "v1",
            "escolaridade_exigida": "Superior",
        },
        {
            "id": 2,
            "nome": "Técnico em TI",
            "edital": "brazil-2024-v2",
            "orgao": "Ministério da Ciência",
            "versao": "v1",
            "escolaridade_exigida": "Técnico",
        },
    ]

    import athenai.gui.main as gui_main
    monkeypatch.setattr(gui_main, "_posicoes_disponiveis", lambda: (posicoes, None))

    resposta = cliente.get("/trilhas/posicoes?q=sistema")
    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["total"] == 1
    assert "Sistema" in dados["posicoes"][0]["nome"]


def test_posicoes_disponiveis_delega_a_cli(gui, monkeypatch):
    """A GUI não consulta o banco: o quadro vem de `trilha posicoes --json`."""
    m, cliente, _ = gui

    posicoes = [
        {
            "id": 1,
            "nome": "Recenseador",
            "edital": "IBGE-2026",
            "orgao": "IBGE — Recenseador",
            "versao": 1,
            "escolaridade_exigida": "Ensino Médio",
        }
    ]
    chamadas: list[list[str]] = []

    def fake_cli(args, timeout=120):
        chamadas.append(list(args))
        return {
            "exit_code": 0,
            "stdout": json.dumps(posicoes, ensure_ascii=False),
            "stderr": "",
            "success": True,
        }

    monkeypatch.setattr(m, "run_cli", fake_cli)

    resposta = cliente.get("/trilhas/posicoes")
    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["total"] == 1
    assert dados["posicoes"][0]["nome"] == "Recenseador"
    assert ["trilha", "posicoes", "--json"] in chamadas


def test_posicoes_disponiveis_propaga_erro_da_cli(gui, monkeypatch):
    """Falha do subprocesso vira mensagem de erro, sem acesso direto ao banco."""
    m, cliente, _ = gui

    def fake_cli(args, timeout=120):
        return {
            "exit_code": 2,
            "stdout": "",
            "stderr": "banco indisponível",
            "success": False,
        }

    monkeypatch.setattr(m, "run_cli", fake_cli)

    resposta = cliente.get("/trilhas/posicoes")
    assert resposta.status_code == 200
    dados = resposta.json()
    assert dados["erro"] == "Erro ao listar posições: banco indisponível"
    assert "posicoes" not in dados


# ===== Edição de trilhas =====


def test_formulario_editar_carregado_via_htmx(gui, monkeypatch):
    """O formulário de edição é carregado via HTMX com dados da trilha."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(
        monkeypatch,
        m,
        lista=[TRILHA_FIXTURE],
        detalhe=TRILHA_FIXTURE,
    )

    resposta = cliente.get("/trilhas/_form-editar/BR Cidad%C3%A3")
    assert resposta.status_code == 200
    html = resposta.text
    # Verificar se o formulário tem o endpoint correto (nome sem encoding no template)
    assert 'action="/trilhas/BR Cidadã/editar"' in html
    assert 'name="nome"' in html
    assert 'value="BR Cidadã"' in html
    assert 'name="escolaridade"' in html
    assert 'value="Superior"' in html
    # Campo hidden nome_atual
    assert 'name="nome_atual"' in html
    assert 'value="BR Cidadã"' in html
    # Cancelar volta para a lista sem submeter (lote 1.2)
    assert "Cancelar" in html
    assert "window.location.href='/trilhas'" in html


def test_editar_trilha_chama_cli_corretamente(gui, monkeypatch):
    """POST de edição de trilha chama o CLI com argumentos corretos."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(
        monkeypatch,
        m,
        lista=[TRILHA_FIXTURE],
        detalhe=TRILHA_FIXTURE,
    )

    resposta = cliente.post(
        "/trilhas/BR Cidad%C3%A3/editar",
        data={"nome_atual": "BR Cidadã", "nome": "BR Cidadã Atualizada", "escolaridade": "Médio"},
    )
    assert resposta.status_code == 200

    editar = [c for c in chamadas if c["args"][:2] == ["trilha", "editar"]]
    assert len(editar) == 1
    args = editar[0]["args"]
    assert args[2] == "BR Cidadã"  # nome_atual vem do path
    assert "--nome" in args
    assert "BR Cidadã Atualizada" in args
    assert "--escolaridade" in args
    assert "Médio" in args


def test_editar_trilha_apenas_nome(gui, monkeypatch):
    """Edição apenas do nome (escolaridade mantida) - omitindo escolaridade no form."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(
        monkeypatch,
        m,
        lista=[TRILHA_FIXTURE],
        detalhe=TRILHA_FIXTURE,
    )

    resposta = cliente.post(
        "/trilhas/BR Cidad%C3%A3/editar",
        data={"nome_atual": "BR Cidadã", "nome": "Novo Nome"},
    )
    assert resposta.status_code == 200

    editar = [c for c in chamadas if c["args"][:2] == ["trilha", "editar"]]
    assert len(editar) == 1
    args = editar[0]["args"]
    assert args[2] == "BR Cidadã"
    assert "--nome" in args
    assert "Novo Nome" in args
    # --escolaridade NÃO deve estar presente quando vazio
    assert "--escolaridade" not in args


def test_editar_trilha_apenas_escolaridade(gui, monkeypatch):
    """Nome igual ao atual: CLI recebe só --escolaridade (sem --nome)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_trilhas(
        monkeypatch, m, lista=[TRILHA_FIXTURE], detalhe=TRILHA_FIXTURE,
    )

    resposta = cliente.post(
        "/trilhas/BR Cidad%C3%A3/editar",
        data={"nome_atual": "BR Cidadã", "nome": "BR Cidadã", "escolaridade": "Médio"},
    )
    assert resposta.status_code == 200
    # sucesso volta para a página de trilhas (não fragmento cru de cmd_result)
    assert "BR Cidadã" in resposta.text

    editar = [c for c in chamadas if c["args"][:2] == ["trilha", "editar"]]
    assert len(editar) == 1
    args = editar[0]["args"]
    assert "--nome" not in args
    assert "--escolaridade" in args and "Médio" in args


def test_editar_trilha_nome_duplicado_mostra_erro(gui, monkeypatch):
    """CLI recusando (nome duplicado): a página volta com o erro visível."""
    m, cliente, _ = gui
    _falso_cli_trilhas(
        monkeypatch, m, lista=[TRILHA_FIXTURE], detalhe=TRILHA_FIXTURE,
        exit_code=2, saida="Erro: já existe uma trilha com esse nome",
    )

    resposta = cliente.post(
        "/trilhas/BR Cidad%C3%A3/editar",
        data={"nome_atual": "BR Cidadã", "nome": "Outra Trilha", "escolaridade": "Médio"},
    )
    assert resposta.status_code == 200
    assert "já existe uma trilha com esse nome" in resposta.text


def test_formulario_editar_trilha_inexistente_mostra_erro(gui, monkeypatch):
    """GET do formulário de edição para trilha inexistente mostra erro honesto."""
    m, cliente, _ = gui
    _falso_cli_trilhas(monkeypatch, m, lista=[], detalhe=None, exit_code=2, saida="")

    resposta = cliente.get("/trilhas/_form-editar/Inexistente")
    assert resposta.status_code == 200
    html = resposta.text
    # Deve mostrar o erro vindo do CLI
    assert "falhou de verdade" in html.lower() or "erro" in html.lower()
    # O template usa 'texto' para a mensagem de erro
    assert "alerta-erro" in html or "erro" in html.lower()


def test_editar_trilha_inexistente_mostra_erro(gui, monkeypatch):
    """POST de edição para trilha inexistente mostra erro honesto."""
    m, cliente, _ = gui
    _falso_cli_trilhas(monkeypatch, m, lista=[], detalhe=None, exit_code=2, saida="")

    resposta = cliente.post(
        "/trilhas/Inexistente/editar",
        data={"nome_atual": "Inexistente", "nome": "Novo", "escolaridade": "Superior"},
    )
    assert resposta.status_code == 200
    html = resposta.text
    assert "falhou de verdade" in html.lower() or "erro" in html.lower()
    # página completa de trilhas com alerta de erro (padrão de trilhas_criar),
    # não o fragmento cru de cmd_result
    assert "alerta-erro" in html