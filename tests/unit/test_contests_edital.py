"""Testes do importador de edital PDF (GEMINI 9.2 e 13): regras determinísticas.

PDFs de teste são gerados na hora com PyMuPDF — nenhuma dependência de rede.
"""

from pathlib import Path

import pymupdf
import pytest

from athenai.contests.edital import (
    LIMIAR_ESCANEADO_CHARS,
    ErroEdital,
    PaginaEdital,
    buscar_edital,
    eh_escaneado,
    hash_do_arquivo,
    importar_edital,
    listar_editais,
)
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog


def gerar_pdf(caminho: Path, textos: list[str]) -> Path:
    """Cria um PDF de teste; string vazia = página sem texto (simula escaneado)."""
    doc = pymupdf.open()
    for texto in textos:
        pagina = doc.new_page()
        if texto:
            pagina.insert_text((72, 72), texto, fontsize=11)
    doc.save(str(caminho))
    doc.close()
    return caminho


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "editais.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao


def test_hash_e_deterministico_e_muda_com_o_conteudo(tmp_path):
    a = gerar_pdf(tmp_path / "a.pdf", ["Edital N.º 03/2026"])
    b = gerar_pdf(tmp_path / "b.pdf", ["Edital N.º 04/2026"])

    assert hash_do_arquivo(a) == hash_do_arquivo(a)
    assert hash_do_arquivo(a) != hash_do_arquivo(b)
    assert len(hash_do_arquivo(a)) == 64


def test_importar_cria_versao_com_texto_por_pagina_e_audita(db, tmp_path):
    pdf = gerar_pdf(
        tmp_path / "edital.pdf",
        [
            "EDITAL N.º 03/2026 — IBGE. " * 20,
            "Página dois com requisitos do concurso. " * 12,
        ],
    )

    resultado = importar_edital(db, pdf, chave="ibge-03-2026")
    db.commit()

    versao = resultado.versao
    assert resultado.ja_conhecido is False
    assert (versao.chave, versao.versao) == ("ibge-03-2026", 1)
    assert versao.escaneado is False
    assert versao.extracao_estado == "pendente"
    assert [p["pagina"] for p in versao.texto_por_pagina] == [1, 2]
    assert "EDITAL" in versao.texto_por_pagina[0]["texto"]
    assert "requisitos" in versao.texto_por_pagina[1]["texto"]
    assert "edital_importado" in [a.acao for a in db.query(AuditLog).all()]


def test_reimportar_o_mesmo_arquivo_e_idempotente(db, tmp_path):
    pdf = gerar_pdf(tmp_path / "edital.pdf", ["EDITAL N.º 03/2026 — IBGE. " * 20])

    primeira = importar_edital(db, pdf, chave="ibge-03-2026")
    segunda = importar_edital(db, pdf, chave="outra-chave")
    db.commit()

    assert primeira.ja_conhecido is False
    assert segunda.ja_conhecido is True
    assert segunda.versao.id == primeira.versao.id  # hash único: não duplica
    assert len(listar_editais(db)) == 1
    # a chave original permanece a dona da linha
    assert buscar_edital(db, "ibge-03-2026").chave == "ibge-03-2026"


def test_retificacao_cria_nova_versao_e_preserva_a_anterior(db, tmp_path):
    original = gerar_pdf(
        tmp_path / "v1.pdf", ["EDITAL N.º 03/2026 — versão original. " * 12]
    )
    retificado = gerar_pdf(
        tmp_path / "v2.pdf", ["EDITAL N.º 03/2026 — RETIFICADO. " * 15]
    )

    primeira = importar_edital(db, original, chave="ibge-03-2026")
    segunda = importar_edital(db, retificado, chave="ibge-03-2026")
    db.commit()

    assert primeira.versao.versao == 1
    assert segunda.versao.versao == 2
    assert segunda.ja_conhecido is False

    # anterior preservada com o texto original (9.2)
    v1 = buscar_edital(db, "ibge-03-2026", versao=1)
    v2 = buscar_edital(db, "ibge-03-2026", versao=2)
    assert "versão original" in v1.texto_por_pagina[0]["texto"]
    assert "RETIFICADO" in v2.texto_por_pagina[0]["texto"]
    assert v1.hash_sha256 != v2.hash_sha256


def test_pdf_escaneado_e_sinalizado(db, tmp_path):
    pdf = gerar_pdf(tmp_path / "escaneado.pdf", ["", "", ""])

    resultado = importar_edital(db, pdf, chave="escaneado-01")
    db.commit()

    assert resultado.versao.escaneado is True
    assert resultado.versao.extracao_estado == "pendente"


def test_eh_escaneado_usa_limiar_de_media_por_pagina():
    textos_longos = [PaginaEdital(numero=i, texto="x" * LIMIAR_ESCANEADO_CHARS * 2)
                     for i in (1, 2)]
    textos_curto = [PaginaEdital(numero=1, texto="x" * (LIMIAR_ESCANEADO_CHARS - 1))]
    assert eh_escaneado(textos_longos) is False
    assert eh_escaneado(textos_curto) is True
    assert eh_escaneado([]) is True


def test_arquivo_inexistente_e_pdf_invalido_sao_recusados(db, tmp_path):
    with pytest.raises(ErroEdital, match="não encontrado"):
        importar_edital(db, tmp_path / "nao_existe.pdf", chave="x")

    invalido = tmp_path / "falso.pdf"
    invalido.write_bytes(b"isto nao e um pdf")
    with pytest.raises(ErroEdital, match="abrir como PDF"):
        importar_edital(db, invalido, chave="x")

    with pytest.raises(ErroEdital, match="chave"):
        importar_edital(db, gerar_pdf(tmp_path / "ok.pdf", ["x"]), chave="  ")


def test_buscar_edital_devolve_versao_mais_recente(db, tmp_path):
    importar_edital(db, gerar_pdf(tmp_path / "v1.pdf", ["um " * 100]), chave="edital-x")
    importar_edital(db, gerar_pdf(tmp_path / "v2.pdf", ["dois " * 100]), chave="edital-x")
    db.commit()

    assert buscar_edital(db, "edital-x").versao == 2
    assert buscar_edital(db, "nao-existe") is None
