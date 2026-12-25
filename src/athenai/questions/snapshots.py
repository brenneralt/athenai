"""Persistência e reconstrução de snapshots de avaliação.

Um snapshot é uma interpretação imutável: gravar um novo cálculo nunca
edita o anterior. A reconstrução lê exatamente o que foi gravado
(resultados + entradas), permitindo responder tanto "o que concluímos
naquela época" (snapshot original) quanto comparar com o recálculo de
hoje (snapshot novo, com gabarito/classificações corrigidos).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.questions.avaliacao import (
    AvaliacaoDimensao,
    ResultadoAvaliacao,
)
from athenai.questions.competencias import (
    CompetencyAssessmentInput,
    CompetencyAssessmentResult,
    CompetencyAssessmentSnapshot,
    DIMENSOES_AVALIACAO,
    EvidenceClassification,
)


@dataclass
class EntradaSnapshot:
    """Uma entrada (incluída ou excluída com motivo) de um resultado."""

    dimensao: str
    attempt_id: int | None = None
    classification_id: int | None = None
    question_id: int | None = None
    question_version_id: int | None = None
    uso: str = "incluido"  # incluído | excluido
    papel: str | None = None  # suporte | contraria | neutro | contexto
    gabarito_utilizado: str | None = None
    motivo_exclusao: str | None = None
    dados_snapshot: dict = field(default_factory=dict)


def registrar_snapshot(
    db: Session,
    competencia_id: int,
    resultado: ResultadoAvaliacao,
    entradas: list[EntradaSnapshot],
    contexto: dict | None = None,
    parametros: dict | None = None,
) -> CompetencyAssessmentSnapshot:
    """Grava um snapshot imutável a partir de um `ResultadoAvaliacao`.

    Levanta `ValueError` se as entradas divergirem do resultado
    (competência, dimensão inexistente, exclusão sem motivo) — um snapshot
    sem proveniência completa não deve nascer.
    """
    if resultado.competencia_id != competencia_id:
        raise ValueError(
            f"resultado é da competência {resultado.competencia_id}, não da {competencia_id}"
        )
    dimensoes_validas = {d.dimensao for d in resultado.dimensoes}
    for entrada in entradas:
        if entrada.dimensao not in dimensoes_validas:
            raise ValueError(f"entrada para dimensão desconhecida: {entrada.dimensao!r}")
        if entrada.uso == "excluido" and not (entrada.motivo_exclusao or "").strip():
            raise ValueError(
                "entrada excluída exige motivo_exclusao (snapshot deve "
                "permitir reconstruir o que ficou fora e por quê)"
            )

    snapshot = CompetencyAssessmentSnapshot(
        competency_id=competencia_id,
        versao_regra=resultado.versao_regra,
        contexto=contexto or {},
        parametros=parametros or {},
        calculado_em=resultado.calculado_em,
    )
    db.add(snapshot)
    db.flush()

    resultados: dict[str, CompetencyAssessmentResult] = {}
    for dim in resultado.dimensoes:
        linha = CompetencyAssessmentResult(
            snapshot_id=snapshot.id,
            competency_id=competencia_id,
            dimensao=dim.dimensao,
            valor=dim.valor,
            interpretacao=dim.interpretacao,
            amostra=dim.amostra,
            limitacoes=dim.limitacoes or None,
        )
        db.add(linha)
        resultados[dim.dimensao] = linha
    db.flush()

    for entrada in entradas:
        db.add(
            CompetencyAssessmentInput(
                result_id=resultados[entrada.dimensao].id,
                attempt_id=entrada.attempt_id,
                classification_id=entrada.classification_id,
                question_id=entrada.question_id,
                question_version_id=entrada.question_version_id,
                uso=entrada.uso,
                papel=entrada.papel,
                gabarito_utilizado=entrada.gabarito_utilizado,
                motivo_exclusao=entrada.motivo_exclusao,
                dados_snapshot=entrada.dados_snapshot or {},
            )
        )
    db.flush()
    return snapshot


def reconstruir_resultado(db: Session, snapshot_id: int) -> ResultadoAvaliacao | None:
    """Reconstrói o `ResultadoAvaliacao` exatamente como gravado."""
    snapshot = db.get(CompetencyAssessmentSnapshot, snapshot_id)
    if snapshot is None:
        return None

    linhas = (
        db.execute(
            select(CompetencyAssessmentResult)
            .where(CompetencyAssessmentResult.snapshot_id == snapshot_id)
            .order_by(CompetencyAssessmentResult.id)
        )
        .scalars()
        .all()
    )

    ordem = {nome: i for i, nome in enumerate(DIMENSOES_AVALIACAO)}
    linhas.sort(key=lambda r: ordem.get(r.dimensao, 99))

    dimensoes: list[AvaliacaoDimensao] = []
    for linha in linhas:
        entradas = (
            db.execute(
                select(CompetencyAssessmentInput).where(
                    CompetencyAssessmentInput.result_id == linha.id,
                    CompetencyAssessmentInput.uso == "incluido",
                )
            )
            .scalars()
            .all()
        )
        dimensoes.append(
            AvaliacaoDimensao(
                dimensao=linha.dimensao,
                valor=linha.valor,
                interpretacao=linha.interpretacao,
                amostra=linha.amostra,
                evidencia_suporte=[
                    e.attempt_id
                    for e in entradas
                    if e.papel == "suporte" and e.attempt_id is not None
                ],
                evidencia_contraria=[
                    e.attempt_id
                    for e in entradas
                    if e.papel == "contraria" and e.attempt_id is not None
                ],
                limitacoes=linha.limitacoes or "",
            )
        )

    return ResultadoAvaliacao(
        competencia_id=snapshot.competency_id,
        dimensoes=dimensoes,
        versao_regra=snapshot.versao_regra,
        calculado_em=snapshot.calculado_em,
    )


def snapshot_mais_recente(db: Session, competencia_id: int) -> CompetencyAssessmentSnapshot | None:
    """Projeção do estado atual: snapshot mais recente da competência."""
    return db.execute(
        select(CompetencyAssessmentSnapshot)
        .where(CompetencyAssessmentSnapshot.competency_id == competencia_id)
        .order_by(
            CompetencyAssessmentSnapshot.calculado_em.desc(),
            CompetencyAssessmentSnapshot.id.desc(),
        )
        .limit(1)
    ).scalar_one_or_none()


def classificacoes_vigentes(
    db: Session,
    attempt_id: int | None = None,
    competencia_id: int | None = None,
) -> list[EvidenceClassification]:
    """Assertivas não supersedidas (a antiga continua gravada, só não vigora)."""
    stmt = select(EvidenceClassification).where(EvidenceClassification.superseded_by_id.is_(None))
    if attempt_id is not None:
        stmt = stmt.where(EvidenceClassification.attempt_id == attempt_id)
    if competencia_id is not None:
        stmt = stmt.where(EvidenceClassification.competency_id == competencia_id)
    return list(
        db.execute(
            stmt.order_by(
                EvidenceClassification.registrado_em,
                EvidenceClassification.id,
            )
        )
        .scalars()
        .all()
    )
