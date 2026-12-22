"""Avaliação multidimensional de competências — calcula dimensões separadas.

Cada dimensão é calculada INDEPENDENTEMENTE. Nenhuma soma, média ou
nota única. O resultado é uma lista de `AvaliacaoDimensao` com valor,
interpretação, amostra, evidências e limitações.

Dimensões:
- `desempenho`: taxa de acertos em tentativas independentes.
- `retencao`: delegado ao interpretador de retenção (retencao.py).
- `transferencia`: questões distintas acertadas (T0 não conta).
- `compreensao`: requer evidência de explicação/justificação —
  sem isso, retorna `nao_avaliada`.
- `processo`: padrões de erro e assistência observados.
- `contexto`: jornadas onde a competência foi demonstrada.

Regras em código, não em prompts (GEMINI 4.3). Tudo é determinístico
e testado. O modelo de linguagem não calcula estas métricas.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from athenai.questions.retencao import (
    ResultadoRetencao,
    TentativaRetencao,
    calcular_retencao,
)

# --- Limites operacionais (hipóteses iniciais, a calibrar) ---
MIN_TENTATIVAS_INDEPENDENTES = 3
MIN_QUESTOES_DISTINTAS_TRANSFERENCIA = 2


@dataclass
class TentativaAvaliacao:
    """Dados de uma tentativa para avaliação multidimensional."""

    id: int
    question_id: int
    data: datetime
    acerto: bool | None  # None = pulou/não avaliado
    nivel_assistencia: str
    tempo_segundos: int | None = None
    confianca_declarada: int | None = None
    # Tipo de transferência (T0=repetida, T1=mesmo tipo, T2=contexto
    # diferente, T3=combinação). None = não classificada.
    tipo_transferencia: int | None = None
    # Se houve instrução intermediária relevante.
    instrucao_intermediaria: bool = False
    # Se a questão é uma repetição de questão anterior.
    repetida: bool = False


@dataclass
class EvidenciaCompreensao:
    """Evidência de compreensão conceitual (se disponível)."""

    attempt_id: int
    # Tipo de evidência: "explicacao_raciocinio", "identificacao_erro",
    # "aplicacao_pratica", "autoavaliacao".
    tipo: str
    # Se a evidência foi validada (contém elementos conceituais corretos).
    validada: bool = False
    # Justificativa/observação preservada.
    justificativa: str = ""


@dataclass
class AvaliacaoDimensao:
    """Resultado da avaliação de UMA dimensão."""

    dimensao: str
    valor: float | None  # 0.0–1.0 ou None se não calculável
    interpretacao: str  # Interpretacao
    amostra: int
    evidencia_suporte: list[int] = field(default_factory=list)
    evidencia_contraria: list[int] = field(default_factory=list)
    limitacoes: str = ""


@dataclass
class ResultadoAvaliacao:
    """Todas as dimensões avaliadas separadamente."""

    competencia_id: int
    dimensoes: list[AvaliacaoDimensao] = field(default_factory=list)
    versao_regra: str = "v1"
    calculado_em: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def obter_dimensao(self, dimensao: str) -> AvaliacaoDimensao | None:
        """Retorna a avaliação de uma dimensão específica."""
        for d in self.dimensoes:
            if d.dimensao == dimensao:
                return d
        return None


def _eh_independente(nivel_assistencia: str) -> bool:
    """Se a tentativa é independente (sem ajuda relevante)."""
    return nivel_assistencia in ("independente", "avaliacao")


def avaliar_desempenho(
    tentativas: list[TentativaAvaliacao],
) -> AvaliacaoDimensao:
    """Taxa de acertos em tentativas independentes.

    Conta apenas tentativas com `nivel_assistencia` em
    ("independente", "avaliacao") e `acerto` não None.

    Se < MIN_TENTATIVAS_INDEPENDENTES → `nao_avaliada` com valor None.
    """
    independentes: list[TentativaAvaliacao] = []
    questoes_vistas: set[int] = set()
    for t in tentativas:
        if not _eh_independente(t.nivel_assistencia) or t.acerto is None:
            continue
        if t.repetida or t.question_id in questoes_vistas:
            continue  # mesma questão repetida não infla a taxa
        questoes_vistas.add(t.question_id)
        independentes.append(t)
    amostra = len(independentes)

    if amostra < MIN_TENTATIVAS_INDEPENDENTES:
        return AvaliacaoDimensao(
            dimensao="desempenho",
            valor=None,
            interpretacao="nao_avaliada",
            amostra=amostra,
            evidencia_suporte=[t.id for t in independentes if t.acerto],
            evidencia_contraria=[t.id for t in independentes if not t.acerto],
            limitacoes=(
                f"apenas {amostra} tentativa(s) independente(s) — "
                f"mínimo {MIN_TENTATIVAS_INDEPENDENTES} para estimar"
            ),
        )

    acertos = sum(1 for t in independentes if t.acerto)
    taxa = round(acertos / amostra, 3)

    # Interpretação simples (v1) — calibrar empiricamente depois.
    if taxa >= 0.8:
        interpretacao = "evidencia_consistente"
    elif taxa >= 0.5:
        interpretacao = "evidencia_limitada"
    else:
        interpretacao = "dificuldade_recorrente"

    return AvaliacaoDimensao(
        dimensao="desempenho",
        valor=taxa,
        interpretacao=interpretacao,
        amostra=amostra,
        evidencia_suporte=[t.id for t in independentes if t.acerto],
        evidencia_contraria=[t.id for t in independentes if not t.acerto],
        limitacoes=(
            f"{acertos}/{amostra} acertos independentes"
            + ("" if amostra >= 10 else " — amostra pequena")
        ),
    )


def avaliar_retencao(
    competencia_id: int,
    tentativas: list[TentativaAvaliacao],
) -> AvaliacaoDimensao:
    """Delega ao interpretador de retenção (retencao.py)."""
    tentativas_ret: list[TentativaRetencao] = [
        TentativaRetencao(
            id=t.id,
            data=t.data,
            acerto=t.acerto,
            nivel_assistencia=t.nivel_assistencia,
            instrucao_intermediaria=t.instrucao_intermediaria,
        )
        for t in tentativas
    ]

    resultado: ResultadoRetencao = calcular_retencao(competencia_id, tentativas_ret)

    if resultado.taxa_recuperacao is None:
        return AvaliacaoDimensao(
            dimensao="retencao",
            valor=None,
            interpretacao="nao_avaliada",
            amostra=resultado.pares_elegiveis,
            limitacoes=resultado.limitacoes or "sem pares elegíveis",
        )

    taxa = resultado.taxa_recuperacao
    if taxa >= 0.8:
        interpretacao = "evidencia_consistente"
    elif taxa >= 0.5:
        interpretacao = "evidencia_limitada"
    else:
        interpretacao = "dificuldade_recorrente"

    return AvaliacaoDimensao(
        dimensao="retencao",
        valor=taxa,
        interpretacao=interpretacao,
        amostra=resultado.pares_elegiveis,
        evidencia_suporte=[
            p.attempt_posterior_id for p in resultado.pares if p.tipo == "recuperacao_demonstrada"
        ],
        evidencia_contraria=[
            p.attempt_posterior_id for p in resultado.pares if p.tipo == "falha_recuperacao"
        ],
        limitacoes=resultado.limitacoes,
    )


def avaliar_transferencia(
    tentativas: list[TentativaAvaliacao],
) -> AvaliacaoDimensao:
    """Classificação T0–T3 de transferência.

    T0 (repetida) NÃO contribui — previne inflação.
    T1 (mesmo tipo, diferente) → peso leve.
    T2 (contexto diferente) → peso médio.
    T3 (combinação de conceitos) → peso forte.

    A fórmula de pesos NÃO é aprovada — registra apenas a contagem
    por tipo com amostra visível. Pesos serão calibrados depois.
    """
    # Relevantes: independentes, NÃO repetidas, com tipo válido 1–3,
    # uma por questão distinta. Assistida não demonstra transferência;
    # tipo fora de 1–3 é ignorado E declarado (nunca entra em nenhum
    # denominador/numerador).
    relevantes: list[TentativaAvaliacao] = []
    questoes_vistas: set[int] = set()
    invalidas = 0
    for t in tentativas:
        if t.repetida or t.acerto is None or not _eh_independente(t.nivel_assistencia):
            continue
        if t.tipo_transferencia is None:
            continue
        if t.tipo_transferencia not in (1, 2, 3):
            invalidas += 1
            continue
        if t.question_id in questoes_vistas:
            continue
        questoes_vistas.add(t.question_id)
        relevantes.append(t)

    if not relevantes:
        # Verifica se há tentativas independentes sem classificação.
        independentes_sem_tipo = [
            t
            for t in tentativas
            if _eh_independente(t.nivel_assistencia)
            and t.acerto
            and t.tipo_transferencia is None
            and not t.repetida
        ]
        limitacao = "nenhuma tentativa classificada como transferência"
        if independentes_sem_tipo:
            limitacao += (
                f" ({len(independentes_sem_tipo)} tentativa(s) "
                "independente(s) sem classificação T0–T3)"
            )
        return AvaliacaoDimensao(
            dimensao="transferencia",
            valor=None,
            interpretacao="nao_avaliada",
            amostra=0,
            limitacoes=limitacao,
        )

    # Contagem por tipo: tentativas E acertos (denominador = TODAS as
    # relevantes, inclusive erros — nunca só os acertos).
    tentativas_por_tipo = {1: 0, 2: 0, 3: 0}
    acertos_por_tipo = {1: 0, 2: 0, 3: 0}
    for t in relevantes:
        assert t.tipo_transferencia in tentativas_por_tipo
        tentativas_por_tipo[t.tipo_transferencia] += 1
        if t.acerto:
            acertos_por_tipo[t.tipo_transferencia] += 1

    total_relevante = len(relevantes)
    acertos_t = sum(acertos_por_tipo.values())

    if total_relevante == 0:
        return AvaliacaoDimensao(
            dimensao="transferencia",
            valor=None,
            interpretacao="nao_avaliada",
            amostra=0,
            limitacoes="nenhuma tentativa relevante classificada",
        )

    taxa = round(acertos_t / total_relevante, 3)

    # Interpretação baseada na diversidade de tipos ACERTADOS.
    tipos_alcancados = sum(1 for v in acertos_por_tipo.values() if v > 0)
    if tipos_alcancados >= 3:
        interpretacao = "evidencia_consistente"
    elif tipos_alcancados >= 2:
        interpretacao = "evidencia_limitada"
    elif acertos_t > 0:
        interpretacao = "evidencia_limitada"
    else:
        interpretacao = "dificuldade_recorrente"

    limitacoes = (
        f"tentativas T1={tentativas_por_tipo[1]}, T2={tentativas_por_tipo[2]}, "
        f"T3={tentativas_por_tipo[3]}; acertos T1={acertos_por_tipo[1]}, "
        f"T2={acertos_por_tipo[2]}, T3={acertos_por_tipo[3]} "
        "— pesos não calibrados, apenas contagem"
    )
    if invalidas:
        limitacoes += f"; {invalidas} com tipo inválido ignorada(s)"
    if total_relevante < MIN_QUESTOES_DISTINTAS_TRANSFERENCIA:
        limitacoes += (
            f" — amostra pequena ({total_relevante} < {MIN_QUESTOES_DISTINTAS_TRANSFERENCIA})"
        )

    return AvaliacaoDimensao(
        dimensao="transferencia",
        valor=taxa,
        interpretacao=interpretacao,
        amostra=total_relevante,
        evidencia_suporte=[t.id for t in relevantes if t.acerto],
        evidencia_contraria=[t.id for t in relevantes if not t.acerto],
        limitacoes=limitacoes,
    )


def avaliar_compreensao(
    evidencias: list[EvidenciaCompreensao],
) -> AvaliacaoDimensao:
    """Compreensão conceitual — requer evidência de explicação.

    NÃO é calculada de acerto/errado. Requer evidência explícita:
    explicação do raciocínio, identificação de erro, aplicação prática
    ou auto-avaliação — com validação de que contém elementos
    conceituais corretos.

    Sem evidência → `nao_avaliada` com valor None.
    """
    if not evidencias:
        return AvaliacaoDimensao(
            dimensao="compreensao",
            valor=None,
            interpretacao="nao_avaliada",
            amostra=0,
            limitacoes=(
                "nenhuma evidência de compreensão coletada — "
                "requer explicação de raciocínio, identificação de "
                "erro ou aplicação prática validada"
            ),
        )

    validadas = [e for e in evidencias if e.validada]
    amostra = len(evidencias)

    if not validadas:
        return AvaliacaoDimensao(
            dimensao="compreensao",
            valor=None,
            interpretacao="evidencia_limitada",
            amostra=amostra,
            evidencia_suporte=[],
            evidencia_contraria=[e.attempt_id for e in evidencias],
            limitacoes=(
                f"{amostra} evidência(s) coletada(s) mas nenhuma "
                "validada — respostas podem ser decoradas"
            ),
        )

    # Fração de evidências validadas.
    taxa = round(len(validadas) / amostra, 3)

    if taxa >= 0.8:
        interpretacao = "evidencia_consistente"
    elif taxa >= 0.5:
        interpretacao = "evidencia_limitada"
    else:
        interpretacao = "dificuldade_recorrente"

    return AvaliacaoDimensao(
        dimensao="compreensao",
        valor=taxa,
        interpretacao=interpretacao,
        amostra=amostra,
        evidencia_suporte=[e.attempt_id for e in validadas],
        evidencia_contraria=[e.attempt_id for e in evidencias if not e.validada],
        limitacoes=(
            f"{len(validadas)}/{amostra} evidências validadas"
            + ("" if amostra >= 5 else " — amostra pequena")
        ),
    )


def avaliar_processo(
    tentativas: list[TentativaAvaliacao],
    causas_erro: dict[int, str] | None = None,
) -> AvaliacaoDimensao:
    """Processo: padrões de erro e dependência de assistência.

    Não é uma nota — é descrição do que aparece repetidamente.
    """
    if not tentativas:
        return AvaliacaoDimensao(
            dimensao="processo",
            valor=None,
            interpretacao="nao_avaliada",
            amostra=0,
            limitacoes="nenhuma tentativa registrada",
        )

    total = len(tentativas)
    assistidas = sum(1 for t in tentativas if not _eh_independente(t.nivel_assistencia))
    erros = sum(1 for t in tentativas if t.acerto is False)

    # Padrões de erro (se causas_erro fornecido).
    padroes: dict[str, int] = {}
    if causas_erro:
        for t in tentativas:
            if t.acerto is False and t.id in causas_erro:
                causa = causas_erro[t.id]
                padroes[causa] = padroes.get(causa, 0) + 1

    # Interpretação baseada em dependência de assistência.
    proporcao_assistida = assistidas / total if total > 0 else 0
    if proporcao_assistida >= 0.7:
        interpretacao = "dificuldade_recorrente"
    elif proporcao_assistida >= 0.4:
        interpretacao = "evidencia_limitada"
    else:
        interpretacao = "evidencia_consistente"

    limitacoes = f"{assistidas}/{total} tentativas assistidas, {erros}/{total} erros"
    if padroes:
        principais = sorted(padroes.items(), key=lambda x: -x[1])[:3]
        limitacoes += " | padrões: " + ", ".join(f"{k}({v})" for k, v in principais)
    if total < 5:
        limitacoes += " — amostra pequena"

    # Valor: proporção de tentativas independentes (inverso da dependência).
    valor = round(1.0 - proporcao_assistida, 3)

    return AvaliacaoDimensao(
        dimensao="processo",
        valor=valor,
        interpretacao=interpretacao,
        amostra=total,
        evidencia_suporte=[t.id for t in tentativas if _eh_independente(t.nivel_assistencia)],
        evidencia_contraria=[t.id for t in tentativas if not _eh_independente(t.nivel_assistencia)],
        limitacoes=limitacoes,
    )


def avaliar_contexto(
    jornadas_demonstradas: dict[int, int],
    total_jornadas: int,
) -> AvaliacaoDimensao:
    """Contexto: jornadas onde a competência foi demonstrada.

    `jornadas_demonstradas`: {journey_id: nº de evidências positivas}.
    `total_jornadas`: total de jornadas ativas do estudante.
    """
    if total_jornadas == 0:
        return AvaliacaoDimensao(
            dimensao="contexto",
            valor=None,
            interpretacao="nao_avaliada",
            amostra=0,
            limitacoes="nenhuma jornada ativa",
        )

    jornadas_com_evidencia = sum(1 for n in jornadas_demonstradas.values() if n > 0)
    valor = round(jornadas_com_evidencia / total_jornadas, 3)

    if jornadas_com_evidencia >= total_jornadas:
        interpretacao = "evidencia_consistente"
    elif jornadas_com_evidencia >= 1:
        interpretacao = "evidencia_limitada"
    else:
        interpretacao = "nao_avaliada"

    return AvaliacaoDimensao(
        dimensao="contexto",
        valor=valor,
        interpretacao=interpretacao,
        amostra=jornadas_com_evidencia,
        limitacoes=(f"demonstrada em {jornadas_com_evidencia}/{total_jornadas} jornada(s)"),
    )


def avaliar_competencia(
    competencia_id: int,
    tentativas: list[TentativaAvaliacao],
    evidencias_compreensao: list[EvidenciaCompreensao] | None = None,
    causas_erro: dict[int, str] | None = None,
    jornadas_demonstradas: dict[int, int] | None = None,
    total_jornadas: int = 0,
) -> ResultadoAvaliacao:
    """Avalia TODAS as dimensões de uma competência, separadamente.

    Retorna `ResultadoAvaliacao` com cada dimensão calculada
    independentemente. Nenhuma soma ou média entre dimensões.
    """
    resultado = ResultadoAvaliacao(competencia_id=competencia_id)

    # Ordena por data para consistência.
    ordenadas = sorted(tentativas, key=lambda t: t.data)

    resultado.dimensoes.append(avaliar_desempenho(ordenadas))
    resultado.dimensoes.append(avaliar_retencao(competencia_id, ordenadas))
    resultado.dimensoes.append(avaliar_transferencia(ordenadas))
    resultado.dimensoes.append(avaliar_compreensao(evidencias_compreensao or []))
    resultado.dimensoes.append(avaliar_processo(ordenadas, causas_erro))
    resultado.dimensoes.append(avaliar_contexto(jornadas_demonstradas or {}, total_jornadas))

    return resultado
