"""Testes da página de questões — Fase 3 (GEMINI 10, 16.3).

Cobrem: seletor legível no lugar de IDs técnicos, estado vazio honesto,
aviso amigável quando a seleção falta, e a regra de a GUI não consultar o
banco (tudo vem de `athenai questoes listar|tentativas --json`).
Sem subprocesso real e sem rede: o CLI é substituído.
"""

import importlib
import json
import re
from pathlib import Path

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


def _arquivo_template(nome: str) -> str:
    from athenai.gui import main as m

    return (Path(m.__file__).parent / "templates" / nome).read_text(encoding="utf-8")


def _falso_cli_questoes(monkeypatch, m, *, questoes=None, tentativas=None, mostrar=None,
                        desempenho="", importar="", revisao="", grafo="", professor="",
                        deletar="", exit_code=0, stderr=""):
    """Substitui o subprocesso do CLI por respostas fixas para questões."""
    chamadas: list[list[str]] = []

    def fake(args, timeout=120):
        chamadas.append(list(args))
        if exit_code != 0:
            corpo = ""
        elif args[:2] == ["questoes", "listar"]:
            corpo = json.dumps(questoes or [], ensure_ascii=False)
        elif args[:2] == ["questoes", "mostrar"]:
            corpo = json.dumps(mostrar or {}, ensure_ascii=False)
        elif args[:2] == ["questoes", "tentativas"]:
            corpo = json.dumps(tentativas or [], ensure_ascii=False)
        elif args[:2] == ["questoes", "desempenho"]:
            corpo = desempenho
        elif args[:2] == ["questoes", "importar"]:
            corpo = importar
        elif args[:2] == ["questoes", "importar-pdf"]:
            corpo = importar  # mesmo retorno para JSON e PDF
        elif args[:2] == ["questoes", "revisao"]:
            corpo = revisao
        elif args[:2] == ["questoes", "grafo"]:
            corpo = grafo
        elif args[:2] == ["questoes", "professor"]:
            corpo = professor
        elif args[:2] == ["questoes", "deletar"]:
            corpo = deletar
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

MOSTRAR_FIXTURE = {
    "id": 7,
    "id_externo": None,
    "label": "Língua Portuguesa · Concordância verbal — Cebraspe · 2026 · IBGE: "
    "Assinale a opção em que há concordância verbal correta…",
    "enunciado": "Assinale a opção em que há concordância verbal correta.",
    "alternativas": {
        "A": "Os alunos, bem como o professor, chegaram atrasados.",
        "B": "Nem os meninos nem a menina gostaram da aula.",
        "C": "A maioria dos estudantes foram aprovados.",
    },
    "texto_apoio": None,
}

MOSTRAR_SEM_ALTERNATIVAS = {**MOSTRAR_FIXTURE, "alternativas": None}
MOSTRAR_ANULADA = {**MOSTRAR_FIXTURE, "anulada": True}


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


# ===== Responder com alternativas reais (sem campo cru A/B/C/D) =====


def test_pagina_questoes_sem_campo_abcd_cru(gui, monkeypatch):
    """O input de texto A/B/C/D virou seletor + contêiner de rádios via HTMX."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, questoes=[QUESTAO_FIXTURE])

    html = cliente.get("/questoes").text

    assert 'placeholder="A/B/C/D"' not in html
    assert 'id="resp-resposta"' not in html
    # seletor de questões + contêiner que recebe os rádios
    assert 'name="questao_id"' in html
    assert 'id="resp-alternativas"' in html
    assert "carregarAlternativas" in html
    assert 'hx-include="#resp-qid,#resp-alternativas,#resp-assistencia"' in html
    # a letra enviada vem do rádio marcado dentro do contêiner (carregado
    # pela rota de alternativas) — nada de letra digitada na página
    assert 'name="resposta"' not in html


def test_rota_alternativas_renderiza_radio_com_texto_real(gui, monkeypatch):
    """GET /questoes/{id}/alternativas devolve rádios com o texto de cada opção."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m, mostrar=MOSTRAR_FIXTURE)

    resposta = cliente.get("/questoes/7/alternativas")

    assert resposta.status_code == 200
    html = resposta.text
    assert ["questoes", "mostrar", "7", "--json"] in chamadas
    assert 'type="radio"' in html
    assert 'name="resposta"' in html
    assert "Os alunos, bem como o professor, chegaram atrasados." in html
    assert "A maioria dos estudantes foram aprovados." in html
    # o gabarito não pode aparecer antes da tentativa (GEMINI 5.6)
    assert "gabarito" not in html.lower()


def test_rota_alternativas_questao_sem_alternativas(gui, monkeypatch):
    """Estado vazio honesto: questão antiga sem alternativas no banco."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, mostrar=MOSTRAR_SEM_ALTERNATIVAS)

    html = cliente.get("/questoes/7/alternativas").text

    assert 'type="radio"' not in html
    assert "não tem alternativas" in html


def test_rota_alternativas_questao_anulada(gui, monkeypatch):
    """Anulada identificada na tela e sem radios de resposta (lote 2.5)."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, mostrar=MOSTRAR_ANULADA)

    html = cliente.get("/questoes/7/alternativas").text

    assert "anulada pela banca" in html
    assert 'type="radio"' not in html


def test_rota_alternativas_erro_devolve_404(gui, monkeypatch):
    """Falha do CLI vira 404 com a mensagem, sem quebrar a página."""
    m, cliente, _ = gui
    _falso_cli_questoes(
        monkeypatch, m, exit_code=2, stderr="Questão 99 não encontrada"
    )

    resposta = cliente.get("/questoes/99/alternativas")

    assert resposta.status_code == 404
    assert "Questão 99 não encontrada" in resposta.text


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


def test_responder_atualiza_dropdown_de_erros(gui, monkeypatch):
    """Após responder, o select de erros vem atualizado via swap OOB (saneamento)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(
        monkeypatch, m, tentativas=[TENTATIVA_FIXTURE]
    )

    resposta = cliente.post(
        "/questoes/responder",
        data={"questao_id": "7", "resposta": "B", "assistencia": "independente"},
    )

    assert resposta.status_code == 200
    assert 'hx-swap-oob="true"' in resposta.text
    assert 'id="erro-aid"' in resposta.text
    assert TENTATIVA_FIXTURE["label"] in resposta.text
    # a lista de erros é relida depois do registro (não é o cache da página)
    assert ["questoes", "tentativas", "--json", "--apenas-erros", "--limite", "20"] in chamadas


def test_responder_sem_alternativa_marcada_devolve_aviso(gui, monkeypatch):
    """Sem rádio marcado (nenhuma alternativa enviada), aviso amigável, não 422."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post(
        "/questoes/responder",
        data={"questao_id": "7", "resposta": "", "assistencia": "independente"},
    )

    assert resposta.status_code == 200
    assert "Marque uma alternativa" in resposta.text
    assert not any(c[:2] == ["questoes", "responder"] for c in chamadas)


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


# ===== POST /questoes/desempenho =====


def test_questoes_desempenho_chama_cli(gui, monkeypatch):
    """POST /questoes/desempenho chama o CLI e retorna o resultado."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m, desempenho="Desempenho por disciplina:\nDir: 80%")

    resposta = cliente.post("/questoes/desempenho")

    assert resposta.status_code == 200
    assert ["questoes", "desempenho"] in chamadas
    assert "Desempenho por disciplina" in resposta.text
    assert "Dir: 80%" in resposta.text


def test_questoes_desempenho_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI em desempenho aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, exit_code=1, stderr="Sem dados", desempenho="")

    resposta = cliente.post("/questoes/desempenho")

    assert resposta.status_code == 200
    assert "Sem dados" in resposta.text
    assert "erro" in resposta.text.lower() or "falhou" in resposta.text.lower()


# ===== POST /questoes/importar =====


def test_questoes_importar_sem_arquivo_retorna_422(gui, monkeypatch):
    """Campo arquivo obrigatório vazio retorna 422."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post("/questoes/importar", data={"arquivo": ""})

    assert resposta.status_code == 422
    assert not any(c[:2] == ["questoes", "importar"] for c in chamadas)


def test_questoes_importar_com_arquivo_chama_cli(gui, monkeypatch):
    """Com arquivo válido, o CLI recebe o comando correto (upload, P0-1)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(
        monkeypatch, m,
        exit_code=0,
        stderr="",
        importar='{"importadas": 5, "ignoradas_duplicadas": 0}',
    )

    resposta = cliente.post(
        "/questoes/importar",
        files={"arquivo": ("questoes.json", b'{"questoes": []}', "application/json")},
        data={"banca": "FGV", "ano": "2023", "orgao": "TCU", "cargo": "Analista"},
    )

    assert resposta.status_code == 200
    chamada = [c for c in chamadas if c[:2] == ["questoes", "importar"]][0]
    assert chamada[:2] == ["questoes", "importar"]
    assert "--banca-default" in chamada
    assert "FGV" in chamada
    assert "--ano-default" in chamada
    assert "2023" in chamada
    assert "importadas" in resposta.text or "sucesso" in resposta.text.lower()


def test_questoes_importar_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI ao importar aparece na resposta (upload, P0-1)."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, exit_code=1, stderr="Arquivo não encontrado")

    resposta = cliente.post(
        "/questoes/importar",
        files={"arquivo": ("inexistente.json", b"{}", "application/json")},
    )

    assert resposta.status_code == 200
    assert "Arquivo não encontrado" in resposta.text


def test_questoes_importar_pdf_chama_cli_pdf(gui, monkeypatch):
    """Upload de .pdf despacha para o subcomando importar-pdf (P0-1)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(
        monkeypatch, m,
        exit_code=0,
        stderr="",
        importar='{"importadas": 3, "ignoradas_duplicadas": 0}',
    )

    resposta = cliente.post(
        "/questoes/importar",
        files={"arquivo": ("prova.pdf", b"%PDF-1.4 fake", "application/pdf")},
        data={"disciplina": "Português", "assunto": "Sintaxe"},
    )

    assert resposta.status_code == 200
    chamada = [c for c in chamadas if c[:2] == ["questoes", "importar-pdf"]][0]
    assert "--disciplina" in chamada
    assert "Português" in chamada
    assert "--assunto" in chamada


def test_questoes_importar_formato_invalido_erro(gui, monkeypatch):
    """Arquivo que não é .json nem .pdf devolve erro amigável (P0-1)."""
    m, cliente, _ = gui
    chamadas: list = []
    monkeypatch.setattr(m, "run_cli", lambda args: chamadas.append(list(args)) or {"exit_code": 0, "stdout": "", "stderr": "", "success": True})

    resposta = cliente.post(
        "/questoes/importar",
        files={"arquivo": ("foto.png", b"\x89PNG", "image/png")},
    )

    assert resposta.status_code == 200
    assert "Formato não suportado" in resposta.text
    assert chamadas == []  # CLI não foi chamado


# ===== POST /questoes/revisao =====


def test_questoes_revisao_listar_chama_cli(gui, monkeypatch):
    """POST /questoes/revisao com listar=true chama CLI --listar."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(
        monkeypatch, m,
        exit_code=0,
        stderr="",
        revisao='[{"assunto": "Dir", "pendentes": 3}]',
    )

    resposta = cliente.post("/questoes/revisao", data={"listar": "true"})

    assert resposta.status_code == 200
    assert ["questoes", "revisao", "--listar"] in chamadas
    assert "Dir" in resposta.text


def test_questoes_revisao_registrar_sem_id_chama_cli_sem_registrar(gui, monkeypatch):
    """Registrar com ID vazio é tratado como não informado (chama CLI só com --listar)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m, revisao='[{"assunto": "Dir", "pendentes": 3}]')

    # Empty string para campo opcional int -> FastAPI trata como None
    resposta = cliente.post("/questoes/revisao", data={"registrar": "", "qualidade": "3"})

    assert resposta.status_code == 200
    # Deve chamar CLI só com --listar (registrar vazio vira None)
    assert ["questoes", "revisao", "--listar"] in chamadas
    # Não deve ter --registrar
    assert not any("--registrar" in c for c in chamadas)


def test_questoes_revisao_registrar_com_id_chama_cli(gui, monkeypatch):
    """Registrar revisão com ID válido chama CLI --registrar --qualidade."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post("/questoes/revisao", data={"listar": "false", "registrar": "123", "qualidade": "4"})

    assert resposta.status_code == 200
    assert ["questoes", "revisao", "--registrar", "123", "--qualidade", "4"] in chamadas


def test_questoes_revisao_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI em revisao aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, exit_code=1, stderr="Card não encontrado")

    resposta = cliente.post("/questoes/revisao", data={"listar": "true"})

    assert resposta.status_code == 200
    assert "Card não encontrado" in resposta.text


# ===== POST /questoes/grafo =====


def test_questoes_grafo_sem_parametros_chama_cli(gui, monkeypatch):
    """POST /questoes/grafo sem parâmetros chama CLI padrão."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(
        monkeypatch, m,
        exit_code=0,
        stderr="",
        grafo='{"nos": 10, "arestas": 15}',
    )

    resposta = cliente.post("/questoes/grafo")

    assert resposta.status_code == 200
    assert ["questoes", "grafo"] in chamadas
    assert "nos" in resposta.text or "arestas" in resposta.text or "grafo" in resposta.text.lower()


def test_questoes_grafo_com_exportar_chama_cli(gui, monkeypatch):
    """POST /questoes/grafo com exportar=true chama CLI --exportar."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post("/questoes/grafo", data={"exportar": "true"})

    assert resposta.status_code == 200
    chamada = [c for c in chamadas if c[:2] == ["questoes", "grafo"]][0]
    assert "--exportar" in chamada


def test_questoes_grafo_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI em grafo aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, exit_code=1, stderr="Sem dados para grafo")

    resposta = cliente.post("/questoes/grafo")

    assert resposta.status_code == 200
    assert "Sem dados para grafo" in resposta.text


# ===== GET /api/fontes/buscar =====


def test_api_fontes_buscar_vazio_retorna_lista_vazia(gui, monkeypatch):
    """GET /api/fontes/buscar?q= retorna lista vazia sem chamar CLI."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.get("/api/fontes/buscar", params={"q": ""})

    assert resposta.status_code == 200
    assert resposta.json() == {"fontes": []}
    assert not chamadas


def test_api_fontes_buscar_com_query_chama_cli(gui, monkeypatch):
    """GET /api/fontes/buscar?q=dir chama CLI conhecimento/edital/trilha listar."""
    m, cliente, _ = gui

    # Mock dos CLIs chamados por _buscar_fontes_autocomplete
    chamadas: list[list[str]] = []

    def fake(args, timeout=120):
        chamadas.append(list(args))
        if args[:2] == ["conhecimento", "listar"]:
            return {"exit_code": 0, "stdout": '[{"id": 1, "filename": "Direito Civil.pdf"}]', "stderr": "", "success": True}
        if args[:2] == ["edital", "listar"]:
            return {"exit_code": 0, "stdout": '[{"id": 2, "chave": "ibge-2026"}]', "stderr": "", "success": True}
        if args[:2] == ["trilha", "listar"]:
            return {"exit_code": 0, "stdout": '[{"id": 3, "nome": "Trilha Direito"}]', "stderr": "", "success": True}
        return {"exit_code": 0, "stdout": "[]", "stderr": "", "success": True}

    monkeypatch.setattr(m, "run_cli", fake)

    resposta = cliente.get("/api/fontes/buscar", params={"q": "dir"})

    assert resposta.status_code == 200
    data = resposta.json()
    assert "fontes" in data
    assert len(data["fontes"]) >= 1
    # Deve ter chamado os 3 CLIs
    assert any(c[:2] == ["conhecimento", "listar"] for c in chamadas)
    assert any(c[:2] == ["edital", "listar"] for c in chamadas)
    assert any(c[:2] == ["trilha", "listar"] for c in chamadas)


def test_api_fontes_buscar_cli_falha_retorna_lista_parcial(gui, monkeypatch):
    """Se um CLI falha, os outros ainda retornam resultados."""
    m, cliente, _ = gui

    chamadas: list[list[str]] = []

    def fake(args, timeout=120):
        chamadas.append(list(args))
        if args[:2] == ["conhecimento", "listar"]:
            return {"exit_code": 1, "stdout": "", "stderr": "erro db", "success": False}
        if args[:2] == ["edital", "listar"]:
            # "ibge" contém "ibge" -> match
            return {"exit_code": 0, "stdout": '[{"id": 2, "chave": "ibge-2026"}]', "stderr": "", "success": True}
        if args[:2] == ["trilha", "listar"]:
            return {"exit_code": 0, "stdout": '[]', "stderr": "", "success": True}
        return {"exit_code": 0, "stdout": "[]", "stderr": "", "success": True}

    # Substituir run_cli ANTES de chamar o endpoint
    monkeypatch.setattr(m, "run_cli", fake)

    resposta = cliente.get("/api/fontes/buscar", params={"q": "ibge"})

    assert resposta.status_code == 200
    data = resposta.json()
    assert "fontes" in data
    # Apenas edital deve ter retornado resultado
    assert len(data["fontes"]) == 1
    assert data["fontes"][0]["tipo"] == "notice_version"


# ===== POST /questoes/deletar =====


def test_questoes_deletar_sem_id_retorna_422(gui, monkeypatch):
    """Campo questao_id obrigatório vazio retorna 422."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(monkeypatch, m)

    resposta = cliente.post("/questoes/deletar", data={"questao_id": ""})

    assert resposta.status_code == 422
    assert not any(c[:2] == ["questoes", "deletar"] for c in chamadas)


def test_questoes_deletar_com_id_chama_cli(gui, monkeypatch):
    """Com questao_id válido, o CLI recebe o comando com --forcar
    (a confirmação real acontece no navegador via hx-confirm, P0-2)."""
    m, cliente, _ = gui
    chamadas = _falso_cli_questoes(
        monkeypatch, m,
        deletar='{"status": "ok", "mensagem": "Questão 7 removida com sucesso."}',
    )

    resposta = cliente.post("/questoes/deletar", data={"questao_id": "7"})

    assert resposta.status_code == 200
    chamada = [c for c in chamadas if c[:2] == ["questoes", "deletar"]][0]
    assert chamada[:3] == ["questoes", "deletar", "7"]
    assert "--forcar" in chamada
    assert "removida com sucesso" in resposta.text


def test_questoes_deletar_template_sem_confirmacao_perigosa():
    """P0-2: sem checkbox 'Confirmar (não perguntar)'; com hx-confirm real
    e botão desabilitado até escolher a questão."""
    html = _arquivo_template("questoes.html")
    assert "não perguntar" not in html
    assert 'id="del-forcar"' not in html
    assert "hx-confirm" in html
    tag = re.search(r"<button[^>]*id=\"del-botao\"[^>]*>", html, re.S)
    assert tag, "botão #del-botao não encontrado"
    assert "disabled" in tag.group(0)


def test_questoes_deletar_cli_falha_mostra_erro(gui, monkeypatch):
    """Erro do CLI ao deletar aparece na resposta."""
    m, cliente, _ = gui
    _falso_cli_questoes(monkeypatch, m, exit_code=2, stderr="Questão 99 não encontrada")

    resposta = cliente.post("/questoes/deletar", data={"questao_id": "99", "forcar": "true"})

    assert resposta.status_code == 200
    assert "Questão 99 não encontrada" in resposta.text
