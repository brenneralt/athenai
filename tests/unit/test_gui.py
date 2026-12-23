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

ROTAS = [
    "/",
    "/professor",
    "/simulado",
    "/questoes",
    "/plano",
    "/ciclo",
    "/estudar",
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
    "/estudar",
    "/diagnostico",
    "/ciclo",
    "/foco",
    "/coordenador",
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


def test_dashboard_passo_sessao_em_andamento(gui, monkeypatch):
    """Com sessão aberta, o passo principal é continuar de onde parou (D1)."""
    modulo, cliente = gui
    monkeypatch.setattr(modulo, "_resumo", lambda: {
        "erros": [], "revisoes": {"pendentes": 0, "proxima": None},
        "desempenho": {"por_disciplina": []},
    })
    monkeypatch.setattr(modulo, "_ciclo_status", lambda *a, **k: _payload_ciclo(
        sessao_em_andamento={
            "block_id": 2, "rotulo": "Matemática — Porcentagem", "inicio": "13/12 15:25",
        },
    ))

    html = cliente.get("/").text

    assert "Estudar agora" in html
    assert "Continue a sessão: Matemática — Porcentagem" in html
    # lote 8: o destino de estudo é o /estudar, não mais o painel /ciclo
    assert 'href="/estudar"' in html
    assert "Continuar estudando" in html
    assert "Continuar no ciclo" not in html


def test_dashboard_passo_revisoes_vencidas(gui, monkeypatch):
    """Sem sessão aberta, revisão vencida vence o próximo bloco (D1)."""
    modulo, cliente = gui
    monkeypatch.setattr(modulo, "_resumo", lambda: {
        "erros": [], "revisoes": {"pendentes": 2, "proxima": "2026-12-13"},
        "desempenho": {"por_disciplina": []},
    })
    monkeypatch.setattr(modulo, "_ciclo_status", lambda *a, **k: _payload_ciclo())

    html = cliente.get("/").text

    assert "Faça 2 revisão(ões) vencida(s)" in html
    assert 'href="/questoes"' in html


# ===== Tour "comece aqui" (ADR-013 P0-3) =====


def test_tour_aparece_para_usuario_novo(gui, monkeypatch):
    """Banco vazio (sem edital, sem material, sem tentativa): o tour está
    na primeira abertura, com os 3 passos e destinos reais."""
    modulo, cliente = gui
    monkeypatch.setattr(modulo, "_resumo", lambda: {
        "erros": [],
        "concurso": None,
        "plano": None,
        "conhecimento": {"documentos": 0, "trechos": 0},
        "desempenho": {"tentativas": 0, "por_disciplina": []},
    })
    monkeypatch.setattr(modulo, "_ciclo_status", lambda *a, **k: _payload_ciclo())

    html = cliente.get("/").text

    assert 'id="tourComeceAqui"' in html
    assert "Comece aqui" in html
    assert "Diga seu objetivo" in html
    assert "Leve seus materiais" in html
    assert "Comece o primeiro bloco" in html
    assert 'href="/editais"' in html
    assert 'href="/conhecimento"' in html


def test_tour_some_quando_usuario_ja_estudou(gui, monkeypatch):
    """Usuário existente (tem tentativa) não vê o tour — mesmo sem material."""
    modulo, cliente = gui
    monkeypatch.setattr(modulo, "_resumo", lambda: {
        "erros": [],
        "concurso": None,
        "plano": None,
        "conhecimento": {"documentos": 0, "trechos": 0},
        "desempenho": {"tentativas": 12, "por_disciplina": []},
    })
    monkeypatch.setattr(modulo, "_ciclo_status", lambda *a, **k: _payload_ciclo())

    html = cliente.get("/").text

    assert 'id="tourComeceAqui"' not in html


def test_tour_permanece_ate_primeiro_bloco(gui, monkeypatch):
    """Edital + material cumpridos, mas sem tentativa: o tour continua
    mostrando o passo em aberto (o some quando o 1º bloco for feito)."""
    modulo, cliente = gui
    monkeypatch.setattr(modulo, "_resumo", lambda: {
        "erros": [],
        "concurso": {"chave": "IBGE-2026", "cargo": "Recenseador"},
        "plano": {"estado": "ativo"},
        "conhecimento": {"documentos": 3, "trechos": 40},
        "desempenho": {"tentativas": 0, "por_disciplina": []},
    })
    monkeypatch.setattr(modulo, "_ciclo_status", lambda *a, **k: _payload_ciclo())

    html = cliente.get("/").text

    assert 'id="tourComeceAqui"' in html
    assert "2 de 3" in html


def test_tour_passo_concluido_marcado(gui, monkeypatch):
    """Passo já cumprido aparece marcado (chip ok + check), não como pendente."""
    modulo, cliente = gui
    monkeypatch.setattr(modulo, "_resumo", lambda: {
        "erros": [],
        "concurso": {"chave": "IBGE-2026"},
        "plano": None,
        "conhecimento": {"documentos": 0, "trechos": 0},
        "desempenho": {"tentativas": 0, "por_disciplina": []},
    })
    monkeypatch.setattr(modulo, "_ciclo_status", lambda *a, **k: _payload_ciclo())

    html = cliente.get("/").text

    assert 'id="tourComeceAqui"' in html
    assert "1 de 3" in html
    assert "is-concluido" in html
    assert "bi-check-lg" in html


def test_tour_fechar_e_js_oculta(gui):
    """O botão Ocultar existe e o app.js guarda/consulta a decisão."""
    _, cliente = gui
    html = cliente.get("/").text
    if 'id="tourComeceAqui"' in html:
        assert 'id="tourFechar"' in html
    js = Path(
        __import__("athenai.gui.main", fromlist=["main"]).__file__
    ).parent.joinpath("static", "app.js").read_text(encoding="utf-8")
    assert "athenai:tour:oculto" in js
    assert 'closest("#tourFechar")' in js


def test_proximo_passo_prioridades():
    """Ordem determinística do passo: bloco do ciclo → disciplina fraca → nada."""
    from athenai.gui.main import _proximo_passo

    # sem sessão e sem revisões: próximo bloco do ciclo
    passo = _proximo_passo({"revisoes": {"pendentes": 0}}, _payload_ciclo())
    assert passo["titulo"] == "Próximo bloco: Matemática — Porcentagem"
    assert passo["href"] == "/estudar"  # lote 8: destino de estudo é o /estudar
    assert passo["acao"] == "Estudar agora"

    # sem ciclo: disciplina mais fraca (menor taxa, com amostra declarada)
    ciclo_vazio = {"sessao_em_andamento": None, "proximo": None}
    resumo = {"desempenho": {"por_disciplina": [
        {"disciplina": "Português", "taxa": 80.0, "amostra": 5},
        {"disciplina": "Matemática", "taxa": 25.0, "amostra": 4},
    ]}}
    passo = _proximo_passo(resumo, ciclo_vazio)
    assert passo["titulo"] == "Reforce Matemática: 25.0% de acerto"
    assert passo["href"] == "/questoes"

    # sem base alguma: nenhum passo inventado
    assert _proximo_passo({}, {}) is None
    assert _proximo_passo({"erros": []}, ciclo_vazio) is None


# ===== Questões com filtro (prompt 02, lote 3) =====


def test_questoes_com_filtro_repassa_ao_cli(gui, monkeypatch):
    """?disciplina/?assunto chegam ao `questoes listar` e o chip aparece."""
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, [])

    html = cliente.get(
        "/questoes",
        params={"disciplina": "Língua Portuguesa", "assunto": "Concordância verbal"},
    ).text

    assert [
        "questoes", "listar", "--json", "--limite", "200",
        "--disciplina", "Língua Portuguesa",
        "--assunto", "Concordância verbal",
    ] in chamadas
    assert "Filtro ativo" in html
    assert "Língua Portuguesa" in html
    assert "Concordância verbal" in html
    assert 'href="/questoes"' in html  # limpar filtro


def test_questoes_sem_filtro_nao_manda_flags(gui, monkeypatch):
    """Sem query string, o comportamento anterior é preservado."""
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, [])

    html = cliente.get("/questoes").text

    assert ["questoes", "listar", "--json", "--limite", "200"] in chamadas
    assert "Filtro ativo" not in html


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


def test_professor_com_contexto_mostra_chip_e_preenchido(gui):
    """?disciplina/?assunto/?questao chegam preenchidos (prompt 02, lote 4)."""
    _, cliente = gui
    html = cliente.get(
        "/professor",
        params={
            "disciplina": "Língua Portuguesa",
            "assunto": "Concordância verbal",
            "questao": "42",
        },
    ).text
    assert "Contexto da conversa" in html
    assert "<strong>Língua Portuguesa</strong>" in html
    assert "<strong>Concordância verbal</strong>" in html
    assert "questão em resolução" in html
    assert 'href="/professor"' in html  # limpar contexto
    # campos do formulário já preenchidos; questão vai oculta, sem número no chip
    assert 'value="Concordância verbal"' in html
    assert 'name="questao" value="42"' in html


def test_professor_sem_contexto_sem_chip(gui):
    _, cliente = gui
    html = cliente.get("/professor").text
    assert "Contexto da conversa" not in html
    assert 'name="questao"' not in html


def test_professor_questao_invalida_e_ignorada(gui):
    """?questao=abc/0/-1 não vira contexto nem campo oculto."""
    _, cliente = gui
    for bruto in ("abc", "0", "-3"):
        html = cliente.get("/professor", params={"questao": bruto}).text
        assert "Contexto da conversa" not in html, bruto
        assert 'name="questao"' not in html, bruto


def test_professor_envia_assunto_e_questao_ao_cli(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, _payload_ok())
    cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={
            "pergunta": "explique de novo",
            "disciplina": "Língua Portuguesa",
            "assunto": "Concordância verbal",
            "questao": "42",
        },
    )
    args = chamadas[0]
    assert args[args.index("--assunto") + 1] == "Concordância verbal"
    assert args[args.index("--questao") + 1] == "42"


def test_professor_questao_invalida_nao_vai_ao_cli(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, _payload_ok())
    cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "oi", "questao": "abc"},
    )
    assert "--questao" not in chamadas[0]
    assert "--assunto" not in chamadas[0]


def test_ciclo_falha_ao_ler_nao_vira_nenhum_ciclo(gui, monkeypatch):
    """Erro do `ciclo status` no /ciclo é erro honesto, não "nenhum ciclo"."""
    m, cliente = gui

    def fake_falha(args):
        return {"exit_code": 1, "stdout": "",
                "stderr": "sqlite3.OperationalError: no such column: attempt.study_session_id",
                "success": False}

    monkeypatch.setattr(m, "run_cli", fake_falha)
    html = cliente.get("/ciclo").text
    assert "Não foi possível ler o ciclo" in html
    assert "no such column" in html
    assert "Nenhum ciclo ativo" not in html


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
    principal, _, _detalhes = corpo.partition("<details")
    assert "<script>" not in principal
    assert "&lt;script&gt;" in principal
    assert "falhou" in principal
    # sem jargão de desenvolvedor na mensagem principal (validação 13/12/2026)
    assert "exit" not in principal
    # o detalhe técnico (em <details>) também é escapado — injeção impossível
    assert "<script>" not in corpo


def test_cmd_result_sucesso_sem_codigo_de_saida():
    from athenai.gui.main import cmd_result

    resposta = cmd_result(
        {"exit_code": 0, "stdout": "Tudo certo", "stderr": "", "success": True}
    )
    corpo = resposta.body.decode() if isinstance(resposta.body, bytes) else resposta.body
    assert "concluído" in corpo
    assert "exit" not in corpo
    assert "Tudo certo" in corpo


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
    # lote 8: sem sessão, o painel também aponta para o espaço de estudo
    assert 'href="/estudar"' in resposta.text
    assert "Interromper (não avança)" not in resposta.text  # sem sessão aberta


def test_ciclo_sessao_oferece_caminho_para_conteudo(gui, monkeypatch):
    """Com sessão em andamento, o painel dá destino de estudo (não é só um
    cronômetro) e a hora aparece legível — validação de uso real 13/12/2026."""
    _m, client = gui
    payload = _payload_ciclo(
        sessao_em_andamento={
            "block_id": 2,
            "rotulo": "Matemática — Porcentagem",
            "disciplina": "Matemática",
            "topico": "Porcentagem",
            "inicio": "13/12 15:25",
        },
    )
    _falso_cli(monkeypatch, gui[0], payload)

    resposta = client.get("/ciclo")
    assert resposta.status_code == 200
    assert "Sessão em andamento" in resposta.text
    # lote 8: atalho primário para o espaço único de estudo…
    assert 'href="/estudar"' in resposta.text
    assert "Estudar agora" in resposta.text
    # …e os caminhos para agir sobre o tópico levam o contexto da sessão
    assert "Resolver questões do assunto" in resposta.text
    assert "Estudar com o Professor" in resposta.text
    from html import unescape
    from urllib.parse import parse_qs, urlparse

    for padrao in (r'href="(/questoes\?[^"]+)"', r'href="(/professor\?[^"]+)"'):
        links = re.findall(padrao, resposta.text)
        assert len(links) == 1, (padrao, links)
        consulta = parse_qs(urlparse(unescape(links[0])).query)
        assert consulta["disciplina"] == ["Matemática"], consulta
        assert consulta["assunto"] == ["Porcentagem"], consulta
    # hora legível, não ISO cru com microssegundos
    assert "desde 13/12 15:25" in resposta.text
    assert "2026-12-13T" not in resposta.text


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


def test_ciclo_acoes_etapa2_dificuldade_e_revisoes(gui, monkeypatch):
    """Etapa 2: rotas /ciclo/dificuldade e /ciclo/revisoes passam pelo CLI."""
    _m, client = gui
    chamadas = _falso_cli(
        monkeypatch, gui[0],
        _payload_ciclo(mensagem="Dificuldade registrada em «Porcentagem» — "
                               "recomendação de reforço adicionada ao fim da sequência."),
    )

    resposta = client.post("/ciclo/dificuldade", data={"motivo": "não entendi"})
    assert resposta.status_code == 200
    assert "recomendação de reforço" in resposta.text
    # a ação foi o CLI (o painel em seguida consulta `status`)
    assert ["ciclo", "dificuldade", "--motivo", "não entendi", "--json"] in chamadas
    assert all(c[-1] == "--json" for c in chamadas)

    # alvo explícito (disciplina/tópico) é repassado ao CLI
    alvo = _falso_cli(
        monkeypatch, gui[0],
        _payload_ciclo(mensagem="Dificuldade registrada em «Porcentagem»."),
    )
    resposta = client.post(
        "/ciclo/dificuldade",
        data={
            "motivo": "não entendi",
            "disciplina": "Matemática",
            "topico": "Porcentagem",
        },
    )
    assert resposta.status_code == 200
    assert ["ciclo", "dificuldade", "--motivo", "não entendi",
            "--disciplina", "Matemática", "--topico", "Porcentagem",
            "--json"] in alvo

    segunda = _falso_cli(
        monkeypatch, gui[0],
        _payload_ciclo(mensagem="1 revisão(ões) SM-2 vencida(s) incluída(s) no ciclo."),
    )
    resposta = client.post("/ciclo/revisoes")
    assert resposta.status_code == 200
    assert "revisão(ões) SM-2" in resposta.text
    assert ["ciclo", "revisoes", "--json"] in segunda


# ===== Plano: versão utilizável, nunca fixada no formulário =====


def test_pagina_plano_mostra_a_versao_utilizavel_sem_fixar_no_form(gui, monkeypatch):
    """O campo `versao` fica em branco: o resolvedor escolhe (conferido, com cargos)."""
    m, cliente = gui
    _falso_cli(
        monkeypatch,
        m,
        payload={
            "plano": None,
            "concurso": {
                "chave": "ibge-03-2026",
                "versao": 11,
                "estado": "conferido",
                "origem": "edital",
            },
        },
    )

    html = cliente.get("/plano").text

    assert "ibge-03-2026" in html
    assert "v11" in html  # o usuário vê qual versão será usada
    assert "melhor utilizável" in html
    campo = re.search(r'<input[^>]*name="versao"[^>]*>', html)
    assert campo is not None
    assert 'value="11"' not in campo.group(0)  # sem versão cravada no formulário


def test_plano_gerar_sem_versao_deixa_o_resolvedor_escolher(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, payload={"plano": None})

    resposta = cliente.post("/plano/gerar", data={"edital_chave": "ibge-03-2026"})

    assert resposta.status_code == 200
    assert chamadas[-1] == ["plano", "ibge-03-2026"]  # sem --versao


def test_plano_gerar_com_versao_vazia_nao_passa_flag(gui, monkeypatch):
    """Input número limpo pelo usuário vira string vazia: não pode quebrar."""
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, payload={"plano": None})

    resposta = cliente.post(
        "/plano/gerar", data={"edital_chave": "ibge-03-2026", "versao": ""}
    )

    assert resposta.status_code == 200
    assert chamadas[-1] == ["plano", "ibge-03-2026"]


def test_plano_gerar_com_versao_exata_passa_a_escolha_explicita(gui, monkeypatch):
    m, cliente = gui
    chamadas = _falso_cli(monkeypatch, m, payload={"plano": None})

    resposta = cliente.post(
        "/plano/gerar", data={"edital_chave": "ibge-03-2026", "versao": "11"}
    )

    assert resposta.status_code == 200
    assert chamadas[-1] == ["plano", "ibge-03-2026", "--versao", "11"]


# ===== Markdown do Professor no servidor (escape primeiro, Markup depois) =====


def test_professor_renderiza_markdown_como_html_de_verdade(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(
        monkeypatch,
        m,
        _payload_ok(
            resposta="Use **negrito** e veja [o site](https://exemplo.com).",
            consultou_documentos=True,
            fontes=[],
        ),
    )

    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "Como escrevo?"},
    )

    html = resposta.text
    assert "<strong>negrito</strong>" in html  # renderizado de verdade
    assert "&lt;strong&gt;" not in html  # não re-escapado pelo Jinja
    assert '<a href="https://exemplo.com"' in html


def test_professor_escapa_html_que_venha_do_modelo(gui, monkeypatch):
    m, cliente = gui
    _falso_cli(
        monkeypatch,
        m,
        _payload_ok(resposta="<script>alert('x')</script> e <img src=x onerror=y>"),
    )

    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "Olá"},
    )

    html = resposta.text
    assert "<script>" not in html
    assert "<img src=x" not in html
    assert "&lt;script&gt;" in html


def test_professor_historico_restaura_escapando_e_nao_injeta_html(gui):
    """localStorage: texto antigo é escapado; HTML do servidor é o único aceito."""
    _, cliente = gui

    html = cliente.get("/professor").text

    assert "escaparTexto(item.texto" in html
    assert "item.renderado && typeof item.html === 'string'" in html
    # rótulo do autocomplete é dado, não marcação
    assert "rotulo.textContent = item.label" in html
    assert "el.innerHTML = `<span>${item.label}</span>`" not in html


# ===== Configuração: salvar chave Gemini no .env e validar de verdade =====


def test_config_salvar_grava_no_env_e_valida_com_chamada_real(gui, monkeypatch, tmp_path):
    """`POST /config/salvar` persiste a chave no .env e devolve a validação."""
    m, cliente = gui
    monkeypatch.setattr(m, "repo_root", lambda: tmp_path)  # nunca tocar no .env real
    monkeypatch.setattr(
        m, "_validar_gemini", lambda chave: "chave válida — gemini-2.5-flash respondeu em 1,2s"
    )
    monkeypatch.setenv("GEMINI_API_KEY", "")  # registra o original p/ restaurar

    resposta = cliente.post("/config/salvar", data={"gemini_key": "AIzaFake123"})

    assert resposta.status_code == 200
    assert "chave válida" in resposta.text
    assert "AIzaFake123" not in resposta.text  # a chave nunca é ecoada na resposta
    env = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=AIzaFake123" in env  # persistiu de verdade
    assert os.environ["GEMINI_API_KEY"] == "AIzaFake123"  # run_cli herda na hora


def test_config_salvar_sem_chave_avisa_sem_inventar(gui, monkeypatch, tmp_path):
    m, cliente = gui
    monkeypatch.setattr(m, "repo_root", lambda: tmp_path)

    resposta = cliente.post("/config/salvar", data={"gemini_key": "   "})

    assert "nenhuma chave informada" in resposta.text
    assert not (tmp_path / ".env").exists()  # nada gravado sem chave


def test_config_salvar_com_chave_recusa_mostra_o_motivo_exato(gui, monkeypatch, tmp_path):
    """401 do Gemini vira mensagem honesta (não 'ok' genérico)."""
    m, cliente = gui
    monkeypatch.setattr(m, "repo_root", lambda: tmp_path)
    monkeypatch.setattr(
        m,
        "_validar_gemini",
        lambda chave: "chave recusada pelo Gemini: gemini HTTP 401: API key not valid",
    )
    monkeypatch.setenv("GEMINI_API_KEY", "")

    resposta = cliente.post("/config/salvar", data={"gemini_key": "AQ.Ab8Invalida"})

    assert "chave recusada pelo Gemini" in resposta.text
    assert "401" in resposta.text
    assert "AQ.Ab8Invalida" not in resposta.text  # nem em erro, a chave aparece


def test_validar_gemini_trata_erro_do_provedor_honestamente(monkeypatch):
    """O validador real nunca lança: recusa/erro de rede viram texto claro."""
    from athenai.llm.erros import ErroProvedor
    from athenai.llm import provedores

    def recusar(self, *, modelo, prompt, sistema, timeout_s):
        raise ErroProvedor("gemini HTTP 401: API key not valid")

    monkeypatch.setattr(provedores.GeminiProvedor, "gerar", recusar)

    m = __import__("athenai.gui.main", fromlist=["main"])
    texto = m._validar_gemini("AQ.Ab8Qualquer")

    assert texto.startswith("chave recusada pelo Gemini:")
    assert "401" in texto


# ===== Configuração do cofre Obsidian no banco (Lote A, fase A4) =====


def _cfg_banco(gui):
    """Lê a linha singleton `vault_config` direto do banco temporário da GUI."""
    from athenai.core.database import get_session
    from athenai.core.models import VaultConfig

    with get_session() as db:
        return db.get(VaultConfig, 1)


def _falso_cli_exportacao(monkeypatch, m, destino: list):
    """Substitui o subprocesso do CLI e registra o destino de cada exportação."""

    def fake(args):
        destino.append(list(args))
        return {
            "exit_code": 0,
            "stdout": "Cofre: x — 0 nota(s): 0 criada(s).",
            "stderr": "",
            "success": True,
        }

    monkeypatch.setattr(m, "run_cli", fake)


def test_config_salvar_persiste_cofre_no_banco(gui, tmp_path):
    """`POST /config/salvar` grava vault_path/auto_sync/intervalo em `vault_config`."""
    m, cliente = gui
    cofre = tmp_path / "cofre-obsidian"  # ainda inexistente: pode ser criado depois

    resposta = cliente.post(
        "/config/salvar",
        data={
            "vault_path": str(cofre),
            "auto_sync": "on",
            "sync_interval_minutes": "30",
        },
    )

    assert resposta.status_code == 200
    assert "cofre salvo no banco" in resposta.text
    cfg = _cfg_banco(gui)
    assert cfg is not None
    assert Path(cfg.vault_path) == cofre.resolve()  # expandido e normalizado
    assert cfg.auto_sync is True
    assert cfg.sync_interval_minutes == 30
    assert cfg.last_sync_at is None  # última sincronização é da fase A3
    # salvar só valida: nada é criado no disco só por gravar a configuração
    assert not cofre.exists()


def test_config_salvar_recusa_cofre_vazio_com_mensagem_clara(gui):
    """Caminho vazio é recusado com motivo claro e nada é persistido."""
    _, cliente = gui

    resposta = cliente.post("/config/salvar", data={"vault_path": ""})

    assert "caminho do cofre vazio" in resposta.text
    assert "nada foi salvo" in resposta.text
    cfg = _cfg_banco(gui)
    assert cfg is None or not cfg.vault_path


def test_config_salvar_recusa_cofre_dentro_do_storage(gui):
    """O cofre jamais pode apontar para dentro do diretório do banco real."""
    from athenai.core.config import repo_root

    _, cliente = gui
    alvo = repo_root() / "storage" / "cofre"

    resposta = cliente.post("/config/salvar", data={"vault_path": str(alvo)})

    assert "não pode ficar dentro de" in resposta.text
    assert "nada foi salvo" in resposta.text
    cfg = _cfg_banco(gui)
    assert cfg is None or not cfg.vault_path


def test_config_testar_nao_cria_nada_no_diretorio_informado(gui, tmp_path, monkeypatch):
    """O teste do cofre roda em diretório temporário; o informado fica intacto."""
    m, cliente = gui
    cofre = tmp_path / "cofre-do-usuario"
    cofre.mkdir()
    destinos: list = []
    _falso_cli_exportacao(monkeypatch, m, destinos)

    resposta = cliente.post("/config/testar", data={"vault_path": str(cofre)})

    assert resposta.status_code == 200
    # 1) o diretório do usuário continua vazio: nada foi criado nele
    assert list(cofre.iterdir()) == []
    # 2) nenhuma chamada de exportação apontou para o caminho do usuário
    assert destinos, "a exportação real deveria ter sido chamada"
    for args in destinos:
        assert str(cofre) not in args
    # 3) a exportação foi para um cofre temporário, já apagado
    temporario = Path(destinos[0][-1])
    assert temporario != cofre
    assert not temporario.exists()
    assert "caminho válido" in resposta.text


def test_config_testar_confirma_que_nada_foi_gravado_no_cofre(gui, tmp_path, monkeypatch):
    """Resposta diz, sem rodeio, que o cofre real do usuário não foi tocado."""
    m, cliente = gui
    cofre = tmp_path / "cofre-real"
    cofre.mkdir()
    destinos: list = []
    _falso_cli_exportacao(monkeypatch, m, destinos)

    resposta = cliente.post("/config/testar", data={"vault_path": str(cofre)})

    corpo = resposta.text.lower()
    assert "nada foi gravado no seu cofre" in corpo
    assert "cofre temporário" in resposta.text
    # como exportar de verdade (decisão do usuário, via CLI)
    assert f"athenai vault exportar --vault {cofre.resolve()}" in resposta.text
    assert list(cofre.iterdir()) == []


def test_config_pagina_mostra_estado_salvo(gui, tmp_path):
    """`GET /config` exibe o cofre salvo, auto_sync, intervalo e última sync."""
    m, cliente = gui
    m._resumo = lambda: {"erros": []}
    cofre = tmp_path / "cofre"
    cliente.post(
        "/config/salvar",
        data={"vault_path": str(cofre), "auto_sync": "on", "sync_interval_minutes": "45"},
    )

    html = cliente.get("/config").text

    assert str(cofre.resolve()) in html  # caminho salvo visível
    texto = re.sub(r"\s+", " ", html)
    assert "sincronização automática: ligada" in texto
    assert "intervalo: 45 min" in texto
    assert "última sincronização: nunca" in texto
    # formulário HTMX para salvar os campos (mesmo padrão da página)
    assert 'hx-post="/config/salvar"' in html
    assert 'id="cfg-auto-sync"' in html
    assert 'id="cfg-intervalo"' in html


def test_config_salvar_permite_desligar_auto_sync(gui, tmp_path):
    """Toggle real: checkbox desmarcado não vem no POST e deve desligar."""
    _, cliente = gui
    cofre = tmp_path / "cofre"
    cliente.post(
        "/config/salvar", data={"vault_path": str(cofre), "auto_sync": "on"}
    )
    assert _cfg_banco(gui).auto_sync is True

    # botão "Salvar cofre" sem o checkbox (HTMX omite input desmarcado)
    cliente.post(
        "/config/salvar",
        data={"vault_path": str(cofre), "sync_interval_minutes": "15"},
    )

    cfg = _cfg_banco(gui)
    assert cfg.auto_sync is False
    assert cfg.sync_interval_minutes == 15
    assert Path(cfg.vault_path) == cofre.resolve()


def test_config_salvar_só_com_gemini_nao_mexe_no_cofre(gui, monkeypatch, tmp_path):
    """POST só com a chave continua salvando só o .env (não regrede o banco)."""
    m, cliente = gui
    monkeypatch.setattr(m, "repo_root", lambda: tmp_path)  # nunca tocar no .env real
    monkeypatch.setattr(m, "_validar_gemini", lambda chave: "chave válida")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    cofre = tmp_path / "cofre"
    cliente.post(
        "/config/salvar", data={"vault_path": str(cofre), "auto_sync": "on"}
    )

    resposta = cliente.post("/config/salvar", data={"gemini_key": "AIzaFake789"})

    assert "chave válida" in resposta.text
    assert "GEMINI_API_KEY=AIzaFake789" in (tmp_path / ".env").read_text(encoding="utf-8")
    cfg = _cfg_banco(gui)  # cofre intacto: caminho e toggle preservados
    assert Path(cfg.vault_path) == cofre.resolve()
    assert cfg.auto_sync is True



def test_acao_ciclo_nao_congela_event_loop(gui, monkeypatch):
    """A ação do ciclo roda o CLI em thread — o loop continua respondendo.

    Regressão de uso real 13/12/2026: `bloco-encerrar` dispara a remoção
    do foco (sudo/pkexec, minutos); rodada síncrono no endpoint, o POST
    congelava a GUI inteira — nem `GET /` respondia durante a espera.
    """
    import asyncio
    import time

    from fastapi.responses import HTMLResponse
    from starlette.requests import Request

    _m, _client = gui

    def _cli_lento(args, timeout=120, etapa=None):
        time.sleep(1.0)
        return {"exit_code": 0, "stdout": "{}", "stderr": "", "success": True}

    monkeypatch.setattr(_m, "run_cli", _cli_lento)
    monkeypatch.setattr(_m, "_painel_ciclo", lambda request, **kw: HTMLResponse("ok"))

    async def cenario():
        req = Request({
            "type": "http", "method": "POST", "path": "/ciclo/revisoes",
            "headers": [], "query_string": b"", "client": ("127.0.0.1", 1),
            "server": ("test", 80),
        })
        inicio = time.monotonic()
        tarefa = asyncio.ensure_future(_m.ciclo_revisoes(req))
        await asyncio.sleep(0.1)
        decorrido = time.monotonic() - inicio
        resposta = await tarefa
        return decorrido, time.monotonic() - inicio, resposta

    durante, total, resposta = asyncio.run(cenario())
    # com o CLI síncrono, `durante` seria ~1.0 s (loop bloqueado)
    assert durante < 0.6
    assert total > 0.9
    assert resposta.status_code == 200


def test_foco_desativar_nao_diz_ativado(gui, monkeypatch):
    """O chip pós-desativação não pode dizer "Foco ativado" (validação 13/12).

    O JSON de `foco desativar` tem o mesmo `resultados` do ativar, sem
    `perfil` — a mensagem era montada por `_foco_mensagem_ativacao` e
    afirmava "Foco ativado" logo após desativar (e com o bloqueio ainda
    de pé, a falha de permissão aparecia só como ✗ solto).
    """
    _m, client = gui
    payload = {
        "sucesso": True,
        "sessao_id": 3,
        "resultados": {
            "processos": {"ok": True, "nota": "processos_mortos_nao_sao_restaurados"},
            "hosts": {"ok": False, "erro": "Falha ao executar como root"},
            "navegadores": {"ok": False, "erro": "falhou"},
        },
    }

    def _fake_cli(args, timeout=120, etapa=None):
        return {"exit_code": 0, "stdout": json.dumps(payload), "stderr": "", "success": True}

    monkeypatch.setattr(_m, "run_cli", _fake_cli)

    resposta = client.post("/foco/desativar")

    assert resposta.status_code == 200
    assert "Foco desativado" in resposta.text
    assert "Foco ativado —" not in resposta.text
    # falha de permissão com o caminho de recuperação — nada é engolido
    assert "bloqueio permanece" in resposta.text
    assert "athenai foco desativar" in resposta.text


def test_foco_mensagem_desativacao_variants():
    from athenai.gui.main import _foco_mensagem_desativacao

    ok = _foco_mensagem_desativacao(
        {"resultados": {"hosts": {"ok": True}, "navegadores": {"ok": True, "precisa_reiniciar": True}}}
    )
    assert ok.startswith("Foco desativado — hosts ✓; navegadores ✓")
    assert "Reinicie Chrome/Firefox" in ok
    falha = _foco_mensagem_desativacao(
        {"resultados": {"hosts": {"ok": False, "erro": "RequerRootError: pkexec"}}}
    )
    assert "hosts ✗" in falha
    assert "bloqueio permanece" in falha


# ===== ADR-013 P0-2: saída técnica do CLI nunca vira texto de tela =====


def _falso_cli_falha(monkeypatch, m, stderr: str, stdout: str = ""):
    """CLI falhando: stderr técnico (ou mensagem de uso em stdout)."""

    def fake(args):
        return {
            "exit_code": 1,
            "stdout": stdout,
            "stderr": stderr,
            "success": False,
        }

    monkeypatch.setattr(m, "run_cli", fake)


def test_questoes_erro_tecnico_vira_aviso_amigavel(gui, monkeypatch):
    """Abertura de Questões com falha técnica: aviso de uso, sem traceback."""
    m, cliente = gui
    _falso_cli_falha(
        monkeypatch,
        m,
        "Traceback (most recent call last):\n"
        "sqlalchemy.exc.OperationalError: no such table: attempt",
    )
    html = cliente.get("/questoes").text
    assert "Traceback" not in html
    assert "no such table" not in html
    assert "log do processo" in html


def test_questoes_mensagem_de_uso_do_cli_passa_intacta(gui, monkeypatch):
    """Falha de validação dita pelo CLI (linguagem de uso) continua aparecendo."""
    m, cliente = gui
    _falso_cli_falha(
        monkeypatch,
        m,
        stderr="Top-K precisa ser pelo menos 1 (você digitou -5). Corrija o valor e tente de novo.",
    )
    html = cliente.get("/questoes").text
    assert "Top-K precisa ser pelo menos 1" in html


def test_dashboard_erros_do_resumo_sao_saneados(gui, monkeypatch):
    """O painel 'Alguns dados não puderam ser lidos' não despeja SQL cru."""
    m, cliente = gui
    payload = {
        "data": "2026-12-18",
        "concurso": None,
        "desempenho": None,
        "revisoes": None,
        "erros": ["concurso: no such table: preparation_plan"],
    }
    _falso_cli(monkeypatch, m, payload)
    html = cliente.get("/").text
    assert "no such table" not in html
    assert "Alguns dados não puderam ser lidos" in html
    assert "log do processo" in html


def test_professor_erro_tecnico_nao_vai_para_o_balao(gui, monkeypatch):
    """Falha técnica do CLI no chat: balão com frase de uso, original no log."""
    m, cliente = gui
    _falso_cli_falha(
        monkeypatch,
        m,
        stderr="OperationalError: no such table: document (fts5: ...)",
    )
    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "O que é concordância verbal?"},
    )
    assert resposta.status_code == 200
    assert "no such table" not in resposta.text
    assert "log do processo" in resposta.text


def test_professor_erro_com_sql_no_json_e_saneado(gui, monkeypatch):
    """JSON de erro com jargão dentro (status=erro) também é saneado no balão."""
    m, cliente = gui
    _falso_cli(
        monkeypatch,
        m,
        _payload_ok(
            resposta="SELECT failed: no such table: question",
            status="erro",
        ),
    )
    resposta = cliente.post(
        "/professor/conversar",
        headers={"HX-Request": "true"},
        data={"pergunta": "Me ajuda"},
    )
    assert resposta.status_code == 200
    assert "no such table" not in resposta.text


# ===== ADR-013 P0-2: rascunho em Conhecimento e Professor =====


def test_rascunho_em_conhecimento_e_professor(gui):
    """Campos de busca/pergunta do Conhecimento e do Professor guardam rascunho."""
    _, cliente = gui
    html_c = cliente.get("/conhecimento").text
    assert 'data-rascunho="conhecimento-busca"' in html_c
    assert 'data-rascunho="conhecimento-pergunta"' in html_c
    assert 'data-rascunho="conhecimento-busca-topk"' in html_c
    assert 'data-rascunho-forcar' in html_c  # Top-K tem default: restaura por cima
    html_p = cliente.get("/professor").text
    assert 'data-rascunho="professor-pergunta"' in html_p
