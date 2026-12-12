"""Perguntas do Coordenador (ADR-011 §3.5) — etapa 3.

Três responsabilidades, um serviço só (CLI, GUI e tick leem daqui):

1. **Orçamento** (§3.5): no máximo ``PERGUNTAS_POR_DIA`` perguntas novas
   por dia, no máximo 1 pergunta aberta por tópico, expiração em
   ``PERGUNTA_EXPIRA_DIAS`` e supressão de 14 dias após ignorada/
   expirada/recusada — salvo mudança material das evidências
   (fingerprint diferente). O tick consulta ``contar_perguntas_hoje`` e
   ``deve_suprimir``
2. **Resposta** (``responder``): "não sei" vira ausência de conhecimento
   (sem fato, sem efeito) e "pular" adia sem equivaler a negativa
   (§10.9). Resposta substantiva segue o caminho de escrita **existente**:
   lacuna de perfil inicia/retoma a sessão no motor de entrevista;
   bloco adiado reagenda (volta à fila) ou mantém, por interpretação
   determinística por palavras-chave — texto ambíguo não resolve nada.
3. **Auditoria**: toda resposta é auditada (ator usuário), com o estado
   resultante e o efeito aplicado.

Nada aqui inventa fato: não responder, pular ou não ter tentativas não
prova desconhecimento nem domínio (§3.5, último parágrafo).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.core.audit import registrar_auditoria
from athenai.coordenador.models import (
    PERGUNTAS_POR_DIA,
    RESPOSTA_NAO_SEI,
    RESPOSTA_PULADA,
    RESPOSTA_SUBSTANTIVA,
    SUPRESSAO_PERGUNTA_DIAS,
    CoordinatorProposal,
)
from athenai.questions.models import StudyBlock


class ErroPergunta(Exception):
    """Resposta inválida ou pergunta já resolvida (mensagem segura)."""


def _como_utc(dt: datetime) -> datetime:
    """SQLite devolve naive: assume UTC (mesma convenção do restante)."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


# --------------------------------------------------------------- orçamento


def contar_perguntas_hoje(db: Session, *, agora: datetime | None = None) -> int:
    """Perguntas (propostas ``nivel="pergunta"``) criadas hoje (UTC)."""
    agora = _como_utc(agora or datetime.now(timezone.utc))
    inicio_do_dia = agora.replace(hour=0, minute=0, second=0, microsecond=0)
    linhas = db.scalars(
        select(CoordinatorProposal.criado_em).where(
            CoordinatorProposal.nivel == "pergunta",
            CoordinatorProposal.criado_em.is_not(None),
            CoordinatorProposal.criado_em >= inicio_do_dia,
        )
    ).all()
    # criado_em volta naive do SQLite: a comparação acima em SQL já cortou
    # pela data em UTC gravada; aqui só contamos as linhas devolvidas.
    return len(linhas)


def deve_suprimir(
    db: Session, *, dedup_key: str, fingerprint: str, agora: datetime | None = None
) -> bool:
    """Mesma pergunta ignorada/expirada/recusada há <14 dias (§3.5)?

    Só suprime com o MESMO fingerprint: evidência nova (mudança material)
    libera a pergunta na hora — é a exceção prevista no ADR.
    """
    agora = _como_utc(agora or datetime.now(timezone.utc))
    desde = agora - timedelta(days=SUPRESSAO_PERGUNTA_DIAS)
    anteriores = db.scalars(
        select(CoordinatorProposal).where(
            CoordinatorProposal.dedup_key == dedup_key,
            CoordinatorProposal.estado.in_(("expirada", "recusada")),
            CoordinatorProposal.fingerprint == fingerprint,
            CoordinatorProposal.decidido_em.is_not(None),
            CoordinatorProposal.decidido_em >= desde,
        )
    ).all()
    return bool(anteriores)


def cabe_no_orcamento(
    db: Session, *, novas_hoje_ate_agora: int, agora: datetime | None = None
) -> bool:
    """Há vaga no orçamento diário para mais uma pergunta nova?"""
    return contar_perguntas_hoje(db, agora=agora) + novas_hoje_ate_agora < PERGUNTAS_POR_DIA


# --------------------------------------------------------------- resposta


_REAGENDAR = ("reagendar", "retomar", "repor", "recolocar", "voltar", "reenfileirar")
_MANTER = ("manter", "continuar adiado", "depois", "mais tarde", "deixa")


def _interpretar_bloco(texto: str) -> str:
    """'reagendar' | 'manter' por palavras-chave; ambíguo → ErroPergunta."""
    t = texto.strip().lower()
    reag = any(k in t for k in _REAGENDAR)
    mant = any(k in t for k in _MANTER)
    if reag and not mant:
        return "reagendar"
    if mant and not reag:
        return "manter"
    raise ErroPergunta(
        "resposta ambígua para o bloco adiado: responda 'reagendar' ou "
        "'manter adiado' (ou use --nao-sei / --pular)"
    )


def responder(
    db: Session,
    proposta_id: int,
    *,
    texto: str | None = None,
    nao_sei: bool = False,
    pular: bool = False,
) -> dict:
    """Responde a uma proposta-pergunta pendente (ADR-011 §3.5/§10.9-11).

    Exatamente uma forma por chamada: texto substantivo, ``nao_sei`` ou
    ``pular``. Devolve o resumo para CLI/GUI (o commit é do chamador,
    exceto o caminho do motor de entrevista, que já persiste o seu).
    """
    if sum(bool(x) for x in (texto and texto.strip(), nao_sei, pular)) != 1:
        raise ErroPergunta("informe exatamente uma forma de resposta: texto, --nao-sei ou --pular")

    proposta = db.get(CoordinatorProposal, proposta_id)
    if proposta is None:
        raise ErroPergunta(f"proposta #{proposta_id} não encontrada")
    if proposta.nivel != "pergunta":
        raise ErroPergunta("esta proposta não é uma pergunta do Coordenador")
    if proposta.estado != "pendente":
        raise ErroPergunta(
            f"pergunta já resolvida (estado '{proposta.estado}') — nada a responder"
        )

    agora = datetime.now(timezone.utc)
    proposta.decidido_em = agora
    efeito: dict = {}

    if pular:
        # "pular" não é negativa nem fato: adia e some por 14 dias (§3.5)
        proposta.estado = "adiada"
        proposta.resposta_tipo = RESPOSTA_PULADA
        proposta.resposta_texto = None
        proposta.validade = agora + timedelta(days=SUPRESSAO_PERGUNTA_DIAS)
        efeito = {"efeito": "pergunta adiada por 14 dias, sem fato criado"}
    elif nao_sei:
        # "não sei" = ausência de conhecimento: encerra sem fato (§10.9)
        proposta.estado = "recusada"
        proposta.resposta_tipo = RESPOSTA_NAO_SEI
        proposta.resposta_texto = "não sei"
        efeito = {"efeito": "registrado como 'não sei' — nenhum fato criado"}
    else:
        proposta.resposta_texto = texto.strip()  # type: ignore[union-attr]
        proposta.resposta_tipo = RESPOSTA_SUBSTANTIVA
        efeito = _aplicar_resposta_substantiva(db, proposta)
        proposta.estado = "aplicada"

    db.flush()
    registrar_auditoria(
        db,
        ator="usuario",
        acao="coordenador_responder_pergunta",
        entrada={
            "proposta_id": proposta.id,
            "tipo": proposta.tipo,
            "resposta_tipo": proposta.resposta_tipo,
        },
        resultado={"estado": proposta.estado, **efeito},
        reversivel=True,
    )
    db.flush()
    return {
        "proposta_id": proposta.id,
        "tipo": proposta.tipo,
        "estado": proposta.estado,
        "resposta_tipo": proposta.resposta_tipo,
        "resposta_texto": proposta.resposta_texto,
        **efeito,
    }


def _aplicar_resposta_substantiva(db: Session, proposta: CoordinatorProposal) -> dict:
    """Efeito de domínio de uma resposta substantiva, por tipo de proposta.

    Caminho de escrita existente em ambos os casos (motor de entrevista /
    serviço do ciclo) — o Coordenador não cria tabela nem fato paralelo.
    """
    texto = proposta.resposta_texto or ""
    acao = proposta.acao or {}
    params = acao.get("params") or {}

    if proposta.tipo == "bloco_adiado":
        decisao = _interpretar_bloco(texto)
        bloco_id = params.get("bloco_id")
        bloco = db.get(StudyBlock, bloco_id) if bloco_id else None
        if bloco is None:
            raise ErroPergunta("bloco da pergunta não existe mais")
        if decisao == "reagendar":
            if bloco.estado != "adiado":
                raise ErroPergunta(f"bloco já não está adiado (estado '{bloco.estado}')")
            bloco.estado = "pendente"
            db.flush()
            from athenai.contests.ciclo import _atualizar_ponteiro, plano_ativo

            plano = plano_ativo(db)
            if plano is not None:
                _atualizar_ponteiro(db, plano)
            db.flush()
            return {"efeito": "bloco reagendado (voltou para a fila de pendentes)"}
        return {"efeito": "bloco mantido adiado, conforme sua resposta"}

    if proposta.tipo == "lacuna_perfil":
        if acao.get("tipo") == "iniciar_entrevista":
            from athenai.interview.motor import MotorEntrevista

            sessao = MotorEntrevista(db).iniciar()
            return {
                "efeito": (
                    "entrevista iniciada/retomada — responda às perguntas "
                    "no fluxo da entrevista (`athenai entrevista`)"
                ),
                "entrevista_sessao_id": sessao.id,
            }
        return {
            "efeito": (
                "lacuna registrada como respondida — retome a entrevista "
                "no fluxo existente (`athenai entrevista`)"
            )
        }

    raise ErroPergunta(f"tipo de pergunta sem resposta substantiva definida: {proposta.tipo}")
