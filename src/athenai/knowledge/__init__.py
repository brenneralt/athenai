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

__all__ = [
    "Document",
    "DocumentChunk",
    "DocumentType",
    "DocumentStatus",
    "KnowledgeSource",
]