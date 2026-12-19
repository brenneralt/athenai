"""Detectores do Coordenador (ADR-011 §3.3) — puros e determinísticos.

Fluxo: ``construir_retrato`` faz consulta somente leitura → os detectores
recebem o retrato e devolvem ``PropostaSugerida`` (sem efeitos colaterais,
sem tocar em banco). Nada aqui executa ação, pergunta ou alteração de
domínio: a etapa 1 só produz propostas para a caixa de entrada.

Conteúdo externo (editais, PDFs, mensagens) é dado não confiável: entra
como evidência legível, nunca como instrução (§3.3).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import desc, or_, select
from sqlalchemy.orm import Session

from athenai.contests.models import NoticeVersion
from athenai.interview.models import InterviewAnswer, InterviewSession
from athenai.questions.models import (
    PreparationPlan,
    SpacedRepetitionCard,
    StudyBlock,
)
from athenai.coordenador.models import NIVEIS_AUTONOMIA, TIPOS_PROPOSTA

#: dias retrocedidos na primeira execução (antes disso não há "último tick")
JANELA_PRIMEIRA_EXECUCAO = 7
#: teto de versões de edital por tick (evita inundar a caixa)
LIMITE_EDITAIS_POR_TICK = 50
#: bloco adiado há pelo menos este nº de dias sem resposta à pergunta
#: (a pergunta expira em 7 dias — §3.5) vira proposta nível 2 de
#: reagendamento automático com desfazer (ADR-011 §3.4, etapa 4)
DIAS_PARA_REAGENDAMENTO_AUTOMATICO = 7


# --------------------------------------------------------------------- dados


@dataclass(frozen=True)
class Evidencia:
    """Evidência com proveniência (§3.3): origem, data, confiança, amostra."""

    origem: str
    data: str
    resumo: str
    confianca: str = "alta"      # "alta" | "media" | "baixa"
    amostra: int | None = None   # tamanho da amostra, quando aplicável

    def para_dict(self) -> dict:
        d = {
            "origem": self.origem,
            "data": self.data,
            "resumo": self.resumo,
            "confianca": self.confianca,
        }
        if self.amostra is not None:
            d["amostra"] = self.amostra
        return d


@dataclass(frozen=True)
class PropostaSugerida:
    """Contrato de proposta (§3.3) — o tick a persiste; os detectores só sugerem."""

    tipo: str                    # TIPOS_PROPOSTA
    nivel: str                   # NIVEIS_AUTONOMIA
    titulo: str
    justificativa: str
    evidencias: tuple[Evidencia, ...]
    acao: dict                   # {"tipo": ..., "params": {...}}
    dedup_key: str
    reversivel: bool = True
    dias_validade: int = 7

    def __post_init__(self) -> None:
        if self.tipo not in TIPOS_PROPOSTA:
            raise ValueError(f"tipo fora da allowlist: {self.tipo!r}")
        if self.nivel not in NIVEIS_AUTONOMIA:
            raise ValueError(f"nível inválido: {self.nivel!r}")


@dataclass(frozen=True)
class Retrato:
    """Retrato somente-leitura do estado que os detectores observam."""

    hoje: date
    #: cartões com proxima_revisao < hoje
    revisoes_vencidas: tuple[SpacedRepetitionCard, ...] = ()
    #: blocos com estado "adiado" do plano ativo
    blocos_adiados: tuple[StudyBlock, ...] = ()
    #: subconjunto dos adiados parados há >= DIAS_PARA_REAGENDAMENTO_AUTOMATICO
    blocos_adiados_antigos: tuple[StudyBlock, ...] = ()
    #: None = entrevista nunca feita; dict {"sessao_id", "lacunas": [...]}
    lacuna_perfil: dict | None = None
    #: versões de edital "conferido" desde a última execução
    editais_novos: tuple[NoticeVersion, ...] = ()


# --------------------------------------------------------------- construtor


def construir_retrato(
    db: Session, *, hoje: date | None = None, desde: datetime | None = None
) -> Retrato:
    """Monta o retrato com consultas somente leitura (nenhuma escrita).

    - ``desde``: corte inferior para "edital novo"; None = primeira
      execução → últimos ``JANELA_PRIMEIRA_EXECUCAO`` dias.
    """
    hoje = hoje or datetime.now(timezone.utc).date()
    if desde is None:
        desde = datetime.now(timezone.utc) - timedelta(days=JANELA_PRIMEIRA_EXECUCAO)

    revisoes = db.scalars(
        select(SpacedRepetitionCard).where(
            SpacedRepetitionCard.proxima_revisao < hoje
        )
    ).all()

    blocos = db.scalars(
        select(StudyBlock)
        .join(PreparationPlan, StudyBlock.plano_id == PreparationPlan.id)
        .where(
            PreparationPlan.estado == "ativo",
            StudyBlock.estado == "adiado",
        )
        .order_by(StudyBlock.ordem)
    ).all()

    sessao = db.scalars(
        select(InterviewSession).order_by(desc(InterviewSession.id)).limit(1)
    ).first()
    lacuna: dict | None
    if sessao is None:
        lacuna = {"sessao_id": None, "lacunas": []}
    else:
        pendentes = db.scalars(
            select(InterviewAnswer).where(
                InterviewAnswer.sessao_id == sessao.id,
                or_(
                    InterviewAnswer.estado.in_(("pulada", "pendente")),
                    InterviewAnswer.resposta.is_(None),
                ),
            )
        ).all()
        lacuna = {
            "sessao_id": sessao.id,
            "lacunas": [
                {"pergunta_id": a.pergunta_id, "bloco": a.bloco, "estado": a.estado}
                for a in pendentes
            ],
        }

    editais = db.scalars(
        select(NoticeVersion)
        .where(
            NoticeVersion.extracao_estado == "conferido",
            NoticeVersion.criado_em >= desde,
        )
        .order_by(desc(NoticeVersion.criado_em))
        .limit(LIMITE_EDITAIS_POR_TICK)
    ).all()

    corte_reagendamento = hoje - timedelta(days=DIAS_PARA_REAGENDAMENTO_AUTOMATICO)
    adiados_antigos = tuple(
        b for b in blocos
        if b.atualizado_em is not None
        and (b.atualizado_em.date() if b.atualizado_em.tzinfo is None
             else b.atualizado_em.astimezone(timezone.utc).date()) <= corte_reagendamento
    )

    return Retrato(
        hoje=hoje,
        revisoes_vencidas=tuple(revisoes),
        blocos_adiados=tuple(blocos),
        blocos_adiados_antigos=adiados_antigos,
        lacuna_perfil=lacuna,
        editais_novos=tuple(editais),
    )


# --------------------------------------------------------------- detectores


def detectar_revisoes_vencidas(retrato: Retrato) -> list[PropostaSugerida]:
    """Nível 1: identificar revisões pendentes (§3.4, exemplos iniciais)."""
    cartoes = retrato.revisoes_vencidas
    if not cartoes:
        return []
    atraso_max = max((retrato.hoje - c.proxima_revisao).days for c in cartoes)
    exemplos = ", ".join(
        sorted({(c.escopo_chave or f"{c.escopo_tipo}:{c.escopo_id}") for c in cartoes})[:5]
    )
    return [
        PropostaSugerida(
            tipo="revisao_vencida",
            nivel="1",
            titulo=f"{len(cartoes)} revisão(ões) vencida(s) — até {atraso_max} dia(s) de atraso",
            justificativa=(
                "Cartões de repetição espaçada com data de revisão anterior ao "
                "hoje. Identificar a fila permite retomar a revisão sem perder "
                "intervalo; a ação proposta é apenas alertar (nível 1)."
            ),
            evidencias=(
                Evidencia(
                    origem="spaced_repetition_card",
                    data=retrato.hoje.isoformat(),
                    resumo=f"Vencidas: {exemplos}",
                    amostra=len(cartoes),
                ),
            ),
            acao={"tipo": "alertar_revisoes_vencidas",
                  "params": {"cartoes": len(cartoes)}},
            dedup_key="revisao_vencida",
            reversivel=True,
        )
    ]


def detectar_blocos_adiados(retrato: Retrato) -> list[PropostaSugerida]:
    """Pergunta: bloco adiado precisa de decisão — reagendar ou manter (§3.5).

    Adiados há >=7 dias não viram pergunta: quem cobre esse caso é o
    detector de reagendamento automático nível 2 (etapa 4) — perguntar e
    reagendar o mesmo bloco no mesmo tick seria ruído (§10.11).
    """
    antigos = {b.id for b in retrato.blocos_adiados_antigos}
    propostas: list[PropostaSugerida] = []
    for bloco in retrato.blocos_adiados:
        if bloco.id in antigos:
            continue
        topico = bloco.topico_texto or bloco.disciplina_nome
        propostas.append(
            PropostaSugerida(
                tipo="bloco_adiado",
                nivel="pergunta",
                titulo=f"Bloco adiado: {bloco.disciplina_nome} — {topico}",
                justificativa=(
                    "Bloco do ciclo ativo está com estado 'adiado'. A resposta "
                    "(reagendar agora ou manter adiado) muda a sequência do "
                    "ciclo; sem ela o bloco permanece fora da fila."
                ),
                evidencias=(
                    Evidencia(
                        origem="study_block",
                        data=retrato.hoje.isoformat(),
                        resumo=(
                            f"Bloco #{bloco.id} (ordem {bloco.ordem}, tipo "
                            f"{bloco.tipo}) adiado"
                            + (f": {bloco.justificativa}" if bloco.justificativa else "")
                        ),
                        confianca="alta",
                    ),
                ),
                acao={"tipo": "perguntar_reagendamento",
                      "params": {"bloco_id": bloco.id}},
                dedup_key=f"bloco_adiado:{bloco.id}",
                reversivel=True,
            )
        )
    return propostas


def detectar_reagendamento_automatico(retrato: Retrato) -> list[PropostaSugerida]:
    """Nível 2: bloco adiado há >=7 dias sem resposta à pergunta (§3.4).

    O efeito é reversível (snapshot + desfazer condicional na execução):
    adiado → pendente, sem alterar ordem nem conteúdo. Se o usuário
    respondeu à pergunta, o bloco já saiu do estado adiado (ou foi
    mantido com interação recente) e este detector não dispara.
    """
    propostas: list[PropostaSugerida] = []
    for bloco in retrato.blocos_adiados_antigos:
        topico = bloco.topico_texto or bloco.disciplina_nome
        ult = bloco.atualizado_em
        ult_txt = ult.date().isoformat() if ult else "?"
        propostas.append(
            PropostaSugerida(
                tipo="bloco_adiado",
                nivel="2",
                titulo=f"Bloco adiado há mais de {DIAS_PARA_REAGENDAMENTO_AUTOMATICO} dias: {bloco.disciplina_nome} — {topico}",
                justificativa=(
                    "O bloco está adiado desde "
                    f"{ult_txt} e a pergunta sobre ele expirou sem resposta "
                    "(etapa 3). Reagendar (adiado → pendente) é alteração "
                    "reversível de nível 2: o executor guarda snapshot e o "
                    "desfazer só restaura se nada mudou depois (§3.4/§10.6)."
                ),
                evidencias=(
                    Evidencia(
                        origem="study_block",
                        data=retrato.hoje.isoformat(),
                        resumo=(
                            f"Bloco #{bloco.id} (ordem {bloco.ordem}, tipo {bloco.tipo}) "
                            f"adiado, última alteração em {ult_txt}"
                            + (f": {bloco.justificativa}" if bloco.justificativa else "")
                        ),
                        confianca="alta",
                    ),
                ),
                acao={"tipo": "reagendar_bloco_adiado",
                      "params": {"bloco_id": bloco.id}},
                dedup_key=f"bloco_adiado_reagendar:{bloco.id}",
                reversivel=True,
            )
        )
    return propostas


def detectar_lacuna_perfil(retrato: Retrato) -> list[PropostaSugerida]:
    """Pergunta: lacuna de perfil cuja resposta pode mudar uma decisão (§3.5)."""
    lacuna = retrato.lacuna_perfil
    if lacuna is None:
        return []
    itens = lacuna.get("lacunas") or []
    sessao_id = lacuna.get("sessao_id")

    if sessao_id is None:
        return [
            PropostaSugerida(
                tipo="lacuna_perfil",
                nivel="pergunta",
                titulo="Entrevista de perfil ainda não foi feita",
                justificativa=(
                    "Sem nenhuma sessão de entrevista, o planejamento e o "
                    "Professor operam sem fatos de perfil declarados. Fazer a "
                    "entrevista pode mudar decisões de priorização; a pergunta "
                    "só é feita uma vez e pode ser pulada."
                ),
                evidencias=(
                    Evidencia(
                        origem="interview_session",
                        data=retrato.hoje.isoformat(),
                        resumo="Nenhuma sessão de entrevista registrada",
                        confianca="alta",
                    ),
                ),
                acao={"tipo": "iniciar_entrevista", "params": {}},
                dedup_key="lacuna_perfil:sem_entrevista",
                reversivel=True,
            )
        ]

    if not itens:
        return []
    ids = ", ".join(i["pergunta_id"] for i in itens[:8])
    return [
        PropostaSugerida(
            tipo="lacuna_perfil",
            nivel="pergunta",
            titulo=f"Entrevista de perfil com {len(itens)} pergunta(s) sem resposta",
            justificativa=(
                "Perguntas puladas ou pendentes deixam lacunas no perfil. "
                "Responder apenas as que podem mudar uma decisão evita "
                "ruído; 'não sei' e 'pular' continuam opções válidas e não "
                "criam fatos."
            ),
            evidencias=(
                Evidencia(
                    origem=f"interview_session:{sessao_id}",
                    data=retrato.hoje.isoformat(),
                    resumo=f"Sem resposta: {ids}",
                    amostra=len(itens),
                ),
            ),
            acao={"tipo": "retomar_entrevista", "params": {"sessao_id": sessao_id}},
            dedup_key=f"lacuna_perfil:sessao:{sessao_id}",
            reversivel=True,
        )
    ]


def detectar_editais_novos(retrato: Retrato) -> list[PropostaSugerida]:
    """Nível 1: alertar sobre edital novo conferido desde a última execução."""
    propostas: list[PropostaSugerida] = []
    for nv in retrato.editais_novos:
        ident = nv.identificacao or nv.nome_original or nv.chave
        propostas.append(
            PropostaSugerida(
                tipo="edital_novo",
                nivel="1",
                titulo=f"Edital novo/conferido: {ident}",
                justificativa=(
                    "Versão de edital com extração já conferida surgiu desde "
                    "a última execução. Alertar é nível 1; importar ou "
                    "materializar depende de aprovação própria."
                ),
                evidencias=(
                    Evidencia(
                        origem=f"notice_version:{nv.id}",
                        data=(nv.criado_em.date().isoformat()
                              if nv.criado_em else retrato.hoje.isoformat()),
                        resumo=f"{ident} — versão {nv.versao}",
                        confianca="alta",
                    ),
                ),
                acao={"tipo": "alertar_edital_novo",
                      "params": {"notice_version_id": nv.id}},
                dedup_key=f"edital_novo:{nv.id}",
                reversivel=True,
            )
        )
    return propostas


def detectar_tudo(retrato: Retrato) -> list[PropostaSugerida]:
    """Roda os quatro detectores em ordem determinística (sem dependência de rede/LLM)."""
    return (
        detectar_revisoes_vencidas(retrato)
        + detectar_blocos_adiados(retrato)
        + detectar_reagendamento_automatico(retrato)
        + detectar_lacuna_perfil(retrato)
        + detectar_editais_novos(retrato)
    )
