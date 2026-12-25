"""
Knowledge Engine (Fase 3) — Ingestão, chunking, busca híbrida FTS5 e Q&A com citações.

Módulos:
- models: Document, DocumentChunk, KnowledgeSource
- ingestion: extração de texto, chunking, indexação
- search: busca FTS5, busca híbrida
- qa: perguntas sobre documentos com citações
- evaluation: avaliação de recuperação (retrieval evaluation)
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
from athenai.knowledge.evaluation import (
    evaluate_retrieval,
    load_ground_truth,
    save_ground_truth,
    create_ground_truth_template,
    print_evaluation_summary,
    RetrievalMetrics,
    EvaluationResult,
    GroundTruthItem,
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
    # Evaluation
    "evaluate_retrieval",
    "load_ground_truth",
    "save_ground_truth",
    "create_ground_truth_template",
    "print_evaluation_summary",
    "RetrievalMetrics",
    "EvaluationResult",
    "GroundTruthItem",
    # CLI helpers
    "listar_documentos",
    "obter_documento",
    "remover_documento",
    "ErroDocumento",
]