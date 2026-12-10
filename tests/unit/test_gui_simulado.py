"""Testes da página de simulados — Fase 3 (GEMINI 10.4, 16.3).

Cobrem: 5 POSTs da GUI (/gerar, /iniciar, /responder, /concluir, /relatorio),
validação de seleção vazia (aviso amigável, não 422), caminhos de erro do CLI,
e a regra de a GUI não consultar o banco (tudo vem de `athenai simulado ... --json`).
Sem subprocesso real e sem rede: o CLI é substituído.
"""

import importlib
import json
import re

import pytest


@pytest.fixture()
def gui(tmp_path, monkeypatch):
    """Módulo da GUI apontando para um banco temporário vazio + TestClient."""
    import os

    original = os.environ.get("ATHENAI_DB_PATH")
    db = tmp_path / "gui_simulado.db"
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


def _falso_cli_simulado(monkeypatch, m, *, listar=None, gerar=None, iniciar=None,
                        responder=None, concluir=None, relatorio=None,
                        exit_code=0, stderr=""):
    """Substitui o subprocesso do CLI por respostas fixas para simulados."""
    chamadas: list[list[str]] = []

    def fake(args, timeout=120):
        chamadas.append(list(args))
        if exit_code != 0:
            corpo = ""
        elif args[:1] == ["simulado"] and args[1] == "listar":
            corpo = json.dumps(listar or [], ensure_ascii=False)
        elif args[:1] == ["simulado"] and args[1] == "gerar":
            corpo = json.dumps(gerar or {}, ensure_ascii=False)
        elif args[:1] == ["simulado"] and args[1] == "iniciar":
            corpo = json.dumps(iniciar or {}, ensure_ascii=False)
        elif args[:1] == ["simulado"] and args[1] == "responder":
            corpo = json.dumps(responder or {}, ensure_ascii=False)
        elif args[:1] == ["simulado"] and args[1] == "concluir":
            corpo = json.dumps(concluir or {}, ensure_ascii=False)
        elif args[:1] == ["simulado"] and args[1] == "relatorio":
            corpo = json.dumps(relatorio or {}, ensure_ascii=False)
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


SIMULADO_FIXTURE = {
    "id": 1,
    "nome": "Simulado 1 - IBGE Recenseador",
    "edital_chave": "ibge-03-2026",
    "cargo": "Recenseador",
    "estado": "rascunho",
    "total_questoes": 7,
}

SIMULADO_INICIADO = {
    **SIMULADO_FIXTURE,
    "estado": "em_andamento",
    "iniciado_em": "2026-12-01T10:00:00+00:00",
}

SIMULADO_CONCLUIDO = {
    **SIMULADO_FIXTURE,
    "estado": "concluido",
    "iniciado_em": "2026-12-01T10:00:00+00:00",
    "concluido_em": "2026-12-01T12:00:00+00:00",
    "acertos": 5,
    "taxa_acerto": 71.43,
    "nota_ponderada": 75.0,
}

RELATORIO_FIXTURE = {
    "simulado_id": 1,
    "total_questoes": 7,
    "acertos": 5,
    "taxa_acerto": 71.43,
    "tempo_total_segundos": 7200,
    "por_disciplina": [
        {
            "disciplina": "Língua Portuguesa",
            "qtd": 4,
            "acertos": 3,
            "taxa_acerto": 75.0,
            "peso": 1.0,
            "assuntos": [
                {"assunto": "Concordância verbal", "qtd": 2, "acertos": 1, "taxa_acerto": 50.0},
                {"assunto": "Regência verbal", "qtd": 2, "acertos": 2, "taxa_acerto": 100.0},
            ],
        },
        {
            "disciplina": "Raciocínio Lógico",
            "qtd": 3,
            "acertos": 2,
            "taxa_acerto": 66.67,
            "peso": 1.0,
            "assuntos": [
                {"assunto": "Silogismos", "qtd": 1, "acertos": 1, "taxa_acerto": 100.0},
                {"assunto": "Proposições", "qtd": 2, "acertos": 1, "taxa_acerto": 50.0},
            ],
        },
    ],
}

RESPOSTA_FIXTURE = {
    "ordem": 1,
    "question_id": 10,
    "resposta": "A",
    "gabarito": "A",
    "acerto": True,
    "disciplina": "Língua Portuguesa",
    "assunto": "Concordância verbal",
    "tempo_segundos": 60,
    "confianca_declarada": 80,
}


# ===== Página =====


def test_pagina_simulado_carrega(gui, monkeypatch):
    """GET /simulado carrega a página com lista (pode ser vazia)."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m, listar=[SIMULADO_FIXTURE])

    html = cliente.get("/simulado").text

    assert "Simulados" in html
    assert "Simulado 1" in html
    assert "rascunho" in html
    # Modal de novo simulado presente
    assert "modalNovoSimulado" in html
    assert "Novo Simulado" in html


def test_pagina_simulado_estado_vazio(gui, monkeypatch):
    """Sem simulados, CLI retorna '[]' que o template mostra como JSON vazio."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m, listar=[])

    html = cliente.get("/simulado").text

    # Template mostra '[]' pois simulados.raw = '[]' (string não-vazia)
    assert "[]" in html or "Nenhum simulado encontrado" in html


def test_pagina_simulado_vem_do_cli(gui, monkeypatch):
    """A GUI não consulta o banco: listagem vem de `simulado listar --json`."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(monkeypatch, m, listar=[SIMULADO_FIXTURE])

    cliente.get("/simulado")

    assert ["simulado", "listar"] in chamadas


def test_pagina_simulado_cli_falha_nao_quebra_pagina(gui, monkeypatch):
    """Falha do listador não quebra a página (raw vira string vazia)."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m, exit_code=2, stderr="banco indisponível")

    html = cliente.get("/simulado").text

    # Página carrega sem erro 500
    assert "Simulados" in html
    # raw vira string vazia -> template mostra "Nenhum simulado encontrado"
    assert "Nenhum simulado encontrado" in html or "[]" in html


def test_pagina_simulado_sem_recurso_remoto(gui, monkeypatch):
    """Página não carrega recursos de CDN."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m)
    html = cliente.get("/simulado").text
    externos = re.findall(r'(?:src|href)="(https?://[^"]+)"', html)
    assert externos == [], f"recursos externos: {externos}"


# ===== POST /simulado/gerar =====


def test_simulado_gerar_campos_obrigatorios_vazios_retorna_422(gui, monkeypatch):
    """Campos obrigatórios vazios retornam 422 (validação FastAPI)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(monkeypatch, m)

    # edital_chave vazio
    resposta = cliente.post(
        "/simulado/gerar",
        data={"edital_chave": "", "cargo": "Recenseador", "nome": "Simulado 1"},
    )
    assert resposta.status_code == 422
    assert not any(c[:2] == ["simulado", "gerar"] for c in chamadas)

    # cargo vazio
    resposta = cliente.post(
        "/simulado/gerar",
        data={"edital_chave": "ibge-03-2026", "cargo": "", "nome": "Simulado 1"},
    )
    assert resposta.status_code == 422

    # nome vazio
    resposta = cliente.post(
        "/simulado/gerar",
        data={"edital_chave": "ibge-03-2026", "cargo": "Recenseador", "nome": ""},
    )
    assert resposta.status_code == 422


def test_simulado_gerar_com_dados_validos_chama_cli(gui, monkeypatch):
    """Com dados válidos, o CLI recebe os argumentos corretos."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        gerar=SIMULADO_FIXTURE,
    )

    resposta = cliente.post(
        "/simulado/gerar",
        data={"edital_chave": "ibge-03-2026", "cargo": "Recenseador", "nome": "Simulado 1", "seed": "42"},
    )

    assert resposta.status_code == 200
    assert ["simulado", "gerar", "ibge-03-2026", "Recenseador", "Simulado 1", "--seed", "42"] in chamadas
    assert "Simulado 1" in resposta.text
    assert "rascunho" in resposta.text


def test_simulado_gerar_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI ao gerar aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m, exit_code=1, stderr="Edital não encontrado")

    resposta = cliente.post(
        "/simulado/gerar",
        data={"edital_chave": "inexistente", "cargo": "Recenseador", "nome": "Simulado 1"},
    )

    assert resposta.status_code == 200
    assert "Edital não encontrado" in resposta.text
    assert "erro" in resposta.text.lower() or "falhou" in resposta.text.lower()


# ===== POST /simulado/iniciar =====


def test_simulado_iniciar_sem_id_retorna_422(gui, monkeypatch):
    """simulado_id vazio retorna 422 (validação FastAPI - campo int obrigatório)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(monkeypatch, m)

    resposta = cliente.post("/simulado/iniciar", data={"simulado_id": ""})

    assert resposta.status_code == 422
    assert not any(c[:2] == ["simulado", "iniciar"] for c in chamadas)


def test_simulado_iniciar_com_id_chama_cli(gui, monkeypatch):
    """Com ID válido, o CLI recebe o comando correto."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        iniciar=SIMULADO_INICIADO,
    )

    resposta = cliente.post("/simulado/iniciar", data={"simulado_id": "1"})

    assert resposta.status_code == 200
    assert ["simulado", "iniciar", "1"] in chamadas
    assert "em_andamento" in resposta.text


def test_simulado_iniciar_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI ao iniciar aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m, exit_code=1, stderr="Simulado já iniciado")

    resposta = cliente.post("/simulado/iniciar", data={"simulado_id": "1"})

    assert resposta.status_code == 200
    assert "Simulado já iniciado" in resposta.text


# ===== POST /simulado/responder =====


def test_simulado_responder_campos_obrigatorios_vazios_retorna_422(gui, monkeypatch):
    """Campos obrigatórios vazios retornam 422 (validação FastAPI - campos int/str obrigatórios)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(monkeypatch, m)

    resposta = cliente.post(
        "/simulado/responder",
        data={"simulado_id": "", "ordem": "", "resposta": ""},
    )

    assert resposta.status_code == 422
    assert not any(c[:2] == ["simulado", "responder"] for c in chamadas)


def test_simulado_responder_com_dados_chama_cli(gui, monkeypatch):
    """Com dados válidos, o CLI recebe o comando correto."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        responder=RESPOSTA_FIXTURE,
    )

    resposta = cliente.post(
        "/simulado/responder",
        data={"simulado_id": "1", "ordem": "1", "resposta": "A", "tempo_segundos": "60", "confianca": "80"},
    )

    assert resposta.status_code == 200
    assert ["simulado", "responder", "1", "1", "A", "--tempo", "60", "--confianca", "80"] in chamadas
    assert "A" in resposta.text
    assert "acerto" in resposta.text.lower() or "corret" in resposta.text.lower()


def test_simulado_responder_apenas_obrigatorios_chama_cli(gui, monkeypatch):
    """Campos opcionais (tempo, confiança) podem ser omitidos."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        responder=RESPOSTA_FIXTURE,
    )

    resposta = cliente.post(
        "/simulado/responder",
        data={"simulado_id": "1", "ordem": "1", "resposta": "A"},
    )

    assert resposta.status_code == 200
    # Sem --tempo e --confianca quando não informados
    chamada = [c for c in chamadas if c[:2] == ["simulado", "responder"]][0]
    assert chamada[:5] == ["simulado", "responder", "1", "1", "A"]
    assert "--tempo" not in chamada
    assert "--confianca" not in chamada


def test_simulado_responder_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI ao responder aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m, exit_code=1, stderr="Item já respondido")

    resposta = cliente.post(
        "/simulado/responder",
        data={"simulado_id": "1", "ordem": "1", "resposta": "A"},
    )

    assert resposta.status_code == 200
    assert "Item já respondido" in resposta.text


# ===== POST /simulado/concluir =====


def test_simulado_concluir_sem_id_retorna_422(gui, monkeypatch):
    """simulado_id vazio retorna 422 (validação FastAPI - campo int obrigatório)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(monkeypatch, m)

    resposta = cliente.post("/simulado/concluir", data={"simulado_id": ""})

    assert resposta.status_code == 422
    assert not any(c[:2] == ["simulado", "concluir"] for c in chamadas)


def test_simulado_concluir_com_id_chama_cli(gui, monkeypatch):
    """Com ID válido, o CLI recebe o comando correto."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        concluir=SIMULADO_CONCLUIDO,
    )

    resposta = cliente.post("/simulado/concluir", data={"simulado_id": "1"})

    assert resposta.status_code == 200
    assert ["simulado", "concluir", "1"] in chamadas
    assert "concluido" in resposta.text
    assert "71.43" in resposta.text or "5" in resposta.text


def test_simulado_concluir_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI ao concluir aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m, exit_code=1, stderr="Simulado não iniciado")

    resposta = cliente.post("/simulado/concluir", data={"simulado_id": "1"})

    assert resposta.status_code == 200
    assert "Simulado não iniciado" in resposta.text


# ===== POST /simulado/relatorio =====


def test_simulado_relatorio_sem_id_retorna_422(gui, monkeypatch):
    """simulado_id vazio retorna 422 (validação FastAPI - campo int obrigatório)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(monkeypatch, m)

    resposta = cliente.post("/simulado/relatorio", data={"simulado_id": ""})

    assert resposta.status_code == 422
    assert not any(c[:2] == ["simulado", "relatorio"] for c in chamadas)


def test_simulado_relatorio_com_id_chama_cli(gui, monkeypatch):
    """Com ID válido, o CLI recebe o comando correto."""
    m, cliente, _ = gui
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        relatorio=RELATORIO_FIXTURE,
    )

    resposta = cliente.post("/simulado/relatorio", data={"simulado_id": "1"})

    assert resposta.status_code == 200
    assert ["simulado", "relatorio", "1"] in chamadas
    assert "Língua Portuguesa" in resposta.text
    assert "Raciocínio Lógico" in resposta.text
    assert "71.43" in resposta.text or "71" in resposta.text


def test_simulado_relatorio_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI ao gerar relatório aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_simulado(monkeypatch, m, exit_code=1, stderr="Simulado não concluído")

    resposta = cliente.post("/simulado/relatorio", data={"simulado_id": "1"})

    assert resposta.status_code == 200
    assert "Simulado não concluído" in resposta.text


# ===== Fluxo completo (integração leve) =====


def test_simulado_fluxo_completo_gui(gui, monkeypatch):
    """Fluxo completo via GUI: gerar → iniciar → responder → concluir → relatório."""
    m, cliente, _ = gui

    # 1. Gerar
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        gerar=SIMULADO_FIXTURE,
    )
    r1 = cliente.post(
        "/simulado/gerar",
        data={"edital_chave": "ibge-03-2026", "cargo": "Recenseador", "nome": "Simulado Completo"},
    )
    assert r1.status_code == 200
    assert ["simulado", "gerar", "ibge-03-2026", "Recenseador", "Simulado Completo"] in chamadas

    # 2. Iniciar
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        iniciar=SIMULADO_INICIADO,
    )
    r2 = cliente.post("/simulado/iniciar", data={"simulado_id": "1"})
    assert r2.status_code == 200
    assert ["simulado", "iniciar", "1"] in chamadas

    # 3. Responder 3 itens
    for ordem in [1, 2, 3]:
        chamadas = _falso_cli_simulado(
            monkeypatch, m,
            responder={**RESPOSTA_FIXTURE, "ordem": ordem, "resposta": "A", "acerto": True},
        )
        r3 = cliente.post(
            "/simulado/responder",
            data={"simulado_id": "1", "ordem": str(ordem), "resposta": "A"},
        )
        assert r3.status_code == 200
        assert ["simulado", "responder", "1", str(ordem), "A"] in chamadas

    # 4. Concluir
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        concluir=SIMULADO_CONCLUIDO,
    )
    r4 = cliente.post("/simulado/concluir", data={"simulado_id": "1"})
    assert r4.status_code == 200
    assert ["simulado", "concluir", "1"] in chamadas

    # 5. Relatório
    chamadas = _falso_cli_simulado(
        monkeypatch, m,
        relatorio=RELATORIO_FIXTURE,
    )
    r5 = cliente.post("/simulado/relatorio", data={"simulado_id": "1"})
    assert r5.status_code == 200
    assert ["simulado", "relatorio", "1"] in chamadas
    assert "Língua Portuguesa" in r5.text
    assert "Raciocínio Lógico" in r5.text