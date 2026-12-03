"""Testes de integração para menções @ no Professor (ADR-006 item 5).

Fluxo completo: fontes_json -> resolução -> busca restrita -> resposta honesta.
Sem fallback ao acervo global quando a seleção não traz trechos.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import text

from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
from athenai.contests.models import (
    CargoTrack,
    CargoTrackPosition,
    NoticeVersion,
    Position,
)
from athenai.knowledge.ingestion import index_chunks_fts5
from athenai.knowledge.models import Document, DocumentChunk, DocumentStatus, DocumentType
from athenai.questions.teaching import chat


@pytest.fixture()
def sessao(tmp_path):
    """Engine SQLite em arquivo com FTS5 (mesmo esquema da migration 0006)."""
    engine = make_engine(tmp_path / "mencoes.db")
    Base.metadata.create_all(engine)
    from sqlalchemy import text as _text

    with engine.connect() as conn:
        conn.execute(
            _text(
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
    factory = make_session_factory(engine)
    yield factory
    engine.dispose()


@pytest.fixture()
def db_com_dados(sessao):
    """Banco com dados de teste: edital, documento indexado, trilha e posições."""
    with sessao() as db:
        nv = NoticeVersion(
            chave="ibge-2024",
            arquivo="edital-ibge.pdf",
            hash_sha256="a" * 64,
            versao=1,
            identificacao="IBGE — Recenseador 2024",
            texto_por_pagina=[],
            extracao_estado="concluido",
        )
        db.add(nv)
        db.flush()

        doc = Document(
            notice_version_id=nv.id,
            filename="edital-ibge.pdf",
            original_path="/tmp/edital-ibge.pdf",
            file_hash="b" * 64,
            file_size=1000,
            mime_type="application/pdf",
            doc_type=DocumentType.PDF,
            status=DocumentStatus.READY,
            total_pages=10,
            total_chunks=1,
            total_chars=100,
        )
        db.add(doc)
        db.flush()

        chunk = DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            text="O cargo de Recenseador requer ensino médio completo.",
            text_clean="O cargo de Recenseador requer ensino médio completo.",
            page_start=3,
            page_end=3,
            char_start=0,
            char_end=52,
        )
        db.add(chunk)
        db.flush()
        index_chunks_fts5(db, doc.id)

        pos = Position(
            notice_version_id=nv.id,
            nome="Recenseador",
            escolaridade_exigida="Ensino médio completo",
            origem="conferido",
            estado_revisao="revisado",
        )
        db.add(pos)
        db.flush()

        track = CargoTrack(nome="Trilha IBGE", escolaridade="Ensino médio")
        db.add(track)
        db.flush()

        db.add(
            CargoTrackPosition(
                track_id=track.id,
                position_id=pos.id,
                papel="principal",
                estado="confirmado",
                origem="usuario",
            )
        )

        # Segunda posição — pendente, não deve ser considerada na resolução
        pos2 = Position(
            notice_version_id=nv.id,
            nome="Agente de Pesquisas",
            escolaridade_exigida="Ensino médio completo",
            origem="conferido",
            estado_revisao="revisado",
        )
        db.add(pos2)
        db.flush()
        db.add(
            CargoTrackPosition(
                track_id=track.id,
                position_id=pos2.id,
                papel="relacionado",
                estado="pendente",
                origem="ia",
            )
        )
        db.commit()

        return {
            "notice_version_id": nv.id,
            "document_id": doc.id,
            "track_id": track.id,
            "position_id": pos.id,
            "position_id_pendente": pos2.id,
        }


class ProvedorOk:
    """Provedor mock que retorna resposta fixa."""

    nome = "ok"

    def __init__(self, texto: str = "Resposta do tutor.") -> None:
        self.texto = texto
        self.sistemas: list[str] = []

    def gerar(self, *, modelo, prompt, sistema, timeout_s):
        self.sistemas.append(sistema or "")
        from athenai.llm.gateway import RespostaProvedor

        return RespostaProvedor(
            texto=self.texto,
            tokens_entrada=10,
            tokens_saida=5,
            latencia_ms=42,
        )


def _gateway(provedores):
    from athenai.llm.gateway import ModelGateway, Rota

    return ModelGateway(
        provedores=provedores,
        rotas={"default": [Rota(p, "modelo-teste") for p in provedores]},
    )


class TestMencoesDocumento:
    """Menção a documento direto restringe a busca a ele."""

    def test_documento_direto_encontra_trechos(self, sessao, db_com_dados):
        doc_id = db_com_dados["document_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=[doc_id],
            )

        assert r.status == "ok"
        assert r.consultou_documentos is True
        assert len(r.fontes) == 1
        assert r.fontes[0].documento == "edital-ibge.pdf"

    def test_documento_inexistente_sem_trechos(self, sessao, db_com_dados):
        """Documento inexistente na seleção NÃO cai para busca global."""
        with sessao() as db:
            r = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=[99999],
            )

        assert r.status == "sem_documentos"
        assert r.consultou_documentos is False
        assert len(r.fontes) == 0


class TestResolucaoPorEdital:
    """Resolução notice_version → documentos do edital."""

    def test_documentos_do_edital_sao_encontrados(self, sessao, db_com_dados):
        """Documentos ligados ao notice_version são resolvidos e usados na busca."""
        nv_id = db_com_dados["notice_version_id"]

        with sessao() as db:
            docs = db.query(Document).filter(Document.notice_version_id == nv_id).all()
            doc_ids = [d.id for d in docs]

        assert len(doc_ids) == 1

        with sessao() as db:
            r = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=doc_ids,
            )

        assert r.status == "ok"
        assert r.consultou_documentos is True
        assert len(r.fontes) == 1


class TestResolucaoPorTrilha:
    """Resolução cargo_track → posições confirmadas → documentos."""

    def test_so_posicoes_confirmadas_geram_documentos(self, sessao, db_com_dados):
        """A trilha tem 2 posições, mas só a confirmada resolve para o documento.

        As duas posições apontam para o mesmo edital; para provar o filtro,
        contamos por `estado` na associação, não pela existência da posição.
        """
        track_id = db_com_dados["track_id"]

        with sessao() as db:
            ctps = (
                db.query(CargoTrackPosition)
                .filter(CargoTrackPosition.track_id == track_id)
                .all()
            )
            confirmadas = [c for c in ctps if c.estado == "confirmado"]
            pendentes = [c for c in ctps if c.estado != "confirmado"]

            assert len(ctps) == 2
            assert len(confirmadas) == 1
            assert len(pendentes) == 1

            doc_ids: list[int] = []
            for c in confirmadas:
                pos = db.query(Position).filter(Position.id == c.position_id).first()
                if pos is None:
                    continue
                docs = (
                    db.query(Document)
                    .filter(Document.notice_version_id == pos.notice_version_id)
                    .all()
                )
                doc_ids.extend(d.id for d in docs)

        assert len(doc_ids) == 1

        with sessao() as db:
            r = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=doc_ids,
            )

        assert r.status == "ok"
        assert r.consultou_documentos is True
        assert len(r.fontes) == 1


class TestHonestidadeEpistemica:
    """Sem trechos na seleção ≠ fallback global (ADR-006 item 5)."""

    def test_selecao_vazia_nao_cai_para_global(self, sessao, db_com_dados):
        """document_ids=[] é seleção explícita vazia: nunca busca no acervo."""
        with sessao() as db:
            r = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=[],
            )

        assert r.status == "sem_documentos"
        assert r.consultou_documentos is False
        assert len(r.fontes) == 0

    def test_sem_document_ids_faz_busca_global(self, sessao, db_com_dados):
        """document_ids=None é o comportamento antigo: busca no acervo todo."""
        with sessao() as db:
            r = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=None,
            )

        assert r.status == "ok"
        assert r.consultou_documentos is True
        assert len(r.fontes) == 1

    def test_none_vs_lista_vazia(self, sessao, db_com_dados):
        """None (global) e [] (seleção vazia) têm comportamentos opostos."""
        with sessao() as db:
            r1 = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=None,
            )
        with sessao() as db:
            r2 = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=[],
            )

        assert r1.status == "ok"
        assert r2.status == "sem_documentos"


class TestFluxoCompletoFontes:
    """fontes_json resolvido pela GUI → document_ids → chat restrito."""

    def test_fontes_json_documento(self, sessao, db_com_dados):
        from athenai.gui.main import _resolver_fontes_json

        doc_id = db_com_dados["document_id"]
        fontes_json = json.dumps([{"tipo": "document", "id": doc_id}])

        doc_ids, erro = _resolver_fontes_json(fontes_json)
        assert erro is None
        assert doc_ids == [doc_id]

        with sessao() as db:
            r = chat.conversar(
                db,
                "o que precisa para ser recenseador?",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=doc_ids,
            )

        assert r.status == "ok"
        assert r.consultou_documentos is True

    def test_fontes_json_com_id_inexistente_nao_cai_para_global(
        self, sessao, db_com_dados
    ):
        from athenai.gui.main import _resolver_fontes_json

        # fontes_json aponta para um documento que não existe no banco
        doc_ids, erro = _resolver_fontes_json('[{"tipo": "document", "id": 424242}]')
        assert erro is None
        assert doc_ids == [424242]

        with sessao() as db:
            r = chat.conversar(
                db,
                "recenseador",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                document_ids=doc_ids,
            )

        # A busca restrita não acha nada e o Professor responde honestamente
        assert r.status == "sem_documentos"
        assert r.consultou_documentos is False
        assert len(r.fontes) == 0
