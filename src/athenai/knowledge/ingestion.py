"""
Ingestão e processamento de documentos para o Knowledge Engine (Fase 3).

Funcionalidades:
- Extração de texto de PDF, TXT, MD
- Chunking com sobreposição configurável
- Indexação FTS5 no SQLite
- Cálculo de hash SHA-256 para deduplicação
"""

import hashlib
import os
import re
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Optional

import fitz  # PyMuPDF
from sqlalchemy import text
from sqlalchemy.orm import Session

from athenai.core.config import Settings
from athenai.knowledge.models import Document, DocumentChunk, DocumentStatus, DocumentType


# Configurações de chunking
DEFAULT_CHUNK_SIZE = 1000      # caracteres por chunk
DEFAULT_CHUNK_OVERLAP = 200    # sobreposição entre chunks
MIN_CHUNK_SIZE = 100           # tamanho mínimo de chunk


def detect_document_type(filepath: str) -> DocumentType:
    """Detecta o tipo de documento pela extensão."""
    ext = Path(filepath).suffix.lower()
    mapping = {
        ".pdf": DocumentType.PDF,
        ".txt": DocumentType.TXT,
        ".md": DocumentType.MD,
        ".markdown": DocumentType.MD,
        ".html": DocumentType.HTML,
        ".htm": DocumentType.HTML,
    }
    return mapping.get(ext, DocumentType.TXT)


def calculate_file_hash(filepath: str) -> str:
    """Calcula SHA-256 do arquivo para deduplicação."""
    sha256 = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


def calculate_stream_hash(stream: BinaryIO) -> str:
    """Calcula SHA-256 de um stream."""
    sha256 = hashlib.sha256()
    for chunk in iter(lambda: stream.read(8192), b""):
        sha256.update(chunk)
    stream.seek(0)
    return sha256.hexdigest()


def extract_text_from_pdf(filepath: str) -> tuple[str, int]:
    """
    Extrai texto de PDF preservando informações de página.
    Retorna (texto_completo, total_paginas).
    """
    doc = fitz.open(filepath)
    total_pages = len(doc)
    pages_text = []
    for page_num in range(total_pages):
        page = doc[page_num]
        text = page.get_text("text")
        pages_text.append(text)
    doc.close()
    full_text = "\n\n---PAGE_BREAK---\n\n".join(pages_text)
    return full_text, total_pages


def extract_text_from_txt(filepath: str) -> tuple[str, int]:
    """Extrai texto de arquivo TXT/MD/HTML."""
    with open(filepath, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    # Para TXT/MD, consideramos 1 "página" lógica
    return text, 1


def extract_text(filepath: str, doc_type: DocumentType) -> tuple[str, int]:
    """Extrai texto baseado no tipo de documento."""
    if doc_type == DocumentType.PDF:
        return extract_text_from_pdf(filepath)
    else:
        return extract_text_from_txt(filepath)


def clean_text(text: str) -> str:
    """Limpa texto para busca: normaliza espaços, remove caracteres de controle e lixo.

    Remove marca d'água/rodapés de sites (ex.: ``pcimarkpci <base64>`` e
    ``www.pciconcursos.com.br``) que poluem o conteúdo extraído de PDFs
    baixados de concurseiros. Essas linhas aparecem uma vez por página e não
    têm valor de conteúdo, mas atrapalham a busca e poluem os snippets.
    """
    # Remove marca d'água base64 do pciconcursos (linha inteira)
    text = re.sub(r"(?im)^\s*pcimarkpci\s+\S+\s*$", "", text)
    # Remove rodapé/cabeçalho de URL do pciconcursos (linha inteira)
    text = re.sub(r"(?im)^\s*www\.pciconcursos\.com\.br\s*$", "", text)
    # Substitui quebras de linha múltiplas por espaço
    text = re.sub(r"\n{3,}", "\n\n", text)
    # Remove caracteres de controle exceto \n e \t
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    # Normaliza espaços
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()


def chunk_text(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    min_chunk_size: int = MIN_CHUNK_SIZE,
) -> list[tuple[str, int, int]]:
    """
    Divide texto em chunks com sobreposição.
    Retorna lista de (chunk_text, char_start, char_end).
    """
    if len(text) <= chunk_size:
        return [(text, 0, len(text))]

    chunks = []
    start = 0
    text_len = len(text)

    while start < text_len:
        end = min(start + chunk_size, text_len)

        # Tenta quebrar em frase ou parágrafo (apenas se não estiver no fim)
        if end < text_len:
            # Procura ponto final, quebra de parágrafo ou espaço
            for sep in [". ", "\n\n", "\n", " "]:
                pos = text.rfind(sep, start, end)
                if pos > start + min_chunk_size:
                    end = pos + len(sep)
                    break

        chunk_text = text[start:end].strip()
        if len(chunk_text) >= min_chunk_size:
            chunks.append((chunk_text, start, end))

        # Avança com sobreposição - apenas se não chegamos ao fim
        if end >= text_len:
            break
        # Garante avanço: se a sobreposição faria start voltar ou ficar igual
        # (ex.: chunk curto próximo do min_chunk_size), avança sem sobreposição.
        proximo_start = end - chunk_overlap
        if proximo_start <= start:
            proximo_start = end
        start = proximo_start
        if start >= text_len:
            break

    return chunks


def estimate_page_for_chunk(
    full_text: str,
    chunk_start: int,
    chunk_end: int,
    total_pages: int,
) -> tuple[int, int]:
    """
    Estima página inicial e final do chunk baseado na posição no texto.
    Para PDFs com marcadores de página, usa os marcadores.
    Para outros, estima proporcionalmente.
    """
    if total_pages <= 1:
        return 1, 1

    # Procura marcadores de página no texto
    page_breaks = [m.start() for m in re.finditer(r"---PAGE_BREAK---", full_text)]

    if page_breaks:
        # PDF com marcadores reais
        page_start = 1
        page_end = 1
        for i, pb in enumerate(page_breaks):
            if pb <= chunk_start:
                page_start = i + 1
            if pb < chunk_end:
                page_end = i + 2
        return min(page_start, total_pages), min(page_end, total_pages)
    else:
        # Estimativa proporcional
        page_start = max(1, int((chunk_start / len(full_text)) * total_pages) + 1)
        page_end = max(1, int((chunk_end / len(full_text)) * total_pages) + 1)
        return min(page_start, total_pages), min(page_end, total_pages)


def create_or_get_document(
    db: Session,
    filepath: str,
    opportunity_id: Optional[int] = None,
    notice_version_id: Optional[int] = None,
) -> Document:
    """
    Cria ou recupera documento existente (por hash).
    Retorna o documento (novo ou existente).
    """
    file_hash = calculate_file_hash(filepath)
    file_size = os.path.getsize(filepath)
    doc_type = detect_document_type(filepath)

    # Verifica se já existe
    existing = db.query(Document).filter(Document.file_hash == file_hash).first()
    if existing:
        return existing

    # Cria novo documento
    filename = os.path.basename(filepath)
    mime_types = {
        DocumentType.PDF: "application/pdf",
        DocumentType.TXT: "text/plain",
        DocumentType.MD: "text/markdown",
        DocumentType.HTML: "text/html",
    }

    doc = Document(
        opportunity_id=opportunity_id,
        notice_version_id=notice_version_id,
        filename=filename,
        original_path=os.path.abspath(filepath),
        file_hash=file_hash,
        file_size=file_size,
        mime_type=mime_types.get(doc_type, "application/octet-stream"),
        doc_type=doc_type,
        status=DocumentStatus.PENDING,
    )
    db.add(doc)
    db.flush()
    return doc


def process_document(
    db: Session,
    document: Document,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> int:
    """
    Processa um documento: extrai texto, faz chunking, cria chunks e indexa no FTS5.
    Retorna número de chunks criados.
    """
    document.status = DocumentStatus.PROCESSING
    db.flush()

    try:
        # Extrai texto
        full_text, total_pages = extract_text(document.original_path, document.doc_type)
        clean_full_text = clean_text(full_text)

        if not clean_full_text.strip():
            document.status = DocumentStatus.ERROR
            document.error_message = "Documento vazio ou sem texto extraível"
            db.flush()
            return 0

        # Chunking
        chunks_data = chunk_text(clean_full_text, chunk_size, chunk_overlap)

        # Cria chunks no banco
        created_chunks = 0
        for idx, (chunk_content, char_start, char_end) in enumerate(chunks_data):
            page_start, page_end = estimate_page_for_chunk(
                clean_full_text, char_start, char_end, total_pages
            )

            chunk = DocumentChunk(
                document_id=document.id,
                chunk_index=idx,
                page_start=page_start,
                page_end=page_end,
                char_start=char_start,
                char_end=char_end,
                text=chunk_content,
                text_clean=chunk_content,  # já limpo
            )
            db.add(chunk)
            created_chunks += 1

        # Atualiza documento
        document.total_pages = total_pages
        document.total_chunks = created_chunks
        document.total_chars = len(clean_full_text)
        document.status = DocumentStatus.READY
        document.processed_at = datetime.utcnow()
        db.flush()

        # Indexa no FTS5
        index_chunks_fts5(db, document.id)

        return created_chunks

    except Exception as e:
        document.status = DocumentStatus.ERROR
        document.error_message = str(e)
        db.flush()
        raise


def index_chunks_fts5(db: Session, document_id: int) -> None:
    """
    Indexa chunks de um documento na tabela virtual FTS5.
    A tabela FTS5 é criada na migração com colunas explícitas.
    FTS5 virtual tables não suportam UPSERT, então usamos DELETE + INSERT.
    """
    # Remove entradas existentes para este documento
    db.execute(
        text("DELETE FROM document_chunk_fts WHERE document_id = :doc_id"),
        {"doc_id": document_id},
    )
    # Insere novos chunks - usa colunas explícitas conforme migration (incluindo chunk_id)
    db.execute(
        text("""
            INSERT INTO document_chunk_fts (chunk_id, document_id, chunk_index, text_clean, page_start, page_end)
            SELECT id, document_id, chunk_index, text_clean, page_start, page_end
            FROM document_chunk
            WHERE document_id = :doc_id
        """),
        {"doc_id": document_id},
    )
    db.flush()


def remove_document_fts5(db: Session, document_id: int) -> None:
    """Remove chunks de um documento da tabela FTS5."""
    db.execute(
        text("DELETE FROM document_chunk_fts WHERE document_id = :doc_id"),
        {"doc_id": document_id},
    )
    db.flush()


def reindex_all_fts5(db: Session) -> int:
    """Reindexa todos os chunks na tabela FTS5. Retorna número de documentos indexados."""
    # Limpa e reindexa tudo
    db.execute(text("DELETE FROM document_chunk_fts"))
    db.execute(
        text("""
            INSERT INTO document_chunk_fts (chunk_id, document_id, chunk_index, text_clean, page_start, page_end)
            SELECT id, document_id, chunk_index, text_clean, page_start, page_end
            FROM document_chunk
        """)
    )
    db.flush()
    # Conta documentos únicos
    result = db.execute(text("SELECT COUNT(DISTINCT document_id) FROM document_chunk_fts")).scalar()
    return result or 0


def ingest_file(
    db: Session,
    filepath: str,
    opportunity_id: Optional[int] = None,
    notice_version_id: Optional[int] = None,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> Document:
    """
    Pipeline completo: cria/recupera documento, processa, indexa.
    Retorna o documento processado.
    """
    doc = create_or_get_document(db, filepath, opportunity_id, notice_version_id)

    if doc.status == DocumentStatus.READY:
        # Já processado, opcionalmente reprocessa
        return doc

    process_document(db, doc, chunk_size, chunk_overlap)
    db.commit()
    return doc


def ingest_directory(
    db: Session,
    directory: str,
    opportunity_id: Optional[int] = None,
    notice_version_id: Optional[int] = None,
    recursive: bool = True,
    extensions: Optional[list[str]] = None,
) -> list[Document]:
    """
    Ingere todos os arquivos suportados em um diretório.
    """
    if extensions is None:
        extensions = [".pdf", ".txt", ".md", ".markdown", ".html", ".htm"]

    path = Path(directory)
    pattern = "**/*" if recursive else "*"
    files = [f for f in path.glob(pattern) if f.is_file() and f.suffix.lower() in extensions]

    documents = []
    for f in files:
        try:
            doc = ingest_file(db, str(f), opportunity_id, notice_version_id)
            documents.append(doc)
        except Exception as e:
            # Log erro mas continua
            print(f"Erro ao processar {f}: {e}")

    return documents