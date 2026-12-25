"""`/estudar` — espaço único da sessão de estudo (prompt 02, lote 1).

Cobre as três situações do ADR-010 na página:
- A: sessão em andamento → cabeçalho com rótulo legível, fluxo em cinco
  passos, passo 5 (encerrar) visível;
- B: nenhum ciclo → estado vazio honesto + caminho para criar o ciclo;
- C: ciclo sem sessão → próximo bloco + "Iniciar sessão", sem passo 5.

E as ações HTMX: cada POST dispara o subcomando `athenai ciclo ...`
correto (o CLI é a fonte única) e devolve o fragmento `#estudar-estado`
atualizado; falha do CLI (exit 2) aparece como alerta honesto. O cabeçalho
nunca expõe IDs técnicos (block_id/session_id) e o menu não ganha item.

O `run_cli` é substituído por um falso: nenhum subprocesso, banco sempre
temporário (padrão do test_gui.py) — nunca `storage/athenai.db`.
"""

from __future__ import annotations

import importlib
import json
import os
import re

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

ROTULO_BLOCO = "Língua Portuguesa — Concordância verbal"


@pytest.fixture()
def gui(tmp_path, monkeypatch):
    """Módulo da GUI apontando para um banco temporário vazio + TestClient."""
    original = os.environ.get("ATHENAI_DB_PATH")
    db = tmp_path / "estudar.db"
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


def _estado(*, sessao=None, proximo=None, com_ciclo=True, posicoes=None,
            revisoes=None, revisoes_total=0):
    """Payload no formato de `athenai ciclo status --json` (estado_ciclo)."""
    return {
        "ciclo": {
            "estado": "ativo",
            "edital_identificacao": "IBGE — Teste 2027",
            "cargo": "Recenseador",
            "data_inicio": "01/01/2026",
            "data_prova": "01/03/2026",
            "dias_restantes": 60,
            "concluidos": 0,
            "total_blocos": 5,
            "percentual": 0,
            "pulados": 0,
            "tempo_realizado_min": 0,
            "tempo_planejado_min": 225,
            "horas_revisao": None,
            "horas_simulados": None,
            "bloco_atual": None,
        }
        if com_ciclo
        else None,
        "proximo": proximo,
        "sessao_em_andamento": sessao,
        "sequencia": [],
        "posicoes_disponiveis": posicoes
        if posicoes is not None
        else [
            {"edital": "ibge-03-2026", "cargo": "Recenseador",
             "rotulo": "IBGE — Recenseador"}
        ],
        "revisoes_pendentes": revisoes if revisoes is not None else [],
        "revisoes_pendentes_total": revisoes_total,
        "avisos": [],
    }


def _sessao(dificuldades=None):
    # block_id existe no JSON do CLI, mas NUNCA deve aparecer no HTML
    return {"block_id": 7, "rotulo": ROTULO_BLOCO,
            "disciplina": "Língua Portuguesa",
            "topico": "Concordância verbal",
            "inicio": "14/12/2026 09:00",
            "dificuldades": dificuldades if dificuldades is not None else []}


def _proximo():
    return {
        "block_id": 8,
        "rotulo": ROTULO_BLOCO,
        "disciplina": "Língua Portuguesa",
        "topico": "Concordância verbal",
        "motivo": "Bloco pendente na sequência do ciclo.",
        "duracao_planejada_min": 45,
        "duracao_realizada_min": 0,
        "tipo": "estudo",
        "estado": "pendente",
    }


def _fake_cli(monkeypatch, m, estado, *, estado_apos_acao=None,
              acao_stdout=None, acao_exit=0, acao_stderr="", erros=None):
    """run_cli falso: `ciclo status` devolve o estado; ações, o resultado.

    Depois de qualquer ação, os próximos `ciclo status` devolvem
    `estado_apos_acao` (ou o mesmo estado) — simula a transição real
    (ex.: iniciar sessão → status passa a mostrar a sessão).
    `questoes tentativas` (leitura do lote 5) devolve `erros` e NÃO
    conta como ação — leituras não disparam a transição de estado.
    """
    chamadas: list[list[str]] = []
    acoes = {"n": 0}

    def fake(args):
        chamadas.append(list(args))
        if args[:2] == ["ciclo", "status"]:
            atual = estado if acoes["n"] == 0 else (estado_apos_acao or estado)
            return {"exit_code": 0,
                    "stdout": json.dumps(atual, ensure_ascii=False),
                    "stderr": "", "success": True}
        if args[:2] == ["questoes", "tentativas"]:
            return {"exit_code": 0,
                    "stdout": json.dumps(erros or [], ensure_ascii=False),
                    "stderr": "", "success": True}
        acoes["n"] += 1
        stdout = (
            acao_stdout
            if acao_stdout is not None
            else json.dumps({"mensagem": "ok"}, ensure_ascii=False)
        )
        return {"exit_code": acao_exit, "stdout": stdout,
                "stderr": acao_stderr, "success": acao_exit == 0}

    monkeypatch.setattr(m, "run_cli", fake)
    return chamadas


# ===== Página: as três situações =====


def test_situacao_b_sem_ciclo(gui):
    _, cliente = gui
    resposta = cliente.get("/estudar")
    assert resposta.status_code == 200
    html = resposta.text
    assert "Nenhum ciclo de estudos ativo" in html
    assert 'href="/ciclo"' in html  # caminho para criar o ciclo
    # sem ciclo não há fluxo a exibir (estado honesto, nada simulado)
    assert "Fluxo da sessão" not in html


def test_situacao_b_sem_editais_mostra_hint(gui, monkeypatch):
    m, cliente = gui
    _fake_cli(monkeypatch, m, _estado(com_ciclo=False, posicoes=[]))
    html = cliente.get("/estudar").text
    assert "importe e revise um edital primeiro" in html


def test_situacao_a_sessao_em_andamento(gui, monkeypatch):
    m, cliente = gui
    _fake_cli(monkeypatch, m, _estado(sessao=_sessao(), proximo=_proximo()))
    html = cliente.get("/estudar").text

    assert "Sessão em andamento" in html
    assert ROTULO_BLOCO in html
    assert "14/12/2026 09:00" in html
    # cabeçalho sem IDs técnicos (o JSON tem block_id; o HTML, não)
    assert "block_id" not in html
    assert "session_id" not in html
    # os cinco passos do fluxo; passo 5 visível só com sessão
    for passo in ("1. Entender", "2. Praticar", "3. Analisar erros",
                  "4. Revisar", "5. Encerrar"):
        assert passo in html, passo
    assert 'href="/professor?' in html  # passo 1 com o contexto do bloco
    assert 'href="/questoes"' in html
    assert 'hx-post="/estudar/dificuldade"' in html
    assert 'name="disciplina"' in html and 'name="topico"' in html
    assert 'hx-post="/estudar/revisoes"' in html
    assert 'hx-post="/estudar/sessao/encerrar"' in html
    # com sessão aberta não se oferece "iniciar"
    assert "Iniciar sessão" not in html


def test_situacao_c_ciclo_sem_sessao(gui, monkeypatch):
    m, cliente = gui
    _fake_cli(monkeypatch, m, _estado(sessao=None, proximo=_proximo()))
    html = cliente.get("/estudar").text

    assert "Próximo bloco" in html
    assert ROTULO_BLOCO in html
    assert "Iniciar sessão" in html
    assert "block_id" not in html
    # sem sessão não há passo 5 nem ações de sessão
    assert "5. Encerrar" not in html
    assert 'hx-post="/estudar/sessao/encerrar"' not in html
    # passos 1–4 continuam disponíveis (estudo independente é legítimo)
    assert "1. Entender" in html and "4. Revisar" in html


def test_menu_marca_estudar_ativo(gui, monkeypatch):
    """/estudar aparece na sidebar e fica marcado como ativo na página."""
    m, cliente = gui
    _fake_cli(monkeypatch, m, _estado(sessao=_sessao(), proximo=_proximo()))
    html = cliente.get("/estudar").text
    nav = html.split('<ul class="nav-principal">')[1].split("</ul>")[0]
    assert 'href="/estudar"' in nav
    assert re.search(r'href="/estudar"[^>]*aria-current="page"', nav)


def test_pagina_sem_recursos_externos(gui):
    _, cliente = gui
    html = cliente.get("/estudar").text
    externos = re.findall(r'(?:src|href)="https?://[^"]+"', html)
    assert externos == [], f"recursos externos: {externos}"


def test_passos_2_e_3_levam_o_contexto_do_bloco(gui, monkeypatch):
    """Os links de questões carregam disciplina+assunto do bloco (lote 3).

    Roundtrip: o /estudar monta a query string a partir do JSON do CLI
    (sem parsing de rótulo) e o /questoes a repassa decodificada para
    `questoes listar --disciplina ... --assunto ...`.
    """
    from html import unescape
    from urllib.parse import parse_qs, urlparse

    m, cliente = gui
    _fake_cli(monkeypatch, m, _estado(sessao=_sessao(), proximo=_proximo()))
    html = cliente.get("/estudar").text

    links = re.findall(r'href="(/questoes\?[^"]+)"', html)
    assert len(links) == 2, links  # passos 2 (praticar) e 3 (erros)
    # autoescape do Jinja vira & em &amp; no HTML; o navegador decodifica
    # ao navegar — o teste faz o mesmo antes de ler a query string
    url = unescape(links[0])

    consulta = parse_qs(urlparse(url).query)
    assert consulta["disciplina"] == ["Língua Portuguesa"]
    assert consulta["assunto"] == ["Concordância verbal"]

    # passo 1 (Professor) leva o mesmo contexto do bloco (lote 4)
    links_prof = re.findall(r'href="(/professor\?[^"]+)"', html)
    assert len(links_prof) == 1, links_prof
    consulta_prof = parse_qs(urlparse(unescape(links_prof[0])).query)
    assert consulta_prof["disciplina"] == ["Língua Portuguesa"]
    assert consulta_prof["assunto"] == ["Concordância verbal"]

    # abrir o link repassa os parâmetros ao CLI (o resto da página segue)
    chamadas = _fake_cli(monkeypatch, m, _estado(sessao=_sessao(),
                                                 proximo=_proximo()))
    cliente.get(url)
    assert [
        "questoes", "listar", "--json", "--limite", "200",
        "--disciplina", "Língua Portuguesa",
        "--assunto", "Concordância verbal",
    ] in chamadas
    assert "Filtro ativo" in cliente.get(url).text


# ===== Ações HTMX: disparam o CLI certo e devolvem o fragmento =====


def test_iniciar_sessao_chama_cli_e_devolve_situacao_a(gui, monkeypatch):
    m, cliente = gui
    chamadas = _fake_cli(
        monkeypatch, m, _estado(sessao=None, proximo=_proximo()),
        estado_apos_acao=_estado(sessao=_sessao(), proximo=_proximo()),
        acao_stdout=json.dumps({"mensagem": "Sessão iniciada: X"},
                               ensure_ascii=False),
    )
    resposta = cliente.post("/estudar/sessao/iniciar")

    assert resposta.status_code == 200
    assert ["ciclo", "bloco-iniciar", "--json"] in chamadas
    # fragmento HTMX com o estado já atualizado (sessão em andamento)
    assert 'id="estudar-estado"' in resposta.text
    assert "Sessão iniciada" in resposta.text  # chip de mensagem
    assert "Próximo bloco" not in resposta.text  # estado novo, não o velho


def test_encerrar_sessao_passa_resultado(gui, monkeypatch):
    m, cliente = gui
    chamadas = _fake_cli(monkeypatch, m, _estado(sessao=_sessao(),
                                                 proximo=_proximo()))
    resposta = cliente.post("/estudar/sessao/encerrar",
                            data={"resultado": "concluido"})

    assert resposta.status_code == 200
    assert ["ciclo", "bloco-encerrar", "--resultado", "concluido",
            "--json"] in chamadas


def test_interromper_sessao_passa_motivo(gui, monkeypatch):
    m, cliente = gui
    chamadas = _fake_cli(monkeypatch, m, _estado(sessao=_sessao(),
                                                 proximo=_proximo()))
    cliente.post("/estudar/sessao/encerrar",
                 data={"resultado": "interrompido", "motivo": "café"})

    assert ["ciclo", "bloco-encerrar", "--resultado", "interrompido",
            "--motivo", "café", "--json"] in chamadas


def test_dificuldade_e_revisoes_usam_o_cli(gui, monkeypatch):
    m, cliente = gui
    chamadas = _fake_cli(monkeypatch, m, _estado(sessao=_sessao(),
                                                 proximo=_proximo()))

    cliente.post("/estudar/dificuldade", data={"motivo": "não sei usar a fórmula"})
    cliente.post(
        "/estudar/dificuldade",
        data={
            "motivo": "confundo regra de três",
            "disciplina": "Matemática",
            "topico": "Regra de três",
        },
    )
    cliente.post("/estudar/revisoes")

    assert ["ciclo", "dificuldade", "--motivo", "não sei usar a fórmula",
            "--json"] in chamadas
    assert ["ciclo", "dificuldade", "--motivo", "confundo regra de três",
            "--disciplina", "Matemática", "--topico", "Regra de três",
            "--json"] in chamadas
    assert ["ciclo", "revisoes", "--json"] in chamadas


def test_falha_do_cli_vira_alerta_honesto(gui, monkeypatch):
    m, cliente = gui
    _fake_cli(
        monkeypatch, m, _estado(sessao=_sessao(), proximo=_proximo()),
        acao_exit=2,
        acao_stdout="Erro: já há uma sessão em andamento em «X»",
    )
    resposta = cliente.post("/estudar/sessao/iniciar")

    assert resposta.status_code == 200
    assert "já há uma sessão em andamento" in resposta.text
    assert 'id="estudar-estado"' in resposta.text
    # a falha não vira sucesso nem engole o motivo
    assert "chip-warn" in resposta.text


def test_falha_ao_ler_o_ciclo_nao_vira_sem_ciclo(gui, monkeypatch):
    """Erro do `ciclo status` é erro — nunca a Situação B ("nenhum ciclo").

    Regressão real (14/12/2026): banco na 0026 sem a coluna do Lote 2
    fazia o status falhar e a página afirmar "nenhum ciclo".
    """
    m, cliente = gui

    def fake_falha(args):
        return {"exit_code": 1, "stdout": "",
                "stderr": "sqlite3.OperationalError: no such column: attempt.study_session_id",
                "success": False}

    monkeypatch.setattr(m, "run_cli", fake_falha)
    html = cliente.get("/estudar").text

    assert "Não foi possível ler o ciclo" in html
    assert "no such column" in html
    assert "Nenhum ciclo de estudos ativo" not in html
    assert "Criar ciclo" not in html


# ===== Seções da sessão: erros, dificuldades, revisões (lote 5) =====


def test_situacao_a_mostra_erros_dificuldades_e_revisoes(gui, monkeypatch):
    m, cliente = gui
    sessao = _sessao(dificuldades=[
        {"motivo": "travei na fórmula do sujeito", "disciplina": "Língua Portuguesa",
         "topico": "Concordância verbal", "criado_em": "14/12/2026 09:12"},
    ])
    revisoes = [{"disciplina": "Língua Portuguesa",
                 "assunto": "Concordância verbal",
                 "proxima_revisao": "2026-12-13"}]
    chamadas = _fake_cli(
        monkeypatch, m,
        _estado(sessao=sessao, proximo=_proximo(),
                revisoes=revisoes, revisoes_total=1),
        erros=[
            {"data": "14/12/2026 09:05", "causa": "desconhecimento",
             "questao_label": "Língua Portuguesa · Concordância verbal: enunciado X",
             "disciplina": "Língua Portuguesa", "assunto": "Concordância verbal"},
        ],
    )
    html = cliente.get("/estudar").text

    # erros recentes do assunto, com causa e data
    assert "Erros recentes neste assunto" in html
    assert "desconhecimento" in html
    assert "14/12/2026 09:05" in html
    # dificuldades DESTA sessão
    assert "Dificuldades registradas nesta sessão" in html
    assert "travei na fórmula do sujeito" in html
    # revisões vencidas com contagem
    assert "1 revisão(ões) vencida(s)" in html
    assert "vence 2026-12-13" in html
    # a busca de erros foi filtrada pelo contexto do bloco no CLI
    assert [
        "questoes", "tentativas", "--json", "--apenas-erros", "--limite", "5",
        "--disciplina", "Língua Portuguesa",
        "--assunto", "Concordância verbal",
    ] in chamadas
    # IDs técnicos do JSON nunca viram texto na página
    assert "block_id" not in html and "session_id" not in html


def test_encerrar_mostra_resumo_da_sessao(gui, monkeypatch):
    """Pós-encerrar: fragmento traz o painel de resumo (lote 7)."""
    m, cliente = gui
    resumo = {
        "rotulo": ROTULO_BLOCO, "resultado": "concluido", "minutos": 40,
        "tentativas_total": 3, "acertos": 1, "erros": 1, "pulos": 1,
        "causas": {"atencao": 1}, "dificuldades": ["fórmula confusa"],
    }
    _fake_cli(
        monkeypatch, m, _estado(sessao=_sessao(), proximo=_proximo()),
        estado_apos_acao=_estado(sessao=None, proximo=_proximo()),
        acao_stdout=json.dumps(
            {"mensagem": "Bloco concluído: X.", "resumo_sessao": resumo},
            ensure_ascii=False),
    )
    html = cliente.post("/estudar/sessao/encerrar",
                        data={"resultado": "concluido"}).text

    assert "Resumo da sessão encerrada" in html
    assert ROTULO_BLOCO in html
    assert "40 min" in html
    assert "3 tentativa(s) vinculada(s)" in html
    assert "atencao ×1" in html
    assert "fórmula confusa" in html
    assert "session_id" not in html and "block_id" not in html


def test_abertura_normal_sem_painel_de_resumo(gui, monkeypatch):
    """GET comum não inventa resumo — painel só vem do encerramento."""
    m, cliente = gui
    _fake_cli(monkeypatch, m, _estado(sessao=_sessao(), proximo=_proximo()))
    html = cliente.get("/estudar").text
    assert "Resumo da sessão encerrada" not in html


def test_situacao_c_sem_erros_nem_revisoes_e_honesto(gui, monkeypatch):
    m, cliente = gui
    _fake_cli(monkeypatch, m, _estado(sessao=None, proximo=_proximo()))
    html = cliente.get("/estudar").text

    assert "nenhum até agora" in html  # erros do assunto: vazio honesto
    assert "Nenhuma revisão vencida no momento" in html
    # sem sessão aberta não há seção de dificuldades da sessão
    assert "Dificuldades registradas nesta sessão" not in html
