"""Model Gateway: independência de provedores (GEMINI 4.2 e 6.2)."""

from athenai.llm.erros import (
    ErroGateway,
    ErroIndisponibilidade,
    ErroProvedor,
    ErroValidacao,
)
from athenai.llm.gateway import (
    ModelGateway,
    RespostaLLM,
    Rota,
    UsoLLM,
    modelo_padrao,
    rotas_padrao,
)
from athenai.llm.provedores import (
    GeminiProvedor,
    OpenRouterProvedor,
    Provedor,
    RespostaProvedor,
    criar_provedores_padrao,
    interpretar_payload,
)
from athenai.llm.registro import gravar_llm_usage

__all__ = [
    "ErroGateway",
    "ErroIndisponibilidade",
    "ErroProvedor",
    "ErroValidacao",
    "ModelGateway",
    "RespostaLLM",
    "Rota",
    "UsoLLM",
    "modelo_padrao",
    "rotas_padrao",
    "GeminiProvedor",
    "OpenRouterProvedor",
    "Provedor",
    "RespostaProvedor",
    "criar_provedores_padrao",
    "interpretar_payload",
    "gravar_llm_usage",
]
