"""Auditoria: toda ação registrada (GEMINI 8, 12.2 e 16).

Função determinística e testada — sem prompts, sem inferências.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from athenai.core.models import Ator, AuditLog


def registrar_auditoria(
    session: Session,
    *,
    ator: Ator,
    acao: str,
    entrada: dict | None = None,
    resultado: dict | None = None,
    reversivel: bool,
    data: datetime | None = None,
) -> AuditLog:
    """Registra uma ação e devolve a linha gravada (a sessão não é dada como commitida).

    Parâmetros:
    - ator: quem agiu — "usuario", "sistema" ou "agente".
    - acao: identificador curto da ação (ex.: "exportar_nota_vault").
    - entrada/resultado: dados estruturados da ação (não incluir segredos).
    - reversivel: se a ação pode ser desfeita (GEMINI 12.2).
    - data: momento da ação; padrão = agora (UTC).
    """
    linha = AuditLog(
        ator=ator,
        acao=acao,
        entrada=entrada,
        resultado=resultado,
        reversivel=reversivel,
        data=data or datetime.now(timezone.utc),
    )
    session.add(linha)
    return linha
