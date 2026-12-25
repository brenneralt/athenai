"""Importação no Knowledge Engine sem IDs técnicos quebrados (R3, C1).

Defeitos cobertos:
- a GUI fixava `value="1"` em oportunidade/edital — importava sempre no
  primeiro registro (o campo agora é opcional e vazio vira `None`);
- ID inexistente passava direto para o INSERT (FK quebrada/órfã) — agora
  o CLI valida antes e recusa com mensagem de uso;
- campo opcional vazio gerava 422 silencioso — agora é normalizado.
"""

import importlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from athenai.core.database import Base, make_engine

import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.questions.simulados  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.focus.models  # noqa: F401
import athenai.coordenador.models  # noqa: F401


@pytest.fixture
def db_conhecimento(tmp_path, monkeypatch):
    """Banco temporário com todas as tabelas, no ambiente do knowledge CLI."""
    db = tmp_path / "conhecimento_r3.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db))
    engine = make_engine(db)
    Base.metadata.create_all(engine)
    engine.dispose()
    return db


@pytest.fixture()
def gui(tmp_path, monkeypatch):
    """Módulo da GUI apontando para um banco temporário vazio + TestClient."""
    original = os.environ.get("ATHENAI_DB_PATH")
    db = tmp_path / "gui_r3.db"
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


def _criar_tabela_fts(db):
    """Cria a FTS5 virtual (schema da migration) num banco de `create_all`.

    Sem ela, ingestão (limpa a FTS antes de indexar) e remoção quebram
    com "no such table: document_chunk_fts" — em banco migrado ela existe.
    """
    from sqlalchemy import text

    db.execute(text(
        "CREATE VIRTUAL TABLE IF NOT EXISTS document_chunk_fts USING fts5("
        "chunk_id UNINDEXED, document_id UNINDEXED, chunk_index UNINDEXED,"
        " page_start UNINDEXED, page_end UNINDEXED, text_clean,"
        " tokenize='unicode61')"
    ))
    db.commit()


def _args(caminho: str, oportunidade=None, edital=None, recursivo=False,
          disciplina=None, assunto=None):
    return SimpleNamespace(
        caminho=caminho,
        oportunidade=oportunidade,
        edital=edital,
        recursivo=recursivo,
        disciplina=disciplina,
        assunto=assunto,
    )


# ===== CLI: validação antes do INSERT =====


def test_oportunidade_inexistente_e_recusada(db_conhecimento, tmp_path, monkeypatch, capsys):
    """ID inexistente: recusa com mensagem de uso e nem chama a ingestão."""
    from athenai.knowledge import cli as kcli

    arquivo = tmp_path / "material.txt"
    arquivo.write_text("conteúdo", encoding="utf-8")

    chamadas = []
    monkeypatch.setattr(
        kcli, "ingest_file", lambda *a, **k: chamadas.append(a) or SimpleNamespace()
    )

    codigo = kcli.cmd_importar(_args(str(arquivo), oportunidade=999))

    assert codigo == 1
    assert chamadas == []  # nada foi inserido
    saida = capsys.readouterr()
    assert "oportunidade 999 não existe" in saida.err
    assert "oportunidade lista" in saida.err


def test_edital_inexistente_e_recusado(db_conhecimento, tmp_path, monkeypatch, capsys):
    """ID de edital inexistente: recusa antes do INSERT, sem traceback."""
    from athenai.knowledge import cli as kcli

    arquivo = tmp_path / "material.txt"
    arquivo.write_text("conteúdo", encoding="utf-8")

    chamadas = []
    monkeypatch.setattr(
        kcli, "ingest_file", lambda *a, **k: chamadas.append(a) or SimpleNamespace()
    )

    codigo = kcli.cmd_importar(_args(str(arquivo), edital=999))

    assert codigo == 1
    assert chamadas == []
    saida = capsys.readouterr()
    assert "edital 999 não existe" in saida.err
    assert "Traceback" not in saida.err


def test_ids_validos_segue_para_ingestao(db_conhecimento, tmp_path, monkeypatch, capsys):
    """ID que existe: segue para a ingestão normalmente."""
    from athenai.contests.models import NoticeVersion, Opportunity
    from athenai.core.database import make_session_factory
    from athenai.knowledge import cli as kcli

    factory = make_session_factory(make_engine(db_conhecimento))
    with factory() as s:
        opp = Opportunity(orgao="IBGE", situacao="aberto")
        s.add(opp)
        s.commit()
        opp_id = opp.id
        nv = NoticeVersion(
            chave="ibge-03-2026",
            arquivo="edital_ibge_2026.pdf",
            hash_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            versao=1,
            texto_por_pagina=[],
        )
        s.add(nv)
        s.commit()
        nv_id = nv.id

    arquivo = tmp_path / "material.txt"
    arquivo.write_text("conteúdo", encoding="utf-8")

    recebidos = {}

    def _falso_ingest(db, caminho, opportunity_id=None, notice_version_id=None):
        recebidos["oportunidade"] = opportunity_id
        recebidos["edital"] = notice_version_id
        return SimpleNamespace(filename="material.txt", id=7, total_chunks=1)

    monkeypatch.setattr(kcli, "ingest_file", _falso_ingest)

    codigo = kcli.cmd_importar(
        _args(str(arquivo), oportunidade=opp_id, edital=nv_id)
    )

    assert codigo == 0
    assert recebidos == {"oportunidade": opp_id, "edital": nv_id}
    assert "Documento importado" in capsys.readouterr().out


def test_sem_ids_nao_valida_nada(db_conhecimento, tmp_path, monkeypatch):
    """Sem --oportunidade/--edital a importação segue direto (campos opcionais)."""
    from athenai.knowledge import cli as kcli

    arquivo = tmp_path / "material.txt"
    arquivo.write_text("conteúdo", encoding="utf-8")

    monkeypatch.setattr(
        kcli,
        "ingest_file",
        lambda *a, **k: SimpleNamespace(filename="material.txt", id=1, total_chunks=1),
    )

    assert kcli.cmd_importar(_args(str(arquivo))) == 0


# ===== ADR-014: tags disciplina/assunto na importação =====


def test_cli_tags_chegam_como_kwarg_para_ingestao(db_conhecimento, tmp_path, monkeypatch):
    """--disciplina/--assunto viram disciplina_nome/assunto_texto (antes:
    TypeError em ingest_file — regressão da Decisão 1)."""
    from athenai.knowledge import cli as kcli

    arquivo = tmp_path / "material.txt"
    arquivo.write_text("conteúdo", encoding="utf-8")

    recebidos: dict = {}

    def _falso_ingest(db, caminho, **kwargs):
        recebidos.update(kwargs)
        return SimpleNamespace(filename="material.txt", id=7, total_chunks=1)

    monkeypatch.setattr(kcli, "ingest_file", _falso_ingest)

    codigo = kcli.cmd_importar(
        _args(str(arquivo), disciplina="Cálculo I", assunto="Funções")
    )

    assert codigo == 0
    assert recebidos["disciplina_nome"] == "Cálculo I"
    assert recebidos["assunto_texto"] == "Funções"


def test_cli_tag_em_branco_nao_vira_kwarg(db_conhecimento, tmp_path, monkeypatch):
    """Flag vazia/whitespace não gera tag string vazia no pipeline."""
    from athenai.knowledge import cli as kcli

    arquivo = tmp_path / "material.txt"
    arquivo.write_text("conteúdo", encoding="utf-8")

    recebidos: dict = {}

    def _falso_ingest(db, caminho, **kwargs):
        recebidos.update(kwargs)
        return SimpleNamespace(filename="material.txt", id=7, total_chunks=1)

    monkeypatch.setattr(kcli, "ingest_file", _falso_ingest)

    codigo = kcli.cmd_importar(_args(str(arquivo), disciplina="   ", assunto=""))

    assert codigo == 0
    assert "disciplina_nome" not in recebidos
    assert "assunto_texto" not in recebidos


# ===== GUI: campo opcional vazio nunca vira 422 =====


def _falso_cli_gravador(monkeypatch, m):
    chamadas: list[list[str]] = []

    def fake(args, *a, **k):
        chamadas.append(list(args))
        return {"exit_code": 0, "stdout": "ok", "stderr": "", "success": True}

    monkeypatch.setattr(m, "run_cli", fake)
    return chamadas


def test_importar_gui_ids_vazios_nao_gera_422(gui, monkeypatch):
    """HTMX envia '' em campo opcional: 200, sem flag nenhuma no CLI."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/importar",
        data={"arquivo": "material.pdf", "oportunidade": "", "edital": ""},
    )

    assert resposta.status_code == 200
    assert chamadas == [["conhecimento", "importar", "material.pdf"]]


def test_importar_gui_ids_preenchidos_vao_para_o_cli(gui, monkeypatch):
    """IDs preenchidos são repassados como estão."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/importar",
        data={"arquivo": "material.pdf", "oportunidade": "5", "edital": "3"},
    )

    assert resposta.status_code == 200
    assert chamadas == [
        ["conhecimento", "importar", "material.pdf", "--oportunidade", "5", "--edital", "3"]
    ]


def test_importar_gui_sem_campos_opcionais_funciona(gui, monkeypatch):
    """Formulário sem os campos opcionais (ou só com o arquivo) funciona."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post("/conhecimento/importar", data={"arquivo": "material.pdf"})

    assert resposta.status_code == 200
    assert chamadas == [["conhecimento", "importar", "material.pdf"]]


def test_importar_gui_tags_vazias_nao_geram_flag(gui, monkeypatch):
    """HTMX envia '' nos campos de tag: flag ausente, nunca `--disciplina ''`."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/importar",
        data={"arquivo": "material.pdf", "disciplina": "", "assunto": "   "},
    )

    assert resposta.status_code == 200
    assert chamadas == [["conhecimento", "importar", "material.pdf"]]


def test_importar_gui_tags_preenchidas_vao_para_o_cli(gui, monkeypatch):
    """Tags preenchidas chegam na CLI como --disciplina/--assunto."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/importar",
        data={
            "arquivo": "material.pdf",
            "disciplina": "Cálculo I",
            "assunto": "Funções",
        },
    )

    assert resposta.status_code == 200
    assert chamadas == [
        [
            "conhecimento",
            "importar",
            "material.pdf",
            "--disciplina",
            "Cálculo I",
            "--assunto",
            "Funções",
        ]
    ]


def test_buscar_gui_topk_vazio_usa_padrao(gui, monkeypatch):
    """top_k vazio cai no padrão 10 em vez de 422."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/buscar",
        data={"query": "porcentagem", "top_k": "", "oportunidade": ""},
    )

    assert resposta.status_code == 200
    assert chamadas == [
        ["conhecimento", "buscar", "porcentagem", "--limite", "10"]
    ]


def test_perguntar_gui_topk_vazio_usa_padrao(gui, monkeypatch):
    """top_k vazio cai no padrão 5 em vez de 422."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/perguntar", data={"query": "o que é?", "top_k": ""}
    )

    assert resposta.status_code == 200
    assert chamadas == [
        ["conhecimento", "perguntar", "o que é?", "--top-k", "5"]
    ]


def test_buscar_gui_topk_negativo_erro_claro(gui, monkeypatch):
    """Top-K −5 não passa em silêncio: mensagem de uso, CLI não é chamado
    (A3-CONHECIMENTO-03, ADR-013 P0-2)."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/buscar",
        data={"query": "porcentagem", "top_k": "-5", "oportunidade": ""},
    )

    assert resposta.status_code == 200
    assert chamadas == []
    assert "Top-K" in resposta.text
    assert "-5" in resposta.text
    assert "erro" in resposta.text  # status "falhou"/"erro" visível


def test_buscar_gui_topk_nao_numerico_erro_claro(gui, monkeypatch):
    """Top-K com texto (ex.: 'abc') também recebe erro de uso, sem jargão."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/buscar",
        data={"query": "porcentagem", "top_k": "abc", "oportunidade": ""},
    )

    assert resposta.status_code == 200
    assert chamadas == []
    assert "Top-K" in resposta.text
    assert "número" in resposta.text


def test_perguntar_gui_topk_negativo_erro_claro(gui, monkeypatch):
    """Mesma validação na rota perguntar."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post(
        "/conhecimento/perguntar", data={"query": "o que é?", "top_k": "0"}
    )

    assert resposta.status_code == 200
    assert chamadas == []
    assert "Top-K" in resposta.text
    assert "pelo menos 1" in resposta.text


def test_formulario_conhecimento_sem_value_fixo():
    """O template não fixa mais `value="1"` nos IDs (importava no registro 1)."""
    from athenai.gui import main as m

    html = (Path(m.__file__).parent / "templates" / "conhecimento.html").read_text(
        encoding="utf-8"
    )
    assert 'id="c-oportunidade" value="1"' not in html.replace("\n", " ")
    assert 'id="c-edital" value="1"' not in html.replace("\n", " ")


# ===== GUI: listar documentos + excluir do acervo =====


def test_remover_gui_chama_cli_com_forcar(gui, monkeypatch):
    """Excluir na GUI delega ao mesmo `conhecimento remover` do CLI."""
    m, cliente = gui
    chamadas = _falso_cli_gravador(monkeypatch, m)

    resposta = cliente.post("/conhecimento/remover", data={"doc_id": "7"})

    assert resposta.status_code == 200
    assert chamadas == [["conhecimento", "remover", "7", "--forcar"]]


def test_pagina_conhecimento_lista_documentos_com_excluir(gui, monkeypatch):
    """A página mostra os documentos reais (via CLI --json) com botão Excluir."""
    import json as _json

    m, cliente = gui

    def fake(args, *a, **k):
        if len(args) > 1 and args[1] == "listar":
            return {
                "exit_code": 0,
                "stdout": _json.dumps([{
                    "id": 7, "filename": "apostila.pdf", "total_chunks": 42,
                    "total_pages": 10, "status": "ready", "doc_type": "pdf",
                    "disciplina_nome": "Matemática", "assunto_texto": "Frações",
                }]),
                "stderr": "",
                "success": True,
            }
        return {"exit_code": 0, "stdout": "ok", "stderr": "", "success": True}

    monkeypatch.setattr(m, "run_cli", fake)
    resposta = cliente.get("/conhecimento")

    assert resposta.status_code == 200
    assert "apostila.pdf" in resposta.text
    assert "Matemática" in resposta.text
    assert "/conhecimento/remover" in resposta.text
    assert "Excluir" in resposta.text


def test_remover_gui_e2e_remove_do_banco(gui, tmp_path):
    """Ponta a ponta (CLI real via subprocesso): POST remover apaga o documento."""
    from athenai.core.database import get_session
    from athenai.knowledge.ingestion import ingest_file

    _m, cliente = gui
    arquivo = tmp_path / "para-excluir.txt"
    arquivo.write_text("conteúdo de teste para exclusão via GUI. " * 5, encoding="utf-8")
    with get_session() as db:
        _criar_tabela_fts(db)
        doc = ingest_file(db, str(arquivo))
        db.commit()
        doc_id = doc.id

    resposta = cliente.post("/conhecimento/remover", data={"doc_id": str(doc_id)})

    assert resposta.status_code == 200
    with get_session() as db:
        from athenai.knowledge.models import Document

        assert db.get(Document, doc_id) is None


def test_listar_json_nao_quebra_e_traz_disciplina(db_conhecimento, tmp_path, capsys):
    """Regressão: `--json` do listar referenciava `doc.edital_id` (atributo
    inexistente) e quebrava com AttributeError — o caminho nunca rodava
    porque o parser do knowledge não declarava a flag."""
    import json as _json

    from athenai.core.database import get_session
    from athenai.knowledge import cli as kcli
    from athenai.knowledge.ingestion import ingest_file

    arquivo = tmp_path / "listavel.txt"
    arquivo.write_text("conteúdo listável em json. " * 5, encoding="utf-8")
    with get_session() as db:
        _criar_tabela_fts(db)
        ingest_file(db, str(arquivo), disciplina_nome="Matemática")
        db.commit()

    codigo = kcli.cmd_listar(SimpleNamespace(
        oportunidade=None, edital=None, status=None, limite=50, json=True,
    ))
    assert codigo == 0
    dados = _json.loads(capsys.readouterr().out)
    assert dados[0]["filename"] == "listavel.txt"
    assert dados[0]["disciplina_nome"] == "Matemática"
