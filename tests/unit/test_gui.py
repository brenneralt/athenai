"""Testes da GUI local (FastAPI + HTMX) — GEMINI 4.7, 16.4, 17.

Caminho HTTP real com `TestClient` (httpx), sem rede e sem servidor:
- páginas abrem e não referenciam CDN/recursos remotos;
- o Professor devolve fragmento para HTMX e página completa sem JavaScript;
- o Dashboard mostra estado vazio honesto (banco temporário sem dados);
- o `run_cli` é substituído por um falso nos testes de conversa para não
  depender de provedor de IA (o fluxo real está em test_professor_chat.py).
"""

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
import athenai.questions.simulados  # noqa: F401
import athenai.knowledge.models  # noqa: F401

ROTAS = [
    "/",
    "/professor",
    "/simulado",
    "/questoes",
    "/plano",
    "/ciclo",
    "/conhecimento",
    "/editais",
    "/trilhas",
    "/config",
    "/health",
]

# Rota POST para teste separado
ROTAS_POST = [
    "/config/testar",
]

ORDEM_MENU = [
    "/",
    "/professor",
    "/professores",
    "/simulado",
    "/questoes",
    "/ciclo",
    "/plano",
    "/conhecimento",
    "/editais",
    "/config",
]


@pytest.fixture()
def gui(tmp_path, monkeypatch):
    """Módulo da GUI apontando para um banco temporário vazio + TestClient."""
    original = os.environ.get("ATHENAI_DB_PATH")
    db = tmp_path / "gui.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db))
    engine = make_engine(db)
    Base.metadata.create_all(engine)
    engine.dispose()

    import athenai.gui.main as m

    importlib.reload(m)  # recalcula _DB_PATH com o ambiente do teste

    from fastapi.testclient import TestClient

    yield m, TestClient(m.app)

    # devolve o módulo ao estado do ambiente original (outros testes o usam)
    if original is None:
        os.environ.pop("ATHENAI_DB_PATH", None)
    else:
        os.environ["ATHENAI_DB_PATH"] = original
    importlib.reload(m)


def _falso_cli(monkeypatch, m, payload: dict, exit_code: int = 0):
    """Substitui o subprocesso do CLI por uma resposta JSON fixa."""
    chamadas: list[list[str]] = []

    def fake(args):
        chamadas.append(list(args))
        return {
            "exit_code": exit_code,
            "stdout": json.dumps(payload, ensure_ascii=False),
            "stderr": "",
            "success": exit_code == 0,
        }

    monkeypatch.setattr(m, "run_cli", fake)
    return chamadas


def _payload_ok(**trocas) -> dict:
    base = {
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
    base.update(trocas)
    return base


# ===== Páginas =====


def test_todas_as_paginas_abrem(gui):
    m, cliente = gui
    m._resumo = lambda: {"erros": []}  # páginas de apoio não precisam do subprocesso
    # Substitui run_cli para evitar chamadas ao subprocesso
    def fake_cli(args):
        return {"exit_code": 0, "stdout": "[]", "stderr": "", "success": True}
    m.run_cli = fake_cli
    for rota in ROTAS:
        resposta = cliente.get(rota)
        assert resposta.status_code == 200, f"{rota} → {resposta.status_code}"

    # Testa rotas POST com dados válidos
    for rota in ROTAS_POST:
        resposta = cliente.post(rota)
        assert resposta.status_code == 200, f"{rota} POST → {resposta.status_code}"


def test_paginas_nao_usam_cdn_nem_recurso_remoto(gui):
    _, cliente = gui
    for rota in ("/", "/professor"):
        html = cliente.get(rota).text
        externos = re.findall(r'(?:src|href)="https?://[^"]+"', html)
        assert externos == [], f"{rota} referencia recursos externos: {externos}"


def test_ordem_do_menu(gui):
    m, cliente = gui
    m._resumo = lambda: {"erros": []}
    html = cliente.get("/").text
    trecho = html.split('<ul class="nav-principal">')[1].split("</ul>")[0]
    links = re.findall(r'href="(/[^"]*)"', trecho)
    assert links == ORDEM_MENU


def test_assets_locais_servem(gui):
    _, cliente = gui
    for rota in (
        "/static/app.css",
        "/static/app.js",
        "/static/vendor/htmx.min.js",
        "/static/vendor/bootstrap.min.css",
        "/static/vendor/bootstrap-icons.css",
        "/static/vendor/fonts/bootstrap-icons.woff2",
    ):
        assert cliente.get(rota).status_code == 200, rota
    css = cliente.get("/static/vendor/bootstrap-icons.css").text
    assert "fonts/bootstrap-icons.woff2" in css  # fonte local, não data-URI remoto
    assert "url(http" not in css and "url(https" not in css


def test_dashboard_banco_vazio_mostra_estado_honesto(gui):
    """Sem dados, o Dashboard declara a ausência — nunca inventa número."""
    _, cliente = gui
    html = cliente.get("/").text
    assert "Nenhuma tentativa registrada" in html
    assert "nenhum simulado criado" in html
    assert "nenhum documento importado" in html
    # nenhum texto de "conquista"/streak fabricado
    for proibido in ("streak", "sequência de dias", "meta de 30"):
        assert proibido.lower() not in html.lower()


def test_professor_estado_inicial_sem_conversa(gui):
    _, cliente = gui
    html = cliente.get("/professor").text
    assert "Tire uma dúvida com o Professor" in html
    assert "msg msg-aluno" not in html  # conversa começa vazia
    # sugestões são botões reais de formulário (funcionam sem JavaScript)
    assert html.count('name="sugestao"') >= 3


# ===== Professor: conversa =====


def test_professor_devolve_fragmento_para_htmx(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(monkeypatch, m, _payload_ok())
    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "O que é concordância verbal?"},
    )
    assert resposta.status_code == 200
    html = resposta.text
    assert "<html" not in html  # fragmento, não página inteira
    assert "msg msg-aluno" in html
    assert "msg msg-professor" in html
    assert "O que é concordância verbal?" in html
    assert "freellmapi" in html  # metadado real do modelo que respondeu


def test_professor_sem_javascript_devolve_pagina_completa(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(monkeypatch, m, _payload_ok())
    resposta = cliente.post(
        "/professor/conversar",
        data={"sugestao": "Explique concordância verbal com um exemplo simples."},
    )
    assert resposta.status_code == 200
    html = resposta.text
    assert "<html" in html  # submissão nativa → página completa
    assert "msg msg-aluno" in html and "msg msg-professor" in html
    assert "Explique concordância verbal" in html


def test_professor_erro_de_provedor_aparece_como_tal(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(
        monkeypatch,
        m,
        _payload_ok(
            resposta="Não consegui responder agora.",
            status="erro",
            provedor=None,
            modelo=None,
            tokens=0,
            latencia_ms=0,
            detalhe="Todas as rotas de 'professor' falharam",
        ),
        exit_code=3,
    )
    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "Pergunta qualquer"},
    )
    html = resposta.text
    assert "msg-erro" in html
    assert "resposta não gerada" in html
    # erro real, não resposta fabricada
    assert "Não consegui responder agora" in html


def test_professor_envia_historico_e_contexto_ao_cli(gui, monkeypatch):
    m, cliente = gui
    historico = json.dumps(
        [
            {"papel": "aluno", "texto": "oi"},
            {"papel": "professor", "texto": "olá!"},
        ],
        ensure_ascii=False,
    )
    chamadas = _falso_cli(monkeypatch, m, _payload_ok())
    cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={
            "pergunta": "e agora?",
            "disciplina": "Português",
            "edital": "ibge-03-2026",
            "historico": historico,
        },
    )
    args = chamadas[0]
    assert args[:3] == ["professor", "conversar", "e agora?"]
    assert "--json" in args
    assert args[args.index("--disciplina") + 1] == "Português"
    assert args[args.index("--edital") + 1] == "ibge-03-2026"
    enviado = json.loads(args[args.index("--historico") + 1])
    assert enviado[0]["texto"] == "oi"
    assert len(enviado) == 2


def test_professor_historico_ilegivel_nao_derruba_a_conversa(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, _payload_ok())
    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "dúvida", "historico": "{json quebrado"},
    )
    assert resposta.status_code == 200
    assert "--historico" not in chamadas[0]


def test_professor_fontes_somente_quando_consultadas(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(
        monkeypatch,
        m,
        _payload_ok(
            status="ok",
            consultou_documentos=True,
            fontes=[
                {
                    "documento": "edital-ibge.pdf",
                    "pagina_inicio": 3,
                    "pagina_fim": 5,
                    "trecho": "cargo de Recenseador...",
                }
            ],
        ),
    )
    html = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "o que cobra a prova?"},
    ).text
    assert "edital-ibge.pdf" in html
    assert "Pág. 3–5" in html
    assert "nenhum documento do acervo foi consultado" not in html


# ===== Fragmentos utilitários =====


def test_cmd_result_escapa_html_do_cli():
    from athenai.gui.main import cmd_result

    resposta = cmd_result(
        {
            "exit_code": 1,
            "stdout": "<script>alert(1)</script>",
            "stderr": "",
            "success": False,
        }
    )
    corpo = resposta.body.decode() if isinstance(resposta.body, bytes) else resposta.body
    assert "<script>" not in corpo
    assert "&lt;script&gt;" in corpo
    assert "falhou" in corpo


def test_parse_historico_filtra_e_trunca():
    from athenai.gui.main import _parse_historico

    bruto = json.dumps(
        [{"papel": "aluno", "texto": "x" * 5000}, {"papel": "invasor", "texto": "y"}]
        + [{"papel": "professor", "texto": "ok"}] * 20,
        ensure_ascii=False,
    )
    limpo = _parse_historico(bruto)
    assert all(i["papel"] in ("aluno", "professor") for i in limpo)
    assert len(limpo) <= 12
    assert all(len(i["texto"]) <= 800 for i in limpo)
    assert _parse_historico("não é json") == []
    assert _parse_historico("") == []


# ===== Ciclo de estudos (ADR-010, Etapa 1) =====


def _payload_ciclo(**trocas) -> dict:
    """Estado do ciclo como o CLI devolve em `athenai ciclo status --json`."""
    base = {
        "mensagem": None,
        "ciclo": {
            "estado": "ativo",
            "edital": "ibge-teste-2027",
            "edital_identificacao": "IBGE — Teste 2027",
            "cargo": "Recenseador",
            "data_inicio": "2026-12-06",
            "data_prova": "2027-02-04",
            "dias_restantes": 40,
            "horas_liquidas_total": 0.0,
            "horas_revisao": 0.0,
            "horas_simulados": 0.0,
            "deficit_horas": False,
            "total_blocos": 5,
            "concluidos": 1,
            "pulados": 0,
            "em_aberto": 4,
            "percentual": 20.0,
            "tempo_planejado_min": 225,
            "tempo_realizado_min": 45,
            "bloco_atual": "Matemática — Porcentagem",
        },
        "proximo": {
            "id": 2,
            "ordem": 2,
            "tipo": "estudo",
            "disciplina": "Matemática",
            "topico": "Porcentagem",
            "rotulo": "Matemática — Porcentagem",
            "estado": "pendente",
            "duracao_planejada_min": 45,
            "duracao_realizada_min": 0,
            "motivo": "Próximo bloco da sequência do ciclo.",
        },
        "sessao_em_andamento": None,
        "sequencia": [
            {
                "id": 1,
                "ordem": 1,
                "tipo": "estudo",
                "disciplina": "Língua Portuguesa",
                "topico": "Interpretação de texto",
                "rotulo": "Língua Portuguesa — Interpretação de texto",
                "estado": "concluido",
                "duracao_planejada_min": 45,
                "duracao_realizada_min": 45,
                "justificativa": None,
            },
            {
                "id": 2,
                "ordem": 2,
                "tipo": "estudo",
                "disciplina": "Matemática",
                "topico": "Porcentagem",
                "rotulo": "Matemática — Porcentagem",
                "estado": "pendente",
                "duracao_planejada_min": 45,
                "duracao_realizada_min": 0,
                "justificativa": None,
            },
        ],
        "posicoes_disponiveis": [],
        "avisos": [],
    }
    base.update(trocas)
    return base


def test_ciclo_pagina_mostra_estado_real_sem_ciclo(gui):
    """Rota /ciclo abre com o CLI real (banco temporário vazio) e é honesta."""
    _m, client = gui
    resposta = client.get("/ciclo")
    assert resposta.status_code == 200
    assert "Ciclo de estudos" in resposta.text
    assert "Nenhum ciclo ativo" in resposta.text
    # a sidebar oferece o acesso ao ciclo
    home = client.get("/")
    assert 'href="/ciclo"' in home.text


def test_ciclo_estado_ativo_renderiza_sequencia_e_acoes(gui, monkeypatch):
    """Com ciclo ativo, a página mostra sequência, próximo e botões de ação."""
    _m, client = gui
    _falso_cli(monkeypatch, gui[0], _payload_ciclo())

    resposta = client.get("/ciclo")
    assert resposta.status_code == 200
    assert "IBGE — Teste 2027" in resposta.text
    assert "Língua Portuguesa — Interpretação de texto" in resposta.text
    assert "Próximo: Matemática — Porcentagem" in resposta.text
    assert "Iniciar sessão" in resposta.text
    assert "Interromper (não avança)" not in resposta.text  # sem sessão aberta


def test_ciclo_acao_htmx_devolve_mensagem_e_painel(gui, monkeypatch):
    """POST da ação devolve o painel atualizado com a mensagem do CLI."""
    _m, client = gui
    payload = _payload_ciclo(mensagem="Ciclo criado com 5 bloco(s) de 45 min.")
    chamadas = _falso_cli(monkeypatch, gui[0], payload)

    resposta = client.post("/ciclo/iniciar", data={"edital_chave": "ibge-teste-2027"})
    assert resposta.status_code == 200
    assert "Ciclo criado com 5 bloco(s) de 45 min." in resposta.text
    assert chamadas and chamadas[0][:2] == ["ciclo", "iniciar"]
    assert chamadas[0][-1] == "--json"
    # o painel devolvido continua mostrando o estado
    assert "Matemática — Porcentagem" in resposta.text


def test_ciclo_erro_do_cli_aparece_como_alerta(gui, monkeypatch):
    """Quando o CLI recusa a ação (exit 2), o motivo aparece — nada é engolido."""
    _m, client = gui
    _falso_cli(
        monkeypatch,
        gui[0],
        {"erro": "já há uma sessão em andamento", "ciclo": None, "sequencia": []},
        exit_code=2,
    )

    resposta = client.post("/ciclo/bloco/iniciar")
    assert resposta.status_code == 200
    assert "já há uma sessão em andamento" in resposta.text
