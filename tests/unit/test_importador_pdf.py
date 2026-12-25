"""Extração de questões de PDF e template JSON (ADR-013, P0-1).

Cobre:
- `extrair_questoes_pdf`: identifica questões numeradas e alternativas A–E,
  grava gabarito None (contrato do módulo) e devolve erro claro sem PDF;
- `importar_questoes_pdf`: grava no banco com dedup por enunciado;
- `obter_template_questoes`: JSON válido e parseável (formato do importador).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.importador import (
    ErroImportacao,
    extrair_questoes_pdf,
    importar_questoes_pdf,
    obter_template_questoes,
)
from athenai.questions.models import Question


def _gerar_pdf_questoes(caminho: Path) -> Path:
    """Cria um PDF mínimo com 2 questões numeradas e alternativas A–E."""
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    pagina = doc.new_page()
    texto = (
        "1. Qual é a capital do Brasil?\n"
        "A) São Paulo\n"
        "B) Brasília\n"
        "C) Rio de Janeiro\n"
        "D) Salvador\n"
        "E) Manaus\n"
        "\n"
        "2. Quanto é 2 + 2?\n"
        "A) 3\n"
        "B) 4\n"
        "C) 5\n"
        "D) 6\n"
        "E) 7\n"
    )
    pagina.insert_text((72, 72), texto, fontsize=11)
    doc.save(str(caminho))
    doc.close()
    return caminho


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "pdf_import.db")
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    yield factory
    engine.dispose()


def test_extrair_questoes_pdf_identifica_enunciado_e_alternativas(tmp_path):
    pdf = _gerar_pdf_questoes(tmp_path / "prova.pdf")
    questoes = extrair_questoes_pdf(pdf, disciplina="Português", assunto="Geral")

    assert len(questoes) == 2
    q1 = questoes[0]
    assert "capital do Brasil" in q1["enunciado"]
    assert q1["disciplina"] == "Português"
    assert q1["assunto"] == "Geral"
    assert q1["alternativas"]["B"] == "Brasília"
    assert q1["gabarito"] is None  # PDF de enunciados não tem gabarito
    assert q1["questao_numero"] == 1
    assert q1["pagina_fonte"] == 1


def test_extrair_questoes_pdf_ignora_continuacao_numerada_como_questao(tmp_path):
    """Linha "0)." (continuação quebrada pelo PDF) não vira questão 0 vazia.

    Regressão da auditoria OpenBot de 19/12/2026: um PDF com a questão 1
    quebrada em duas linhas ("... para valor ?" / "0).") gerava 8 questões
    para 7 itens, incluindo uma questão de número 0 com enunciado ".".
    """
    pymupdf = pytest.importorskip("pymupdf")
    caminho = tmp_path / "quebra.pdf"
    doc = pymupdf.open()
    pagina = doc.new_page()
    texto = (
        "1. Determine o domínio de k(x) = raiz(x - 4), definida para valor ?\n"
        "0).\n"
        "\n"
        "2. Quanto é 2 + 2?\n"
    )
    pagina.insert_text((72, 72), texto, fontsize=11)
    doc.save(str(caminho))
    doc.close()

    questoes = extrair_questoes_pdf(caminho)

    assert len(questoes) == 2
    assert [q["questao_numero"] for q in questoes] == [1, 2]
    assert "0)." in questoes[0]["enunciado"]
    assert all(q["enunciado"].strip() not in ("", ".") for q in questoes)


def test_extrair_questoes_pdf_arquivo_inexistente_erro_claro(tmp_path):
    with pytest.raises(ErroImportacao, match="PDF"):
        extrair_questoes_pdf(tmp_path / "nao_existe.pdf")


def test_extrair_questoes_pdf_sem_pymupdf_erro_instalacao(tmp_path, monkeypatch):
    """Sem pymupdf instalado, erro claro pedindo a instalação (sem traceback)."""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "pymupdf":
            raise ImportError("No module named pymupdf")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    pdf = tmp_path / "prova.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    with pytest.raises(ErroImportacao, match="pymupdf"):
        extrair_questoes_pdf(pdf)


def test_importar_questoes_pdf_grava_no_banco_e_dedup(db, tmp_path):
    pdf = _gerar_pdf_questoes(tmp_path / "prova.pdf")

    with db() as sessao:
        r1 = importar_questoes_pdf(
            sessao, pdf, disciplina="Matemática", assunto="Aritmética",
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Analista",
        )
        sessao.commit()

    assert r1["importadas"] == 2
    assert r1["erros"] == []

    with db() as sessao:
        total = sessao.query(Question).count()
        assert total == 2
        q = sessao.query(Question).first()
        assert q.gabarito is None  # sem gabarito — não é praticável ainda
        assert q.origem == "importado"
        assert q.banca == "Cebraspe"

    # reimportar o mesmo PDF não duplica (dedup por enunciado)
    with db() as sessao:
        r2 = importar_questoes_pdf(
            sessao, pdf, disciplina="Matemática", assunto="Aritmética",
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Analista",
        )
        sessao.commit()
    assert r2["importadas"] == 0
    assert r2["ignoradas_duplicadas"] == 2

    with db() as sessao:
        assert sessao.query(Question).count() == 2


def test_template_questoes_json_valido():
    """O template baixado é JSON válido e no formato aceito pelo importador."""
    import json

    conteudo = obter_template_questoes()
    dados = json.loads(conteudo)  # não pode levantar
    assert "questoes" in dados
    assert len(dados["questoes"]) >= 1
    q = dados["questoes"][0]
    # campos mínimos do contrato de importação
    for campo in ("enunciado", "disciplina", "assunto"):
        assert campo in q
    assert isinstance(q.get("alternativas"), dict) or q.get("alternativas") is None


# ===== ADR-013 P0-2: erro por questão em linguagem de uso =====


def test_texto_erro_questao_sanea_erro_tecnico(caplog):
    """Exceção de banco (SQL/constraint) vira frase de uso; original no log."""
    import logging

    from athenai.questions.importador import _texto_erro_questao

    # fileConfig do Alembic (disable_existing_loggers) desliga este logger
    # em testes anteriores da sessão — reabilitar (padrão do repositório).
    logging.getLogger("athenai.questions.importador").disabled = False
    with caplog.at_level(logging.WARNING, logger="athenai.questions.importador"):
        texto = _texto_erro_questao(
            Exception(
                "no such table: question (SQL: INSERT INTO question ...)"
            )
        )
    assert "no such table" not in texto
    assert "INSERT" not in texto
    assert "detalhe no log" in texto
    assert any("no such table" in r.getMessage() for r in caplog.records)


def test_texto_erro_questao_mantem_mensagem_de_validacao():
    """Mensagem de validação do arquivo (PT-BR de uso) passa intacta."""
    from athenai.questions.importador import _texto_erro_questao

    msg = "anulada deve ser booleano (true/false)"
    assert _texto_erro_questao(ValueError(msg)) == msg
