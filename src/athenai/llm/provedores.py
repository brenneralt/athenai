"""Adaptadores de provedores do Model Gateway (GEMINI 6.2).

Implementados nesta fase:
- Gemini (único provedor autorizado pelo usuário em 24/11/2026) — usa a API
  REST com a biblioteca padrão do Python, sem dependência adicional.

Groq, DeepSeek, OpenAI, Anthropic e Ollama ficam para quando forem autorizados
e precisados (nada de código "para o futuro" — GEMINI 3.6).

Regra de 6.2: não presumir capacidades do modelo — JSON válido, saída
estruturada e limites são verificados antes de depender deles.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Protocol

from athenai.llm.erros import ErroProvedor

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


@dataclass(frozen=True)
class RespostaProvedor:
    """Resposta crua do provedor, normalizada."""

    texto: str
    tokens_entrada: int | None
    tokens_saida: int | None
    latencia_ms: int


class Provedor(Protocol):
    """Contrato mínimo de um provedor (entrada e saída tipadas — GEMINI 12.1)."""

    nome: str

    def gerar(
        self,
        *,
        modelo: str,
        prompt: str,
        sistema: str | None,
        timeout_s: float,
    ) -> RespostaProvedor: ...


class GeminiProvedor:
    """Gemini via REST (generateContent). Chave em GEMINI_API_KEY, fora do Git."""

    nome = "gemini"

    def __init__(self, api_key: str | None = None, base_url: str = BASE_URL) -> None:
        self._api_key = api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")
        self._base_url = base_url.rstrip("/")

    def gerar(
        self,
        *,
        modelo: str,
        prompt: str,
        sistema: str | None,
        timeout_s: float,
    ) -> RespostaProvedor:
        if not self._api_key:
            raise ErroProvedor("GEMINI_API_KEY não configurada")

        url = f"{self._base_url}/models/{modelo}:generateContent"
        payload: dict = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
        if sistema:
            payload["systemInstruction"] = {"parts": [{"text": sistema}]}

        requisicao = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self._api_key,
            },
            method="POST",
        )

        inicio = time.monotonic()
        try:
            with urllib.request.urlopen(requisicao, timeout=timeout_s) as resposta:
                corpo = json.loads(resposta.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as erro:
            detalhe = erro.read().decode("utf-8", errors="replace")[:300]
            raise ErroProvedor(f"HTTP {erro.code}: {detalhe}") from erro
        except (urllib.error.URLError, TimeoutError, OSError) as erro:
            raise ErroProvedor(f"falha de rede/timeout: {erro}") from erro

        latencia_ms = int((time.monotonic() - inicio) * 1000)
        return interpretar_payload(corpo, latencia_ms=latencia_ms)


def interpretar_payload(payload: dict, *, latencia_ms: int) -> RespostaProvedor:
    """Extrai texto e uso do JSON do Gemini; erros viram `ErroProvedor` (testável sem rede)."""
    feedback = payload.get("promptFeedback") or {}
    if feedback.get("blockReason"):
        raise ErroProvedor(f"prompt bloqueado: {feedback['blockReason']}")

    candidatos = payload.get("candidates") or []
    if not candidatos:
        raise ErroProvedor("resposta sem candidatos: " + json.dumps(payload, ensure_ascii=False)[:300])

    conteudo = candidatos[0].get("content") or {}
    partes = conteudo.get("parts") or []
    texto = "".join(parte.get("text", "") for parte in partes)
    if not texto.strip():
        raise ErroProvedor("candidato sem texto")

    uso = payload.get("usageMetadata") or {}
    return RespostaProvedor(
        texto=texto,
        tokens_entrada=uso.get("promptTokenCount"),
        tokens_saida=uso.get("candidatesTokenCount"),
        latencia_ms=latencia_ms,
    )


def criar_provedores_padrao() -> dict[str, Provedor]:
    """Provedores autorizados hoje: apenas Gemini."""
    return {"gemini": GeminiProvedor()}
