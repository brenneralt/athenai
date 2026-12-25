"""
Modelos do Knowledge Engine (Fase 3).

Document: documento fonte (PDF, TXT, MD) associado a um edital/oportunidade.
DocumentChunk: pedaço do documento com texto, posição, página e embedding opcional.
Professor: perfil pedagógico configurável por matéria (ADR-007).
ProfessorDocument: vinculação muitos-para-muitos professor ↔ documento (ADR-007).
"""

from datetime import datetime
from enum import Enum
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum as SQLEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from athenai.core.models import Base


class DocumentType(str, Enum):
    """Tipos de documento suportados."""

    PDF = "pdf"
    TXT = "txt"
    MD = "md"
    HTML = "html"


class DocumentStatus(str, Enum):
    """Status do processamento do documento."""

    PENDING = "pending"      # aguardando processamento
    PROCESSING = "processing"  # em processamento
    READY = "ready"          # processado e indexado
    ERROR = "error"          # erro no processamento


class Document(Base):
    """Documento fonte para o Knowledge Engine."""

    __tablename__ = "document"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    opportunity_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("opportunity.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # Referência opcional a notice_version (edital) - usa notice_version.id
    notice_version_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("notice_version.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Metadados do arquivo
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    original_path: Mapped[str] = mapped_column(String(1024), nullable=False)  # caminho do arquivo original
    file_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)  # SHA-256
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    doc_type: Mapped[DocumentType] = mapped_column(SQLEnum(DocumentType), nullable=False)

    # Tags de estudo fora de edital (ADR-014, Decisão 1): material de
    # disciplina/assunto sem moldura de concurso. Nullable — materiais de
    # edital e imports antigos permanecem sem tag (nenhum backfill).
    disciplina_nome: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="Disciplina do material (ex.: Cálculo I)"
    )
    assunto_texto: Mapped[Optional[str]] = mapped_column(
        String(200), nullable=True, comment="Assunto/tópico do material (ex.: Funções)"
    )

    # Conteúdo extraído
    total_pages: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_chunks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_chars: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # Status e erro
    status: Mapped[DocumentStatus] = mapped_column(
        SQLEnum(DocumentStatus), default=DocumentStatus.PENDING, nullable=False
    )
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), onupdate=func.now(), nullable=False
    )
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    # Relacionamentos
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        "DocumentChunk", back_populates="document", cascade="all, delete-orphan", lazy="dynamic"
    )

    __table_args__ = (
        UniqueConstraint("file_hash", name="uq_document_file_hash"),
        Index("ix_document_opportunity_status", "opportunity_id", "status"),
        Index("ix_document_notice_version_status", "notice_version_id", "status"),
    )


class DocumentChunk(Base):
    """Pedaço (chunk) de um documento com texto e metadados de posição."""

    __tablename__ = "document_chunk"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("document.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Posição no documento
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)  # ordem sequencial
    page_start: Mapped[int] = mapped_column(Integer, nullable=False)   # página inicial (1-based)
    page_end: Mapped[int] = mapped_column(Integer, nullable=False)     # página final (1-based)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)   # caractere inicial no texto completo
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)     # caractere final no texto completo

    # Conteúdo
    text: Mapped[str] = mapped_column(Text, nullable=False)
    text_clean: Mapped[str] = mapped_column(Text, nullable=False)  # texto limpo para busca

    # Embedding opcional (para busca vetorial futura)
    # embedding: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), nullable=False)

    # Relacionamentos
    document: Mapped[Document] = relationship("Document", back_populates="chunks")

    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
        Index("ix_document_chunk_document_page", "document_id", "page_start"),
        # FTS5 virtual table será criada separadamente via migration
    )


class KnowledgeSource(Base):
    """
    Fonte de conhecimento para rastreabilidade.
    Permite saber de onde veio cada pedaço de informação.
    """

    __tablename__ = "knowledge_source"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("document.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chunk_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("document_chunk.id", ondelete="CASCADE"), nullable=False, index=True
    )

    # Tipo de uso desta fonte
    # "citation" = usado como citação em resposta
    # "context" = usado como contexto para LLM
    # "search" = retornado em busca
    usage_type: Mapped[str] = mapped_column(String(32), nullable=False)

    # Referência à resposta/pergunta que usou esta fonte
    reference_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_knowledge_source_reference", "reference_id"),
    )


class ProfessorEstilo(str, Enum):
    """Estilo de explicação do professor (ADR-007)."""

    DIRETO = "direto"       # explicação direta, completa
    PISTAS = "pistas"       # pistas progressivas (níveis 2-3)
    SOCRATICO = "socratico"  # método socrático (perguntas guiadas)


class ProfessorProfundidade(str, Enum):
    """Nível de profundidade do professor (ADR-007)."""

    BASICO = "basico"
    MEDIO = "medio"
    AVANCADO = "avancado"


class Professor(Base):
    """Professor configurável por matéria (ADR-007).

    Cada professor tem:
    - instruções pedagógicas (prompt template em JSON)
    - profundidade (básico/médio/avançado)
    - estilo (direto/pistas/socrático)
    - documentos vinculados (via ProfessorDocument)
    """

    __tablename__ = "professor"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    nome: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    materia: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    instrucoes_pedagogicas: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    profundidade: Mapped[str] = mapped_column(
        String(20), default=ProfessorProfundidade.MEDIO, nullable=False
    )
    estilo_explicacao: Mapped[str] = mapped_column(
        String(20), default=ProfessorEstilo.DIRETO, nullable=False
    )
    ativo: Mapped[bool] = mapped_column(default=True, nullable=False)
    limit_chunks: Mapped[int] = mapped_column(Integer, default=8, nullable=False)
    max_tokens: Mapped[int] = mapped_column(Integer, default=3000, nullable=False)
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=func.now(), nullable=False)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime, default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relacionamentos
    documentos: Mapped[list["ProfessorDocument"]] = relationship(
        "ProfessorDocument", back_populates="professor", cascade="all, delete-orphan", lazy="dynamic"
    )

    __table_args__ = (
        Index("ix_professor_materia_ativo", "materia", "ativo"),
    )


class ProfessorDocument(Base):
    """Vinculação muitos-para-muitos Professor ↔ Document (ADR-007).

    Permite que cada professor tenha seu próprio conjunto de documentos
    de referência, isolando o contexto por matéria.
    """

    __tablename__ = "professor_document"

    professor_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("professor.id", ondelete="CASCADE"), primary_key=True
    )
    document_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("document.id", ondelete="CASCADE"), primary_key=True
    )
    criado_em: Mapped[datetime] = mapped_column(DateTime, default=func.now(), nullable=False)

    # Relacionamentos
    professor: Mapped[Professor] = relationship("Professor", back_populates="documentos")
    document: Mapped[Document] = relationship("Document")