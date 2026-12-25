"""Testes do adaptador OpenRouter (Lote F — autorizado em 11/12/2026).

Regras cobertas aqui (6.2 + Free First):
- chave ausente vira `ErroProvedor` claro, sem chamada de rede;
- request vai para `/chat/completions` com Bearer e atribuição (X-Title;
  HTTP-Referer só quando configurado);
- payload usa o modelo configurado (padrão `openrouter/free` — só gratuitos);
- HTTP de erro e sucesso interpretados sem rede (urlopen falso);
- ordem do fallback: Gemini → Freellmapi → OpenRouter.

Sem rede: `urlopen` substituído por falso em todos os testes de request.
"""

import io
import json
import urllib.error

import pytest

from athenai.llm.erros import ErroProvedor
from athenai.llm.gateway import (
    ModelGateway,
    modelo_openrouter,
    rotas_padrao,
)
from athenai.llm.provedores import (
    OpenRouterProvedor,
    criar_provedores_padrao,
)

CORPO_OK = json.dumps(
    {
        "choices": [{"message": {"role": "assistant", "content": "resposta livre"}}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 7},
    }
).encode("utf-8")


class _RespostaFake:
    """Contexto manager com read(), como o objeto do urlopen real."""

    def __init__(self, corpo: bytes):
        self._corpo = corpo

    def read(self) -> bytes:
        return self._corpo

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _instalar_urlopen(monkeypatch, *, corpo: bytes = CORPO_OK, erro=None):
    """Substitui urlopen; devolve dict onde `requisicao`/`timeout` são gravados."""
    captura: dict = {}

    def fake_urlopen(requisicao, timeout=None):
        captura["requisicao"] = requisicao
        captura["timeout"] = timeout
        if erro is not None:
            raise erro
        return _RespostaFake(corpo)

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    return captura


def _headers_minusculos(requisicao) -> dict[str, str]:
    return {chave.lower(): valor for chave, valor in requisicao.headers.items()}


# ------------------------------------------------------------- request


def test_sem_chave_falha_antes_de_qualquer_rede(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    provedor = OpenRouterProvedor()

    with pytest.raises(ErroProvedor, match="OPENROUTER_API_KEY não configurada"):
        provedor.gerar(modelo="openrouter/free", prompt="oi", sistema=None, timeout_s=5)


def test_request_vai_para_openrouter_com_bearer_e_payload(monkeypatch):
    captura = _instalar_urlopen(monkeypatch)
    provedor = OpenRouterProvedor(api_key="sk-teste")

    resposta = provedor.gerar(
        modelo="openrouter/free",
        prompt="olá",
        sistema="você é um professor",
        timeout_s=30,
    )

    req = captura["requisicao"]
    assert req.full_url == "https://openrouter.ai/api/v1/chat/completions"
    assert captura["timeout"] == 30

    headers = _headers_minusculos(req)
    assert headers["authorization"] == "Bearer sk-teste"
    assert headers["x-openrouter-title"] == "AthenAI"
    # Sem referer configurado: header ausente (não inventar URL)
    assert "http-referer" not in headers

    payload = json.loads(req.data.decode("utf-8"))
    assert payload["model"] == "openrouter/free"
    assert payload["stream"] is False
    assert payload["messages"] == [
        {"role": "system", "content": "você é um professor"},
        {"role": "user", "content": "olá"},
    ]

    assert resposta.texto == "resposta livre"
    assert resposta.tokens_entrada == 12
    assert resposta.tokens_saida == 7


def test_referer_entrar_no_header_quando_configurado(monkeypatch):
    monkeypatch.setenv("OPENROUTER_HTTP_REFERER", "https://example.org/athenai")
    captura = _instalar_urlopen(monkeypatch)
    OpenRouterProvedor(api_key="sk-teste").gerar(
        modelo="openrouter/free", prompt="oi", sistema=None, timeout_s=5
    )

    headers = _headers_minusculos(captura["requisicao"])
    assert headers["http-referer"] == "https://example.org/athenai"
    assert headers["x-openrouter-title"] == "AthenAI"


def test_erro_http_vira_erro_de_provedor_com_detalhe(monkeypatch):
    http_erro = urllib.error.HTTPError(
        "https://openrouter.ai/api/v1/chat/completions",
        429,
        "Too Many Requests",
        None,
        io.BytesIO(b'{"error": {"message": "limite de requisicoes"}}'),
    )
    _instalar_urlopen(monkeypatch, erro=http_erro)

    with pytest.raises(ErroProvedor, match="openrouter HTTP 429"):
        OpenRouterProvedor(api_key="sk-teste").gerar(
            modelo="openrouter/free", prompt="oi", sistema=None, timeout_s=5
        )


def test_erro_de_rede_vira_erro_de_provedor(monkeypatch):
    _instalar_urlopen(
        monkeypatch, erro=urllib.error.URLError("dns quebrado")
    )

    with pytest.raises(ErroProvedor, match="openrouter falha de rede/timeout"):
        OpenRouterProvedor(api_key="sk-teste").gerar(
            modelo="openrouter/free", prompt="oi", sistema=None, timeout_s=5
        )


def test_base_url_sobrescrevivel_por_ambiente(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_BASE_URL", "http://localhost:9999/v1")
    captura = _instalar_urlopen(monkeypatch)

    OpenRouterProvedor(api_key="sk-teste").gerar(
        modelo="openrouter/free", prompt="oi", sistema=None, timeout_s=5
    )

    assert captura["requisicao"].full_url == "http://localhost:9999/v1/chat/completions"


# ------------------------------------------------------------- configuração


def test_modelo_padrao_e_roteador_gratuito(monkeypatch):
    """Free First: o padrão é o roteador `openrouter/free` (só gratuitos)."""
    monkeypatch.delenv("OPENROUTER_MODELO", raising=False)
    assert modelo_openrouter() == "openrouter/free"


def test_modelo_sobrescrevivel_por_variavel(monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODELO", "meta-llama/llama-3.3-70b-instruct:free")
    assert modelo_openrouter() == "meta-llama/llama-3.3-70b-instruct:free"


def test_rotas_padrao_colocam_openrouter_como_ultimo_recurso():
    rotas = rotas_padrao()

    assert [r.provedor for r in rotas["default"]] == ["gemini", "freellmapi", "openrouter"]
    assert [r.provedor for r in rotas["edital_analyzer"]] == [
        "gemini",
        "freellmapi",
        "openrouter",
    ]
    # Free First: a rota do openrouter usa o roteador gratuito por padrão
    assert rotas["default"][-1].modelo == "openrouter/free"


def test_criar_provedores_padrao_inclui_openrouter():
    provedores = criar_provedores_padrao()
    assert set(provedores) == {"gemini", "freellmapi", "openrouter"}
    assert provedores["openrouter"].nome == "openrouter"


# ------------------------------------------------------------- fallback


class _Quebrado:
    nome = "quebrado"

    def gerar(self, *, modelo, prompt, sistema, timeout_s):
        raise ErroProvedor("fora do ar")


class _Ok:
    nome = "ok"

    def __init__(self):
        self.chamadas = 0

    def gerar(self, *, modelo, prompt, sistema, timeout_s):
        from athenai.llm.provedores import RespostaProvedor

        self.chamadas += 1
        return RespostaProvedor(
            texto="deu certo", tokens_entrada=1, tokens_saida=1, latencia_ms=5
        )


def test_fallback_alcanca_open_router_quando_os_dois_primeiros_falham():
    """Cadeia real das rotas padrão: gemini e freellmapi caem → openrouter serve."""
    openrouter_falso = _Ok()
    gateway = ModelGateway(
        provedores={
            "gemini": _Quebrado(),
            "freellmapi": _Quebrado(),
            "openrouter": openrouter_falso,
        },
        rotas=rotas_padrao(),
    )

    resposta = gateway.gerar("default", "pergunta pública")

    assert resposta.texto == "deu certo"
    assert resposta.provedor == "openrouter"
    assert openrouter_falso.chamadas == 1
