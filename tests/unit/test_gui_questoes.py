"""Testes da página de questões — Fase 3 (GEMINI 10, 16.3).

Cobrem: seletor legível no lugar de IDs técnicos, estado vazio honesto,
aviso amigável quando a seleção falta, e a regra de a GUI não consultar o
banco (tudo vem de `athenai questoes listar|tentativas --json`).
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
    db = tmp_path / "gui_questoes.db"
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


def _falso_cli_questoes(monkeypatch, m, *, questoes=None, tentativas=None,
                        desempenho="", exit_code=0, stderr=""):
    """Substitui o subprocesso do CLI por respostas fixas para questões."""
    chamadas: list[list[str]] = []

    def fake(args, timeout=120):
        chamadas.append(list(args))
        if exit_code != 0:
            corpo = ""
        elif args[:2] == ["questoes", "listar"]:
            corpo = json.dumps(questoes or [], ensure_ascii=False)
        elif args[:2] == ["questoes", "tentativas"]:
            corpo = json.dumps(tentativas or [], ensure_ascii=False)
        elif args[:2] == ["questoes", "desempenho"]:
            corpo = desempenho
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


QUESTAO_FIXTURE = {
    "id": 7,
    "label": "Língua Portuguesa · Concordância verbal — Cebraspe · 2026 · IBGE: "
    "Assinale a opção em que há concordância verbal correta…",
    "disciplina": "Língua Portuguesa",
    "assunto": "Concordância verbal",
    "banca": "Cebraspe",
    "ano": 2026,
    "orgao": "IBGE",
    "cargo": "Recenseador",
}

TENTATIVA_FIXTURE = {
    "id": 12,
    "questao_id": 7,
    "questao_label": "Língua Portuguesa · Concordância verbal",
    "label": "#12 · ERRO · 05/12/2026 10:32 · causa: desconhecimento · "
    "Língua Portuguesa · Concordância verbal",
    "resultado": "ERRO",
    "causa": "desconhecimento",
    "data": "05/12/2026 10:32",
}


# ===== Página =====


def test_pagina_questoes_mostra_seletor_legivel(gui, monkeypatch):
    """Os três campos de ID viram <select> com rótulo legível e id como value."""
    m, cliente, _ = gui
    _falso_cli_questoes(
        monkeypatch, m, questoes=[QUESTAO_FIXTURE], tentativas=[TENTATIVA_FIXTURE]
    )

    html = cliente.get("/questoes").text

    # seletor de questão: valor é o id, texto é o rótulo
    assert 'name="questao_id"' in html
    assert '<option value="7">' in html
    assert QUESTAO_FIXTURE["label"] in html
    # seletor de tentativa para o Registrar Erro
    assert 'name="attempt_id"' in html
    assert '<option value="12">' in html
    assert TENTATIVA_FIXTURE["label"] in html
    # questão opcional do card do professor também vira seletor
    assert 'name="questao"' in html
    # nenhum placeholder de ID técnico sobra
    assert "ID questão" not in html
    assert "ID tentativa" not in html
    assert "ID Questão" not in html


def test_pagina_questoes_estado_vazio_honesto(gui, monkeypatch):
    """Sem questões e sem erros, a página diz o estado e o próximo passo."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, questoes=[], tentativas=[])

    html = cliente.get("/questoes").text

    assert "Nenhuma questão no banco" in html
    assert "Importe um JSON" in html
    assert "Nenhuma resposta errada registrada" in html


def test_pagina_questoes_vem_do_cli(gui, monkeypatch):
    """A GUI não consulta o banco: listagens vêm de `questoes ... --json`."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(
        monkeypatch, m, questoes=[QUESTAO_FIXTURE], tentativas=[TENTATIVA_FIXTURE]
    )

    cliente.get("/questoes")

    assert ["questoes", "listar", "--json", "--limite", "200"] in chamadas
    assert [
        "questoes",
        "tentativas",
        "--json",
        "--apenas-erros",
        "--limite",
        "20",
    ] in chamadas


def test_pagina_questoes_aviso_quando_cli_falha(gui, monkeypatch):
    """Falha do listador aparece como aviso na página, sem quebrar o resto."""
    m, cliente, _ = gui
    _falso_cli_questoes(
        monkeypatch, m, exit_code=2, stderr="banco indisponível", desempenho=""
    )

    html = cliente.get("/questoes").text

    assert "banco indisponível" in html
    assert "chip-warn" in html


def test_pagina_questoes_sem_recurso_remoto(gui, monkeypatch):
    """Página não carrega recursos de CDN."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m)
    html = cliente.get("/questoes").text
    externos = re.findall(r'(?:src|href)="(https?://[^"]+)"', html)
    assert externos == [], f"recursos externos: {externos}"


# ===== Ações =====


def test_responder_sem_selecao_devolve_aviso_amigavel(gui, monkeypatch):
    """Seleção vazia não vira 422: aviso amigável no alvo do HTMX."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post(
        "/questoes/responder",
        data={"questao_id": "", "resposta": "B", "assistencia": "independente"},
    )

    assert resposta.status_code == 200
    assert "Selecione uma questão" in resposta.text
    assert not any(c[:2] == ["questoes", "responder"] for c in chamadas)


def test_responder_com_selecao_chama_cli(gui, monkeypatch):
    """Com questão escolhida, o CLI recebe o id (que era o value da opção)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post(
        "/questoes/responder",
        data={"questao_id": "7", "resposta": "B", "assistencia": "com_ajuda"},
    )

    assert resposta.status_code == 200
    assert ["questoes", "responder", "7", "B", "--assistencia", "com_ajuda"] in chamadas
    assert "concluído" in resposta.text


def test_erro_sem_tentativa_devolve_aviso_amigavel(gui, monkeypatch):
    """Registrar Erro sem seleção também vira aviso, não 422."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post(
        "/questoes/erro",
        data={"attempt_id": "", "causa": "leitura", "origem": "confirmada"},
    )

    assert resposta.status_code == 200
    assert "Selecione uma tentativa" in resposta.text
    assert not any(c[:2] == ["questoes", "erro"] for c in chamadas)


def test_professor_com_questao_vazia_nao_envia_id(gui, monkeypatch):
    """A questão opcional vazia do card do professor não vira --questao."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post(
        "/questoes/professor",
        data={
            "tipo": "aula",
            "disciplina": "Português",
            "assunto": "concordância",
            "questao": "",
            "tipo_desafio": "",
        },
    )

    assert resposta.status_code == 200
    professor = [c for c in chamadas if c[:2] == ["questoes", "professor"]]
    assert len(professor) == 1
    assert "--questao" not in professor[0]


def test_professor_com_questao_escolhida_envia_id(gui, monkeypatch):
    """Com questão escolhida no seletor, o id vai para o CLI."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    cliente.post(
        "/questoes/professor",
        data={
            "tipo": "desafio",
            "disciplina": "Português",
            "assunto": "",
            "questao": "7",
            "tipo_desafio": "tentar_antes",
        },
    )

    professor = [c for c in chamadas if c[:2] == ["questoes", "professor"]]
    assert len(professor) == 1
    assert "--questao" in professor[0]
    assert professor[0][professor[0].index("--questao") + 1] == "7"
