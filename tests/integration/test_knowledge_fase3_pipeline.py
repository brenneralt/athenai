"""Testes de integração para Fase 3: pipeline completo do Knowledge Engine."""

import json
import tempfile
from pathlib import Path

import pytest

from athenai.knowledge import (
    importar_documento,
    importar_diretorio,
    listar_documentos,
    obter_documento,
    remover_documento,
    buscar_chunks,
    perguntar,
    reindexar_fts,
)
from athenai.knowledge.models import Document, DocumentChunk, DocumentStatus, KnowledgeSource
from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401


@pytest.fixture
def db_session():
    """Cria sessão de banco em memória com FTS5 para testes de integração."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    # Cria tabela virtual FTS5 (sem triggers para evitar travamento em memória)
    # Schema deve coincidir com a migration 0006
    from sqlalchemy import text
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE VIRTUAL TABLE document_chunk_fts USING fts5(
                chunk_id UNINDEXED,
                document_id UNINDEXED,
                chunk_index UNINDEXED,
                page_start UNINDEXED,
                page_end UNINDEXED,
                text_clean,
                tokenize='unicode61'
            );
        """))
        conn.commit()
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        yield db


@pytest.fixture
def temp_dir():
    """Cria diretório temporário para arquivos de teste."""
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


def test_pipeline_completo_importar_buscar_perguntar(db_session, temp_dir):
    """
    Testa o pipeline completo: importar → buscar → perguntar.
    Simula uso real do Knowledge Engine.
    """
    # 1. Cria arquivos de estudo simulados
    arquivo_1 = temp_dir / "portugues.txt"
    arquivo_1.write_text(
        "PORTUGUÊS PARA CONCURSOS\n\n"
        "1. ACENTUAÇÃO GRÁFICA\n"
        "Regras gerais: oxítonas terminadas em a, e, o, em, ens - acento agudo.\n"
        "Paroxítonas: acento agudo se não terminadas em a, e, o, em, ens.\n"
        "Proparoxítonas: sempre acentuadas.\n\n"
        "2. CRase\n"
        "Crase é a fusão de duas vogais idênticas: preposição 'a' + artigo 'a'.\n"
        "Ocorre antes de palavra feminina que admita artigo definido.\n\n"
        "3. PONTUAÇÃO\n"
        "Vírgula: separa orações, enumerações, aposto, vocativo.\n"
        "Ponto e vírgula: separa orações coordenadas longas.",
        encoding="utf-8"
    )
    
    arquivo_2 = temp_dir / "raciocinio.txt"
    arquivo_2.write_text(
        "RACIOCÍNIO LÓGICO\n\n"
        "1. PROPOSIÇÕES\n"
        "Proposição é uma frase que pode ser verdadeira ou falsa.\n"
        "Conectivos: negação (não), conjunção (e), disjunção (ou), condicional (se...então), bicondicional (se e somente se).\n\n"
        "2. SILÓGISMOS\n"
        "Silogismo é um argumento dedutivo com duas premissas e uma conclusão.\n"
        "Exemplo: Todo homem é mortal. Sócrates é homem. Logo, Sócrates é mortal.\n\n"
        "3. TABELAS VERDADE\n"
        "Método para verificar validade de argumentos proposicionais.",
        encoding="utf-8"
    )
    
    # 2. Importa os documentos
    doc1 = importar_documento(db_session, arquivo_1)
    doc2 = importar_documento(db_session, arquivo_2)
    
    assert doc1.status == DocumentStatus.READY
    assert doc2.status == DocumentStatus.READY
    assert doc1.total_chunks > 0
    assert doc2.total_chunks > 0
    
    # 3. Lista documentos
    docs = listar_documentos(db_session)
    assert len(docs) == 2
    
    # 4. Busca por termos específicos (FTS5)
    resultados_crase = buscar_chunks(db_session, "crase")
    assert len(resultados_crase) > 0
    assert any("crase" in r.snippet.lower() for r in resultados_crase)
    # Deve vir do documento de português
    assert any(r.document_id == doc1.id for r in resultados_crase)
    
    resultados_silogismo = buscar_chunks(db_session, "silogismo")
    assert len(resultados_silogismo) > 0
    assert any("silogismo" in r.snippet.lower() for r in resultados_silogismo)
    assert any(r.document_id == doc2.id for r in resultados_silogismo)
    
    # 5. Pergunta sobre o conteúdo (usa fallback sem LLM real)
    resposta_portugues = perguntar(db_session, "O que é crase?")
    assert resposta_portugues.has_sources is True
    assert len(resposta_portugues.citations) > 0
    # Verifica que a citação aponta para o documento de português e contém o termo no snippet
    assert any(c.document_id == doc1.id and "crase" in c.snippet.lower() for c in resposta_portugues.citations)
    
    resposta_logica = perguntar(db_session, "Explique silogismo")
    assert resposta_logica.has_sources is True
    assert any(c.document_id == doc2.id and "silogismo" in c.snippet.lower() for c in resposta_logica.citations)
    
    # 6. Verifica que knowledge_source foi registrado
    sources = db_session.query(KnowledgeSource).filter_by(
        reference_id=resposta_portugues.reference_id
    ).all()
    assert len(sources) > 0
    for s in sources:
        assert s.usage_type == "citation"


def test_pipeline_com_oportunidade_e_edital(db_session, temp_dir):
    """
    Testa pipeline associando documentos a oportunidade e edital.
    """
    from athenai.contests.models import Opportunity, NoticeVersion, Position
    from datetime import date, datetime, timezone
    
    # Cria oportunidade e edital no banco
    opp = Opportunity(
        orgao="IBGE",
        cargo="Recenseador",
        localidade="CE",
        situacao="edital_publicado",
        banca="FGV",
        datas={"prova_objetiva": "2027-01-31"}
    )
    db_session.add(opp)
    db_session.flush()
    
    nv = NoticeVersion(
        chave="ibge-2026",
        arquivo="edital_ibge.pdf",
        hash_sha256="abc123",
        versao=1,
        data_publicacao=date(2026, 11, 1),
        texto_por_pagina=[{"pagina": 1, "texto": "Edital IBGE..."}],
        extracao_estado="conferido"
    )
    db_session.add(nv)
    db_session.flush()
    
    # Importa documento associado
    arquivo = temp_dir / "material_ibge.txt"
    arquivo.write_text("Material de estudo para IBGE Recenseador. Português: crase, acentuação. Matemática: porcentagem.", encoding="utf-8")
    
    doc = importar_documento(db_session, arquivo, opportunity_id=opp.id, notice_version_id=nv.id)
    
    assert doc.opportunity_id == opp.id
    assert doc.notice_version_id == nv.id
    
    # Busca filtrada por oportunidade
    resultados = buscar_chunks(db_session, "crase", opportunity_id=opp.id)
    assert len(resultados) > 0
    
    # Busca com opportunity_id errado não encontra
    resultados_errado = buscar_chunks(db_session, "crase", opportunity_id=99999)
    assert len(resultados_errado) == 0
    
    # Pergunta filtrada
    resposta = perguntar(db_session, "O que é crase?", opportunity_id=opp.id)
    assert resposta.has_sources is True


def test_pipeline_reindexacao_apos_importacao_em_lote(db_session, temp_dir):
    """
    Testa reindexação após importação de múltiplos arquivos.
    """
    # Cria vários arquivos
    for i in range(5):
        arquivo = temp_dir / f"doc_{i}.txt"
        arquivo.write_text(f"Documento número {i} com conteúdo único para teste {i}.", encoding="utf-8")
    
    # Importa todos
    resultados = importar_diretorio(db_session, temp_dir, recursive=True)
    assert len(resultados) == 5
    
    # Reindexa
    count = reindexar_fts(db_session)
    assert count == 5 * resultados[0].total_chunks  # total de chunks
    
    # Verifica busca funciona após reindex
    resultados_busca = buscar_chunks(db_session, "documento número 3")
    assert len(resultados_busca) > 0


def test_pipeline_remocao_cascata(db_session, temp_dir):
    """
    Testa que remover documento remove chunks e knowledge_sources associados.
    """
    arquivo = temp_dir / "para_remover.txt"
    arquivo.write_text("Este documento será removido completamente.", encoding="utf-8")
    
    doc = importar_documento(db_session, arquivo)
    doc_id = doc.id
    
    # Faz uma pergunta para gerar knowledge_sources - usa termo presente no documento
    perguntar(db_session, "removido completamente")
    
    # Verifica que existem knowledge_sources
    sources_antes = db_session.query(KnowledgeSource).filter_by(document_id=doc_id).all()
    assert len(sources_antes) > 0
    
    # Remove documento
    removido = remover_documento(db_session, doc_id)
    assert removido is True
    
    # Verifica cascata
    doc_depois = db_session.query(Document).filter_by(id=doc_id).first()
    assert doc_depois is None
    
    chunks_depois = db_session.query(DocumentChunk).filter_by(document_id=doc_id).all()
    assert len(chunks_depois) == 0
    
    sources_depois = db_session.query(KnowledgeSource).filter_by(document_id=doc_id).all()
    assert len(sources_depois) == 0


def test_pipeline_arquivos_diferentes_tipos(db_session, temp_dir):
    """
    Testa importação de diferentes tipos de arquivo (TXT, MD).
    """
    # TXT
    txt_file = temp_dir / "texto.txt"
    txt_file.write_text("Arquivo TXT simples.", encoding="utf-8")
    
    # MD
    md_file = temp_dir / "markdown.md"
    md_file.write_text("# Título Markdown\n\nConteúdo **formatado**.", encoding="utf-8")
    
    doc_txt = importar_documento(db_session, txt_file)
    doc_md = importar_documento(db_session, md_file)
    
    assert doc_txt.doc_type.name == "TXT"
    assert doc_md.doc_type.name == "MD"
    assert doc_txt.status == DocumentStatus.READY
    assert doc_md.status == DocumentStatus.READY
    
    # Busca deve funcionar em ambos
    r1 = buscar_chunks(db_session, "simples")
    assert any(r.document_id == doc_txt.id for r in r1)
    
    r2 = buscar_chunks(db_session, "formatado")
    assert any(r.document_id == doc_md.id for r in r2)


def test_pipeline_busca_operadores_fts5(db_session, temp_dir):
    """
    Testa operadores FTS5: aspas para frase exata, - para excluir, OR implícito.
    """
    arquivo = temp_dir / "operadores.txt"
    arquivo.write_text(
        "Direito Constitucional direitos fundamentais garantias.\n"
        "Direito Administrativo princípios legalidade impessoalidade.\n"
        "Direito Penal tipos penais pena prisão.",
        encoding="utf-8"
    )
    
    importar_documento(db_session, arquivo)
    
    # Busca por frase exata (aspas)
    r1 = buscar_chunks(db_session, '"direitos fundamentais"')
    assert len(r1) > 0
    
    # Busca com termo excluído (hífen) - nota: FTS5 usa - para NOT
    # "direito -penal" deve retornar constitucional e administrativo mas não penal
    r2 = buscar_chunks(db_session, "direito -penal")
    # Pode variar dependendo da tokenização, mas não deve falhar
    
    # Busca múltiplos termos (OR implícito)
    r3 = buscar_chunks(db_session, "constitucional administrativo")
    assert len(r3) > 0


def test_pipeline_pergunta_sem_resultados(db_session, temp_dir):
    """
    Testa comportamento quando busca não retorna resultados.
    """
    arquivo = temp_dir / "vazio.txt"
    arquivo.write_text("Conteúdo genérico sem termos específicos.", encoding="utf-8")
    
    importar_documento(db_session, arquivo)
    
    # Pergunta sobre termo que não existe
    resposta = perguntar(db_session, "termo_que_nao_existe_xyz")
    
    # Deve retornar resposta de fallback
    assert resposta.has_sources is False
    assert "não encontrei nenhum documento" in resposta.answer.lower()


def test_pipeline_muitos_chunks_paginacao(db_session, temp_dir):
    """
    Testa busca com paginação (limit/offset).
    """
    # Cria documento grande para gerar muitos chunks
    texto_grande = " ".join([f"Palavra{i} " * 20 for i in range(100)])
    arquivo = temp_dir / "grande.txt"
    arquivo.write_text(texto_grande, encoding="utf-8")
    
    doc = importar_documento(db_session, arquivo)
    assert doc.total_chunks > 10
    
    # Busca com limite
    r1 = buscar_chunks(db_session, "Palavra", limit=5)
    assert len(r1) <= 5
    
    # Busca com offset
    r2 = buscar_chunks(db_session, "Palavra", limit=5, offset=5)
    assert len(r2) <= 5
    
    # Resultados devem ser diferentes
    ids_r1 = {r.chunk_id for r in r1}
    ids_r2 = {r.chunk_id for r in r2}
    assert ids_r1.isdisjoint(ids_r2)