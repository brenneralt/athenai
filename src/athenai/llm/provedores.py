"""Adaptadores de provedores do Model Gateway (GEMINI 6.2).

Implementados nesta fase:
- Gemini (único provedor autorizado pelo usuário em 24/11/2026) — usa a API
  REST com a biblioteca padrão do Python, sem dependência adicional.
- Freellmapi (autorizado pelo usuário em 29/11/2026) — API compatível com OpenAI.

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
# FreeLLMAPI é um roteador LOCAL (chave unificada `freellmapi-...`): o endpoint
# oficial fica em localhost:3001. O domínio antigo `api.freellmapi.com` não
# responde mais (TLS falha), por isso o padrão mudou. Sobrescreva com
# FREELLM_API_BASE_URL para apontar outro endpoint.
FREELLM_API_BASE_URL = "http://localhost:3001/v1"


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
            raise ErroProvedor(f"gemini HTTP {erro.code}: {detalhe}") from erro
        except (urllib.error.URLError, TimeoutError, OSError) as erro:
            raise ErroProvedor(f"gemini falha de rede/timeout em {self._base_url}: {erro}") from erro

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


class FreellmapiProvedor:
    """Freellmapi via API compatível com OpenAI. Chave em FREELLM_API_KEY, fora do Git."""

    nome = "freellmapi"

    def __init__(
        self, api_key: str | None = None, base_url: str | None = None
    ) -> None:
        self._api_key = api_key if api_key is not None else os.environ.get("FREELLM_API_KEY", "")
        base = base_url or os.environ.get("FREELLM_API_BASE_URL", FREELLM_API_BASE_URL)
        self._base_url = base.rstrip("/")

    def gerar(
        self,
        *,
        modelo: str,
        prompt: str,
        sistema: str | None,
        timeout_s: float,
    ) -> RespostaProvedor:
        if not self._api_key:
            raise ErroProvedor("FREELLM_API_KEY não configurada")

        url = f"{self._base_url}/chat/completions"
        mensagens = []
        if sistema:
            mensagens.append({"role": "system", "content": sistema})
        mensagens.append({"role": "user", "content": prompt})

        payload = {
            "model": modelo,
            "messages": mensagens,
            "stream": False,
        }

        requisicao = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self._api_key}",
            },
            method="POST",
        )

        inicio = time.monotonic()
        try:
            with urllib.request.urlopen(requisicao, timeout=timeout_s) as resposta:
                corpo = json.loads(resposta.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as erro:
            detalhe = erro.read().decode("utf-8", errors="replace")[:300]
            raise ErroProvedor(f"freellmapi HTTP {erro.code} em {self._base_url}: {detalhe}") from erro
        except (urllib.error.URLError, TimeoutError, OSError) as erro:
            raise ErroProvedor(
                f"falha de rede/timeout em {self._base_url}: {erro}"
            ) from erro

        latencia_ms = int((time.monotonic() - inicio) * 1000)
        return interpretar_payload_openai(corpo, latencia_ms=latencia_ms)


def interpretar_payload_openai(payload: dict, *, latencia_ms: int) -> RespostaProvedor:
    """Extrai texto e uso do JSON do OpenAI/Freellmapi; erros viram `ErroProvedor`."""
    escolhas = payload.get("choices") or []
    if not escolhas:
        raise ErroProvedor("resposta sem escolhas: " + json.dumps(payload, ensure_ascii=False)[:300])

    mensagem = escolhas[0].get("message") or {}
    texto = mensagem.get("content", "")
    if not texto or not texto.strip():
        raise ErroProvedor("escolha sem texto")

    uso = payload.get("usage") or {}
    return RespostaProvedor(
        texto=texto,
        tokens_entrada=uso.get("prompt_tokens"),
        tokens_saida=uso.get("completion_tokens"),
        latencia_ms=latencia_ms,
    )


def criar_provedores_padrao() -> dict[str, Provedor]:
    """Provedores autorizados: Gemini e Freellmapi."""
    return {"gemini": GeminiProvedor(), "freellmapi": FreellmapiProvedor()}
