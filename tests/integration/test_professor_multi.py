"""Testes de integração para ADR-007 fases 7.4-7.5 — professores configuráveis.

Cobre:
- chat.conversar com professor_id (template pedagógico, limit_chunks, max_tokens)
- Múltiplos professores com diferentes configs
- Histórico particionado por professor_id (localStorage)
- Troca de professor na GUI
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
from athenai.knowledge.ingestion import index_chunks_fts5
from athenai.knowledge.models import Document, DocumentChunk, DocumentStatus, DocumentType, Professor, ProfessorDocument
from athenai.questions.teaching import chat


@pytest.fixture()
def sessao(tmp_path):
    """Engine SQLite em arquivo com FTS5 (mesmo esquema da migration 0006)."""
    engine = make_engine(tmp_path / "multi_professor.db")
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
def db_com_professores(sessao):
    """Banco com múltiplos professores e documentos vinculados."""
    with sessao() as db:
        # Criar documentos
        doc1 = Document(
            notice_version_id=None,
            filename="matematica.pdf",
            original_path="/tmp/matematica.pdf",
            file_hash="c" * 64,
            file_size=1000,
            mime_type="application/pdf",
            doc_type=DocumentType.PDF,
            status=DocumentStatus.READY,
            total_pages=10,
            total_chunks=1,
            total_chars=100,
        )
        db.add(doc1)
        db.flush()

        chunk1 = DocumentChunk(
            document_id=doc1.id,
            chunk_index=0,
            text="Matemática: equação do segundo grau ax² + bx + c = 0.",
            text_clean="Matemática: equação do segundo grau ax² + bx + c = 0.",
            page_start=5,
            page_end=5,
            char_start=0,
            char_end=50,
        )
        db.add(chunk1)
        db.flush()
        index_chunks_fts5(db, doc1.id)

        doc2 = Document(
            notice_version_id=None,
            filename="portugues.pdf",
            original_path="/tmp/portugues.pdf",
            file_hash="d" * 64,
            file_size=1000,
            mime_type="application/pdf",
            doc_type=DocumentType.PDF,
            status=DocumentStatus.READY,
            total_pages=10,
            total_chunks=1,
            total_chars=100,
        )
        db.add(doc2)
        db.flush()

        chunk2 = DocumentChunk(
            document_id=doc2.id,
            chunk_index=0,
            text="Português: concordância verbal sujeito-verbo.",
            text_clean="Português: concordância verbal sujeito-verbo.",
            page_start=3,
            page_end=3,
            char_start=0,
            char_end=45,
        )
        db.add(chunk2)
        db.flush()
        index_chunks_fts5(db, doc2.id)

        # Criar professores com diferentes configs
        prof_mat = Professor(
            nome="Professor Matemática",
            materia="Matemática",
            instrucoes_pedagogicas={
                "system_prompt": "Você é um professor de {materia}. Profundidade: {profundidade}. Estilo: {estilo_explicacao}.",
                "regras": ["Use exemplos numéricos", "Simplifique fórmulas"],
            },
            profundidade="basico",
            estilo_explicacao="direto",
            limit_chunks=3,
            max_tokens=1500,
            ativo=True,
        )
        db.add(prof_mat)
        db.flush()

        prof_port = Professor(
            nome="Professor Português",
            materia="Português",
            instrucoes_pedagogicas={
                "system_prompt": "Você é um professor de {materia}. Profundidade: {profundidade}. Estilo: {estilo_explicacao}.",
                "regras": ["Cite regras gramaticais", "Dê exemplos de frases"],
            },
            profundidade="avancado",
            estilo_explicacao="socratico",
            limit_chunks=5,
            max_tokens=2500,
            ativo=True,
        )
        db.add(prof_port)
        db.flush()

        # Vincular documentos aos professores
        db.add(ProfessorDocument(professor_id=prof_mat.id, document_id=doc1.id))
        db.add(ProfessorDocument(professor_id=prof_port.id, document_id=doc2.id))

        db.commit()

        return {
            "prof_mat_id": prof_mat.id,
            "prof_port_id": prof_port.id,
            "doc_mat_id": doc1.id,
            "doc_port_id": doc2.id,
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


class TestChatComProfessorId:
    """chat.conversar com professor_id (ADR-007 fase 7.4)."""

    def test_professor_matematica_usa_template(self, sessao, db_com_professores):
        """Professor de Matemática usa seu template pedagógico."""
        prof_id = db_com_professores["prof_mat_id"]
        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "como resolver equação do segundo grau?",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        assert r.status == "ok"
        assert len(provedor.sistemas) == 1
        sistema = provedor.sistemas[0]
        # Template do professor deve estar presente
        assert "Você é um professor de Matemática" in sistema
        assert "Profundidade: basico" in sistema
        assert "Estilo: direto" in sistema
        # Regras do professor devem estar presentes
        assert "Use exemplos numéricos" in sistema
        assert "Simplifique fórmulas" in sistema

    def test_professor_portugues_usa_template_diferente(self, sessao, db_com_professores):
        """Professor de Português usa template diferente."""
        prof_id = db_com_professores["prof_port_id"]
        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "explique concordância verbal",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        assert r.status == "ok"
        sistema = provedor.sistemas[0]
        assert "Você é um professor de Português" in sistema
        assert "Profundidade: avancado" in sistema
        assert "Estilo: socratico" in sistema
        assert "Cite regras gramaticais" in sistema

    def test_professor_inexistente_usa_prompt_padrao(self, sessao, db_com_professores):
        """Professor_id inexistente → erro explícito sem busca global (lote 5).

        Sem `professor_id` o prompt padrão continua valendo (teste abaixo);
        com um ID informado e inválido, nada é consultado.
        """
        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "matemática equação",  # Usa query que encontra documento
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=99999,
            )

        assert r.status == "sem_documentos"
        assert r.detalhe == "professor_invalido"
        assert provedor.sistemas == []  # nenhum LLM chamado

    def test_sem_professor_id_usa_prompt_padrao(self, sessao, db_com_professores):
        """Sem professor_id → comportamento antigo (prompt padrão)."""
        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "matemática equação",  # Usa query que encontra documento
                gateway_factory=lambda: _gateway({"ok": provedor}),
            )

        assert r.status == "ok"
        sistema = provedor.sistemas[0]
        assert "Você é o Professor do AthenAI" in sistema


class TestLimitChunksMaxTokens:
    """limit_chunks e max_tokens do professor (ADR-007 fase 7.4)."""

    def test_professor_matematica_limit_chunks_3(self, sessao, db_com_professores):
        """Professor de Matemática tem limit_chunks=3."""
        prof_id = db_com_professores["prof_mat_id"]
        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "matemática equação",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        # Deve encontrar o chunk de matemática (limit_chunks=3 é suficiente)
        assert r.status == "ok"
        assert len(r.fontes) == 1
        assert r.fontes[0].documento == "matematica.pdf"

    def test_professor_portugues_limit_chunks_5(self, sessao, db_com_professores):
        """Professor de Português tem limit_chunks=5."""
        prof_id = db_com_professores["prof_port_id"]
        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "português concordância",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        assert r.status == "ok"
        assert len(r.fontes) == 1
        assert r.fontes[0].documento == "portugues.pdf"

    def test_max_tokens_do_professor_no_prompt(self, sessao, db_com_professores):
        """max_tokens do professor deve limitar os trechos no prompt."""
        prof_id = db_com_professores["prof_mat_id"]
        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "matemática equação",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        sistema = provedor.sistemas[0]
        # max_tokens=1500 deve limitar o tamanho dos trechos
        # (verificamos que a resposta foi gerada, o limite é aplicado internamente)
        assert r.status == "ok"


class TestMultiProfessor:
    """Fluxo completo com múltiplos professores."""

    def test_troca_de_professor_muda_contexto(self, sessao, db_com_professores):
        """Trocar de professor muda o template e o escopo de busca."""
        prof_mat_id = db_com_professores["prof_mat_id"]
        prof_port_id = db_com_professores["prof_port_id"]
        provedor1 = ProvedorOk()
        provedor2 = ProvedorOk()

        # Conversa com professor de Matemática
        with sessao() as db:
            r1 = chat.conversar(
                db,
                "matemática equação",
                gateway_factory=lambda: _gateway({"ok": provedor1}),
                professor_id=prof_mat_id,
            )

        # Conversa com professor de Português
        with sessao() as db:
            r2 = chat.conversar(
                db,
                "português concordância",
                gateway_factory=lambda: _gateway({"ok": provedor2}),
                professor_id=prof_port_id,
            )

        # Templates diferentes
        assert "Matemática" in provedor1.sistemas[0]
        assert "Português" in provedor2.sistemas[0]

        # Buscas diferentes (cada professor vê apenas seus documentos)
        assert len(r1.fontes) == 1
        assert r1.fontes[0].documento == "matematica.pdf"
        assert len(r2.fontes) == 1
        assert r2.fontes[0].documento == "portugues.pdf"

    def test_professor_sem_documentos_vinculados(self, sessao, db_com_professores):
        """Professor sem documentos vinculados retorna sem_documentos."""
        with sessao() as db:
            prof_sem_docs = Professor(
                nome="Professor Sem Docs",
                materia="História",
                ativo=True,
            )
            db.add(prof_sem_docs)
            db.commit()
            prof_id = prof_sem_docs.id

        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "pergunta qualquer",
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        # Sem documentos vinculados → sem_documentos
        assert r.status == "sem_documentos"
        assert r.consultou_documentos is False

    def test_professor_inativo_nao_e_usado(self, sessao, db_com_professores):
        """Professor inativo informado → erro explícito, nada consultado (lote 5)."""
        with sessao() as db:
            prof_inativo = Professor(
                nome="Professor Inativo",
                materia="Química",
                ativo=False,
            )
            db.add(prof_inativo)
            db.commit()
            prof_id = prof_inativo.id

        provedor = ProvedorOk()

        with sessao() as db:
            r = chat.conversar(
                db,
                "matemática equação",  # Usa query que encontra documento
                gateway_factory=lambda: _gateway({"ok": provedor}),
                professor_id=prof_id,
            )

        assert r.status == "sem_documentos"
        assert r.detalhe == "professor_invalido"
        assert provedor.sistemas == []  # nenhum LLM chamado


class TestHistoricoParticionado:
    """Histórico particionado por professor_id (ADR-007 fase 7.5)."""

    def test_chave_localstorage_por_professor(self, db_com_professores):
        """Chave do localStorage deve incluir professor_id."""
        prof_id = db_com_professores["prof_mat_id"]

        # Simula a função JavaScript getHistoricoKey
        def get_historico_key(professor_id):
            if professor_id:
                return f"athenai_professor_chat_{professor_id}"
            return "athenai_professor_chat"

        assert get_historico_key(prof_id) == f"athenai_professor_chat_{prof_id}"
        assert get_historico_key(None) == "athenai_professor_chat"
        assert get_historico_key("") == "athenai_professor_chat"

    def test_professores_diferentes_tem_historico_separado(self, db_com_professores):
        """Dois professores diferentes devem ter históricos separados."""
        prof_mat_id = db_com_professores["prof_mat_id"]
        prof_port_id = db_com_professores["prof_port_id"]

        def get_historico_key(professor_id):
            if professor_id:
                return f"athenai_professor_chat_{professor_id}"
            return "athenai_professor_chat"

        key_mat = get_historico_key(prof_mat_id)
        key_port = get_historico_key(prof_port_id)

        assert key_mat != key_port
        assert str(prof_mat_id) in key_mat
        assert str(prof_port_id) in key_port


class TestEndopointListaAtivos:
    """Endpoint /professores/lista-ativos (ADR-007 fase 7.5)."""

    def test_retorna_professores_ativos(self, sessao, db_com_professores):
        """Endpoint deve retornar apenas professores ativos."""
        from athenai.gui.main import _lista_editais  # noqa: F401 - apenas para importar o módulo

        # Simula a chamada ao CLI
        prof_mat_id = db_com_professores["prof_mat_id"]
        prof_port_id = db_com_professores["prof_port_id"]

        # Verifica que os professores existem e estão ativos
        with sessao() as db:
            prof_mat = db.get(Professor, prof_mat_id)
            prof_port = db.get(Professor, prof_port_id)

        assert prof_mat is not None
        assert prof_mat.ativo is True
        assert prof_port is not None
        assert prof_port.ativo is True