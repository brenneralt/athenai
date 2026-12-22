"""Interpretador de retenção — pares elegíveis com memória de demonstração.

Retenção NÃO é "acertou depois de 3 dias". Exige demonstração independente
anterior + nova tentativa independente bem-sucedida após intervalo mínimo.

Correções pós-auditoria:

- **Acerto assistido nunca é "falha de recuperação".** Tentativa posterior
  com assistência vira `tentativa_assistida` (registrada, inelegível) —
  não sucesso nem fracasso independente.
- **A demonstração anterior é a última demonstração independente**, não só
  o predecessor imediato: sucesso → falha → sucesso recupera em relação à
  demonstração original (a falha fica registrada como par próprio).
- **Item pulado não apaga a demonstração**: a referência volta à última
  tentativa avaliada/demonstrada, não ao `None`.
- **Instrução intermediária** é registrada como sequência temporal
  (precedência), nunca como causa: afeta apenas a descrição/limitações,
  jamais a elegibilidade — correlação temporal não é causalidade aqui.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

INTERVALO_MINIMO_RETENCAO_DIAS = 3

TipoParRetencao = Literal[
    "nova_oportunidade",
    "recuperacao_demonstrada",
    "falha_recuperacao",
    "reaprendizagem",
    "revisao_curta",
    "tentativa_assistida",
    "sem_avaliacao",
]


@dataclass
class ParRetencao:
    """Um par classificado: referência (demonstração ou predecessor) → posterior."""

    attempt_anterior_id: int
    attempt_posterior_id: int
    data_anterior: datetime
    data_posterior: datetime
    intervalo_dias: float
    tipo: TipoParRetencao
    instrucao_intermediaria: bool = False
    justificativa: str = ""


@dataclass
class ResultadoRetencao:
    """Resultado da análise de retenção para uma competência."""

    competencia_id: int
    pares: list[ParRetencao] = field(default_factory=list)

    taxa_recuperacao: float | None = None
    pares_elegiveis: int = 0
    falhas_recuperacao: int = 0
    revisoes_curtas: int = 0
    reaprendizagens: int = 0
    novas_oportunidades: int = 0
    tentativas_assistidas: int = 0
    pares_com_instrucao_intermediaria: int = 0
    total_pares: int = 0
    limitacoes: str = ""


@dataclass
class TentativaRetencao:
    """Dados mínimos de uma tentativa para o interpretador."""

    id: int
    data: datetime
    acerto: bool | None
    nivel_assistencia: str
    # Houve intervenção registrada entre a referência e esta tentativa.
    # É precedência temporal — NÃO uma alegação causal sobre o resultado.
    instrucao_intermediaria: bool = False


def _eh_independente(tentativa: TentativaRetencao) -> bool:
    return tentativa.nivel_assistencia in ("independente", "avaliacao")


def _delta_dias(a: datetime, b: datetime) -> float:
    if a.tzinfo is None:
        a = a.replace(tzinfo=timezone.utc)
    if b.tzinfo is None:
        b = b.replace(tzinfo=timezone.utc)
    return (b - a).total_seconds() / 86400.0


def _par(
    referencia: TentativaRetencao,
    posterior: TentativaRetencao,
    tipo: TipoParRetencao,
    justificativa: str,
) -> ParRetencao:
    return ParRetencao(
        attempt_anterior_id=referencia.id,
        attempt_posterior_id=posterior.id,
        data_anterior=referencia.data,
        data_posterior=posterior.data,
        intervalo_dias=_delta_dias(referencia.data, posterior.data),
        tipo=tipo,
        instrucao_intermediaria=posterior.instrucao_intermediaria,
        justificativa=justificativa,
    )


def classificar_par(
    anterior: TentativaRetencao,
    posterior: TentativaRetencao,
    intervalo_minimo_dias: float = INTERVALO_MINIMO_RETENCAO_DIAS,
) -> ParRetencao:
    """Classifica um par consecutivo (sem memória de demonstrações além dele).

    `calcular_retencao` usa a versão com memória; `classificar_par` é o
    caso simples de dois itens — inclusive aqui, posterior assistido NÃO é
    falha de recuperação.
    """
    delta = _delta_dias(anterior.data, posterior.data)

    if anterior.acerto is None or posterior.acerto is None:
        return _par(
            anterior,
            posterior,
            "sem_avaliacao",
            "tentativa não avaliada (pulou ou sem gabarito)",
        )

    if not _eh_independente(posterior):
        return _par(
            anterior,
            posterior,
            "tentativa_assistida",
            "tentativa posterior com assistência — registrada, "
            "não é sucesso nem falha independente",
        )

    if delta < intervalo_minimo_dias:
        return _par(
            anterior,
            posterior,
            "revisao_curta",
            f"intervalo {delta:.1f}d < mínimo {intervalo_minimo_dias}d — "
            "revisão de curto prazo, não retenção",
        )

    demonstracao_anterior = anterior.acerto and _eh_independente(anterior)

    if not demonstracao_anterior:
        if posterior.acerto:
            return _par(
                anterior,
                posterior,
                "reaprendizagem",
                "sem demonstração independente anterior — acerto aqui é "
                "aprendizagem/recuperação inicial, não retenção",
            )
        return _par(
            anterior,
            posterior,
            "nova_oportunidade",
            "sem demonstração independente anterior e erro agora — "
            "nova oportunidade de aprendizagem",
        )

    if posterior.acerto:  # posterior já sabido independente aqui
        return _par(
            anterior,
            posterior,
            "recuperacao_demonstrada",
            f"demonstração independente anterior + recuperação independente após {delta:.1f}d",
        )
    return _par(
        anterior,
        posterior,
        "falha_recuperacao",
        f"demonstração independente anterior mas erro independente "
        f"após {delta:.1f}d — evidência negativa de retenção",
    )


def _classificar_com_memoria(
    posterior: TentativaRetencao,
    *,
    anterior: TentativaRetencao,
    ultima_demonstracao: TentativaRetencao | None,
    ultima_avaliada: TentativaRetencao | None,
    intervalo_minimo_dias: float,
) -> ParRetencao:
    """Classifica `posterior` lembrando a última demonstração independente."""
    if posterior.acerto is None:
        return _par(
            anterior,
            posterior,
            "sem_avaliacao",
            "tentativa posterior não avaliada (pulou ou sem gabarito)",
        )

    if not _eh_independente(posterior):
        return _par(
            anterior,
            posterior,
            "tentativa_assistida",
            "tentativa posterior com assistência — registrada, "
            "não é sucesso nem falha independente",
        )

    # Há demonstração anterior: o intervalo que conta é o desde ELA,
    # mesmo com tentativas (assistidas/puladas/falhas) no meio.
    if ultima_demonstracao is not None:
        delta_demo = _delta_dias(ultima_demonstracao.data, posterior.data)
        if delta_demo < intervalo_minimo_dias:
            return _par(
                ultima_demonstracao,
                posterior,
                "revisao_curta",
                f"intervalo {delta_demo:.1f}d desde a demonstração "
                f"< mínimo {intervalo_minimo_dias}d — revisão curta",
            )
        if posterior.acerto:
            return _par(
                ultima_demonstracao,
                posterior,
                "recuperacao_demonstrada",
                f"demonstração independente anterior + recuperação "
                f"independente após {delta_demo:.1f}d",
            )
        return _par(
            ultima_demonstracao,
            posterior,
            "falha_recuperacao",
            f"demonstração independente anterior mas erro independente "
            f"após {delta_demo:.1f}d — evidência negativa de retenção",
        )

    # Sem demonstração ainda: referência é o predecessor imediato se
    # avaliado; senão a última avaliada (pulada não apaga a referência).
    referencia = anterior if anterior.acerto is not None else ultima_avaliada
    if referencia is None:
        return _par(
            anterior,
            posterior,
            "sem_avaliacao",
            "sem tentativa avaliada anterior para referenciar",
        )

    delta = _delta_dias(referencia.data, posterior.data)
    if delta < intervalo_minimo_dias:
        return _par(
            referencia,
            posterior,
            "revisao_curta",
            f"intervalo {delta:.1f}d < mínimo {intervalo_minimo_dias}d — revisão curta",
        )
    if posterior.acerto:
        return _par(
            referencia,
            posterior,
            "reaprendizagem",
            "sem demonstração independente anterior — acerto aqui é "
            "aprendizagem/recuperação inicial, não retenção",
        )
    return _par(
        referencia,
        posterior,
        "nova_oportunidade",
        "sem demonstração independente anterior e erro agora — nova oportunidade de aprendizagem",
    )


def calcular_retencao(
    competencia_id: int,
    tentativas: list[TentativaRetencao],
    intervalo_minimo_dias: float = INTERVALO_MINIMO_RETENCAO_DIAS,
) -> ResultadoRetencao:
    """Calcula retenção lembrando a última demonstração independente.

    Taxa só sobre pares elegíveis (recuperação + falha). Revisões curtas,
    reaprendizagens, novas oportunidades, assistidas e sem-avaliação ficam
    fora do denominador, mas registradas em `pares`. Sem elegíveis →
    `taxa_recuperacao is None` (não 0.0).
    """
    resultado = ResultadoRetencao(competencia_id=competencia_id)

    if len(tentativas) < 2:
        resultado.limitacoes = (
            f"apenas {len(tentativas)} tentativa(s) — mínimo 2 para analisar pares"
        )
        return resultado

    ordenadas = sorted(tentativas, key=lambda t: t.data)
    ultima_demonstracao: TentativaRetencao | None = None
    ultima_avaliada: TentativaRetencao | None = None
    anterior = ordenadas[0]

    if anterior.acerto and _eh_independente(anterior):
        ultima_demonstracao = anterior
    if anterior.acerto is not None:
        ultima_avaliada = anterior

    for posterior in ordenadas[1:]:
        par = _classificar_com_memoria(
            posterior,
            anterior=anterior,
            ultima_demonstracao=ultima_demonstracao,
            ultima_avaliada=ultima_avaliada,
            intervalo_minimo_dias=intervalo_minimo_dias,
        )
        resultado.pares.append(par)
        resultado.total_pares += 1
        if par.instrucao_intermediaria:
            resultado.pares_com_instrucao_intermediaria += 1

        if par.tipo == "recuperacao_demonstrada":
            resultado.pares_elegiveis += 1
        elif par.tipo == "falha_recuperacao":
            resultado.pares_elegiveis += 1
            resultado.falhas_recuperacao += 1
        elif par.tipo == "revisao_curta":
            resultado.revisoes_curtas += 1
        elif par.tipo == "reaprendizagem":
            resultado.reaprendizagens += 1
        elif par.tipo == "nova_oportunidade":
            resultado.novas_oportunidades += 1
        elif par.tipo == "tentativa_assistida":
            resultado.tentativas_assistidas += 1

        # A memória avança DEPOIS de classificar contra a demonstração.
        if posterior.acerto and _eh_independente(posterior):
            ultima_demonstracao = posterior
        if posterior.acerto is not None:
            ultima_avaliada = posterior
        anterior = posterior

    if resultado.pares_elegiveis > 0:
        sucessos = resultado.pares_elegiveis - resultado.falhas_recuperacao
        resultado.taxa_recuperacao = round(sucessos / resultado.pares_elegiveis, 3)
    else:
        resultado.limitacoes = (
            "nenhum par elegível para retenção — "
            f"{resultado.revisoes_curtas} revisão(ões) curta(s), "
            f"{resultado.reaprendizagens} reaprendizagem(ns), "
            f"{resultado.tentativas_assistidas} assistida(s). "
            "Intervalo insuficiente ou sem demonstração independente anterior."
        )

    avisos: list[str] = []
    if resultado.falhas_recuperacao > 0:
        avisos.append(
            f"{resultado.falhas_recuperacao} falha(s) de recuperação "
            "registrada(s) — retenção não é consistente."
        )
    if 0 < resultado.pares_elegiveis < 3:
        avisos.append(
            f"amostra pequena: apenas {resultado.pares_elegiveis} "
            "par(es) elegível(is) — generalização frágil."
        )
    if resultado.pares_com_instrucao_intermediaria > 0:
        avisos.append(
            f"{resultado.pares_com_instrucao_intermediaria} par(es) com "
            "instrução intermediária registrada — precedência temporal "
            "preservada; efeito causal não inferido."
        )
    if avisos:
        resultado.limitacoes = (
            resultado.limitacoes + " " + " ".join(avisos)
            if resultado.limitacoes
            else " ".join(avisos)
        )

    return resultado
