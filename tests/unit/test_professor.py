"""Regressões do Professor no CLI (GEMINI 10.4, 4.7) — busca real no Knowledge Engine.

Bug corrigido: `cmd_questoes_professor` chamava `gerar_aula_estruturada` sem
`buscar_fn`, e `_encontrar_fontes_para_assunto` devolvia `[]` — a aula
estruturada saía SEM fontes, silenciosamente.

Cenários cobertos:
 1. Aula estruturada com documentos indexados RETORNA fontes (busca FTS5 real).
 2. `cmd_questoes_professor` passa `buscar_fn` — a busca do Knowledge Engine é
    realmente executada nos modos `aula` e `guiada` (busca mockada).
 3. Sem documentos no acervo: falha honesta com explicação (GEMINI 4.7),
    nunca saída vazia sem motivo.
 4. Escopo por edital: documento de OUTRO edital não vira fonte da aula.

Banco sempre temporário (`tmp_path`) — nunca `storage/athenai.db`.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import text

from athenai.cli import _buscar_fontes_professor, cmd_questoes_professor
from athenai.contests.models import NoticeVersion
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.knowledge.ingestion import index_chunks_fts5
from athenai.knowledge.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentType,
)
from athenai.questions.models import Question

import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401


# Texto do acervo: precisa conter TODOS os termos da consulta natural
# ("Língua Portuguesa Concordância verbal"), porque o FTS5 usa AND implícito.
TEXTO_APOSTILA = (
    "Língua Portuguesa: regras da concordância verbal nos concursos "
    "públicos, com exemplos de sujeito e predicado."
)


@pytest.fixture()
def sessao(tmp_path):
    """Engine SQLite em arquivo com FTS5 (mesmo esquema da migration 0006)."""
    engine = make_engine(tmp_path / "professor_fontes.db")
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
    factory = make_session_factory(engine)
    yield factory
    engine.dispose()


class Args:
    """Namespace simples para simular argparse (mesmo padrão do CLI)."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        defaults = {
            "modo": "aula",
            "disciplina": "Língua Portuguesa",
            "assunto": "Concordância verbal",
            "questao": None,
            "tipo_desafio": "tentar_antes",
            "edital": "ibge-03-2026",
        }
        for key, value in defaults.items():
            if key not in self.__dict__:
                setattr(self, key, value)


def _criar_edital(db, chave: str) -> NoticeVersion:
    nv = NoticeVersion(
        chave=chave,
        arquivo=f"{chave}.pdf",
        versao=1,
        hash_sha256=(chave[:8].ljust(8, "a") + "0" * 64)[:64],
        extracao_estado="conferido",
        texto_por_pagina=[],
        extracao={"datas": {}},
    )
    db.add(nv)
    db.flush()
    return nv


def _criar_doc_indexado(
    db, *, filename: str, texto: str, pagina: int, notice_version_id=None
) -> Document:
    """Cria documento com um chunk e indexa no FTS5."""
    doc = Document(
        notice_version_id=notice_version_id,
        filename=filename,
        original_path=f"/tmp/{filename}",
        file_hash=(filename[:16].ljust(16, "x") + "0" * 64)[:64],
        file_size=1000,
        mime_type="application/pdf",
        doc_type=DocumentType.PDF,
        status=DocumentStatus.READY,
        total_pages=10,
        total_chunks=1,
        total_chars=len(texto),
    )
    db.add(doc)
    db.flush()
    db.add(
        DocumentChunk(
            document_id=doc.id,
            chunk_index=0,
            text=texto,
            text_clean=texto,
            page_start=pagina,
            page_end=pagina,
            char_start=0,
            char_end=len(texto),
        )
    )
    db.flush()
    index_chunks_fts5(db, doc.id)
    return doc


def _criar_questao(db) -> Question:
    q = Question(
        banca="Cebraspe",
        ano=2026,
        orgao="IBGE",
        cargo="Recenseador",
        disciplina="Língua Portuguesa",
        assunto="Concordância verbal",
        enunciado="Assinale a opção em que há concordância verbal correta.",
        gabarito="C",
        origem="importado",
    )
    db.add(q)
    db.flush()
    return q


def _resultado_mockado(filename: str = "fonte_mockada.pdf"):
    """Resultado no formato de `knowledge.search.SearchResult` (sem FTS real)."""
    return SimpleNamespace(
        chunk_id=1,
        document_id=1,
        document_filename=filename,
        chunk_index=0,
        page_start=7,
        page_end=7,
        snippet="s",
        rank=0.0,
        text_clean="trecho mockado do Knowledge Engine",
    )


# ---------------------------------------------------------------------------
# 1. Aula com documentos indexados → fontes reais
# ---------------------------------------------------------------------------


class TestAulaComFontesReais:
    def test_aula_com_documentos_indexados_retorna_fontes(self, sessao):
        """Com documentos no Knowledge Engine, a aula traz referência verificável."""
        with sessao() as db:
            nv = _criar_edital(db, "ibge-03-2026")
            _criar_doc_indexado(
                db,
                filename="apostila_concordancia.pdf",
                texto=TEXTO_APOSTILA,
                pagina=12,
                notice_version_id=nv.id,
            )
            db.commit()

        saidas: list[str] = []
        rc = cmd_questoes_professor(
            Args(modo="aula", disciplina="Língua Portuguesa", assunto="Concordância verbal"),
            escrever=saidas.append,
            Sessao=sessao,
        )

        assert rc == 0
        texto = "\n".join(saidas)
        assert "apostila_concordancia.pdf" in texto, "aula deve citar a fonte do acervo"
        assert "Fonte principal" in texto
        assert "pág. 12" in texto

    def test_buscar_fontes_professor_devolve_contrato_do_professor(self, sessao):
        """O adaptador devolve `.documento`, `.pagina` e `.trecho` (contrato)."""
        with sessao() as db:
            nv = _criar_edital(db, "ibge-03-2026")
            _criar_doc_indexado(
                db,
                filename="apostila_concordancia.pdf",
                texto=TEXTO_APOSTILA,
                pagina=12,
                notice_version_id=nv.id,
            )
            db.commit()

            fontes = _buscar_fontes_professor(
                db, "ibge-03-2026", "Língua Portuguesa", "Concordância verbal", 3
            )

        assert fontes, "busca real no FTS5 deve encontrar o documento indexado"
        fonte = fontes[0]
        assert fonte.documento == "apostila_concordancia.pdf"
        assert fonte.pagina == "12"
        assert "concordância verbal" in fonte.trecho.lower()

    def test_material_sem_edital_vinculado_entra_no_escopo(self, sessao):
        """Apostila sem edital é material comum: entra no escopo do edital ativo."""
        with sessao() as db:
            _criar_edital(db, "ibge-03-2026")
            _criar_doc_indexado(
                db,
                filename="apostila_geral.pdf",
                texto=TEXTO_APOSTILA,
                pagina=3,
                notice_version_id=None,
            )
            db.commit()

            fontes = _buscar_fontes_professor(
                db, "ibge-03-2026", "Língua Portuguesa", "Concordância verbal", 3
            )

        assert fontes
        assert fontes[0].documento == "apostila_geral.pdf"

    def test_edital_inexistente_no_banco_busca_global(self, sessao):
        """Chave sem NoticeVersion: busca global (mesmo comportamento do chat)."""
        with sessao() as db:
            _criar_doc_indexado(
                db,
                filename="apostila_geral.pdf",
                texto=TEXTO_APOSTILA,
                pagina=5,
                notice_version_id=None,
            )
            db.commit()

            fontes = _buscar_fontes_professor(
                db, "edital-que-nao-existe", "Língua Portuguesa", "Concordância verbal", 3
            )

        assert fontes, "sem edital no banco, a busca não pode inventar escopo"


# ---------------------------------------------------------------------------
# 2. `cmd_questoes_professor` passa `buscar_fn` (busca mockada)
# ---------------------------------------------------------------------------


class TestCmdProfessorPassaBuscarFn:
    def test_modo_aula_executa_a_busca_do_knowledge_engine(self, sessao, monkeypatch):
        """Regressão: o modo `aula` chama `search_chunks` (via `buscar_fn`)."""
        from athenai.knowledge import search as busca_knowledge

        chamadas: list[dict] = []

        def busca_falsa(db_, consulta, **kwargs):
            chamadas.append({"consulta": consulta, "document_ids": kwargs.get("document_ids")})
            return [_resultado_mockado()]

        monkeypatch.setattr(busca_knowledge, "search_chunks", busca_falsa)

        with sessao() as db:
            _criar_edital(db, "ibge-03-2026")
            db.commit()

        saidas: list[str] = []
        rc = cmd_questoes_professor(
            Args(modo="aula", disciplina="Língua Portuguesa", assunto="Concordância verbal"),
            escrever=saidas.append,
            Sessao=sessao,
        )

        assert rc == 0
        assert chamadas, "a aula DEVE executar a busca do Knowledge Engine (buscar_fn)"
        assert "concordância" in chamadas[0]["consulta"].lower()
        # A fonte mockada aparece na teoria da aula
        assert "fonte_mockada.pdf" in "\n".join(saidas)

    def test_modo_guiada_tambem_recebe_buscar_fn(self, sessao, monkeypatch):
        """`gerar_resolucao_guiada` também recebe o `buscar_fn` (GEMINI 10.4)."""
        from athenai.knowledge import search as busca_knowledge

        chamadas: list[dict] = []

        def busca_falsa(db_, consulta, **kwargs):
            chamadas.append({"consulta": consulta})
            return [_resultado_mockado()]

        monkeypatch.setattr(busca_knowledge, "search_chunks", busca_falsa)

        with sessao() as db:
            _criar_edital(db, "ibge-03-2026")
            questao = _criar_questao(db)
            questao_id = questao.id
            db.commit()

        saidas: list[str] = []
        rc = cmd_questoes_professor(
            Args(modo="guiada", questao=questao_id),
            escrever=saidas.append,
            Sessao=sessao,
        )

        assert rc == 0
        assert chamadas, "resolução guiada deve consultar o Knowledge Engine"
        texto = "\n".join(saidas)
        assert "fonte_mockada.pdf" in texto
        assert "Referência:" in texto


# ---------------------------------------------------------------------------
# 3. Sem documentos → falha honesta (GEMINI 4.7)
# ---------------------------------------------------------------------------


class TestAulaSemDocumentos:
    def test_aula_sem_acervo_explica_a_ausencia_de_fonte(self, sessao):
        """Busca executada e vazia: a aula diz o que houve e o que fazer."""
        with sessao() as db:
            _criar_edital(db, "ibge-03-2026")
            db.commit()

        saidas: list[str] = []
        rc = cmd_questoes_professor(
            Args(modo="aula", disciplina="Língua Portuguesa", assunto="Concordância verbal"),
            escrever=saidas.append,
            Sessao=sessao,
        )

        assert rc == 0
        texto = "\n".join(saidas)
        assert "não retornou nenhum trecho" in texto
        assert "indexe material" in texto.lower()
        assert "Sem fonte direta no Knowledge Engine" in texto

    def test_aula_sem_buscar_fn_avisa_que_nada_foi_consultado(self):
        """Sem `buscar_fn`, a aula não finge ter consultado o acervo."""
        from athenai.questions.teaching.professor import (
            ProfessorContext,
            gerar_aula_estruturada,
        )

        contexto = ProfessorContext(edital_chave="ibge-03-2026")
        aula = gerar_aula_estruturada(contexto, "Direito", "Administrativo")

        assert aula.fontes == []
        assert "Nenhuma busca no Knowledge Engine foi configurada" in aula.teoria

    def test_guiada_sem_acervo_explica_a_ausencia_de_fonte(self, sessao):
        """Regressão: resolução guiada sem acervo avisa motivo + ação
        (não segue em silêncio nem simula referência)."""
        with sessao() as db:
            _criar_edital(db, "ibge-03-2026")
            questao = _criar_questao(db)
            questao_id = questao.id
            db.commit()

        saidas: list[str] = []
        rc = cmd_questoes_professor(
            Args(modo="guiada", questao=questao_id),
            escrever=saidas.append,
            Sessao=sessao,
        )

        assert rc == 0
        texto = "\n".join(saidas)
        assert "não retornou nenhum trecho" in texto
        assert "indexe material" in texto.lower()
        assert "Sem fonte direta no Knowledge Engine" in texto
        assert "Referência:" not in texto


# ---------------------------------------------------------------------------
# 4. Escopo por edital
# ---------------------------------------------------------------------------


class TestEscopoEdital:
    def test_documento_de_outro_edital_nao_vira_fonte(self, sessao):
        """Material de OUTRO edital fica fora do escopo da aula."""
        with sessao() as db:
            _criar_edital(db, "ibge-03-2026")
            outro = _criar_edital(db, "outro-edital-2026")
            _criar_doc_indexado(
                db,
                filename="material_de_outro_edital.pdf",
                texto=TEXTO_APOSTILA,
                pagina=4,
                notice_version_id=outro.id,
            )
            db.commit()

            fontes = _buscar_fontes_professor(
                db, "ibge-03-2026", "Língua Portuguesa", "Concordância verbal", 3
            )

        assert fontes == [], "documento de outro edital não pode entrar no escopo"

        saidas: list[str] = []
        rc = cmd_questoes_professor(
            Args(modo="aula", disciplina="Língua Portuguesa", assunto="Concordância verbal"),
            escrever=saidas.append,
            Sessao=sessao,
        )
        assert rc == 0
        texto = "\n".join(saidas)
        assert "material_de_outro_edital.pdf" not in texto
        assert "não retornou nenhum trecho" in texto
