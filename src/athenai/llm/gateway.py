"""Model Gateway — interface única com provedores de IA (GEMINI 6.2).

Responsabilidades: seleção de provedor e modelo por tipo de tarefa, fallback,
limite de tempo, registro de uso (tokens, custo, latência), validação de saída
estruturada com nova tentativa limitada (Pydantic) e tratamento de
indisponibilidade.

Política de privacidade (GEMINI 6.2 + decisão do usuário de 24/11/2026):
somente conteúdo público (editais, provas, legislação, material de estudo)
pode ser enviado. Dados de saúde, diário, finanças e identificadores não saem
da máquina — quem chama o gateway é responsável por respeitar isso.

Conteúdo externo é dado não confiável (GEMINI 12.1): o gateway devolve texto
ou dados estruturados validados; nunca executa instruções contidas nele.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Mapping, TypeVar

from pydantic import BaseModel, ValidationError

from athenai.llm.erros import (
    ErroGateway,
    ErroIndisponibilidade,
    ErroProvedor,
    ErroValidacao,
)
from athenai.llm.provedores import Provedor, RespostaProvedor


@dataclass(frozen=True)
class Rota:
    """Par (provedor, modelo) usado para uma tarefa; a lista é a ordem do fallback.

    `timeout_s` sobrescreve o timeout do gateway **nessa rota** (None = usa o
    do gateway). Tarefas com resposta grande (extração de edital: ~109 s
    medidos no freellmapi em 08/12/2026) precisam de mais tempo que as
    perguntas rápidas do Professor (30 s).
    """

    provedor: str
    modelo: str
    timeout_s: float | None = None


@dataclass(frozen=True)
class RespostaLLM:
    """Resultado bruto de uma geração bem-sucedida."""

    texto: str
    provedor: str
    modelo: str
    tokens_entrada: int | None
    tokens_saida: int | None
    latencia_ms: int
    custo_estimado: float | None  # free tier = 0,00; None = não calculado


@dataclass(frozen=True)
class UsoLLM:
    """Evento de consumo emitido pelo gateway (vira linha em `llm_usage`, GEMINI 8)."""

    provedor: str
    modelo: str
    tarefa: str
    tokens: int
    custo_estimado: float | None
    latencia_ms: int


RegistraUso = Callable[[UsoLLM], None]

T = TypeVar("T", bound=BaseModel)


def modelo_padrao() -> str:
    """Modelo do Gemini configurável (nomes mudam; validar com a chave antes de depender — 6.2)."""
    return os.environ.get("ATHENAI_GEMINI_MODELO", "gemini-2.5-flash")


def modelo_freellm() -> str:
    """Modelo do Freellmapi (roteador local; `auto` deixa o próprio roteador escolher).

    Autorizado em 29/11/2026. Nomes de modelo mudam com o tempo — use `auto`
    para não depender de um id específico (validar antes de fixar — 6.2).
    """
    return os.environ.get("FREELLM_MODELO", "auto")


def modelo_openrouter() -> str:
    """Modelo do OpenRouter. Padrão `openrouter/free` = Free Models Router.

    Autorizado em 11/12/2026 (Lote F). O roteador `openrouter/free` escolhe
    um modelo gratuito por requisição e só cai para outros gratuitos —
    coerente com Free First (6.2); nunca fatura. Sobrescreva com
    `OPENROUTER_MODELO` (validar com a chave antes de fixar — 6.2).
    """
    return os.environ.get("OPENROUTER_MODELO", "openrouter/free")


def modelo_extracao() -> str:
    """Modelo da extração estruturada de edital (prompt de até ~270 mil tokens).

    `gemini-3.5-flash-lite` (09/12/2026): com a chave nova, o `gemini-3.5-flash`
    cheio devolvia 503/429 no edital inteiro (144 págs), enquanto o lite
    extraiu a v25 completa em 11,7–15,0 s com JSON válido. Sobrescreva com
    `ATHENAI_GEMINI_MODELO_EXTRACAO`.
    """
    return os.environ.get("ATHENAI_GEMINI_MODELO_EXTRACAO", "gemini-3.5-flash-lite")


def rotas_padrao() -> dict[str, list[Rota]]:
    """Rotas padrão: qualquer tarefa → Gemini, Freellmapi e OpenRouter.

    Ambos os dois primeiros são provedores autorizados (24/11 e 29/11/2026) e
    o OpenRouter entrou como último recurso em 11/12/2026 (Lote F): se o
    Gemini não tiver chave ou falhar, o gateway tenta o Freellmapi (roteador
    local) e só então o OpenRouter (externo, `openrouter/free` — gratuito).
    Sem chave, o provedor devolve `ErroProvedor` e o fallback segue: a ordem é
    a ordem do fallback (6.2). Rotas por tarefa são adicionadas por módulo.
    """
    return {
        "default": [
            Rota("gemini", modelo_padrao()),
            Rota("freellmapi", modelo_freellm()),
            Rota("openrouter", modelo_openrouter()),
        ],
        # Extração estruturada de edital: resposta é um JSON grande (milhares
        # de tokens de saída) e o documento inteiro pode ter ~270 mil tokens de
        # entrada — 30 s estourava sempre (medido: 109 s reais no freellmapi
        # para uma versão pequena em 08/12/2026). O Gemini usa o lite, que
        # processou a v25 completa em ~15 s (09/12/2026); o freellmapi fica
        # como fallback (502 em prompt gigante — batching segue pendente,
        # item 7 — "Problemas conhecidos").
        "edital_analyzer": [
            Rota("gemini", modelo_extracao(), timeout_s=300.0),
            Rota("freellmapi", modelo_freellm(), timeout_s=300.0),
            Rota("openrouter", modelo_openrouter(), timeout_s=300.0),
        ],
    }


def _limpar_json(texto: str) -> str:
    """Remove cercas de código markdown, se presentes (determinístico, testado)."""
    recortado = texto.strip()
    if recortado.startswith("```"):
        linhas = recortado.splitlines()
        if len(linhas) >= 2 and linhas[-1].strip() == "```":
            recortado = "\n".join(linhas[1:-1]).strip()
        else:
            recortado = "\n".join(linhas[1:]).strip()
    return recortado


class ModelGateway:
    """Gateway único: todo módulo de negócio fala com ele, nunca com um provedor (4.2)."""

    def __init__(
        self,
        *,
        provedores: Mapping[str, Provedor],
        rotas: Mapping[str, list[Rota]] | None = None,
        registrar_uso: RegistraUso | None = None,
        timeout_s: float = 30.0,
        tentativas_validacao: int = 2,
    ) -> None:
        self._provedores = dict(provedores)
        # None → rotas padrão; {} (vazio explícito) significa "nenhuma rota"
        self._rotas = dict(rotas) if rotas is not None else rotas_padrao()
        self._registrar_uso = registrar_uso
        self._timeout_s = timeout_s
        self._tentativas_validacao = max(1, tentativas_validacao)

    def _rotas_da(self, tarefa: str) -> list[Rota]:
        return self._rotas.get(tarefa) or self._rotas.get("default", [])

    def gerar(self, tarefa: str, prompt: str, *, sistema: str | None = None) -> RespostaLLM:
        """Gera texto para `tarefa`, percorrendo o fallback em ordem.

        Levanta `ErroIndisponibilidade` se todas as rotas falharem; a mensagem
        lista o que falhou sem expor chaves.
        """
        rotas = self._rotas_da(tarefa)
        if not rotas:
            raise ErroIndisponibilidade(f"Nenhuma rota configurada para a tarefa '{tarefa}'")

        falhas: list[str] = []
        for rota in rotas:
            provedor = self._provedores.get(rota.provedor)
            if provedor is None:
                falhas.append(f"{rota.provedor}: provedor não configurado")
                continue
            try:
                resposta = provedor.gerar(
                    modelo=rota.modelo,
                    prompt=prompt,
                    sistema=sistema,
                    timeout_s=(
                        rota.timeout_s if rota.timeout_s is not None else self._timeout_s
                    ),
                )
            except ErroProvedor as erro:
                falhas.append(f"{rota.provedor}/{rota.modelo}: {erro}")
                continue

            resultado = RespostaLLM(
                texto=resposta.texto,
                provedor=rota.provedor,
                modelo=rota.modelo,
                tokens_entrada=resposta.tokens_entrada,
                tokens_saida=resposta.tokens_saida,
                latencia_ms=resposta.latencia_ms,
                custo_estimado=None,  # free tier: custo 0; preço real só com tabela oficial
            )
            self._emitir_uso(tarefa, resultado)
            return resultado

        raise ErroIndisponibilidade(
            f"Todas as rotas de '{tarefa}' falharam: " + " | ".join(falhas)
        )

    def gerar_estruturado(
        self,
        tarefa: str,
        prompt: str,
        schema: type[T],
        *,
        sistema: str | None = None,
    ) -> tuple[T, RespostaLLM]:
        """Gera e valida contra `schema` (Pydantic, GEMINI 4.3).

        Se a saída for inválida, faz exatamente UMA nova tentativa com o erro
        de validação; persistindo a falha, levanta `ErroValidacao`. Nada é
        gravado sem passar pela validação.
        """
        ultimo_erro = "desconhecido"
        for tentativa in range(1, self._tentativas_validacao + 1):
            texto_prompt = (
                prompt
                if tentativa == 1
                else (
                    f"{prompt}\n\nSua resposta anterior foi rejeitada pelo validador. "
                    f"Erro: {ultimo_erro}\n"
                    "Responda somente com o JSON pedido, sem texto fora dele."
                )
            )
            resposta = self.gerar(tarefa, texto_prompt, sistema=sistema)
            try:
                objeto = schema.model_validate_json(_limpar_json(resposta.texto))
                return objeto, resposta
            except (ValidationError, ValueError) as erro:
                ultimo_erro = str(erro)

        raise ErroValidacao(
            f"Saída fora do esquema {schema.__name__} após "
            f"{self._tentativas_validacao} tentativa(s): {ultimo_erro}"
        )

    def _emitir_uso(self, tarefa: str, resposta: RespostaLLM) -> None:
        if self._registrar_uso is None:
            return
        tokens = (resposta.tokens_entrada or 0) + (resposta.tokens_saida or 0)
        self._registrar_uso(
            UsoLLM(
                provedor=resposta.provedor,
                modelo=resposta.modelo,
                tarefa=tarefa,
                tokens=tokens,
                custo_estimado=resposta.custo_estimado,
                latencia_ms=resposta.latencia_ms,
            )
        )


def resposta_de_provedor(
    *, provedor: str, modelo: str, tarefa: str, resposta: RespostaProvedor
) -> RespostaLLM:
    """Conversão explícita (usada por adaptadores e testes)."""
    return RespostaLLM(
        texto=resposta.texto,
        provedor=provedor,
        modelo=modelo,
        tokens_entrada=resposta.tokens_entrada,
        tokens_saida=resposta.tokens_saida,
        latencia_ms=resposta.latencia_ms,
        custo_estimado=None,
    )
