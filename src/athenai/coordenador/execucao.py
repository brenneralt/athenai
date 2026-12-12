"""Executor de ações do Coordenador (ADR-011 §3.4, §6) — etapas 2 e 4.

Etapa 2: nível 1 (executar e registrar). Etapa 4: **nível 2 com desfazer
condicional** — executar, notificar e oferecer desfazer, exigindo
snapshot da versão anterior e verificação de conflito: o desfazer só
restaura se o registro não sofreu alterações posteriores (§10.6);
alteração posterior nunca é sobrescrita por snapshot antigo (§3.4).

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
from athenai.coordenador import pausa as _pausa
from athenai.coordenador.models import CoordinatorProposal
from athenai.questions.models import SpacedRepetitionCard, StudyBlock

#: Allowlist fechada de ações nível 1 executáveis (ADR-011 §3.4 — exemplos
#: iniciais desta etapa: identificar revisões pendentes e alertar edital
#: novo; ambos apenas registram o alerta, sem tocar em domínio).
ACOES_NIVEL_1 = ("alertar_revisoes_vencidas", "alertar_edital_novo")

#: Allowlist fechada de ações nível 2 (alteração reversível + desfazer
#: condicional — §3.4). Ação fora dela nunca executa em nenhum nível.
ACOES_NIVEL_2 = ("reagendar_bloco_adiado",)


class ErroDesfazer(Exception):
    """Desfazer recusado ou inválido (mensagem segura para o usuário)."""


def _como_utc(dt):
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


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


# ------------------------------------------------- nível 2 + desfazer (etapa 4)


def _entrada_audit(proposta: CoordinatorProposal, acao_nivel: str) -> dict:
    return {
        "proposta_id": proposta.id,
        "tipo": proposta.tipo,
        "nivel": proposta.nivel,
        "dedup_key": proposta.dedup_key,
        "fingerprint": proposta.fingerprint,
        "evidencias": proposta.evidencias,
        "acao": (proposta.acao or {}).get("tipo"),
        "acao_nivel": acao_nivel,
    }


def executar_proposta_nivel_2(db: Session, proposta: CoordinatorProposal) -> dict:
    """Executa UMA proposta nível 2 com snapshot prévio (§3.4).

    Contrato (§10.6/§10.14): sucesso → ``aplicada`` com ``dados_desfazer``
    (estado/versão anteriores e posteriores); situação sumiu → ``obsoleta``;
    pausa ativa, allowlist ou erro → ``falhou`` honesto sem tocar no domínio.
    A pausa é respeitada antes de cada ação (§6) — no tick ela já barra
    tudo; aqui é defesa em profundidade para chamadas diretas.
    """
    entrada = _entrada_audit(proposta, "nivel_2")
    tipo_acao = (proposta.acao or {}).get("tipo")
    params = (proposta.acao or {}).get("params") or {}

    if _pausa.esta_pausado(db):
        registrar_auditoria(
            db, ator="sistema", acao="coordenador_executar_nivel_2",
            entrada=entrada, resultado={"ok": False, "estado": "pendente", "motivo": "coordenador pausado"},
            reversivel=True,
        )
        db.flush()
        return {"ok": False, "estado": "pendente", "detalhe": None, "erro": "coordenador pausado"}
    if proposta.nivel != "2" or proposta.estado != "pendente":
        return _falhar_nivel_2(db, proposta, entrada, f"nível/estado não executável: {proposta.nivel!r}/{proposta.estado!r}")
    if tipo_acao not in ACOES_NIVEL_2:
        return _falhar_nivel_2(db, proposta, entrada, f"ação fora da allowlist de nível 2: {tipo_acao!r}")

    try:
        bloco = db.get(StudyBlock, params.get("bloco_id"))
        if bloco is None or bloco.estado != "adiado":
            proposta.estado = "obsoleta"
            proposta.decidido_em = _agora()
            db.flush()
            registrar_auditoria(
                db, ator="sistema", acao="coordenador_executar_nivel_2", entrada=entrada,
                resultado={"ok": False, "estado": "obsoleta", "motivo": "bloco não está mais adiado"},
                reversivel=True,
            )
            db.flush()
            return {"ok": False, "estado": "obsoleta", "detalhe": None, "erro": None}

        snapshot = {
            "entidade": "study_block",
            "bloco_id": bloco.id,
            "estado_anterior": bloco.estado,
            "justificativa_anterior": bloco.justificativa,
            "atualizado_em_anterior": _como_utc(bloco.atualizado_em).isoformat() if bloco.atualizado_em else None,
        }
        bloco.estado = "pendente"
        db.flush()
        from athenai.contests.ciclo import _atualizar_ponteiro, plano_ativo

        plano = plano_ativo(db)
        if plano is not None:
            _atualizar_ponteiro(db, plano)
        db.flush()
        snapshot["estado_aplicado"] = bloco.estado
        snapshot["atualizado_em_apos"] = _como_utc(bloco.atualizado_em).isoformat() if bloco.atualizado_em else None

        proposta.dados_desfazer = snapshot
        proposta.estado = "aplicada"
        proposta.decidido_em = _agora()
        db.flush()
        registrar_auditoria(
            db, ator="sistema", acao="coordenador_executar_nivel_2", entrada=entrada,
            resultado={"ok": True, "estado": "aplicada", "snapshot": snapshot},
            reversivel=True,
        )
        db.flush()
        return {"ok": True, "estado": "aplicada", "detalhe": snapshot, "erro": None}
    except Exception as exc:  # noqa: BLE001 — falha honesta (§10.14)
        db.rollback()
        db.refresh(proposta)
        return _falhar_nivel_2(db, proposta, entrada, _sanificar_erro(exc))


def _falhar_nivel_2(db, proposta, entrada, erro):
    proposta.estado = "falhou"
    proposta.decidido_em = _agora()
    db.flush()
    registrar_auditoria(
        db, ator="sistema", acao="coordenador_executar_nivel_2", entrada=entrada,
        resultado={"ok": False, "estado": "falhou", "erro": erro}, reversivel=True,
    )
    db.flush()
    return {"ok": False, "estado": "falhou", "detalhe": None, "erro": erro}


def executar_pendentes_nivel_2(db: Session, chaves_atuais: set[str] | None = None) -> ResultadoExecucao:
    """Executa as propostas pendentes nível 2 desta rodada (pós-nível 1)."""
    pendentes = db.scalars(
        select(CoordinatorProposal).where(
            CoordinatorProposal.estado == "pendente",
            CoordinatorProposal.nivel == "2",
        )
    ).all()
    resultado = ResultadoExecucao(detalhes=[])
    for proposta in pendentes:
        if chaves_atuais is not None and proposta.dedup_key not in chaves_atuais:
            continue
        saida = executar_proposta_nivel_2(db, proposta)
        if saida["ok"]:
            resultado.executadas += 1
        elif saida["estado"] not in ("obsoleta", "pendente"):
            resultado.falhadas += 1
        resultado.detalhes.append({
            "proposta_id": proposta.id,
            "estado": saida["estado"],
            "erro": saida["erro"],
        })
    return resultado


def desfazer(db: Session, proposta_id: int, *, por: str = "usuario") -> dict:
    """Desfaz proposta nível 2 aplicada — SOMENTE se nada mudou depois (§10.6).

    Verificação de conflito: o registro precisa estar exatamente como a
    execução o deixou (mesmo ``atualizado_em`` do snapshot e mesmo estado
    aplicado). Qualquer alteração posterior (usuário, ciclo ou outro
    tick) recusa o desfazer — snapshot antigo nunca sobrescreve dado novo.
    """
    proposta = db.get(CoordinatorProposal, proposta_id)
    if proposta is None:
        raise ErroDesfazer(f"proposta #{proposta_id} não encontrada")
    if proposta.nivel != "2":
        raise ErroDesfazer("desfazer vale apenas para propostas de nível 2")
    if proposta.estado != "aplicada":
        raise ErroDesfazer(f"proposta não está aplicada (estado '{proposta.estado}') — nada a desfazer")
    snap = proposta.dados_desfazer or {}
    if snap.get("entidade") != "study_block" or not snap.get("bloco_id"):
        raise ErroDesfazer("proposta aplicada sem snapshot de desfazer registrado")

    bloco = db.get(StudyBlock, snap["bloco_id"])
    if bloco is None:
        raise ErroDesfazer("bloco do snapshot não existe mais")
    atual_iso = _como_utc(bloco.atualizado_em).isoformat() if bloco.atualizado_em else None
    if bloco.estado != snap.get("estado_aplicado") or atual_iso != snap.get("atualizado_em_apos"):
        raise ErroDesfazer(
            "o bloco mudou depois da execução automática — desfazer recusado "
            "para não sobrescrever alterações posteriores (§10.6)"
        )

    bloco.estado = snap["estado_anterior"]
    bloco.justificativa = snap.get("justificativa_anterior")
    db.flush()
    from athenai.contests.ciclo import _atualizar_ponteiro, plano_ativo

    plano = plano_ativo(db)
    if plano is not None:
        _atualizar_ponteiro(db, plano)
    db.flush()

    proposta.estado = "desfeita"
    proposta.decidido_em = _agora()
    db.flush()
    registrar_auditoria(
        db, ator=por, acao="coordenador_desfazer",
        entrada=_entrada_audit(proposta, "nivel_2"),
        resultado={"ok": True, "estado": "desfeita", "snapshot": snap},
        reversivel=False,
    )
    db.flush()
    return {
        "proposta_id": proposta.id,
        "estado": "desfeita",
        "bloco_id": bloco.id,
        "estado_restaurado": bloco.estado,
    }
