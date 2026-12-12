"""GUI do Coordenador (ADR-011 §5.1) — camada fina sobre o CLI.

- a página `/coordenador` abre, mostra saúde e caixa de entrada;
- os botões disparam `athenai coordenador rodar` (e dry-run) via `run_cli`;
- falha do CLI aparece como erro honesto, nunca como sucesso.

O `run_cli` é substituído por um falso: nenhum subprocesso, nenhum banco
real (banco temporário do fixture, como em test_gui.py).
"""

from __future__ import annotations

import importlib
import json
import os

import pytest

from athenai.core.database import Base, make_engine

# modelos registrados no metadata (create_all do banco temporário da GUI)
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.focus.models  # noqa: F401
import athenai.coordenador.models  # noqa: F401

CAIXA_VAZIA = {
    "saude": {
        "ultima_execucao": None,
        "pendentes": 0,
        "erros_recentes": [],
        "pausa": {"pausada": False, "pausada_em": None,
                  "pausada_por": None, "motivo": None},
    },
    "propostas": [],
}

CAIXA_PAUSADA = {
    "saude": {
        "ultima_execucao": {
            "id": 1,
            "gatilho": "cli",
            "iniciado_em": "2026-12-12T10:00:00+00:00",
            "terminado_em": "2026-12-12T10:00:01+00:00",
            "resultado": "pausada",
            "resumo": {"pausada": True, "propostas_novas": 0},
            "erro": None,
        },
        "pendentes": 0,
        "erros_recentes": [],
        "pausa": {"pausada": True, "pausada_em": "2026-12-12T09:00:00+00:00",
                  "pausada_por": "usuario", "motivo": "prova próxima"},
    },
    "propostas": [],
}

CAIXA_COM_PROPOSTA = {
    "saude": {
        "ultima_execucao": {
            "id": 1,
            "gatilho": "cli",
            "iniciado_em": "2026-12-12T10:00:00+00:00",
            "terminado_em": "2026-12-12T10:00:01+00:00",
            "resultado": "ok",
            "resumo": {"propostas_novas": 1, "atualizadas": 0,
                       "obsoletas": 0, "pendentes": 1},
            "erro": None,
        },
        "pendentes": 1,
        "erros_recentes": [],
    },
    "propostas": [
        {
            "id": 7,
            "tipo": "bloco_adiado",
            "nivel": "pergunta",
            "estado": "pendente",
            "titulo": "Bloco adiado: Língua Portuguesa — Concordância verbal",
            "justificativa": "A resposta muda a sequência do ciclo.",
            "evidencias": [
                {"origem": "study_block", "data": "2026-12-12",
                 "resumo": "Bloco #3 adiado", "confianca": "alta"}
            ],
            "acao": {"tipo": "perguntar_reagendamento", "params": {"bloco_id": 3}},
            "reversivel": True,
            "fingerprint": "abcdef0123456789abcdef0123456789",
            "validade": "2026-12-19T10:00:00+00:00",
            "criado_em": "2026-12-12T10:00:01+00:00",
            "decidido_em": None,
        }
    ],
}


@pytest.fixture()
def gui(tmp_path, monkeypatch):
    """Módulo da GUI apontando para banco temporário + TestClient."""
    original = os.environ.get("ATHENAI_DB_PATH")
    db = tmp_path / "gui_coord.db"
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


def _falso_cli(monkeypatch, m, payload: dict | None, exit_code: int = 0,
               stderr: str = "", acao_texto: str = "tick executado: 0 proposta(s)"):
    """Substitui o subprocesso do CLI por uma resposta fixa.

    Chamadas de ação (`rodar`, `pausar`, `retomar`) devolvem `acao_texto`
    (texto corrido, como o CLI real); as demais devolvem o JSON de `payload`.
    """
    chamadas: list[list[str]] = []

    def fake(args, timeout: int = 120, *, etapa: str | None = None):
        chamadas.append(list(args))
        if exit_code != 0:
            stdout = ""                      # CLI real: falha não imprime stdout
        elif list(args[:2]) in (
            ["coordenador", "rodar"],
            ["coordenador", "pausar"],
            ["coordenador", "retomar"],
            ["coordenador", "responder"],
            ["coordenador", "desfazer"],
        ):
            stdout = acao_texto
        else:
            stdout = json.dumps(payload, ensure_ascii=False) if payload else ""
        return {
            "exit_code": exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "success": exit_code == 0,
        }

    monkeypatch.setattr(m, "run_cli", fake)
    return chamadas


def test_pagina_abre_e_pede_a_caixa_ao_cli(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, CAIXA_VAZIA)

    resp = cliente.get("/coordenador")
    assert resp.status_code == 200
    assert "Coordenador de estudos" in resp.text
    assert chamadas == [["coordenador", "caixa", "--json", "--estado", "todos"]]


def test_pagina_renderiza_proposta_com_evidencias(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(monkeypatch, m, CAIXA_COM_PROPOSTA)

    resp = cliente.get("/coordenador")
    assert resp.status_code == 200
    assert "Bloco adiado: Língua Portuguesa" in resp.text
    assert "perguntar_reagendamento" in resp.text
    assert "não executada" in resp.text          # etapa 1: nada é executado
    assert "estudo" in resp.text or "study_block" in resp.text
    assert "Última execução" in resp.text
    assert "Pendentes aguardando decisão" in resp.text


def test_botao_rodar_dispara_tick(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, CAIXA_VAZIA)

    resp = cliente.post("/coordenador/rodar")
    assert resp.status_code == 200
    assert ["coordenador", "rodar"] in chamadas       # tick disparado via CLI
    assert "tick executado" in resp.text              # resultado honesto exibido


def test_botao_dry_run_dispara_tick_sem_gravar(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, CAIXA_VAZIA)

    resp = cliente.post("/coordenador/rodar/dry-run")
    assert resp.status_code == 200
    assert ["coordenador", "rodar", "--dry-run"] in chamadas


def test_falha_do_cli_vira_erro_honesto(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(
        monkeypatch, m, None, exit_code=1,
        stderr="no such table: coordinator_run",
    )

    resp = cliente.post("/coordenador/rodar")
    assert resp.status_code == 200
    assert "no such table: coordinator_run" in resp.text   # erro visível
    assert "tick executado" not in resp.text               # nunca sucesso falso
    assert ["coordenador", "rodar"] in chamadas


# ============================================ etapa 2: pausa global (§10.4)


def test_botao_pausar_e_retomar_disparam_cli(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, CAIXA_VAZIA,
                          acao_texto="Coordenador pausado — ações autônomas "
                                     "ficam suspensas.")

    resp = cliente.post("/coordenador/pausar")
    assert resp.status_code == 200
    assert ["coordenador", "pausar"] in chamadas
    assert "pausado" in resp.text

    chamadas.clear()
    resp = cliente.post("/coordenador/retomar")
    assert resp.status_code == 200
    assert ["coordenador", "retomar"] in chamadas


def test_pagina_mostra_pausa_ativa(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(monkeypatch, m, CAIXA_PAUSADA)

    resp = cliente.get("/coordenador")
    assert resp.status_code == 200
    assert "Coordenador pausado" in resp.text      # aviso de pausa
    assert "prova próxima" in resp.text            # motivo exibido
    assert "pausada" in resp.text                  # badge da última execução


def test_falha_do_pausar_vira_erro_honesto(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(monkeypatch, m, None, exit_code=1,
               stderr="falha de banco de dados")

    resp = cliente.post("/coordenador/pausar")
    assert resp.status_code == 200
    assert "falha de banco de dados" in resp.text   # erro visível
    assert "Coordenador pausado" not in resp.text   # nunca sucesso falso


# ============================================ etapa 3: perguntas (§3.5)


def test_pagina_mostra_formulario_de_resposta_na_pergunta(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(monkeypatch, m, CAIXA_COM_PROPOSTA)

    resp = cliente.get("/coordenador")
    assert resp.status_code == 200
    assert "/coordenador/pergunta/responder" in resp.text
    assert "Não sei" in resp.text
    assert "reagendar" in resp.text.lower()


def test_responder_texto_dispara_cli(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, CAIXA_VAZIA,
                          acao_texto="Pergunta #7 respondida (substantiva)")

    resp = cliente.post(
        "/coordenador/pergunta/responder",
        data={"id": 7, "acao": "responder", "resposta": "reagendar"},
    )
    assert resp.status_code == 200
    assert ["coordenador", "responder", "7", "--json", "--resposta", "reagendar"] in chamadas
    assert "respondida" in resp.text


def test_responder_nao_sei_e_pular_disparam_cli(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, CAIXA_VAZIA)

    resp = cliente.post(
        "/coordenador/pergunta/responder",
        data={"id": 7, "acao": "nao_sei", "resposta": ""},
    )
    assert resp.status_code == 200
    assert ["coordenador", "responder", "7", "--json", "--nao-sei"] in chamadas

    chamadas.clear()
    resp = cliente.post(
        "/coordenador/pergunta/responder",
        data={"id": 7, "acao": "pular", "resposta": ""},
    )
    assert resp.status_code == 200
    assert ["coordenador", "responder", "7", "--json", "--pular"] in chamadas


# ============================================ etapa 4: desfazer nível 2 (§10.6)

CAIXA_NIVEL2_APLICADA = {
    "saude": {
        "ultima_execucao": {
            "id": 2, "gatilho": "cli",
            "iniciado_em": "2026-12-12T10:00:00+00:00",
            "terminado_em": "2026-12-12T10:00:01+00:00",
            "resultado": "ok",
            "resumo": {"propostas_novas": 0, "executadas_nivel_2": 1, "pendentes": 0},
            "erro": None,
        },
        "pendentes": 0,
        "perguntas_abertas": 0,
        "perguntas_hoje": 0,
        "erros_recentes": [],
        "pausa": {"pausada": False, "pausada_em": None,
                  "pausada_por": None, "motivo": None},
    },
    "propostas": [
        {
            "id": 9, "tipo": "bloco_adiado", "nivel": "2", "estado": "aplicada",
            "titulo": "Bloco adiado há mais de 7 dias: Língua Portuguesa",
            "justificativa": "Reagendamento automático reversível.",
            "evidencias": [{"origem": "study_block", "data": "2026-12-12",
                            "resumo": "Bloco #3 adiado", "confianca": "alta"}],
            "acao": {"tipo": "reagendar_bloco_adiado", "params": {"bloco_id": 3}},
            "reversivel": True,
            "fingerprint": "abcdef0123456789abcdef0123456789",
            "validade": "2026-12-19T10:00:00+00:00",
            "criado_em": "2026-12-12T10:00:01+00:00",
            "decidido_em": "2026-12-12T10:00:01+00:00",
            "resposta_tipo": None, "resposta_texto": None,
        }
    ],
}


def test_pagina_mostra_botao_desfazer_na_aplicada_nivel2(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(monkeypatch, m, CAIXA_NIVEL2_APLICADA)

    resp = cliente.get("/coordenador")
    assert resp.status_code == 200
    assert "/coordenador/desfazer" in resp.text
    assert "Desfazer" in resp.text


def test_desfazer_dispara_cli(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, CAIXA_VAZIA,
                          acao_texto="Proposta #9 desfeita")

    resp = cliente.post("/coordenador/desfazer", data={"id": 9})
    assert resp.status_code == 200
    assert ["coordenador", "desfazer", "9", "--json"] in chamadas
    assert "desfeita" in resp.text
