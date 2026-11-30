"""
Knowledge Engine (Fase 3) — Ingestão, chunking, busca híbrida FTS5 e Q&A com citações.

Módulos:
- models: Document, DocumentChunk, KnowledgeSource
- ingestion: extração de texto, chunking, indexação
- search: busca FTS5, busca híbrida
- qa: perguntas sobre documentos com citações
- cli: comandos `athenai conhecimento`
"""

from athenai.knowledge.models import (
    Document,
    DocumentChunk,
    DocumentType,
    DocumentStatus,
    KnowledgeSource,
)
from athenai.knowledge.ingestion import (
    ingest_file as importar_documento,
    ingest_directory as importar_diretorio,
    reindex_all_fts5 as reindexar_fts,
)
from athenai.knowledge.search import (
    search_chunks as buscar_chunks,
    SearchResult,
)
from athenai.knowledge.qa import (
    ask_question as perguntar,
    QAResponse,
    Citation,
)
from athenai.knowledge.cli import (
    listar_documentos,
    obter_documento,
    remover_documento,
    ErroDocumento,
)

__all__ = [
    # Models
    "Document",
    "DocumentChunk",
    "DocumentType",
    "DocumentStatus",
    "KnowledgeSource",
    # Ingestion
    "importar_documento",
    "importar_diretorio",
    "reindexar_fts",
    # Search
    "buscar_chunks",
    "SearchResult",
    # QA
    "perguntar",
    "QAResponse",
    "Citation",
    # CLI helpers
    "listar_documentos",
    "obter_documento",
    "remover_documento",
    "ErroDocumento",
]