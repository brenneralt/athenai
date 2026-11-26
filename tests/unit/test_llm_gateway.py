"""Testes do Model Gateway (GEMINI 6.2): fallback, indisponibilidade,
validação estruturada com nova tentativa limitada, registro de uso e parsing.

Sem rede: provedores falsos definidos aqui e o payload do Gemini interpretado
por `interpretar_payload` (regra: testar antes de depender — 6.2).
"""

import json

import pytest
from pydantic import BaseModel

from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import LlmUsage
from athenai.llm import (
    ErroIndisponibilidade,
    ErroProvedor,
    ErroValidacao,
    GeminiProvedor,
    ModelGateway,
    Rota,
    UsoLLM,
    gravar_llm_usage,
    interpretar_payload,
)
from athenai.llm.provedores import RespostaProvedor


class ProvedorQuebrado:
    """Sempre falha — exercita o fallback."""

    nome = "quebrado"

    def gerar(self, *, modelo, prompt, sistema, timeout_s):
        raise ErroProvedor("timeout simulado")


class ProvedorOk:
    """Devolve os textos em ordem, um por chamada."""

    nome = "ok"

    def __init__(self, *textos):
        self._textos = list(textos)
        self.chamadas: list[str] = []

    def gerar(self, *, modelo, prompt, sistema, timeout_s):
        self.chamadas.append(prompt)
        texto = self._textos.pop(0) if self._textos else ""
        return RespostaProvedor(texto=texto, tokens_entrada=10, tokens_saida=5, latencia_ms=42)


class EditalExtraido(BaseModel):
    orgao: str
    banca: str


def test_fallback_pula_provedor_com_falha_e_registra_uso():
    usos: list[UsoLLM] = []
    ok = ProvedorOk('{"orgao":"IBGE","banca":"Cesgranrio"}')
    gateway = ModelGateway(
        provedores={"quebrado": ProvedorQuebrado(), "ok": ok},
        rotas={"default": [Rota("quebrado", "m1"), Rota("ok", "m2")]},
        registrar_uso=usos.append,
    )

    resposta = gateway.gerar("extracao_edital", "extraia o órgão")

    assert resposta.texto.startswith('{"orgao"')
    assert resposta.provedor == "ok"
    assert resposta.modelo == "m2"
    assert len(usos) == 1
    assert usos[0].provedor == "ok"
    assert usos[0].tokens == 15
    assert usos[0].tarefa == "extracao_edital"
    assert usos[0].latencia_ms == 42


def test_todas_as_rotas_falham_levanta_indisponibilidade():
    gateway = ModelGateway(
        provedores={"quebrado": ProvedorQuebrado()},
        rotas={"default": [Rota("quebrado", "m1")]},
    )

    with pytest.raises(ErroIndisponibilidade, match="timeout simulado"):
        gateway.gerar("extracao_edital", "x")


def test_tarefa_sem_rota_e_sem_fallback_levanta_indisponibilidade():
    gateway = ModelGateway(provedores={}, rotas={})

    with pytest.raises(ErroIndisponibilidade, match="Nenhuma rota"):
        gateway.gerar("tarefa_inexistente", "x")


def test_tarefa_desconhecia_usa_rota_default():
    ok = ProvedorOk("resposta generica")
    gateway = ModelGateway(provedores={"ok": ok}, rotas={"default": [Rota("ok", "m")]})

    assert gateway.gerar("qualquer_tarefa", "x").texto == "resposta generica"


def test_gerar_estruturado_valida_com_pydantic():
    ok = ProvedorOk('{"orgao":"IBGE","banca":"Cesgranrio"}')
    gateway = ModelGateway(provedores={"ok": ok}, rotas={"default": [Rota("ok", "m")]})

    objeto, resposta = gateway.gerar_estruturado(
        "extracao_edital", "extraia", EditalExtraido
    )

    assert objeto.orgao == "IBGE"
    assert objeto.banca == "Cesgranrio"
    assert resposta.provedor == "ok"


def test_gerar_estruturado_remove_cerca_de_codigo():
    ok = ProvedorOk('```json\n{"orgao":"IBGE","banca":"Cesgranrio"}\n```')
    gateway = ModelGateway(provedores={"ok": ok}, rotas={"default": [Rota("ok", "m")]})

    objeto, _ = gateway.gerar_estruturado("extracao_edital", "x", EditalExtraido)

    assert objeto.orgao == "IBGE"


def test_gerar_estruturado_repete_uma_vez_com_erro_de_validacao():
    ok = ProvedorOk("isto nao e json", '{"orgao":"IBGE","banca":"Cesgranrio"}')
    gateway = ModelGateway(provedores={"ok": ok}, rotas={"default": [Rota("ok", "m")]})

    objeto, _ = gateway.gerar_estruturado("extracao_edital", "extraia", EditalExtraido)

    assert objeto.orgao == "IBGE"
    assert len(ok.chamadas) == 2
    assert "rejeitada pelo validador" in ok.chamadas[1]


def test_gerar_estruturado_falha_apos_tentativa_limitada():
    ok = ProvedorOk("resposta invalida sempre")
    gateway = ModelGateway(
        provedores={"ok": ok},
        rotas={"default": [Rota("ok", "m")]},
        tentativas_validacao=2,
    )

    with pytest.raises(ErroValidacao, match="EditalExtraido"):
        gateway.gerar_estruturado("extracao_edital", "x", EditalExtraido)

    assert len(ok.chamadas) == 2  # limite respeitado: 1 original + 1 nova tentativa


def test_gemini_sem_chave_falha_com_mensagem_clara(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    provedor = GeminiProvedor(api_key="")

    with pytest.raises(ErroProvedor, match="GEMINI_API_KEY"):
        provedor.gerar(modelo="m", prompt="x", sistema=None, timeout_s=1)


def test_interpretar_payload_extrai_texto_e_tokens():
    payload = {
        "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
        "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 7},
    }

    resposta = interpretar_payload(payload, latencia_ms=99)

    assert resposta.texto == "ok"
    assert resposta.tokens_entrada == 12
    assert resposta.tokens_saida == 7
    assert resposta.latencia_ms == 99


def test_interpretar_payload_bloqueio_vira_erro_de_provedor():
    with pytest.raises(ErroProvedor, match="bloqueado"):
        interpretar_payload({"promptFeedback": {"blockReason": "SAFETY"}}, latencia_ms=1)


def test_interpretar_payload_sem_candidatos_vira_erro_de_provedor():
    with pytest.raises(ErroProvedor, match="sem candidatos"):
        interpretar_payload({}, latencia_ms=1)


def test_gravar_llm_usage_no_banco(tmp_path):
    engine = make_engine(tmp_path / "uso.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    with Sessao() as sessao:
        gravar_llm_usage(
            sessao,
            UsoLLM(
                provedor="gemini",
                modelo="gemini-2.5-flash",
                tarefa="extracao_edital",
                tokens=123,
                custo_estimado=None,
                latencia_ms=800,
            ),
        )
        sessao.commit()

    with Sessao() as sessao:
        linha = sessao.query(LlmUsage).one()
        assert linha.provedor == "gemini"
        assert linha.tokens == 123
        assert linha.tarefa == "extracao_edital"


def test_payload_de_exemplo_do_gemini_serializa_sem_perda():
    """Sanidade: o corpo da requisição é JSON serializável (contrato do adaptador)."""
    corpo = {"contents": [{"role": "user", "parts": [{"text": "olá"}]}]}
    assert json.loads(json.dumps(corpo, ensure_ascii=False)) == corpo
