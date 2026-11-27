"""Testes do alerta Telegram (GEMINI 6.1: bot API simples) — sem rede real.

O transporte é injetado: nada sai desta máquina nos testes.
"""

import io
import json
import urllib.error

import pytest

from athenai.contests.telegram import ErroTelegram, configurado, enviar_alerta


class RespostaFake:
    def __init__(self, carga: dict):
        self._bytes = json.dumps(carga).encode("utf-8")

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _sem_chaves(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)


def test_configurado_reflete_o_ambiente(monkeypatch):
    _sem_chaves(monkeypatch)
    assert configurado() is False
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    assert configurado() is False  # chat_id ainda falta
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    assert configurado() is True


def test_sem_chave_levanta_erro_claro(monkeypatch):
    _sem_chaves(monkeypatch)
    with pytest.raises(ErroTelegram, match="TELEGRAM_BOT_TOKEN"):
        enviar_alerta("oi", transporte=lambda *a, **k: RespostaFake({"ok": True}))


def test_envio_com_sucesso(monkeypatch):
    chamado = {}

    def transporte(requisicao, timeout=None):
        chamado["url"] = requisicao.full_url
        chamado["corpo"] = json.loads(requisicao.data.decode("utf-8"))
        return RespostaFake({"ok": True})

    enviar_alerta(
        "🚨 teste",
        token="123:abc", chat_id="42", transporte=transporte,
    )

    assert chamado["url"].endswith("/bot123:abc/sendMessage")
    assert chamado["corpo"] == {"chat_id": "42", "text": "🚨 teste"}


def test_recusa_do_telegram_vira_erro():
    def transporte(requisicao, timeout=None):
        return RespostaFake({"ok": False, "description": "chat not found"})

    with pytest.raises(ErroTelegram, match="chat not found"):
        enviar_alerta("oi", token="t", chat_id="c", transporte=transporte)


def test_http_500_vira_erro():
    def transporte(requisicao, timeout=None):
        raise urllib.error.HTTPError(
            "https://api.telegram.org", 500, "erro",
            {}, io.BytesIO(b'{"description":"internal"}'),
        )

    with pytest.raises(ErroTelegram, match="HTTP 500"):
        enviar_alerta("oi", token="t", chat_id="c", transporte=transporte)


def test_rede_indisponivel_vira_erro():
    def transporte(requisicao, timeout=None):
        raise urllib.error.URLError("sem rota")

    with pytest.raises(ErroTelegram, match="falha de rede"):
        enviar_alerta("oi", token="t", chat_id="c", transporte=transporte)


def test_mensagem_vazia_e_rejeitada():
    with pytest.raises(ErroTelegram, match="vazia"):
        enviar_alerta("   ", token="t", chat_id="c")
