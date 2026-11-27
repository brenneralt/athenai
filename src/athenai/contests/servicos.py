"""Serviços de oportunidades (GEMINI 9.1): cadastro manual, mudança de
situação com histórico, fontes e regras determinísticas.

Funções não commitam — quem chama decide a transação (como no resto).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from athenai.core.audit import registrar_auditoria
from athenai.contests.models import (
    FONTES_SERIAS,
    SITUACOES,
    TIPOS_FONTE,
    Opportunity,
    OpportunitySource,
    OpportunityUpdate,
)


class ErroOportunidade(Exception):
    """Entrada inválida ou transição proibida."""


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def cadastrar_oportunidade(
    db: Session,
    *,
    orgao: str,
    localidade: str | None,
    situacao: str,
    cargo: str | None = None,
    banca: str | None = None,
    datas: dict | None = None,
) -> Opportunity:
    """Cadastra uma oportunidade declarada pelo usuário (auditada)."""
    if situacao not in SITUACOES:
        raise ErroOportunidade(
            f"Situação inválida: {situacao!r} — use uma de {', '.join(SITUACOES)}"
        )
    if not orgao.strip():
        raise ErroOportunidade("Órgão é obrigatório")

    oportunidade = Opportunity(
        orgao=orgao.strip(),
        cargo=cargo,
        localidade=localidade,
        situacao=situacao,
        banca=banca,
        datas=datas,
    )
    db.add(oportunidade)
    db.flush()
    registrar_auditoria(
        db, ator="usuario", acao="oportunidade_cadastrada",
        entrada={"orgao": oportunidade.orgao, "situacao": situacao},
        reversivel=True,
    )
    return oportunidade


def listar_oportunidades(db: Session, *, apenas_serias: bool = True) -> list[Opportunity]:
    """Oportunidades ordenadas por órgão. Por padrão exclui as de fonte não séria.

    Regra da 9.1: rumor/previsão/especulação/não confirmado não é oportunidade.
    Oportunidade sem fonte nenhuma é declaração do usuário e conta como séria.
    """
    oportunidades = list(
        db.scalars(
            select(Opportunity)
            .options(joinedload(Opportunity.fontes))
            .order_by(Opportunity.orgao, Opportunity.id)
        )
        .unique()  # joinedload em coleção exige unique()
        .all()
    )
    if not apenas_serias:
        return oportunidades
    return [o for o in oportunidades if _e_seria(o)]


def _e_seria(oportunidade: Opportunity) -> bool:
    if not oportunidade.fontes:
        return True  # declaração direta do usuário
    return any(fonte.tipo in FONTES_SERIAS for fonte in oportunidade.fontes)


def mudar_situacao(
    db: Session,
    oportunidade: Opportunity,
    *,
    nova_situacao: str,
    descricao: str | None = None,
    reversivel: bool = True,
) -> OpportunityUpdate:
    """Avança a situação (apenas para frente) e registra no histórico.

    Histórico é imutável: nada é apagado — retificações entram como nova linha.
    """
    if nova_situacao not in SITUACOES:
        raise ErroOportunidade(
            f"Situação inválida: {nova_situacao!r} — use uma de {', '.join(SITUACOES)}"
        )
    atual = oportunidade.situacao
    if nova_situacao == atual:
        raise ErroOportunidade("Situação já é essa; nada mudou")
    if SITUACOES.index(nova_situacao) < SITUACOES.index(atual):
        raise ErroOportunidade(
            f"Transição para trás proibida: {atual} → {nova_situacao}"
        )

    atualizar = OpportunityUpdate(
        oportunidade_id=oportunidade.id,
        situacao_anterior=atual,
        situacao_nova=nova_situacao,
        descricao=descricao,
        data=_agora(),
    )
    oportunidade.situacao = nova_situacao
    db.add(atualizar)
    registrar_auditoria(
        db, ator="usuario", acao="oportunidade_situacao_alterada",
        entrada={"oportunidade_id": oportunidade.id, "de": atual, "para": nova_situacao},
        reversivel=reversivel,
    )
    return atualizar


def registrar_retificacao(
    db: Session,
    oportunidade: Opportunity,
    *,
    descricao: str,
) -> OpportunityUpdate:
    """Registra retificação sem trocar a situação (histórico da 9.1)."""
    linha = OpportunityUpdate(
        oportunidade_id=oportunidade.id,
        situacao_anterior=oportunidade.situacao,
        situacao_nova=oportunidade.situacao,
        descricao=descricao,
        data=_agora(),
    )
    db.add(linha)
    registrar_auditoria(
        db, ator="sistema", acao="oportunidade_retificada",
        entrada={"oportunidade_id": oportunidade.id, "descricao": descricao},
        reversivel=False,
    )
    return linha


def registrar_fonte(
    db: Session,
    oportunidade: Opportunity,
    *,
    url: str,
    tipo: str,
    confiabilidade: float | None = None,
) -> OpportunitySource:
    """Registra fonte com data de verificação (9.1: cada registro tem fonte)."""
    if tipo not in TIPOS_FONTE:
        raise ErroOportunidade(
            f"Tipo de fonte inválido: {tipo!r} — use uma de {', '.join(TIPOS_FONTE)}"
        )
    fonte = OpportunitySource(
        oportunidade_id=oportunidade.id,
        url=url,
        tipo=tipo,
        data_verificacao=_agora(),
        confiabilidade=confiabilidade,
    )
    db.add(fonte)
    registrar_auditoria(
        db, ator="usuario", acao="oportunidade_fonte_registrada",
        entrada={"oportunidade_id": oportunidade.id, "tipo": tipo, "url": url},
        reversivel=True,
    )
    return fonte


def buscar_por_orgao(db: Session, orgao: str) -> Opportunity | None:
    """Primeira oportunidade com o órgão exato (usado pelo monitor)."""
    return db.scalars(
        select(Opportunity).where(Opportunity.orgao == orgao).order_by(Opportunity.id)
    ).first()


def registrar_falha_coleta(
    db: Session, *, fonte: str, erro: str
) -> None:
    """Falha de coleta é registrada, nunca silenciada (9.1)."""
    registrar_auditoria(
        db, ator="sistema", acao="falha_coleta_monitor",
        entrada={"fonte": fonte, "erro": erro},
        reversivel=False,
    )
