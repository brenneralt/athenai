"""Pausa global do Coordenador (ADR-011 §3.2 item 2, §6 e §10.4) — etapa 2.

Serviço único consumido por tick, CLI e GUI (nenhuma regra duplicada):

- ``obter_config``: linha singleton (id=1), criada de forma preguiçosa;
- ``pausar`` / ``retomar``: mutações idempotentes, auditadas (ator=
  "usuario" — o produto nunca pausa sozinho);
- ``esta_pausado``: leitura barata usada pelo tick antes de agir.

A pausa é persistente (sobrevive a reinício), visível no painel de saúde
da caixa de entrada e respeitada antes de cada ação (§6). Ação já
iniciada termina normalmente — a pausa impede **novas** ações.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.core.audit import registrar_auditoria
from athenai.coordenador.models import CoordinatorConfig


def obter_config(db: Session) -> CoordinatorConfig:
    """Devolve a linha singleton, criando-a se ainda não existir."""
    config = db.get(CoordinatorConfig, 1)
    if config is None:
        config = CoordinatorConfig(id=1)
        db.add(config)
        db.flush()
    return config


def esta_pausado(db: Session) -> bool:
    """Pausa global ativa? (leitura — nunca cria nem altera nada)."""
    config = db.get(CoordinatorConfig, 1)
    return bool(config.pausada) if config is not None else False


def pausar(
    db: Session,
    *,
    motivo: str | None = None,
    por: str = "usuario",
) -> CoordinatorConfig:
    """Ativa a pausa global (idempotente) e audita a mutação."""
    config = obter_config(db)
    ja_pausada = bool(config.pausada)
    if not ja_pausada:
        config.pausada = True
        config.pausada_em = datetime.now(timezone.utc)
    config.pausada_por = por
    config.motivo = motivo
    db.flush()

    registrar_auditoria(
        db,
        ator=por,
        acao="coordenador_pausar",
        entrada={"motivo": motivo, "ja_pausada": ja_pausada},
        resultado={"pausada": True},
        reversivel=True,
    )
    db.flush()
    return config


def retomar(
    db: Session,
    *,
    por: str = "usuario",
) -> CoordinatorConfig:
    """Desativa a pausa global (idempotente) e audita a mutação."""
    config = obter_config(db)
    ja_ativa = bool(config.pausada)
    if ja_ativa:
        config.pausada = False
        config.pausada_em = None
        config.pausada_por = None
        config.motivo = None
    db.flush()

    registrar_auditoria(
        db,
        ator=por,
        acao="coordenador_retomar",
        entrada={"ja_pausada": ja_ativa},
        resultado={"pausada": False},
        reversivel=True,
    )
    db.flush()
    return config


def resumo_pausa(db: Session) -> dict:
    """Estado legível da pausa para o painel de saúde (caixa de entrada)."""
    config = db.get(CoordinatorConfig, 1)
    return {
        "pausada": bool(config.pausada) if config is not None else False,
        "pausada_em": (
            config.pausada_em.isoformat()
            if config is not None and config.pausada_em
            else None
        ),
        "pausada_por": config.pausada_por if config is not None else None,
        "motivo": config.motivo if config is not None else None,
    }
