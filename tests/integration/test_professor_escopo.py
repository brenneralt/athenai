"""Testes de integração — escopo do professor e semântica de interseção.

Auditoria ADR-007 (Opção A — menções cumulativas e restritivas):

    D_final = D_professor ∩ D_@menções

Cenários exigidos:
 1. Professor com três documentos vinculados, sem menção explícita.
 2. Pergunta mencionando um documento específico (dentro do escopo).
 3. Pergunta mencionando múltiplas fontes (interseção).
 4. Professor sem documentos vinculados.
 5. Documento inexistente ou incompatível (fora do escopo do professor).
 6. Professor inexistente ou inativo.
 7. Busca sem resultados dentro do escopo.
 8. Documentos externos ao escopo NÃO são recuperados.
 9. Sem fallback silencioso para busca global.
10. Menção inválida/incompatível informada (interseção vazia).
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
from athenai.knowledge.ingestion import index_chunks_fts5
from athenai.knowledge.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentType,
    Professor,
    ProfessorDocument,
)
from athenai.questions.teaching import chat


@pytest.fixture()
def sessao(tmp_path):
    """Engine SQLite em arquivo com FTS5 (mesmo esquema da migration 0006)."""
    engine = make_engine(tmp_path / "escopo_professor.db")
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


def _criar_doc_com_chunk(db, *, filename, hash_, texto, pagina):
    """Cria documento indexado com um chunk (auxiliar do fixture)."""
    doc = Document(
        notice_version_id=None,
        filename=filename,
        original_path=f"/tmp/{filename}",
        file_hash=hash_,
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
    chunk = DocumentChunk(
        document_id=doc.id,
        chunk_index=0,
        text=texto,
        text_clean=texto,
        page_start=pagina,
        page_end=pagina,
        char_start=0,
        char_end=len(texto),
    )
    db.add(chunk)
    db.flush()
    index_chunks_fts5(db, doc.id)
    return doc


@pytest.fixture()
def db_escopo(sessao):
    """Professor de Matemática com 3 documentos + 1 documento externo.

    - prof_mat (ativo): vincula doc_mat1, doc_mat2, doc_mat3
    - prof_port (ativo): vincula doc_port (FORA do escopo de Matemática)
    - Cada documento tem conteúdo distinto para provar restrição de busca.
    """
    with sessao() as db:
        doc_mat1 = _criar_doc_com_chunk(
            db,
            filename="apostila_equacoes.pdf",
            hash_="a" * 64,
            texto="Matemática: equação do segundo grau é ax² + bx + c = 0.",
            pagina=4,
        )
        doc_mat2 = _criar_doc_com_chunk(
            db,
            filename="lista_geometria.pdf",
            hash_="b" * 64,
            texto="Geometria: área do círculo vale π vezes o raio ao quadrado.",
            pagina=7,
        )
        doc_mat3 = _criar_doc_com_chunk(
            db,
            filename="caderno_estatistica.pdf",
            hash_="c" * 64,
            texto="Estatística: a média aritmética soma os valores e divide pela quantidade.",
            pagina=2,
        )
        doc_port = _criar_doc_com_chunk(
            db,
            filename="manual_concordancia.pdf",
            hash_="d" * 64,
            texto="Português: concordância verbal entre sujeito e verbo no plural.",
            pagina=9,
        )

        prof_mat = Professor(
            nome="Professor Matemática",
            materia="Matemática",
            profundidade="basico",
            estilo_explicacao="direto",
            limit_chunks=5,
            max_tokens=2000,
            ativo=True,
        )
        prof_port = Professor(
            nome="Professor Português",
            materia="Português",
            profundidade="avancado",
            estilo_explicacao="socratico",
            limit_chunks=5,
            max_tokens=2000,
            ativo=True,
        )
        db.add_all([prof_mat, prof_port])
        db.flush()

        db.add_all(
            [
                ProfessorDocument(professor_id=prof_mat.id, document_id=doc_mat1.id),
                ProfessorDocument(professor_id=prof_mat.id, document_id=doc_mat2.id),
                ProfessorDocument(professor_id=prof_mat.id, document_id=doc_mat3.id),
                ProfessorDocument(professor_id=prof_port.id, document_id=doc_port.id),
            ]
        )
        db.commit()

        return {
            "prof_mat_id": prof_mat.id,
            "prof_port_id": prof_port.id,
            "doc_mat1_id": doc_mat1.id,
            "doc_mat2_id": doc_mat2.id,
            "doc_mat3_id": doc_mat3.id,
            "doc_port_id": doc_port.id,
        }


class ProvedorOk:
    """Provedor mock que retorna resposta fixa e captura o sistema."""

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


class TestEscopoPadraoDoProfessor:
    """Cenário 1: professor com três documentos, sem menção explícita."""

    def test_busca_restrita_aos_tres_documentos_vinculados(
        self, sessao, db_escopo
    ):
        prof_id = db_escopo["prof_mat_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "equação geometria estatística média",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
            )

        assert r.status == "ok"
        documentos = {f.documento for f in r.fontes}
        # Os 3 documentos do professor podem aparecer…
        assert documentos <= {
            "apostila_equacoes.pdf",
            "lista_geometria.pdf",
            "caderno_estatistica.pdf",
        }
        # …e NENHUM externo ao escopo.
        assert "manual_concordancia.pdf" not in documentos

    def test_documento_externo_ao_escopo_nunca_aparece(self, sessao, db_escopo):
        """Cenário 8: termo que só existe no documento externo não recupera nada."""
        prof_id = db_escopo["prof_mat_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "concordância verbal",  # termo presente apenas no doc externo
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
            )

        # Dentro do escopo do professor não há trecho → honesto, sem global
        assert r.status == "sem_documentos"
        assert r.consultou_documentos is False
        assert r.fontes == []

    def test_contraprova_mesma_pergunta_sem_professor_encontra_externo(
        self, sessao, db_escopo
    ):
        """Prova de que o teste acima é por escopo, não por falta de indexação."""
        with sessao() as db:
            r = chat.conversar(
                db,
                "concordância verbal",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=None,  # sem professor → busca global (retrocompatível)
            )

        assert r.status == "ok"
        assert {f.documento for f in r.fontes} == {"manual_concordancia.pdf"}


class TestMencaoDocumentoEspecifico:
    """Cenário 2: menção a um documento específico restringe ao documento."""

    def test_mencao_dentro_do_escopo_usa_somente_ele(self, sessao, db_escopo):
        prof_id = db_escopo["prof_mat_id"]
        doc1 = db_escopo["doc_mat1_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "explique a equação do segundo grau",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
                document_ids=[doc1],
            )

        assert r.status == "ok"
        assert {f.documento for f in r.fontes} == {"apostila_equacoes.pdf"}


class TestMultiplasFontesInterseccao:
    """Cenário 3 e 10: múltiplas fontes → interseção; vazia → informa."""

    def test_interseccao_professor_com_mencao_dentro_do_escopo(
        self, sessao, db_escopo
    ):
        prof_id = db_escopo["prof_mat_id"]
        doc2 = db_escopo["doc_mat2_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "área do círculo",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
                document_ids=[doc2],
            )

        assert r.status == "ok"
        assert {f.documento for f in r.fontes} == {"lista_geometria.pdf"}

    def test_mencao_incompativel_com_professor_retorna_escopos_incompativeis(
        self, sessao, db_escopo
    ):
        """Cenário 10: menção fora do escopo do professor → interseção vazia,
        informada explicitamente — NUNCA busca global."""
        prof_id = db_escopo["prof_mat_id"]
        doc_port = db_escopo["doc_port_id"]  # documento do Professor Português

        with sessao() as db:
            r = chat.conversar(
                db,
                "concordância verbal",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
                document_ids=[doc_port],
            )

        assert r.status == "sem_documentos"
        assert r.detalhe == "escopos_incompativeis"
        assert r.consultou_documentos is False
        assert r.fontes == []
        # O documento externo não foi recuperado nem citado
        assert "manual_concordancia.pdf" not in {
            f.documento for f in r.fontes
        }

    def test_selecao_de_dois_documentos_do_escopo(self, sessao, db_escopo):
        """Dois documentos do escopo marcados: ambos são consultáveis."""
        prof_id = db_escopo["prof_mat_id"]
        doc_mat1 = db_escopo["doc_mat1_id"]
        doc_mat2 = db_escopo["doc_mat2_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "equação área",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
                document_ids=[doc_mat1, doc_mat2],
            )

        assert r.status == "ok"
        documentos = {f.documento for f in r.fontes}
        assert documentos <= {"apostila_equacoes.pdf", "lista_geometria.pdf"}
        assert "manual_concordancia.pdf" not in documentos


class TestProfessorSemDocumentos:
    """Cenário 4: professor sem documentos vinculados."""

    def test_retorna_sem_documentos_sem_chamar_llm(self, sessao, db_escopo):
        with sessao() as db:
            prof_vazio = Professor(
                nome="Professor Vazio",
                materia="História",
                ativo=True,
            )
            db.add(prof_vazio)
            db.commit()
            prof_id = prof_vazio.id

        provedor = ProvedorOk()
        with sessao() as db:
            r = chat.conversar(
                db,
                "pergunta qualquer",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        assert r.status == "sem_documentos"
        assert r.detalhe == "professor_sem_documentos"
        assert r.consultou_documentos is False
        # Sem LLM: a resposta é explicativa, não gerada
        assert provedor.sistemas == []
        assert "não possui documentos vinculados" in r.resposta


class TestDocumentoInexistenteOuIncompativel:
    """Cenário 5: documento inexistente ou fora do escopo."""

    def test_documento_inexistente_no_escopo_do_professor(self, sessao, db_escopo):
        prof_id = db_escopo["prof_mat_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "equação",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
                document_ids=[999999],
            )

        assert r.status == "sem_documentos"
        assert r.detalhe == "escopos_incompativeis"
        assert r.consultou_documentos is False


class TestProfessorInexistenteOuInativo:
    """Cenário 6 (revisto, prompt 01 lote 5): ID informado inválido falha honesto.

    Antes, professor inexistente/inativo caía no comportamento padrão com
    busca global e prompt genérico — escopo nunca autorizado. Agora:
    erro explícito, nada consultado, nenhum LLM chamado.
    """

    def test_professor_inexistente_usa_comportamento_padrao(self, sessao, db_escopo):
        provedor = ProvedorOk()
        with sessao() as db:
            r = chat.conversar(
                db,
                "equação do segundo grau",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=999999,
            )

        assert r.status == "sem_documentos"
        assert r.detalhe == "professor_invalido"
        assert r.consultou_documentos is False
        assert provedor.sistemas == []  # nenhum LLM chamado

    def test_professor_inativo_nao_restringe_nem_e_usado(self, sessao, db_escopo):
        provedor = ProvedorOk()
        with sessao() as db:
            prof_inativo = Professor(
                nome="Professor Inativo",
                materia="Química",
                ativo=False,
            )
            db.add(prof_inativo)
            db.commit()
            prof_id = prof_inativo.id

        with sessao() as db:
            r = chat.conversar(
                db,
                "equação do segundo grau",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        assert r.status == "sem_documentos"
        assert r.detalhe == "professor_invalido"
        assert r.consultou_documentos is False
        assert provedor.sistemas == []


class TestBuscaSemResultadosNoEscopo:
    """Cenário 7: busca sem resultados dentro do escopo autorizado."""

    def test_pergunta_sem_termos_no_escopo(self, sessao, db_escopo):
        prof_id = db_escopo["prof_mat_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "zzzzz termo_inexistente_qqqq",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
            )

        assert r.status == "sem_documentos"
        assert r.consultou_documentos is False
        assert r.fontes == []
        # A mensagem avisa que os materiais do professor não retornaram trechos
        assert "professor ativo" in r.resposta


class TestSemFallbackGlobal:
    """Cenário 9: garantia de ausência de fallback silencioso."""

    def test_com_escopo_nunca_recupera_documento_externo(self, sessao, db_escopo):
        """Varredura: com professor ativo, nenhuma pergunta recupera o doc externo."""
        prof_id = db_escopo["prof_mat_id"]
        perguntas = [
            "concordância verbal",  # só no externo
            "sujeito verbo plural",  # só no externo
            "equação",  # dentro do escopo
            "mediana moda",  # inexistente em qualquer lugar
        ]

        for pergunta in perguntas:
            with sessao() as db:
                r = chat.conversar(
                    db,
                    pergunta,
                    gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                    professor_id=prof_id,
                )
            externos = [
                f for f in r.fontes if f.documento == "manual_concordancia.pdf"
            ]
            assert externos == [], (
                f"pergunta {pergunta!r} recuperou documento externo ao escopo"
            )

    def test_interseccao_vazia_nao_vira_busca_global(self, sessao, db_escopo):
        """Interseção vazia → resposta explícita, sem nenhuma chamada de busca."""
        prof_id = db_escopo["prof_mat_id"]
        doc_port = db_escopo["doc_port_id"]

        with sessao() as db:
            r = chat.conversar(
                db,
                "qualquer coisa",
                gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
                professor_id=prof_id,
                document_ids=[doc_port],
            )

        assert r.status == "sem_documentos"
        assert r.detalhe == "escopos_incompativeis"
        assert r.fontes == []
        assert r.consultou_documentos is False
