"""Testes do serviço de envio de editais (Fase B — ADR-006).

Cobrem: PDF → NoticeVersion + Knowledge Engine (FTS5), idempotência por
hash, falha honesta no acervo, herança de identificação na retificação e
extração via gateway falso. Sem rede, sem LLM real.
"""

import json
from pathlib import Path

import pytest
from pymupdf import pymupdf
from sqlalchemy import text

from athenai.core.database import Base, make_engine, make_session_factory
from athenai.editais import servico
from athenai.editais.servico import (
    ACEVRO_AUSENTE,
    ACEVRO_FALHOU,
    ACEVRO_INDEXADO,
    EXTRACAO_FALHOU,
    chave_de_identificacao,
    enviar_edital,
)


def gerar_pdf(caminho: Path, textos: list[str]) -> Path:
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
    engine = make_engine(tmp_path / "servico.db")
    Base.metadata.create_all(engine)
    with engine.connect() as conn:
        conn.execute(
            text(
                """
                CREATE VIRTUAL TABLE document_chunk_fts USING fts5(
                    chunk_id UNINDEXED,
                    document_id UNINDEXED,
                    chunk_index UNINDEXED,
                    page_start UNINDEXED,
                    page_end UNINDEXED,
                    text_clean,
                    tokenize='unicode61'
                );
                """
            )
        )
        conn.commit()
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao, Sessao


def pdf_exemplo(caminho: Path) -> Path:
    return gerar_pdf(
        caminho,
        [
            "EDITAL N.º 03/2026 — Instituto Brasileiro de Geografia e Estatística. " * 20,
            "CARGO: Recenseador — vagas 40 ampla e 4 PCD. Remuneração R$ 4.166,27. " * 15,
            "Inscrições de 05 a 25 de novembro de 2026. Prova objetiva 31 de janeiro de 2027. " * 10,
        ],
    )


class _Resposta:
    tokens_entrada = 100
    tokens_saida = 50


class _GatewayQuebrado:
    def gerar_estruturado(self, *args, **kwargs):
        raise RuntimeError("nenhum provedor configurado")


class _GatewayOk:
    """Devolve o fixture já validado (o mesmo usado no teste de integração)."""

    def __init__(self, texto_json: str):
        from athenai.contests.analisador import ExtracaoEdital

        self._objeto = ExtracaoEdital.model_validate_json(texto_json)

    def gerar_estruturado(self, *args, **kwargs):
        return self._objeto, _Resposta()


def test_chave_de_identificacao_e_slug_seguro():
    assert chave_de_identificacao("IBGE — Recenseador 2026") == "ibge-recenseador-2026"
    assert chave_de_identificacao("../..//etc/passwd") == "etc-passwd"
    assert chave_de_identificacao("   ") == "edital"
    assert "/" not in chave_de_identificacao("a/b\\c")


def test_enviar_indexa_no_acervo_e_vincula_a_versao(db, tmp_path):
    sessao, _ = db
    pdf = pdf_exemplo(tmp_path / "edital.pdf")

    resultado = enviar_edital(
        sessao,
        pdf,
        chave="ibge-03-2026",
        identificacao="IBGE — Recenseador 2026",
        escrever=lambda *_: None,
    )

    assert resultado.ja_conhecido is False
    assert resultado.acervo == ACEVRO_INDEXADO
    assert resultado.documento is not None
    assert resultado.documento.notice_version_id == resultado.versao.id
    assert resultado.documento.total_chunks > 0
    assert resultado.versao.identificacao == "IBGE — Recenseador 2026"
    assert resultado.extracao == servico.EXTRACAO_NAO_SOLICITADA

    # o texto está recuperável pelo FTS5 (mesma tabela do Professor)
    linhas = sessao.execute(
        text("SELECT COUNT(*) FROM document_chunk_fts WHERE document_chunk_fts MATCH 'Recenseador'")
    ).scalar()
    assert linhas and linhas > 0


def test_enviar_e_idempotente_por_hash(db, tmp_path):
    sessao, _ = db
    pdf = pdf_exemplo(tmp_path / "edital.pdf")

    enviar_edital(sessao, pdf, chave="ibge-03-2026", escrever=lambda *_: None)
    segunda = enviar_edital(sessao, pdf, chave="ibge-03-2026", escrever=lambda *_: None)

    assert segunda.ja_conhecido is True
    assert segunda.versao.versao == 1
    total = sessao.execute(text("SELECT COUNT(*) FROM notice_version")).scalar()
    docs = sessao.execute(text("SELECT COUNT(*) FROM document")).scalar()
    assert total == 1 and docs == 1


def test_falha_no_acervo_preserva_o_edital(db, tmp_path, monkeypatch):
    sessao, _ = db
    pdf = pdf_exemplo(tmp_path / "edital.pdf")

    def _quebrar(*args, **kwargs):
        raise RuntimeError("disco cheio")

    monkeypatch.setattr(servico, "ingest_file", _quebrar)

    resultado = enviar_edital(sessao, pdf, chave="ibge-03-2026", escrever=lambda *_: None)

    assert resultado.acervo == ACEVRO_FALHOU
    assert "disco cheio" in (resultado.acervo_detalhe or "")
    # o edital não some por causa do acervo
    linhas = sessao.execute(text("SELECT COUNT(*) FROM notice_version")).scalar()
    assert linhas == 1
    assert any("falhou" in m for m in resultado.mensagens)


def test_sem_conhecimento_o_acervo_fica_ausente(db, tmp_path):
    sessao, _ = db
    pdf = pdf_exemplo(tmp_path / "edital.pdf")

    resultado = enviar_edital(
        sessao, pdf, chave="ibge-03-2026", conhecimento=False, escrever=lambda *_: None
    )

    assert resultado.acervo == ACEVRO_AUSENTE
    assert resultado.documento is None
    assert sessao.execute(text("SELECT COUNT(*) FROM document")).scalar() == 0


def test_retificacao_herda_a_identificacao(db, tmp_path):
    sessao, _ = db
    v1 = pdf_exemplo(tmp_path / "v1.pdf")
    v2 = gerar_pdf(tmp_path / "v2.pdf", ["EDITAL RETIFICADO N.º 03/2026 — nova data de prova. " * 30])

    enviar_edital(
        sessao, v1, chave="ibge-03-2026", identificacao="IBGE — Recenseador 2026",
        escrever=lambda *_: None,
    )
    retificada = enviar_edital(
        sessao, v2, chave="ibge-03-2026", escrever=lambda *_: None
    )

    assert retificada.versao.versao == 2
    assert retificada.versao.identificacao == "IBGE — Recenseador 2026"
    assert retificada.ja_conhecido is False


def test_identificacao_nova_sobrescreve_a_da_versao(db, tmp_path):
    sessao, _ = db
    v1 = pdf_exemplo(tmp_path / "v1.pdf")
    v2 = gerar_pdf(tmp_path / "v2.pdf", ["OUTRO EDITAL — versão corrigida. " * 40])

    enviar_edital(sessao, v1, chave="x", identificacao="Antigo rótulo", escrever=lambda *_: None)
    nova = enviar_edital(sessao, v2, chave="x", identificacao="Rótulo novo", escrever=lambda *_: None)

    assert nova.versao.identificacao == "Rótulo novo"


def test_extrair_registra_quando_o_gateway_devolve(db, tmp_path, monkeypatch):
    sessao, _ = db
    pdf = pdf_exemplo(tmp_path / "edital.pdf")
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "extracao_exemplo.json"
    monkeypatch.setattr(
        "athenai.llm.gateway.ModelGateway",
        lambda *a, **k: _GatewayOk(fixture.read_text(encoding="utf-8")),
    )

    resultado = enviar_edital(
        sessao, pdf, chave="ibge-03-2026", conhecimento=False, extrair=True,
        escrever=lambda *_: None,
    )

    assert resultado.extracao == "extraido"
    assert resultado.versao.extracao_estado == "extraido"
    assert resultado.versao.extracao, "extração deve ficar gravada"


def test_extrair_falha_honestamente_sem_desfazer_o_import(db, tmp_path, monkeypatch):
    sessao, _ = db
    pdf = pdf_exemplo(tmp_path / "edital.pdf")
    monkeypatch.setattr(
        "athenai.llm.gateway.ModelGateway",
        lambda *a, **k: _GatewayQuebrado(),
    )

    resultado = enviar_edital(
        sessao, pdf, chave="ibge-03-2026", conhecimento=True, extrair=True,
        escrever=lambda *_: None,
    )

    assert resultado.extracao == EXTRACAO_FALHOU
    assert "nenhum provedor" in (resultado.extracao_detalhe or "")
    # estado reflete a REALIDADE: falhou, nunca pendente eterno (nem extraído)
    assert resultado.versao.extracao_estado == "falhou"
    assert resultado.acervo == ACEVRO_INDEXADO  # acervo continua íntegro
    assert sessao.execute(text("SELECT COUNT(*) FROM notice_version")).scalar() == 1
    # motivo da falha fica na auditoria (GEMINI 8) — etapa + motivo
    auditoria = json.loads(
        sessao.execute(
            text("SELECT entrada FROM audit_log WHERE acao = 'edital_extracao_falhou'")
        ).scalar()
    )
    assert "nenhum provedor" in auditoria["motivo"]
    assert auditoria["etapa"] == "extracao"


def test_extrair_falha_depois_nao_fica_pendente_nem_duplica(db, tmp_path, monkeypatch):
    """Retry seguro: falhou → tentar de novo regrava a MESMA versão."""
    sessao, _ = db
    pdf = pdf_exemplo(tmp_path / "edital.pdf")
    monkeypatch.setattr(
        "athenai.llm.gateway.ModelGateway",
        lambda *a, **k: _GatewayQuebrado(),
    )
    enviar_edital(
        sessao, pdf, chave="ibge-03-2026", conhecimento=False, extrair=True,
        escrever=lambda *_: None,
    )

    # provedor volta: nova tentativa sem reimportar nada
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "extracao_exemplo.json"
    monkeypatch.setattr(
        "athenai.llm.gateway.ModelGateway",
        lambda *a, **k: _GatewayOk(fixture.read_text(encoding="utf-8")),
    )
    resultado = enviar_edital(
        sessao, pdf, chave="ibge-03-2026", conhecimento=False, extrair=True,
        escrever=lambda *_: None,
    )

    assert resultado.versao.extracao_estado == "extraido"
    assert resultado.versao.extracao, "a extração da nova tentativa fica gravada"
    # nada duplicado: uma versão só, e a auditoria registra as duas tentativas
    assert sessao.execute(text("SELECT COUNT(*) FROM notice_version")).scalar() == 1
    falhas = sessao.execute(
        text("SELECT COUNT(*) FROM audit_log WHERE acao = 'edital_extracao_falhou'")
    ).scalar()
    assert falhas == 1
