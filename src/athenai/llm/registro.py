"""Registro do consumo do Model Gateway na tabela `llm_usage` (GEMINI 8)."""

from __future__ import annotations

from sqlalchemy.orm import Session

from athenai.core.models import LlmUsage
from athenai.llm.gateway import UsoLLM


def gravar_llm_usage(sessao: Session, uso: UsoLLM) -> LlmUsage:
    """Persiste um evento de uso. A sessão não é commitada aqui (decide o chamador)."""
    linha = LlmUsage(
        provedor=uso.provedor,
        modelo=uso.modelo,
        tarefa=uso.tarefa,
        tokens=uso.tokens,
        custo_estimado=uso.custo_estimado,
        latencia_ms=uso.latencia_ms,
    )
    sessao.add(linha)
    return linha
