"""Testes da página de editais (Fase B — ADR-006).

Cobrem: lista honesta, validação de upload (extensão/MIME/assinatura),
chamada correta ao CLI, detalhe por rótulo e ausência de recursos remotos.
Sem subprocesso real e sem rede: o CLI é substituído.
"""

import importlib
import json
from pathlib import Path

import pytest
from pymupdf import pymupdf


@pytest.fixture()
def gui(tmp_path, monkeypatch):
    """Módulo da GUI apontando para um banco temporário vazio + TestClient."""
    import os

    original = os.environ.get("ATHENAI_DB_PATH")
    db = tmp_path / "gui_editais.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db))

    from athenai.core.database import Base, make_engine

    # registra todos os modelos antes do create_all (mesmo padrão dos testes
    # de conhecimento): sem isso o CLI não acha as tabelas no banco do teste
    import athenai.core.models  # noqa: F401
    import athenai.profile.models  # noqa: F401
    import athenai.interview.models  # noqa: F401
    import athenai.contests.models  # noqa: F401
    import athenai.questions.models  # noqa: F401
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


def _falso_cli(monkeypatch, m, *, lista=None, detalhe=None, revisao=None,
               exit_code=0, saida=""):
    """Substitui o subprocesso do CLI por respostas fixas por subcomando."""
    chamadas: list[dict] = []

    def fake(args, timeout=120, **kwargs):
        chamadas.append({"args": list(args), "timeout": timeout, **kwargs})
        if args[:2] == ["edital", "listar"]:
            corpo = json.dumps(lista or [], ensure_ascii=False)
        elif args[:2] == ["edital", "mostrar"]:
            corpo = json.dumps(detalhe, ensure_ascii=False) if detalhe else ""
        elif args[:2] == ["edital", "revisar"]:
            if "--listar" in args and "--json" in args:
                corpo = json.dumps(revisao or {}, ensure_ascii=False)
            elif "--confirmar" in args:
                corpo = saida or f"Campo confirmado: {args}"
            elif "--correcoes" in args:
                corpo = saida or f"Correção aplicada: {args}"
            else:
                corpo = saida or "Revisão salva"
        elif args[:2] == ["edital", "importar"]:
            corpo = saida or "Importado: ibge-03-2026 v1"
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


def _pdf_bytes(tmp_path: Path) -> bytes:
    caminho = tmp_path / "origem_do_upload.pdf"
    doc = pymupdf.open()
    pagina = doc.new_page()
    pagina.insert_text((72, 72), "EDITAL DE TESTE — conteúdo real para leitura. " * 20)
    doc.save(str(caminho))
    doc.close()
    return caminho.read_bytes()


def _arquivo_storage(tmp_path: Path) -> list[Path]:
    pasta = tmp_path / "editais"
    return sorted(pasta.glob("*.pdf")) if pasta.is_dir() else []


def test_pagina_editais_mostra_estado_vazio(gui):
    _, cliente, _ = gui
    html = cliente.get("/editais").text
    assert cliente.get("/editais").status_code == 200
    assert "Nenhum edital importado ainda" in html
    assert "Enviar PDF do edital" in html


def test_pagina_editais_sem_recurso_remoto(gui):
    _, cliente, _ = gui
    html = cliente.get("/editais").text
    externos = [
        alvo
        for alvo in __import__("re").findall(r'(?:src|href)="(https?://[^"]+)"', html)
    ]
    assert externos == [], f"recursos externos: {externos}"


def test_upload_sem_identificacao_e_recusado(gui, monkeypatch):
    m, cliente, tmp_path = gui
    _falso_cli(monkeypatch, m)
    resposta = cliente.post(
        "/editais/upload",
        data={"identificacao": "   "},
        files={"arquivo": ("edital.pdf", _pdf_bytes(tmp_path), "application/pdf")},
    )
    assert resposta.status_code == 200
    assert "Informe uma identificação" in resposta.text
    assert _arquivo_storage(tmp_path) == []  # nada gravado


def test_upload_rejeita_extensao_errada(gui, monkeypatch):
    m, cliente, tmp_path = gui
    _falso_cli(monkeypatch, m)
    resposta = cliente.post(
        "/editais/upload",
        data={"identificacao": "IBGE — Recenseador 2026"},
        files={"arquivo": ("edital.txt", b"texto qualquer", "text/plain")},
    )
    assert "extensão não suportada" in resposta.text
    assert _arquivo_storage(tmp_path) == []


def test_upload_rejeita_pdf_falso_pela_assinatura(gui, monkeypatch):
    m, cliente, tmp_path = gui
    _falso_cli(monkeypatch, m)
    resposta = cliente.post(
        "/editais/upload",
        data={"identificacao": "IBGE — Recenseador 2026"},
        files={"arquivo": ("edital.pdf", b"isto nao e um pdf", "application/pdf")},
    )
    assert "%PDF-" in resposta.text
    assert _arquivo_storage(tmp_path) == []


def test_upload_valido_chama_o_cli_com_acervo_e_extracao(gui, monkeypatch):
    m, cliente, tmp_path = gui
    chamadas = _falso_cli(monkeypatch, m, saida="Importado: ibge-03-2026 v1\nAcervo: indexado")

    resposta = cliente.post(
        "/editais/upload",
        data={"identificacao": "IBGE — Recenseador 2026"},
        files={"arquivo": ("edital.pdf", _pdf_bytes(tmp_path), "application/pdf")},
    )

    assert resposta.status_code == 200
    assert "concluído" in resposta.text

    salvos = _arquivo_storage(tmp_path)
    assert len(salvos) == 1  # guardado por SHA-256 em storage/editais

    importar = [c for c in chamadas if c["args"][:2] == ["edital", "importar"]]
    assert len(importar) == 1
    args = importar[0]["args"]
    assert args[2] == str(salvos[0])
    assert "--identificacao" in args and "IBGE — Recenseador 2026" in args
    assert "--nome-original" in args and "edital.pdf" in args
    assert "--conhecimento" in args and "--extrair" in args
    assert importar[0]["timeout"] >= 300  # extração via LLM pode demorar
    assert "importação do edital" in importar[0].get("etapa", "")  # etapa no timeout

    # a resposta traz a lista atualizada (mesmo CLI, outro subcomando)
    assert any(c["args"][:2] == ["edital", "listar"] for c in chamadas)


def test_upload_repetido_nao_duplica_arquivo(gui, monkeypatch):
    m, cliente, tmp_path = gui
    _falso_cli(monkeypatch, m)
    pdf = _pdf_bytes(tmp_path)  # mesmos bytes nas duas submissões

    for _ in range(2):
        cliente.post(
            "/editais/upload",
            data={"identificacao": "IBGE — Recenseador 2026"},
            files={"arquivo": ("edital.pdf", pdf, "application/pdf")},
        )

    assert len(_arquivo_storage(tmp_path)) == 1  # mesmo hash → mesmo arquivo


def test_upload_com_falha_do_cli_aparece_como_erro(gui, monkeypatch):
    m, cliente, tmp_path = gui
    _falso_cli(monkeypatch, m, exit_code=2, saida="Erro: arquivo não encontrado")

    resposta = cliente.post(
        "/editais/upload",
        data={"identificacao": "IBGE — Recenseador 2026"},
        files={"arquivo": ("edital.pdf", _pdf_bytes(tmp_path), "application/pdf")},
    )

    assert "não concluído" in resposta.text
    assert "Erro: arquivo não encontrado" in resposta.text


def test_lista_mostra_o_que_o_cli_devolve(gui, monkeypatch):
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        lista=[
            {
                "chave": "ibge-03-2026",
                "versao": 1,
                "identificacao": "IBGE — Recenseador 2026",
                "nome_original": "edital.pdf",
                "escaneado": False,
                "extracao_estado": "extraido",
                "paginas": 3,
                "correcoes": 0,
                "hash": "abc123def456",
                "alertas": [],
                "acervo": {"estado": "indexado", "trechos": 42},
            }
        ],
    )

    html = cliente.get("/editais").text
    assert "IBGE — Recenseador 2026" in html
    assert "extraído · falta revisar" in html
    assert "42 trecho(s)" in html
    assert "/editais/ibge-03-2026" in html


def test_detalhe_mostra_rótulo_e_estados(gui, monkeypatch):
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        detalhe={
            "chave": "ibge-03-2026",
            "versao": 2,
            "identificacao": "IBGE — Recenseador 2026",
            "nome_original": "retificacao.pdf",
            "arquivo": "abc.pdf",
            "escaneado": False,
            "extracao_estado": "extraido",
            "paginas": 4,
            "correcoes": 1,
            "hash": "abc123def456",
            "alertas": ["datas divergentes entre páginas 2 e 5"],
            "acervo": {"estado": "indexado", "trechos": 42},
            "versoes": [
                {"versao": 2, "escaneado": False, "extracao_estado": "extraido", "hash": "abc123def456"},
                {"versao": 1, "escaneado": False, "extracao_estado": "conferido", "hash": "111222333444"},
            ],
        },
    )

    html = cliente.get("/editais/ibge-03-2026").text
    assert "IBGE — Recenseador 2026" in html
    assert "revisão pendente" in html
    assert "datas divergentes entre páginas 2 e 5" in html
    assert "retificacao.pdf" in html
    assert "v1" in html and "v2" in html
    # extraído: a extração NÃO é refeita (só quando pendente)
    assert "Extrair estrutura agora" not in html


def test_detalhe_com_extracao_pendente_oferece_extrair(gui, monkeypatch):
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        detalhe={
            "chave": "ibge-03-2026",
            "versao": 1,
            "identificacao": "IBGE — Recenseador 2026",
            "nome_original": "edital.pdf",
            "arquivo": "abc.pdf",
            "escaneado": False,
            "extracao_estado": "pendente",
            "paginas": 3,
            "correcoes": 0,
            "hash": "abc123def456",
            "alertas": [],
            "acervo": {"estado": "indexado", "trechos": 10},
            "versoes": [],
        },
    )

    html = cliente.get("/editais/ibge-03-2026").text
    assert "extração pendente" in html
    assert "Extrair estrutura agora" in html
    assert "não alimenta elegibilidade" in html  # aviso honesto


def test_detalhe_com_extracao_falhou_oferece_tentar_de_novo(gui, monkeypatch):
    """Estado 'falhou' aparece como falha e mantém o retry visível (sem duplicar)."""
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        detalhe={
            "chave": "ibge-03-2026",
            "versao": 1,
            "identificacao": "IBGE — Recenseador 2026",
            "nome_original": "edital.pdf",
            "arquivo": "abc.pdf",
            "escaneado": False,
            "extracao_estado": "falhou",
            "paginas": 3,
            "correcoes": 0,
            "hash": "abc123def456",
            "alertas": [],
            "acervo": {"estado": "indexado", "trechos": 10},
            "versoes": [
                {"versao": 1, "escaneado": False, "extracao_estado": "falhou", "hash": "abc123def456"},
            ],
        },
    )

    html = cliente.get("/editais/ibge-03-2026").text
    # chip de falha (nunca "pendente" eterno nem "extraído")
    assert "extração falhou" in html
    # retry visível e com rótulo de nova tentativa
    assert "Tentar extração novamente" in html
    assert "repetir não duplica" in html
    # botão antigo (de estado pendente) não aparece no lugar
    assert "Extrair estrutura agora" not in html


def test_detalhe_inexistente_mostra_erro_honesto(gui, monkeypatch):
    m, cliente, _ = gui
    _falso_cli(monkeypatch, m, exit_code=2, saida="")

    resposta = cliente.get("/editais/nao-existe")
    assert resposta.status_code == 200
    assert "não foi possível ler este edital" in resposta.text


# ===== Revisão (Fase C) =====

REVISAO_FIXTURE = {
    "chave": "ibge-03-2026",
    "versao": 1,
    "estado": "extraido",
    "resolvidos": 0,
    "total": 2,
    "campos": [
        {
            "caminho": "edital.orgao",
            "valor_modelo": "Instituto Brasileiro de Geografia e Estatística",
            "valor_final": "Instituto Brasileiro de Geografia e Estatística",
            "pagina": 1,
            "trecho_original": "EDITAL N.º 03/2026",
            "confianca": 0.95,
            "estado": "pendente",
        },
        {
            "caminho": "cargo[0].nome",
            "valor_modelo": "Recenseador",
            "valor_final": "Recenseador",
            "pagina": 5,
            "trecho_original": "CARGO 1: Recenseador",
            "confianca": 0.97,
            "estado": "pendente",
        },
    ],
}


def test_revisao_pagina_mostra_campos_e_progresso(gui, monkeypatch):
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        revisao=REVISAO_FIXTURE,
        detalhe={
            "chave": "ibge-03-2026",
            "versao": 1,
            "identificacao": "IBGE — Recenseador 2026",
            "extracao_estado": "extraido",
            "escaneado": False,
        },
    )

    html = cliente.get("/editais/ibge-03-2026/revisar").text
    assert "Revisão dos campos críticos" in html
    assert "IBGE — Recenseador 2026" in html
    assert "edital.orgao" in html
    assert "cargo[0].nome" in html
    # o template exibe "{{ d.resolvidos }}/{{ d.total }}&nbsp;campo(s) revisado(s)"
    import re as _re
    m_progress = _re.search(r"<strong>.*?</strong>&nbsp;campo\(s\)", html, _re.S)
    assert m_progress, f"linha de progresso não renderizada: {html[:2000]}"
    assert "campo(s)" in m_progress.group(0)
    assert "Recenseador" in html
    assert "confirmar" in html and "Corrigir" in html


def test_revisao_campo_confirmar_chama_cli_com_flag(gui, monkeypatch):
    m, cliente, _ = gui
    chamadas = _falso_cli(
        monkeypatch,
        m,
        revisao=REVISAO_FIXTURE,
        saida="Campo confirmado",
    )

    resposta = cliente.post(
        "/editais/ibge-03-2026/revisar/campo",
        data={"caminho": "edital.orgao", "acao": "confirmar"},
    )
    assert resposta.status_code == 200

    revisar = [c for c in chamadas if c["args"][:2] == ["edital", "revisar"]]
    assert len(revisar) == 2  # --confirmar + --listar --json para refrescar fragmento
    assert "--confirmar" in revisar[0]["args"]
    assert "edital.orgao" in revisar[0]["args"]
    assert "--nao-interativo" in revisar[0]["args"]
    assert "Campo confirmado" in resposta.text


def test_revisao_campo_corrigir_chama_cli_com_json(gui, monkeypatch):
    m, cliente, _ = gui
    chamadas = _falso_cli(
        monkeypatch,
        m,
        revisao=REVISAO_FIXTURE,
        saida="Correção aplicada",
    )

    resposta = cliente.post(
        "/editais/ibge-03-2026/revisar/campo",
        data={"caminho": "edital.orgao", "acao": "corrigir", "valor": "IBGE Corrigido"},
    )
    assert resposta.status_code == 200

    revisar = [c for c in chamadas if c["args"][:2] == ["edital", "revisar"]]
    assert "--correcoes" in revisar[0]["args"]
    assert "--nao-interativo" in revisar[0]["args"]
    assert "\"edital.orgao\"" in revisar[0]["args"][revisar[0]["args"].index("--correcoes") + 1]
    assert "Correção aplicada" in resposta.text


def test_revisao_finalizar_chama_cli_com_finalizar(gui, monkeypatch):
    m, cliente, _ = gui
    chamadas = _falso_cli(
        monkeypatch,
        m,
        revisao={**REVISAO_FIXTURE, "estado": "conferido"},
        saida="Estado: conferido — 2/2 campo(s) revisado(s)",
    )

    resposta = cliente.post(
        "/editais/ibge-03-2026/revisar/finalizar",
    )
    assert resposta.status_code == 200

    revisar = [c for c in chamadas if c["args"][:2] == ["edital", "revisar"]]
    assert "--finalizar" in revisar[0]["args"]
    assert "--nao-interativo" in revisar[0]["args"]
    assert "Estado: conferido" in resposta.text


def test_revisao_erro_do_cli_aparece_como_erro(gui, monkeypatch):
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        revisao=REVISAO_FIXTURE,
        saida="Erro: campo crítico desconhecido",
        exit_code=2,
    )

    resposta = cliente.post(
        "/editais/ibge-03-2026/revisar/campo",
        data={"caminho": "edital.inexistente", "acao": "confirmar"},
    )
    assert resposta.status_code == 200
    assert "Erro" in resposta.text


def _versao(versao: int, extracao_estado: str, hash_curto: str) -> dict:
    return {
        "chave": "ibge-03-2026",
        "versao": versao,
        "identificacao": "IBGE — Recenseador 2026",
        "nome_original": f"v{versao}.pdf",
        "escaneado": False,
        "extracao_estado": extracao_estado,
        "paginas": 144,
        "correcoes": 0,
        "hash": hash_curto,
        "alertas": [],
        "acervo": {"estado": "indexado", "trechos": 10},
    }


def test_lista_agrupa_versoes_repetidas_do_mesmo_edital(gui, monkeypatch):
    """Hierarquia: uma linha por edital; versões anteriores recuadas com estado."""
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        lista=[
            _versao(3, "extraido", "aaa111bbb222"),
            _versao(2, "conferido", "ccc333ddd444"),
            _versao(1, "falhou", "eee555fff666"),
        ],
    )

    html = cliente.get("/editais").text
    # destaque único do edital (não uma linha por versão)
    assert html.count("<strong>IBGE — Recenseador 2026</strong>") == 1
    assert "v3 de 3" in html
    assert "3 versões" in html
    # versões anteriores aparecem com o próprio estado, sem virar linha principal
    assert "versões anteriores" in html
    assert "v2 (conferido)" in html
    assert "v1 (falhou)" in html


def test_timeout_do_cli_vira_mensagem_amigável_com_etapa(gui, monkeypatch):
    """Tempo esgotado: motivo + etapa + ação segura, nunca 'Timeout (300s)' cru."""
    import subprocess

    m, _, _ = gui

    def _estourar(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=["athenai"], timeout=7)

    monkeypatch.setattr(m.subprocess, "run", _estourar)

    result = m.run_cli(["edital", "listar", "--json"], timeout=7, etapa="listagem de editais")

    assert result["success"] is False
    assert result["timeout"] is True
    assert "Tempo esgotado na listagem de editais" in result["stderr"]
    assert "7s" in result["stderr"]
    assert "Motivo nos logs" in result["stderr"]
    assert "nada é duplicado" in result["stderr"]
    assert "Timeout (7s)" not in result["stderr"]


def test_rota_extrair_devolve_o_que_o_cli_diz(gui, monkeypatch):
    """POST de retry devolve a resposta honesta do CLI + link para atualizar."""
    m, cliente, _ = gui
    chamadas = _falso_cli(
        monkeypatch,
        m,
        saida="Estado registrado como 'falhou' (nada fica pendente).",
        exit_code=3,
    )

    resposta = cliente.post("/editais/ibge-03-2026/extrair")

    assert resposta.status_code == 200
    assert "Estado registrado como 'falhou'" in resposta.text
    assert "Atualizar estado" in resposta.text
    # a chamada nomeia a etapa para a mensagem de tempo esgotado
    assert chamadas[-1]["args"] == ["edital", "extrair", "ibge-03-2026"]
    assert chamadas[-1]["etapa"] == "extração estruturada do edital"


def _linha_edital(chave, versao, estado, **extra):
    """Linha no formato que `athenai edital listar --json` devolve."""
    dados = {
        "chave": chave,
        "versao": versao,
        "identificacao": None,
        "nome_original": "edital.pdf",
        "escaneado": False,
        "extracao_estado": estado,
        "paginas": 3,
        "correcoes": 0,
        "hash": "abc123def456",
        "alertas": [],
        "acervo": {"estado": "ausente", "trechos": 0},
    }
    dados.update(extra)
    return dados


def test_lista_oferece_extrair_somente_para_pendente_ou_falhou(gui, monkeypatch):
    """Botão de retry na lista: pendente/falhou têm; conferido não tem."""
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        lista=[
            _linha_edital("ibge-03-2026", 25, "pendente"),
            _linha_edital("outro-credito", 1, "conferido"),
            _linha_edital("edital-quebrado", 2, "falhou"),
        ],
    )

    html = cliente.get("/editais").text

    assert 'hx-post="/editais/ibge-03-2026/extrair"' in html
    assert 'hx-post="/editais/edital-quebrado/extrair"' in html
    assert "Tentar extração novamente" in html  # rótulo do estado falhou
    assert 'hx-post="/editais/outro-credito/extrair"' not in html
    # o retry responde no container da própria linha, sem recarregar a página
    assert 'hx-target="#extrair-ibge-03-2026"' in html


def test_lista_mostra_o_acervo_da_chave_nao_de_uma_versao_só(gui, monkeypatch):
    """v25 pendente sem documento não pode esconder os 775 trechos da v11."""
    m, cliente, _ = gui
    _falso_cli(
        monkeypatch,
        m,
        lista=[
            _linha_edital(
                "ibge-03-2026", 25, "pendente",
                acervo={"estado": "ausente", "trechos": 0},
                acervo_chave={"estado": "indexado", "trechos": 775},
            ),
            _linha_edital(
                "ibge-03-2026", 11, "conferido",
                acervo={"estado": "indexado", "trechos": 775},
                acervo_chave={"estado": "indexado", "trechos": 775},
            ),
        ],
    )

    html = cliente.get("/editais").text

    assert "775 trecho(s)" in html
    assert "sem acervo" not in html
