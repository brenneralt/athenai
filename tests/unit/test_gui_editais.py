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


def _falso_cli(monkeypatch, m, *, lista=None, detalhe=None, exit_code=0, saida=""):
    """Substitui o subprocesso do CLI por respostas fixas por subcomando."""
    chamadas: list[dict] = []

    def fake(args, timeout=120):
        chamadas.append({"args": list(args), "timeout": timeout})
        if args[:2] == ["edital", "listar"]:
            corpo = json.dumps(lista or [], ensure_ascii=False)
        elif args[:2] == ["edital", "mostrar"]:
            corpo = json.dumps(detalhe, ensure_ascii=False) if detalhe else ""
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


def test_detalhe_inexistente_mostra_erro_honesto(gui, monkeypatch):
    m, cliente, _ = gui
    _falso_cli(monkeypatch, m, exit_code=2, saida="")

    resposta = cliente.get("/editais/nao-existe")
    assert resposta.status_code == 200
    assert "não foi possível ler este edital" in resposta.text
