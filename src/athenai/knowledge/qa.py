"""
Q&A sobre documentos com citações (Fase 3).

Usa o Model Gateway para gerar respostas baseadas em chunks recuperados via FTS5.
Inclui citações com referência a documento, página e trecho.
"""

import json
import uuid
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy.orm import Session

from athenai.knowledge.models import Document, DocumentChunk, KnowledgeSource
from athenai.knowledge.search import SearchResult, search_chunks, get_chunk_context
from athenai.llm.gateway import ModelGateway, RespostaLLM
from athenai.llm.provedores import criar_provedores_padrao
from athenai.core.config import Settings


@dataclass
class Citation:
    """Citação de fonte em uma resposta."""
    document_id: int
    document_filename: str
    chunk_id: int
    page_start: int
    page_end: int
    snippet: str
    text_excerpt: str  # trecho relevante (até 300 chars)


@dataclass
class QAResponse:
    """Resposta de Q&A com citações."""
    question: str
    answer: str
    citations: list[Citation] = field(default_factory=list)
    reference_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    has_sources: bool = False
    model_used: Optional[str] = None
    tokens_used: int = 0


# Prompt do sistema para Q&A com citações
SYSTEM_PROMPT_QA = """Você é um assistente de estudos para concursos públicos.
Responda APENAS com base nos trechos de documentos fornecidos abaixo.

REGRAS OBRIGATÓRIAS:
1. Se a informação NÃO estiver nos trechos, diga: "Não encontrei essa informação nos documentos fornecidos."
2. NUNCA invente informações. NUNCA use conhecimento externo.
3. Cite SEMPRE a fonte: use o formato [Doc: nome_do_arquivo, Pág: X-Y] após cada afirmação.
4. Se houver contradição entre trechos, mencione e cite ambos.
5. Responda em português do Brasil, de forma direta e objetiva.
6. Se a pergunta pedir explicação, explique com base nos trechos.
7. Mantenha as citações precisas: página inicial e final do trecho usado.

TRECHOS DISPONÍVEIS:
{context}

--- FIM DOS TRECHOS ---"""


def build_context(chunks: list[SearchResult], max_chars: int = 8000) -> tuple[str, list[Citation]]:
    """
    Constrói contexto para o LLM a partir dos chunks de busca.
    Retorna (contexto_formatado, lista_de_citações).

    O limite é o orçamento TOTAL (`max_chars`), aplicado ao contexto já
    formatado (cabeçalhos + separadores + trechos). Um chunk de ~800 chars
    tinha metade final descartada (corte fixo em 500 por chunk), então o
    modelo respondia "não consta nos trechos" mesmo com o documento
    recuperado. Agora nenhum chunk é truncado a menos que o orçamento
    total se esgotar.
    """
    context_parts: list[str] = []
    citations: list[Citation] = []

    def contexto_total() -> int:
        return len("\n\n---\n\n".join(context_parts))

    for i, chunk in enumerate(chunks):
        chunk_header = (
            f"[Trecho {i+1}] Doc: {chunk.document_filename}, "
            f"Pág: {chunk.page_start}-{chunk.page_end}"
        )
        separador = "\n\n---\n\n" if context_parts else ""
        # Cabeçalho do chunk + separador + quebra de linha após o cabeçalho
        base = len(separador) + len(chunk_header) + 1
        total = contexto_total()
        if total + base > max_chars:
            break
        disponivel = max_chars - total - base
        texto = chunk.text_clean or ""
        excerpt = texto[:disponivel]
        chunk_text = f"{chunk_header}\n{excerpt}"
        context_parts.append(chunk_text)

        # Cria citação
        citations.append(Citation(
            document_id=chunk.document_id,
            document_filename=chunk.document_filename,
            chunk_id=chunk.chunk_id,
            page_start=chunk.page_start,
            page_end=chunk.page_end,
            snippet=chunk.snippet,
            text_excerpt=excerpt,
        ))

    return "\n\n---\n\n".join(context_parts), citations


def ask_question(
    db: Session,
    question: str,
    opportunity_id: Optional[int] = None,
    notice_version_id: Optional[int] = None,
    document_ids: Optional[list[int]] = None,
    top_k: int = 5,
    model: Optional[str] = None,
    temperature: float = 0.1,
) -> QAResponse:
    """
    Pergunta sobre documentos e retorna resposta com citações.
    """
    # 1. Busca chunks relevantes
    search_results = search_chunks(
        db,
        question,
        opportunity_id=opportunity_id,
        notice_version_id=notice_version_id,
        document_ids=document_ids,
        limit=top_k,
    )

    if not search_results:
        return QAResponse(
            question=question,
            answer="Não encontrei nenhum documento relevante para responder esta pergunta.",
            has_sources=False,
        )

    # 2. Constrói contexto e citações
    context, citations = build_context(search_results)

    # 3. Chama LLM via Model Gateway
    gateway = ModelGateway(provedores=criar_provedores_padrao())
    system_prompt = SYSTEM_PROMPT_QA.format(context=context)

    try:
        response = gateway.gerar(
            tarefa="qa",
            prompt=question,
            sistema=system_prompt,
        )

        answer = response.texto
        model_used = response.modelo
        tokens_used = (response.tokens_entrada or 0) + (response.tokens_saida or 0)

        # 4. Registra fontes usadas (knowledge_source)
        ref_id = str(uuid.uuid4())[:8]
        for cite in citations:
            ks = KnowledgeSource(
                document_id=cite.document_id,
                chunk_id=cite.chunk_id,
                usage_type="citation",
                reference_id=ref_id,
            )
            db.add(ks)
        db.flush()

        return QAResponse(
            question=question,
            answer=answer,
            citations=citations,
            reference_id=ref_id,
            has_sources=True,
            model_used=model_used,
            tokens_used=tokens_used,
        )

    except Exception as e:
        # Em caso de erro no LLM, retorna resposta baseada apenas nos trechos
        # Registra knowledge_source mesmo no fallback
        ref_id = str(uuid.uuid4())[:8]
        for cite in citations:
            ks = KnowledgeSource(
                document_id=cite.document_id,
                chunk_id=cite.chunk_id,
                usage_type="citation",
                reference_id=ref_id,
            )
            db.add(ks)
        db.flush()
        
        fallback_answer = (
            "Erro ao consultar o modelo de linguagem. "
            "Aqui estão os trechos mais relevantes encontrados:\n\n"
        )
        for i, cite in enumerate(citations):
            fallback_answer += f"[{i+1}] {cite.document_filename} (Pág. {cite.page_start}-{cite.page_end}): {cite.text_excerpt[:200]}...\n\n"

        return QAResponse(
            question=question,
            answer=fallback_answer,
            citations=citations,
            reference_id=ref_id,
            has_sources=True,
            model_used=None,
            tokens_used=0,
        )


def ask_question_with_context(
    db: Session,
    question: str,
    context_chunks: list[SearchResult],
    model: Optional[str] = None,
    temperature: float = 0.1,
) -> QAResponse:
    """
    Pergunta usando chunks de contexto já fornecidos (para follow-ups ou contexto específico).
    """
    if not context_chunks:
        return QAResponse(
            question=question,
            answer="Nenhum contexto fornecido para responder.",
            has_sources=False,
        )

    context, citations = build_context(context_chunks)

    # API antiga (LLMMessage/gateway.chat) não existe mais: o gateway atual
    # expõe gerar(tarefa, prompt, sistema=...), igual a ask_question.
    # `model` e `temperature` ficam na assinatura por compatibilidade (não
    # são usados — igual a ask_question).
    gateway = ModelGateway(provedores=criar_provedores_padrao())

    try:
        response = gateway.gerar(
            tarefa="qa",
            prompt=question,
            sistema=SYSTEM_PROMPT_QA.format(context=context),
        )

        ref_id = str(uuid.uuid4())[:8]
        for cite in citations:
            ks = KnowledgeSource(
                document_id=cite.document_id,
                chunk_id=cite.chunk_id,
                usage_type="citation",
                reference_id=ref_id,
            )
            db.add(ks)
        db.flush()

        return QAResponse(
            question=question,
            answer=response.texto,
            citations=citations,
            reference_id=ref_id,
            has_sources=True,
            model_used=response.modelo,
            tokens_used=(response.tokens_entrada or 0) + (response.tokens_saida or 0),
        )

    except Exception:
        fallback_answer = "Erro ao consultar o modelo. Trechos disponíveis:\n\n"
        for i, cite in enumerate(citations):
            fallback_answer += f"[{i+1}] {cite.document_filename} (Pág. {cite.page_start}-{cite.page_end}): {cite.text_excerpt[:200]}...\n\n"

        return QAResponse(
            question=question,
            answer=fallback_answer,
            citations=citations,
            has_sources=True,
        )


def get_sources_for_reference(db: Session, reference_id: str) -> list[KnowledgeSource]:
    """Recupera fontes registradas para um reference_id."""
    return db.query(KnowledgeSource).filter(
        KnowledgeSource.reference_id == reference_id
    ).all()