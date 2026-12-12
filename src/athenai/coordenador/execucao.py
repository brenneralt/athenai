"""Executor de ações nível 1 do Coordenador (ADR-011 §3.4, §6) — etapa 2.

Política (§3.4): nível 1 é **executar e registrar**, desde que a ação seja
idempotente, não destrutiva e esteja dentro de limites previamente
definidos. A allowlist de ações executáveis é fechada: ação fora dela
nunca é executada (falha honesta, §10.14).

Revalidação antes de executar (§6):
- o tick só oferece ao executor propostas pendentes cuja situação ainda
  existe no retrato atual (chave de deduplicação presente); uma situação
  que sumiu virou ``obsoleta`` no detector — nunca é executada em
  silêncio (§10.8);
- o executor reforça a revalidação por ação (ex.: contar de novo os
  cartões vencidos); se a situação acabou entre o retrato e a execução,
  a proposta vira ``obsoleta`` e nada é aplicado.

Idempotência (§10.2): aplicar a mesma proposta duas vezes não duplica
efeito — as ações nível 1 desta etapa apenas confirmam o alerta (a
própria proposta ``aplicada`` na caixa + audit log é o registro) e a
janela de reaplicação (``JANELA_REAPLICACAO_HORAS``) impede recriação.

Falha (§10.14): falha de ação vira estado ``falhou`` com erro sanitizado
e auditoria; nunca aparece como sucesso; as demais propostas seguem.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.core.audit import registrar_auditoria
from athenai.coordenador.models import CoordinatorProposal
from athenai.questions.models import SpacedRepetitionCard

#: Allowlist fechada de ações nível 1 executáveis (ADR-011 §3.4 — exemplos
#: iniciais desta etapa: identificar revisões pendentes e alertar edital
#: novo; ambos apenas registram o alerta, sem tocar em domínio).
ACOES_NIVEL_1 = ("alertar_revisoes_vencidas", "alertar_edital_novo")


class ErroExecucao(Exception):
    """Falha de execução de proposta (mensagem segura para usuário)."""


@dataclass
class ResultadoExecucao:
    """Resumo honesto da rodada de execução (§10.14 — parcial auditado)."""

    executadas: int = 0
    falhadas: int = 0
    detalhes: list[dict] | None = None


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _sanificar_erro(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:300]


# --------------------------------------------------------- revalidações


def _revalidar_revisoes_vencidas(db: Session, params: dict) -> dict | None:
    """Conta os cartões vencidos agora; None = situação não existe mais."""
    hoje: date = datetime.now(timezone.utc).date()
    vencidos = db.scalars(
        select(SpacedRepetitionCard).where(
            SpacedRepetitionCard.proxima_revisao < hoje
        )
    ).all()
    if not vencidos:
        return None
    return {"cartoes": len(vencidos)}


def _revalidar_edital_novo(db: Session, params: dict) -> dict | None:
    """Confirma que a versão do edital ainda existe; None se sumiu."""
    from athenai.contests.models import NoticeVersion

    nv_id = params.get("notice_version_id")
    if nv_id is None:
        return None
    nv = db.get(NoticeVersion, nv_id)
    if nv is None:
        return None
    return {"notice_version_id": nv.id}


_REVALIDACOES = {
    "alertar_revisoes_vencidas": _revalidar_revisoes_vencidas,
    "alertar_edital_novo": _revalidar_edital_novo,
}


# ------------------------------------------------------------- executor


def executar_proposta(db: Session, proposta: CoordinatorProposal) -> dict:
    """Executa UMA proposta nível 1 e devolve o resultado honesto.

    Contrato de estado (§10.14):
    - sucesso → estado ``aplicada``, ``decidido_em`` preenchido, audit com
      evidências e fingerprint (§10.5);
    - situação não existe mais → estado ``obsoleta`` (nada é executado em
      silêncio, §10.8);
    - ação fora da allowlist ou erro interno → estado ``falhou`` com erro
      sanitizado e audit; a exceção NÃO se propaga para não abortar o
      restante da rodada.

    Returns:
        dict: ``{"ok": bool, "estado": str, "detalhe": dict|None,
        "erro": str|None}``
    """
    acao = proposta.acao or {}
    tipo_acao = acao.get("tipo")
    params = acao.get("params") or {}
    entrada_audit = {
        "proposta_id": proposta.id,
        "tipo": proposta.tipo,
        "nivel": proposta.nivel,
        "dedup_key": proposta.dedup_key,
        "fingerprint": proposta.fingerprint,
        "evidencias": proposta.evidencias,
        "acao": tipo_acao,
    }

    # 1. nível e estado: só pendente nível 1 é executável aqui
    if proposta.nivel != "1":
        return _falhar(
            db, proposta, entrada_audit,
            f"nível {proposta.nivel!r} não é executável nesta etapa",
        )
    if proposta.estado != "pendente":
        return _falhar(
            db, proposta, entrada_audit,
            f"estado {proposta.estado!r} não permite execução",
        )

    # 2. allowlist fechada (§3.4): ação não cadastrada nunca executa
    if tipo_acao not in ACOES_NIVEL_1:
        return _falhar(
            db, proposta, entrada_audit,
            f"ação fora da allowlist de nível 1: {tipo_acao!r}",
        )

    # 3. revalidação por ação (§6): a situação ainda existe?
    try:
        revalidar = _REVALIDACOES[tipo_acao]
        detalhe = revalidar(db, params)
    except Exception as exc:  # noqa: BLE001 — falha honesta, sem traceback
        return _falhar(db, proposta, entrada_audit, _sanificar_erro(exc))

    if detalhe is None:
        proposta.estado = "obsoleta"
        proposta.decidido_em = _agora()
        db.flush()
        registrar_auditoria(
            db,
            ator="sistema",
            acao="coordenador_executar_nivel_1",
            entrada=entrada_audit,
            resultado={"ok": False, "estado": "obsoleta",
                       "motivo": "situação não existe mais"},
            reversivel=True,
        )
        db.flush()
        return {"ok": False, "estado": "obsoleta", "detalhe": None, "erro": None}

    # 4. aplicação idempotente: o alerta é a própria proposta + audit
    proposta.estado = "aplicada"
    proposta.decidido_em = _agora()
    db.flush()
    registrar_auditoria(
        db,
        ator="sistema",
        acao="coordenador_executar_nivel_1",
        entrada=entrada_audit,
        resultado={"ok": True, "estado": "aplicada", "detalhe": detalhe},
        reversivel=bool(proposta.reversivel),
    )
    db.flush()
    return {"ok": True, "estado": "aplicada", "detalhe": detalhe, "erro": None}


def _falhar(
    db: Session, proposta: CoordinatorProposal, entrada: dict, erro: str
) -> dict:
    """Falha honesta (§10.14): estado ``falhou``, erro sanitizado, audit."""
    proposta.estado = "falhou"
    proposta.decidido_em = _agora()
    db.flush()
    registrar_auditoria(
        db,
        ator="sistema",
        acao="coordenador_executar_nivel_1",
        entrada=entrada,
        resultado={"ok": False, "estado": "falhou", "erro": erro},
        reversivel=True,
    )
    db.flush()
    return {"ok": False, "estado": "falhou", "detalhe": None, "erro": erro}


def executar_pendentes_nivel_1(
    db: Session, chaves_atuais: set[str] | None = None
) -> ResultadoExecucao:
    """Executa as propostas pendentes nível 1 desta rodada (§3.4).

    ``chaves_atuais``: chaves de deduplicação presentes no retrato que
    acabou de ser reavaliado — proposta cuja chave sumiu já foi marcada
    obsoleta pelo tick e não chega aqui (defesa em profundidade).
    """
    pendentes = db.scalars(
        select(CoordinatorProposal).where(
            CoordinatorProposal.estado == "pendente",
            CoordinatorProposal.nivel == "1",
        )
    ).all()

    resultado = ResultadoExecucao(detalhes=[])
    for proposta in pendentes:
        if chaves_atuais is not None and proposta.dedup_key not in chaves_atuais:
            continue
        saida = executar_proposta(db, proposta)
        if saida["ok"]:
            resultado.executadas += 1
        elif saida["estado"] != "obsoleta":
            # obsoleta não conta como falha nem como execução
            resultado.falhadas += 1
        resultado.detalhes.append({
            "proposta_id": proposta.id,
            "estado": saida["estado"],
            "erro": saida["erro"],
        })
    return resultado
