"""Testes de integração do CLI `athenai edital` (GEMINI 9.2).

Fluxo completo: importar → extrair (mock) → revisar → conferir → materializado.
Sem rede: provedor falso, PDFs gerados na hora, JSON do fixture.
"""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from pymupdf import pymupdf

from athenai.cli import (
    cmd_edital_importar,
    cmd_edital_listar,
    cmd_edital_mostrar,
    cmd_edital_extrair,
    cmd_edital_revisar,
)
from athenai.contests.analisador import carregar_extracao
from athenai.contests.models import NoticeVersion, Position, Requirement
from athenai.core.database import Base, make_engine, make_session_factory

FIXTURE_JSON = Path(__file__).resolve().parents[1] / "fixtures" / "extracao_exemplo.json"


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
    engine = make_engine(tmp_path / "cli_edital.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao, Sessao


class Args:
    """Namespace simples para simular argparse."""
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        if 'versao' not in self.__dict__:
            self.versao = None


def test_fluxo_completo_importar_extrair_revisar_materializa(db, tmp_path):
    """Integração: importar → extrair (JSON manual) → revisar (mock input) → conferido."""
    _, Sessao = db
    
    # 1) Importar PDF realista (páginas longas para não marcar como escaneado)
    pdf = gerar_pdf(
        tmp_path / "edital.pdf",
        [
            "EDITAL N.º 03/2026 — Instituto Brasileiro de Geografia e Estatística (IBGE). " * 20,
            "CARGO 1: Recenseador — vagas 40 ampla, 4 PCD. Remuneração R$ 4.166,27. " * 15,
            "Inscrições de 05 a 25 de novembro de 2026. Prova objetiva 31 de janeiro de 2027. " * 10,
        ],
    )

    # Mock do input/print para importar
    outputs = []
    def mock_print(s): outputs.append(s)
    def mock_input(p): return ""

    cmd_edital_importar(Args(arquivo=pdf, chave="ibge-03-2026"), escrever=mock_print, Sessao=Sessao)
    assert any("Importado" in o for o in outputs)

    # 2) Listar
    outputs.clear()
    cmd_edital_listar(Args(), escrever=mock_print, Sessao=Sessao)
    assert any("ibge-03-2026" in o for o in outputs)

    # 3) Mostrar
    outputs.clear()
    cmd_edital_mostrar(Args(chave="ibge-03-2026", versao=None), escrever=mock_print, Sessao=Sessao)
    assert any("pendente" in o for o in outputs)

    # 4) Extrair via JSON manual (sem gateway)
    outputs.clear()
    cmd_edital_extrair(Args(chave="ibge-03-2026", versao=None, json=FIXTURE_JSON), escrever=mock_print, Sessao=Sessao)
    assert any("extraido" in o for o in outputs)

    # 5) Revisar com input simulado (confirma tudo com Enter, finaliza com 'sim')
    # O fixture tem 37 campos críticos — 37 enters + 'sim' = 38 inputs
    inputs = iter([""] * 37 + ["sim"])
    outputs.clear()
    def mock_ler(p): return next(inputs)
    cmd_edital_revisar(Args(chave="ibge-03-2026", versao=None, finalizar=True), ler=mock_ler, escrever=mock_print, Sessao=Sessao)

    assert any("conferido" in o for o in outputs)
    assert any("materializados" in o for o in outputs)

    # 6) Verificar no banco: Position e Requirement criados
    with Sessao() as db_session:
        positions = db_session.query(Position).all()
        assert len(positions) >= 1
        assert positions[0].origem == "declarado e conferido"
        # estado_revisao é "confirmado" quando não há correção, "corrigido" quando há
        assert positions[0].estado_revisao in ("confirmado", "corrigido")

        requirements = db_session.query(Requirement).all()
        assert len(requirements) >= 1
        assert all(r.origem == "declarado e conferido" for r in requirements)
        # estado_revisao é "confirmado" quando não há correção, "corrigido" quando há
        assert all(r.estado_revisao in ("confirmado", "corrigido") for r in requirements)

        # Edital em estado conferido
        edital = db_session.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        assert edital.extracao_estado == "conferido"


def test_revisar_com_correcao_aplica_overlay(db, tmp_path):
    """Correção em revisão entra no overlay `correcoes`, não altera `extracao`."""
    _, Sessao = db
    pdf = gerar_pdf(
        tmp_path / "edital.pdf",
        ["EDITAL N.º 03/2026 — IBGE. " * 20, "Cargo Recenseador. " * 15],
    )

    outputs = []
    def mock_print(s): outputs.append(s)
    def mock_input(p): return ""

    cmd_edital_importar(Args(arquivo=pdf, chave="ibge-03-2026"), escrever=mock_print, Sessao=Sessao)
    cmd_edital_extrair(Args(chave="ibge-03-2026", json=FIXTURE_JSON), escrever=mock_print, Sessao=Sessao)

    # Simular: primeiro campo corrige, resto confirma (37 campos = 37 inputs), finaliza com 'sim'
    # 37 campos + 1 confirmação final = 38 inputs
    inputs = iter(["NOVO ÓRGÃO CORRIGIDO"] + [""] * 36 + ["sim"])
    outputs.clear()
    def mock_ler(p): return next(inputs)
    cmd_edital_revisar(Args(chave="ibge-03-2026", finalizar=True), ler=mock_ler, escrever=mock_print, Sessao=Sessao)

    # Usar nova sessão para ver alterações commitadas pelo CLI
    with Sessao() as db_session:
        edital = db_session.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        assert edital.correcoes is not None
        assert "edital.orgao" in edital.correcoes
        assert edital.correcoes["edital.orgao"] == "NOVO ÓRGÃO CORRIGIDO"

        # Extração bruta NÃO mudou
        assert edital.extracao["edital"]["orgao"]["valor"].startswith("Instituto Brasileiro")


def test_importar_idempotente_hash_unico(db, tmp_path):
    """Reimportar mesmo arquivo não duplica (hash único)."""
    db_session, Sessao = db
    pdf = gerar_pdf(tmp_path / "edital.pdf", ["EDITAL N.º 03/2026 — IBGE. " * 20])

    outputs = []
    def mock_print(s): outputs.append(s)

    cmd_edital_importar(Args(arquivo=pdf, chave="ibge-03-2026"), escrever=mock_print, Sessao=Sessao)
    cmd_edital_importar(Args(arquivo=pdf, chave="outra-chave"), escrever=mock_print, Sessao=Sessao)

    assert any("já importado" in o for o in outputs)

    # Só uma linha no banco
    editais = db_session.query(NoticeVersion).all()
    assert len(editais) == 1
    assert editais[0].chave == "ibge-03-2026"  # chave original preservada


def test_retificacao_nova_versao(db, tmp_path):
    """PDF diferente com mesma chave cria nova versão."""
    _, Sessao = db
    v1 = gerar_pdf(tmp_path / "v1.pdf", ["EDITAL N.º 03/2026 — original. " * 15])
    v2 = gerar_pdf(tmp_path / "v2.pdf", ["EDITAL N.º 03/2026 — RETIFICADO. " * 15])

    outputs = []
    def mock_print(s): outputs.append(s)

    cmd_edital_importar(Args(arquivo=v1, chave="ibge-03-2026"), escrever=mock_print, Sessao=Sessao)
    cmd_edital_importar(Args(arquivo=v2, chave="ibge-03-2026"), escrever=mock_print, Sessao=Sessao)

    with Sessao() as db_session:
        editais = db_session.query(NoticeVersion).filter_by(chave="ibge-03-2026").all()
        assert len(editais) == 2
        versoes = sorted([e.versao for e in editais])
        assert versoes == [1, 2]
        assert "original" in editais[0].texto_por_pagina[0]["texto"]
        assert "RETIFICADO" in editais[1].texto_por_pagina[0]["texto"]


def test_extrair_recusa_se_ja_conferido(db, tmp_path):
    """Extração falha se edital já está conferido (precisa retificar)."""
    _, Sessao = db
    pdf = gerar_pdf(tmp_path / "edital.pdf", ["EDITAL. " * 20])
    outputs = []
    def mock_print(s): outputs.append(s)

    cmd_edital_importar(Args(arquivo=pdf, chave="ibge-03-2026"), escrever=mock_print, Sessao=Sessao)
    cmd_edital_extrair(Args(chave="ibge-03-2026", json=FIXTURE_JSON), escrever=mock_print, Sessao=Sessao)

    # Forçar estado conferido
    with Sessao() as db_session:
        edital = db_session.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        edital.extracao_estado = "conferido"
        db_session.commit()

    outputs.clear()
    rc = cmd_edital_extrair(Args(chave="ibge-03-2026", json=FIXTURE_JSON), escrever=mock_print, Sessao=Sessao)
    assert rc == 2
    assert any("já conferido" in o for o in outputs)


def test_extrair_falha_persiste_estado_e_retry_sem_duplicar(db, tmp_path, monkeypatch):
    """Falha do provedor grava 'falhou' + auditoria; retry regrava a mesma versão."""
    _, Sessao = db
    pdf = gerar_pdf(tmp_path / "edital.pdf", ["EDITAL IBGE 2026. " * 20])
    outputs = []
    def mock_print(s): outputs.append(s)

    cmd_edital_importar(Args(arquivo=pdf, chave="ibge-03-2026"), escrever=mock_print, Sessao=Sessao)

    class _ProvedorQuebrado:
        def gerar_estruturado(self, *a, **k):
            raise RuntimeError("sem provedor: GEMINI_API_KEY não configurada")

    monkeypatch.setattr(
        "athenai.llm.gateway.ModelGateway", lambda *a, **k: _ProvedorQuebrado()
    )
    outputs.clear()
    rc = cmd_edital_extrair(Args(chave="ibge-03-2026", json=None), escrever=mock_print, Sessao=Sessao)
    assert rc == 3
    assert any("GEMINI_API_KEY" in o for o in outputs)
    assert any("Estado registrado como 'falhou'" in o for o in outputs)

    with Sessao() as db_session:
        edital = db_session.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        # estado reflete a realidade — nunca pendente eterno após a falha
        assert edital.extracao_estado == "falhou"
        from athenai.core.models import AuditLog

        auditoria = (
            db_session.query(AuditLog).filter_by(acao="edital_extracao_falhou").all()
        )
        assert len(auditoria) == 1
        assert "extracao" in (auditoria[0].entrada or {}).get("etapa", "")

    # provedor "volta": retry via JSON manual regrava a MESMA versão
    monkeypatch.undo()
    outputs.clear()
    rc = cmd_edital_extrair(
        Args(chave="ibge-03-2026", json=FIXTURE_JSON), escrever=mock_print, Sessao=Sessao
    )
    assert rc == 0
    with Sessao() as db_session:
        total = db_session.query(NoticeVersion).filter_by(chave="ibge-03-2026").count()
        assert total == 1, "retry não pode duplicar versão"
        edital = db_session.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        assert edital.extracao_estado == "extraido"


def test_revisar_recusa_se_nao_extraido(db, tmp_path):
    """Revisão só disponível no estado 'extraido'."""
    _, Sessao = db
    pdf = gerar_pdf(tmp_path / "edital.pdf", ["EDITAL. " * 20])
    outputs = []
    def mock_print(s): outputs.append(s)

    cmd_edital_importar(Args(arquivo=pdf, chave="ibge-03-2026"), escrever=mock_print, Sessao=Sessao)
    # NÃO extrair — estado continua 'pendente'

    rc = cmd_edital_revisar(Args(chave="ibge-03-2026"), ler=lambda p: "", escrever=mock_print, Sessao=Sessao)
    assert rc == 2
    assert any("deve estar em estado 'extraido'" in o for o in outputs)


def test_edital_escaneado_marcado(db, tmp_path):
    """PDF sem texto por página é marcado como escaneado."""
    _, Sessao = db
    # PDF vazio (3 páginas sem texto)
    pdf = gerar_pdf(tmp_path / "escaneado.pdf", ["", "", ""])

    outputs = []
    def mock_print(s): outputs.append(s)
    cmd_edital_importar(Args(arquivo=pdf, chave="escaneado-01"), escrever=mock_print, Sessao=Sessao)

    assert any("escaneado" in o for o in outputs)

    with Sessao() as db_session:
        edital = db_session.query(NoticeVersion).filter_by(chave="escaneado-01").first()
        assert edital.escaneado is True
        assert edital.extracao_estado == "pendente"



# ===== Acervo agregado por CHAVE (não por versão) =====


def _agregar_acervo(linhas):
    from athenai.cli import _agregar_acervo_por_chave

    _agregar_acervo_por_chave(linhas)
    return linhas


def test_acervo_agregado_prefere_indexado_sobre_ausente():
    """v25 pendente sem documento não pode esconder os trechos da v11."""
    linhas = _agregar_acervo([
        {"chave": "ibge-03-2026", "acervo": {"estado": "ausente", "trechos": 0}},
        {"chave": "ibge-03-2026", "acervo": {"estado": "indexado", "trechos": 775}},
        {"chave": "ibge-2026", "acervo": {"estado": "indexado", "trechos": 772}},
    ])

    assert linhas[0]["acervo_chave"] == {"estado": "indexado", "trechos": 775}
    assert linhas[1]["acervo_chave"] == {"estado": "indexado", "trechos": 775}
    assert linhas[2]["acervo_chave"] == {"estado": "indexado", "trechos": 772}


def test_acervo_agregado_ordena_estado_e_desempata_por_trechos():
    linhas = _agregar_acervo([
        {"chave": "a", "acervo": {"estado": "falhou", "trechos": 10}},
        {"chave": "a", "acervo": {"estado": "pendente", "trechos": 5}},
        {"chave": "b", "acervo": {"estado": "indexado", "trechos": 3}},
        {"chave": "b", "acervo": {"estado": "indexado", "trechos": 9}},
        {"chave": "c", "acervo": {"estado": "ausente", "trechos": 0}},
    ])

    assert linhas[0]["acervo_chave"]["estado"] == "pendente"  # > falhou > ausente
    assert linhas[2]["acervo_chave"]["trechos"] == 9          # empate: maior vence
    assert linhas[4]["acervo_chave"] == {"estado": "ausente", "trechos": 0}


def test_listar_json_traz_acervo_da_chave_com_documento_na_versao_antiga(db, tmp_path):
    """Integração: 2 versões da mesma chave; só a v1 tem documento indexado."""
    _, Sessao = db

    pdf_v1 = gerar_pdf(
        tmp_path / "v1.pdf",
        ["EDITAL N.º 03/2026 — IBGE. " * 20, "Página dois com requisitos. " * 12],
    )
    pdf_v2 = gerar_pdf(
        tmp_path / "v2.pdf",
        ["EDITAL N.º 03/2026 RETIFICADO — IBGE. " * 20, "Página dois nova. " * 12],
    )
    cmd_edital_importar(Args(arquivo=pdf_v1, chave="ibge-03-2026"), escrever=lambda s: None, Sessao=Sessao)
    cmd_edital_importar(Args(arquivo=pdf_v2, chave="ibge-03-2026"), escrever=lambda s: None, Sessao=Sessao)

    from athenai.knowledge.models import Document, DocumentStatus, DocumentType

    with Sessao() as sessao:
        v1 = (
            sessao.query(NoticeVersion)
            .filter_by(chave="ibge-03-2026", versao=1)
            .one()
        )
        sessao.add(
            Document(
                notice_version_id=v1.id,
                filename="edital.pdf",
                original_path="storage/editais/edital.pdf",
                file_hash="a" * 64,
                file_size=1024,
                mime_type="application/pdf",
                doc_type=DocumentType.PDF,
                total_pages=2,
                total_chunks=775,
                status=DocumentStatus.READY,
            )
        )
        sessao.commit()

    saidas: list[str] = []
    cmd_edital_listar(Args(json=True), escrever=saidas.append, Sessao=Sessao)

    linhas = json.loads(saidas[-1])
    assert len(linhas) == 2
    for linha in linhas:
        assert linha["acervo_chave"]["estado"] == "indexado"
        assert linha["acervo_chave"]["trechos"] == 775
    # a v2 continua sem documento próprio — só o agregado da chave aparece
    v2 = next(l for l in linhas if l["versao"] == 2)
    assert v2["acervo"] == {"estado": "ausente", "trechos": 0}


def test_cmd_elegibilidade_importa_o_modulo_correto(db):
    """Regressão: o import dizia `elegibilidade` (typo) e o comando quebrava."""
    _, Sessao = db

    with Sessao() as sessao:
        nv = NoticeVersion(
            chave="ibge-03-2026",
            arquivo="edital.pdf",
            hash_sha256="b" * 64,
            versao=1,
            texto_por_pagina=[{"pagina": 1, "texto": "texto"}],
            extracao_estado="conferido",
        )
        sessao.add(nv)
        sessao.commit()
        sessao.add(
            Position(
                notice_version_id=nv.id,
                nome="Recenseador",
                origem="declarado e conferido",
                estado_revisao="confirmado",
            )
        )
        sessao.commit()

    from athenai.cli import cmd_elegibilidade

    saidas: list[str] = []
    codigo = cmd_elegibilidade(
        Args(chave="ibge-03-2026"), escrever=saidas.append, Sessao=Sessao
    )

    assert codigo == 0
    assert any("Posição 1" in s for s in saidas)
