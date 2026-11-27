"""Alertas por Telegram via bot API simples (GEMINI 6.1 — aceito na Fase 1).

Segredos só em variáveis de ambiente (`TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`),
fora do Git. Falha de envio NUNCA é silenciada: levanta `ErroTelegram` e o
chamador registra em auditoria (9.1).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

API_BASE = "https://api.telegram.org"


class ErroTelegram(Exception):
    """Falha ao enviar mensagem no Telegram (configuração ou rede)."""


def configurado() -> bool:
    """True se token e chat_id estão definidos no ambiente."""
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()) and bool(
        os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    )


def enviar_alerta(
    texto: str,
    *,
    token: str | None = None,
    chat_id: str | None = None,
    timeout_s: float = 15.0,
    transporte=None,
) -> None:
    """Envia `texto` ao chat configurado. `transporte` é injetável nos testes.

    Levanta `ErroTelegram` em qualquer falha (configuração, HTTP, rede).
    """
    token = token if token is not None else os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = chat_id if chat_id is not None else os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise ErroTelegram(
            "TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID não configurados (ver .env.example)"
        )
    if not texto.strip():
        raise ErroTelegram("Mensagem vazia")

    url = f"{API_BASE}/bot{token}/sendMessage"
    corpo = json.dumps({"chat_id": chat_id, "text": texto}).encode("utf-8")
    requisicao = urllib.request.Request(
        url,
        data=corpo,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    abrir = transporte or urllib.request.urlopen
    try:
        with abrir(requisicao, timeout=timeout_s) as resposta:
            carga = json.loads(resposta.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as erro:
        detalhe = erro.read().decode("utf-8", errors="replace")[:200]
        raise ErroTelegram(f"HTTP {erro.code}: {detalhe}") from erro
    except (urllib.error.URLError, TimeoutError, OSError) as erro:
        raise ErroTelegram(f"falha de rede/timeout: {erro}") from erro
    except ValueError as erro:  # resposta não é JSON
        raise ErroTelegram(f"resposta inválida do Telegram: {erro}") from erro

    if not carga.get("ok"):
        raise ErroTelegram(f"Telegram recusou: {str(carga.get('description'))[:200]}")
