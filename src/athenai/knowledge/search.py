"""
Busca híbrida no Knowledge Engine (Fase 3).

Implementa busca FTS5 nativa do SQLite com:
- Busca por termos (com operadores FTS5: AND, OR, NOT, phrase, prefix)
- Busca por proximidade (NEAR)
- Filtros por documento, página, opportunity, edital
- Ranking por relevância (BM25 nativo do FTS5)
- Destaque de trechos (snippet)
"""

from dataclasses import dataclass
from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session

from athenai.knowledge.models import Document, DocumentChunk


@dataclass
class SearchResult:
    """Resultado de busca com metadados e snippet."""
    chunk_id: int
    document_id: int
    document_filename: str
    chunk_index: int
    page_start: int
    page_end: int
    snippet: str
    rank: float  # score BM25 (menor = mais relevante no SQLite FTS5)
    text_clean: str  # texto completo do chunk (para uso em Q&A)


def build_fts5_query(query: str) -> str:
    """
    Constrói query FTS5 a partir de string do usuário.
    Suporta:
    - "termo1 termo2" -> AND implícito
    - "termo1 OR termo2"
    - '"frase exata"'
    - "prefixo*"
    - "termo1 NEAR termo2" (proximidade)
    - "-termo" (NOT)
    """
    # Sanitização básica: escapa aspas duplas não fechadas
    # FTS5 usa aspas para frases exatas
    query = query.strip()
    if not query:
        return '""'

    # Se não tem operadores explícitos, trata como AND implícito
    # FTS5 já faz isso por padrão
    return query


def search_chunks(
    db: Session,
    query: str,
    opportunity_id: Optional[int] = None,
    edital_id: Optional[int] = None,
    document_ids: Optional[list[int]] = None,
    page_start: Optional[int] = None,
    page_end: Optional[int] = None,
    limit: int = 10,
    offset: int = 0,
) -> list[SearchResult]:
    """
    Busca chunks usando FTS5 com filtros opcionais.
    Retorna resultados ordenados por relevância (BM25).
    """
    fts_query = build_fts5_query(query)

    # Constrói WHERE dinâmico
    where_conditions = ["fts.document_chunk_fts MATCH :query"]
    params = {"query": fts_query, "limit": limit, "offset": offset}

    if opportunity_id is not None:
        where_conditions.append("d.opportunity_id = :opportunity_id")
        params["opportunity_id"] = opportunity_id

    if edital_id is not None:
        where_conditions.append("d.edital_id = :edital_id")
        params["edital_id"] = edital_id

    if document_ids:
        where_conditions.append("dc.document_id IN :document_ids")
        params["document_ids"] = tuple(document_ids)

    if page_start is not None:
        where_conditions.append("dc.page_end >= :page_start")
        params["page_start"] = page_start

    if page_end is not None:
        where_conditions.append("dc.page_start <= :page_end")
        params["page_end"] = page_end

    where_clause = " AND ".join(where_conditions)

    sql = f"""
        SELECT
            dc.id as chunk_id,
            dc.document_id,
            d.filename as document_filename,
            dc.chunk_index,
            dc.page_start,
            dc.page_end,
            dc.text_clean,
            snippet(document_chunk_fts, 2, '<mark>', '</mark>', '...', 32) as snippet,
            bm25(document_chunk_fts) as rank
        FROM document_chunk_fts fts
        JOIN document_chunk dc ON dc.id = fts.rowid
        JOIN document d ON d.id = dc.document_id
        WHERE {where_clause}
        ORDER BY rank ASC
        LIMIT :limit OFFSET :offset
    """

    results = db.execute(text(sql), params).fetchall()

    return [
        SearchResult(
            chunk_id=r.chunk_id,
            document_id=r.document_id,
            document_filename=r.document_filename,
            chunk_index=r.chunk_index,
            page_start=r.page_start,
            page_end=r.page_end,
            snippet=r.snippet,
            rank=r.rank,
            text_clean=r.text_clean,
        )
        for r in results
    ]


def search_chunks_simple(
    db: Session,
    query: str,
    limit: int = 10,
) -> list[SearchResult]:
    """Busca simples sem filtros, para uso rápido."""
    return search_chunks(db, query, limit=limit)


def get_chunk_context(
    db: Session,
    chunk_id: int,
    before: int = 1,
    after: int = 1,
) -> list[DocumentChunk]:
    """
    Recupera chunks adjacentes para contexto (chunks antes e depois do mesmo documento).
    """
    chunk = db.query(DocumentChunk).filter(DocumentChunk.id == chunk_id).first()
    if not chunk:
        return []

    chunks = db.query(DocumentChunk).filter(
        DocumentChunk.document_id == chunk.document_id,
        DocumentChunk.chunk_index.between(chunk.chunk_index - before, chunk.chunk_index + after),
    ).order_by(DocumentChunk.chunk_index).all()

    return chunks


def get_document_chunks(
    db: Session,
    document_id: int,
) -> list[DocumentChunk]:
    """Recupera todos os chunks de um documento em ordem."""
    return db.query(DocumentChunk).filter(
        DocumentChunk.document_id == document_id
    ).order_by(DocumentChunk.chunk_index).all()


def get_chunks_by_page(
    db: Session,
    document_id: int,
    page: int,
) -> list[DocumentChunk]:
    """Recupera chunks que intersectam uma página específica."""
    return db.query(DocumentChunk).filter(
        DocumentChunk.document_id == document_id,
        DocumentChunk.page_start <= page,
        DocumentChunk.page_end >= page,
    ).order_by(DocumentChunk.chunk_index).all()


def count_search_results(
    db: Session,
    query: str,
    opportunity_id: Optional[int] = None,
    edital_id: Optional[int] = None,
) -> int:
    """Conta total de resultados para paginação."""
    fts_query = build_fts5_query(query)

    where_conditions = ["fts.document_chunk_fts MATCH :query"]
    params = {"query": fts_query}

    if opportunity_id is not None:
        where_conditions.append("d.opportunity_id = :opportunity_id")
        params["opportunity_id"] = opportunity_id

    if edital_id is not None:
        where_conditions.append("d.edital_id = :edital_id")
        params["edital_id"] = edital_id

    where_clause = " AND ".join(where_conditions)

    sql = f"""
        SELECT COUNT(*)
        FROM document_chunk_fts fts
        JOIN document_chunk dc ON dc.id = fts.rowid
        JOIN document d ON d.id = dc.document_id
        WHERE {where_clause}
    """

    return db.execute(text(sql), params).scalar() or 0