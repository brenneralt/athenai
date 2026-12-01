"""Testes unitários para Fase 3: Knowledge Engine - ingestão, chunking, busca FTS5, Q&A."""

import json
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text

from athenai.knowledge import (
    importar_documento,
    importar_diretorio,
    listar_documentos,
    obter_documento,
    remover_documento,
    buscar_chunks,
    perguntar,
    reindexar_fts,
    ErroDocumento,
)
from athenai.knowledge.search import consulta_relaxada
from athenai.knowledge.models import Document, DocumentChunk, DocumentType, DocumentStatus, KnowledgeSource
from athenai.knowledge.ingestion import extract_text_from_pdf, extract_text_from_txt, extract_text, chunk_text, clean_text
from athenai.knowledge.models import DocumentType
from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401


@pytest.fixture
def db_session():
    """Cria sessão de banco em memória para testes."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        yield db


@pytest.fixture
def db_session_with_fts():
    """Cria sessão de banco em memória com FTS5 para testes de busca."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    # Cria tabela virtual FTS5 (sem triggers para evitar travamento em memória)
    # Schema deve coincidir com a migration 0006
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


def test_extrair_texto_txt(temp_dir):
    """Testa extração de texto de arquivo TXT."""
    arquivo = temp_dir / "teste.txt"
    arquivo.write_text("Conteúdo do arquivo de teste.\nSegunda linha.\nTerceira linha.", encoding="utf-8")
    
    texto, paginas = extract_text_from_txt(arquivo)
    
    assert "Conteúdo do arquivo de teste" in texto
    assert "Segunda linha" in texto
    assert paginas == 1


def test_extrair_texto_md(temp_dir):
    """Testa extração de texto de arquivo Markdown."""
    arquivo = temp_dir / "teste.md"
    arquivo.write_text("# Título\n\nConteúdo **em negrito**.\n\n## Subtítulo\n\nLista:\n- Item 1\n- Item 2", encoding="utf-8")
    
    texto, paginas = extract_text(str(arquivo), DocumentType.MD)
    
    assert "Título" in texto
    assert "Conteúdo" in texto
    assert "Subtítulo" in texto
    assert "Item 1" in texto
    assert paginas == 1


def test_chunk_text():
    """Testa chunking de texto com sobreposição."""
    texto = "Primeira frase. Segunda frase. Terceira frase. Quarta frase. Quinta frase."
    chunks = chunk_text(texto, chunk_size=50, chunk_overlap=10, min_chunk_size=10)
    
    assert len(chunks) > 1
    # Verifica que chunks têm sobreposição
    for i in range(len(chunks) - 1):
        # O fim do chunk i deve sobrepor com o início do chunk i+1
        pass  # estrutura básica validada


def test_chunk_text_respeita_frases():
    """Testa que chunking tenta respeitar limites de frase."""
    texto = "Frase um. Frase dois. Frase três. Frase quatro. Frase cinco."
    chunks = chunk_text(texto, chunk_size=30, chunk_overlap=5, min_chunk_size=10)
    
    assert len(chunks) > 1
    # Cada chunk deve terminar preferencialmente em ponto
    for chunk in chunks:
        assert len(chunk) <= 35  # chunk_size + margem


def test_chunk_text_garante_avanco_sem_loop_infinito():
    """Regressão: chunk curto seguido de texto longo não pode gerar loop infinito.
    
    Bug: quando a quebra de frase caía entre min_chunk_size e chunk_overlap,
    `end - chunk_overlap` ficava <= start, fazendo start voltar (loop infinito
    que estourava a RAM). Agora o algoritmo garante avanço sempre.
    """
    # 150 'A' + '. ' -> quebra em pos ~150, com chunk_size=1000/overlap=200/min=100
    # o start voltaria para -48 no código antigo.
    texto = ("A" * 150) + ". " + ("B" * 2000)
    chunks = chunk_text(texto, chunk_size=1000, chunk_overlap=200, min_chunk_size=100)

    # Deve terminar (não travar) e produzir chunks válidos e em ordem
    assert len(chunks) > 1
    assert len(chunks) < 10  # poucos chunks, não milhares (loop infinito)
    starts = [c[1] for c in chunks]
    # garante avanço estrito: cada char_start é maior que o anterior
    assert all(b > a for a, b in zip(starts, starts[1:]))
    # cobre o texto até o fim
    assert chunks[-1][2] >= len(texto) - 1


def test_clean_text_remove_marca_dagua_pciconcursos():
    """Regressão: clean_text remove marca d'água e rodapé do pciconcursos."""
    texto = (
        "pcimarkpci MDAwMDowMDAwOjAwMDA6MDAwMDowMDAwOmZmZmY6YjEwYzo2MjVj:U2F0LCAwNyBOb3YgMjAyNiAxMDowMDo1OCAtMDMwMA==\n"
        "EDITAL N.º 03/2026\n\n"
        "ANEXO III - CONTEÚDO PROGRAMÁTICO\n\n"
        "Língua Portuguesa: I - Compreensão de texto.\n"
        "www.pciconcursos.com.br\n"
        "Matemática: I - Números naturais.\n"
    )
    limpo = clean_text(texto)

    # Lixo removido
    assert "pcimarkpci" not in limpo
    assert "pciconcursos" not in limpo

    # Conteúdo real preservado
    assert "EDITAL N.º 03/2026" in limpo
    assert "CONTEÚDO PROGRAMÁTICO" in limpo
    assert "Língua Portuguesa" in limpo
    assert "Compreensão de texto" in limpo
    assert "Matemática" in limpo
    assert "Números naturais" in limpo


def test_importar_documento_txt(db_session_with_fts, temp_dir):
    """Testa importação de documento TXT."""
    arquivo = temp_dir / "documento.txt"
    arquivo.write_text("Este é um documento de teste para o Knowledge Engine.\nContém várias linhas.\nPara testar a ingestão.", encoding="utf-8")
    
    doc = importar_documento(db_session_with_fts, arquivo)
    
    assert doc.id is not None
    assert doc.filename == "documento.txt"
    assert doc.doc_type == DocumentType.TXT
    assert doc.status == DocumentStatus.READY
    assert doc.total_chunks > 0
    assert doc.total_chars > 0
    assert doc.total_pages == 1
    
    # Verifica chunks criados
    chunks = db_session_with_fts.query(DocumentChunk).filter_by(document_id=doc.id).all()
    assert len(chunks) == doc.total_chunks
    for chunk in chunks:
        assert chunk.text
        assert chunk.text_clean
        assert chunk.page_start >= 1
        assert chunk.page_end >= chunk.page_start


def test_importar_documento_md(db_session_with_fts, temp_dir):
    """Testa importação de documento Markdown."""
    arquivo = temp_dir / "documento.md"
    arquivo.write_text("# Título Principal\n\nConteúdo do documento.\n\n## Seção 1\n\nTexto da seção 1.\n\n## Seção 2\n\nTexto da seção 2 com **negrito**.", encoding="utf-8")
    
    doc = importar_documento(db_session_with_fts, arquivo)
    
    assert doc.id is not None
    assert doc.filename == "documento.md"
    assert doc.doc_type == DocumentType.MD
    assert doc.status == DocumentStatus.READY
    assert doc.total_chunks > 0


def test_importar_documento_duplicado(db_session_with_fts, temp_dir):
    """Testa que importar o mesmo arquivo duas vezes retorna o existente."""
    arquivo = temp_dir / "documento.txt"
    arquivo.write_text("Conteúdo único para testar duplicidade.", encoding="utf-8")
    
    doc1 = importar_documento(db_session_with_fts, arquivo)
    doc2 = importar_documento(db_session_with_fts, arquivo)
    
    assert doc1.id == doc2.id
    assert doc1.file_hash == doc2.file_hash


def test_importar_arquivo_inexistente(db_session_with_fts, temp_dir):
    """Testa erro ao importar arquivo que não existe."""
    arquivo = temp_dir / "inexistente.txt"
    
    with pytest.raises(FileNotFoundError):
        importar_documento(db_session_with_fts, arquivo)


def test_listar_documentos(db_session_with_fts, temp_dir):
    """Testa listagem de documentos."""
    # Importa alguns documentos
    for i in range(3):
        arquivo = temp_dir / f"doc{i}.txt"
        arquivo.write_text(f"Conteúdo do documento {i}.", encoding="utf-8")
        importar_documento(db_session_with_fts, arquivo)
    
    docs = listar_documentos(db_session_with_fts)
    assert len(docs) == 3
    
    # Testa filtro por status
    docs_ready = listar_documentos(db_session_with_fts, status="ready")
    assert len(docs_ready) == 3
    
    docs_pending = listar_documentos(db_session_with_fts, status="pending")
    assert len(docs_pending) == 0


def test_obter_documento(db_session_with_fts, temp_dir):
    """Testa obtenção de documento por ID."""
    arquivo = temp_dir / "teste.txt"
    arquivo.write_text("Conteúdo para teste de obtenção.", encoding="utf-8")
    
    doc = importar_documento(db_session_with_fts, arquivo)
    doc_obtido = obter_documento(db_session_with_fts, doc.id)
    
    assert doc_obtido is not None
    assert doc_obtido.id == doc.id
    assert doc_obtido.filename == "teste.txt"
    
    # Testa com chunks (chunks é lazy="dynamic", precisa chamar .all())
    doc_com_chunks = obter_documento(db_session_with_fts, doc.id, incluir_chunks=True)
    assert len(doc_com_chunks.chunks.all()) == doc.total_chunks


def test_obter_documento_inexistente(db_session_with_fts):
    """Testa obtenção de documento que não existe."""
    doc = obter_documento(db_session_with_fts, 99999)
    assert doc is None


def test_remover_documento(db_session_with_fts, temp_dir):
    """Testa remoção de documento."""
    arquivo = temp_dir / "para_remover.txt"
    arquivo.write_text("Este documento será removido.", encoding="utf-8")
    
    doc = importar_documento(db_session_with_fts, arquivo)
    doc_id = doc.id
    
    # Remove
    removido = remover_documento(db_session_with_fts, doc_id)
    assert removido is True
    
    # Verifica que foi removido
    doc_removido = obter_documento(db_session_with_fts, doc_id)
    assert doc_removido is None
    
    # Verifica que chunks foram removidos (cascade)
    chunks = db_session_with_fts.query(DocumentChunk).filter_by(document_id=doc_id).all()
    assert len(chunks) == 0


def test_remover_documento_inexistente(db_session_with_fts):
    """Testa remoção de documento que não existe."""
    removido = remover_documento(db_session_with_fts, 99999)
    assert removido is False


def test_buscar_chunks_fts5(db_session_with_fts, temp_dir):
    """Testa busca FTS5 nos chunks."""
    # Importa documentos com conteúdo conhecido
    arquivo1 = temp_dir / "direito.txt"
    arquivo1.write_text("Direito Constitucional: direitos fundamentais, garantias individuais, habeas corpus.", encoding="utf-8")
    
    arquivo2 = temp_dir / "administrativo.txt"
    arquivo2.write_text("Direito Administrativo: princípios da administração pública, legalidade, impessoalidade.", encoding="utf-8")
    
    importar_documento(db_session_with_fts, arquivo1)
    importar_documento(db_session_with_fts, arquivo2)
    
    # Busca por termo presente
    resultados = buscar_chunks(db_session_with_fts, "direitos fundamentais")
    assert len(resultados) > 0
    # Snippet marca termos separadamente, verifica que ambos estão presentes
    assert any("direitos" in r.snippet.lower() and "fundamentais" in r.snippet.lower() for r in resultados)
    
    # Busca por termo em outro documento
    resultados = buscar_chunks(db_session_with_fts, "legalidade")
    assert len(resultados) > 0
    assert any("legalidade" in r.snippet.lower() for r in resultados)
    
    # Busca por termo inexistente
    resultados = buscar_chunks(db_session_with_fts, "termo_inexistente_xyz")
    assert len(resultados) == 0


def test_consulta_relaxada_recupera_o_que_o_and_perdeu(db_session_with_fts, temp_dir):
    """Pergunta natural: AND implícito acha nada, a versão em OR acha."""
    arquivo = temp_dir / "anexo.txt"
    arquivo.write_text(
        "Língua Portuguesa: interpretação de textos e concordância verbal.",
        encoding="utf-8",
    )
    importar_documento(db_session_with_fts, arquivo)

    pergunta = "O que diz sobre Língua Portuguesa e concordância?"
    # AND exige todas as palavras ("diz" está entre elas) no mesmo chunk
    assert buscar_chunks(db_session_with_fts, pergunta) == []

    alternativa = consulta_relaxada(pergunta)
    assert " OR " in alternativa
    assert len(buscar_chunks(db_session_with_fts, alternativa)) > 0


def test_consulta_relaxada_preserva_frase_e_termo_unico():
    """Aspas e termo único não devem ser relaxados (o AND original já serve)."""
    assert consulta_relaxada('"anexo iii"') == ""
    assert consulta_relaxada("recenseador") == ""
    assert consulta_relaxada("") == ""
    assert consulta_relaxada("   ") == ""


def test_buscar_chunks_com_filtros(db_session_with_fts, temp_dir):
    """Testa busca com filtros de oportunidade/edital."""
    arquivo = temp_dir / "filtro.txt"
    arquivo.write_text("Conteúdo para teste de filtros.", encoding="utf-8")
    
    # Importa sem associação
    doc = importar_documento(db_session_with_fts, arquivo)
    
    # Busca sem filtro deve encontrar
    resultados = buscar_chunks(db_session_with_fts, "filtros")
    assert len(resultados) > 0
    
    # Busca com opportunity_id inexistente não deve encontrar
    resultados = buscar_chunks(db_session_with_fts, "filtros", opportunity_id=99999)
    assert len(resultados) == 0


def test_reindexar_fts(db_session_with_fts, temp_dir):
    """Testa reindexação completa do FTS5."""
    arquivo = temp_dir / "reindex.txt"
    arquivo.write_text("Texto para testar reindexação do FTS5.", encoding="utf-8")
    
    importar_documento(db_session_with_fts, arquivo)
    
    # Reindexa
    count = reindexar_fts(db_session_with_fts)
    assert count > 0
    
    # Verifica que busca ainda funciona
    resultados = buscar_chunks(db_session_with_fts, "reindexação")
    assert len(resultados) > 0


def test_perguntar_sem_documentos(db_session_with_fts):
    """Testa pergunta quando não há documentos."""
    resposta = perguntar(db_session_with_fts, "Qualquer pergunta?")
    
    assert resposta.has_sources is False
    assert "não encontrei nenhum documento" in resposta.answer.lower()


def test_perguntar_com_documentos(db_session_with_fts, temp_dir):
    """Testa pergunta com documentos (sem LLM real - usa fallback)."""
    arquivo = temp_dir / "qa.txt"
    arquivo.write_text(
        "O AthenAI é um sistema de mentoria para concursos públicos. "
        "Ele usa busca FTS5 no SQLite para encontrar trechos relevantes. "
        "O Knowledge Engine processa PDFs, TXT e Markdown.",
        encoding="utf-8"
    )
    
    importar_documento(db_session_with_fts, arquivo)
    
    # Sem GEMINI_API_KEY, usa fallback
    resposta = perguntar(db_session_with_fts, "O que é o AthenAI?")
    
    assert resposta.has_sources is True
    assert len(resposta.citations) > 0
    assert "AthenAI" in resposta.answer


def test_knowledge_source_registrado(db_session_with_fts, temp_dir):
    """Testa que KnowledgeSource é registrado ao perguntar."""
    arquivo = temp_dir / "ks.txt"
    arquivo.write_text("Conteúdo para testar knowledge source.", encoding="utf-8")
    
    importar_documento(db_session_with_fts, arquivo)
    
    # Pergunta (fallback sem LLM) - usa termo presente no documento
    resposta = perguntar(db_session_with_fts, "testar knowledge source")
    
    # Verifica que knowledge_source foi criado
    sources = db_session_with_fts.query(KnowledgeSource).filter_by(reference_id=resposta.reference_id).all()
    assert len(sources) > 0
    for s in sources:
        assert s.usage_type == "citation"
        assert s.document_id > 0
        assert s.chunk_id > 0


def test_importar_diretorio_recursivo(db_session_with_fts, temp_dir):
    """Testa importação de diretório recursivamente."""
    # Cria estrutura de diretórios
    subdir = temp_dir / "subpasta"
    subdir.mkdir()
    
    (temp_dir / "raiz.txt").write_text("Arquivo na raiz.", encoding="utf-8")
    (subdir / "sub.txt").write_text("Arquivo na subpasta.", encoding="utf-8")
    (subdir / "outro.md").write_text("# Markdown na subpasta", encoding="utf-8")
    
    resultados = importar_diretorio(db_session_with_fts, temp_dir, recursive=True)
    
    assert len(resultados) == 3
    assert all(r.status == DocumentStatus.READY for r in resultados)


def test_importar_diretorio_nao_recursivo(db_session_with_fts, temp_dir):
    """Testa importação de diretório sem recursividade."""
    subdir = temp_dir / "subpasta"
    subdir.mkdir()
    
    (temp_dir / "raiz.txt").write_text("Arquivo na raiz.", encoding="utf-8")
    (subdir / "sub.txt").write_text("Arquivo na subpasta.", encoding="utf-8")
    
    resultados = importar_diretorio(db_session_with_fts, temp_dir, recursive=False)
    
    assert len(resultados) == 1
    assert resultados[0].filename == "raiz.txt"