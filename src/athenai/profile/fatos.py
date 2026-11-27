"""Registro de fatos do usuário (GEMINI 8 e 9.3).

Funções determinísticas: gravam, substituem e consultam `profile_fact`.
Nenhuma função daqui commita — quem chama decide a transação.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.profile.models import ProfileFact


def registrar_fato(
    db: Session,
    *,
    chave: str,
    valor: object,
    origem: str = "declarado",
    confianca: float | None = None,
    pergunta_ou_fonte: str | None = None,
    data: datetime | None = None,
) -> ProfileFact:
    """Grava um fato como `ativo` e substitui os anteriores da mesma chave.

    A substituição preserva o histórico (estado "substituido") — o usuário
    pode ver, corrigir e contestar qualquer fato (GEMINI 9.3).
    """
    db.flush()  # autoflush está desligado (previsibilidade): garante que
    # fatos pendentes da mesma sessão sejam visíveis para a seleção abaixo
    anteriores = db.scalars(
        select(ProfileFact).where(
            ProfileFact.chave == chave, ProfileFact.estado == "ativo"
        )
    )
    for antigo in anteriores:
        antigo.estado = "substituido"

    fato = ProfileFact(
        chave=chave,
        valor=valor,
        origem=origem,
        confianca=confianca,
        data=data or datetime.now(timezone.utc),
        pergunta_ou_fonte=pergunta_ou_fonte,
        estado="ativo",
    )
    db.add(fato)
    return fato


def fato_ativo(db: Session, chave: str) -> ProfileFact | None:
    """Último fato ativo da chave, ou None (dado ausente → indeterminado)."""
    return db.scalars(
        select(ProfileFact)
        .where(ProfileFact.chave == chave, ProfileFact.estado == "ativo")
        .order_by(ProfileFact.id.desc())
    ).first()


def valor_fato(db: Session, chave: str) -> object | None:
    """Valor do fato ativo da chave, ou None."""
    fato = fato_ativo(db, chave)
    return fato.valor if fato else None
