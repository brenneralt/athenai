"""Ciclo contínuo de estudos (ADR-010, Etapa 1 do pedido).

Diferença central em relação ao que já existia:

- `contests.planejamento` gera o PLANO SEMANAL (distribuição de horas por
  disciplina até a prova) — continua sendo a base de horas, dias e reservas;
- este módulo monta e conduz a SEQUÊNCIA CONTÍNUA de blocos que o estudante
  executa um a um, com posição persistida e retomada automática.

Regras (seção 3 do pedido):

- a sequência e a posição atual ficam no banco — sobrevivem a reinício;
- iniciar, pausar, retomar e concluir sessões;
- tempo planejado (`duracao_planejada_min`) separado do tempo efetivamente
  estudado (`duracao_realizada_min`);
- concluir, interromper, adiar ou pular bloco, com justificativa quando
  exigida (pulo);
- interromper NUNCA avança a sequência em silêncio: o ciclo volta ao mesmo
  bloco;
- nada depende de dias fixos da semana — a ordem é do bloco, não do dia.

Regras em código, não em prompts (GEMINI 4.3); sem LLM em nenhum ponto.
"""
from __future__ import annotations

import logging
import unicodedata
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athenai.contests.models import (
    Discipline,
    NoticeVersion,
    Position,
    Topic,
    TopicPreRequisito,
)
from athenai.contests.planejamento import (
    ParametrosPlanejamento,
    _extrair_datas_edital,
    gerar_plano_semanal,
)
from athenai.questions.models import (
    RESULTADOS_SESSAO,
    Attempt,
    ErrorAnalysis,
    PreparationPlan,
    Question,
    SpacedRepetitionCard,
    StudyBlock,
    StudyDifficulty,
    StudySession,
)

logger = logging.getLogger(__name__)

# Duração padrão de um bloco quando o usuário não informa outra.
DURACAO_PADRAO_MIN = 45

# --- Etapa 1 da ADR-015: progressão por evidência (conclusão de bloco) ---
# Parâmetros nomeados do código (nunca número mágico em prompt — GEMINI 4.3).
# Bloco de conteúdo só conclui com prática independente: >= estas tentativas
# independentes no tópico, OU tópico em desenvolvimento com >= 1 acerto
# independente recente. Bloco SEM questões praticáveis no banco mantém a
# regra mínima do R8 (impossível praticar o que não existe).
_MIN_TENTATIVAS_CONCLUSAO = 3
_DIAS_ACERTO_RECENTE = 30

# Fase 2 (pré-requisitos sob demanda) — critério MÍNIMO de desbloqueio de
# um pré-requisito, distinto do critério de consolidação (base de 3
# independentes + 2ª evidência): basta 1 tentativa independente avaliada
# no tópico pré-requisito OU 1 intervenção registrada sobre ele. É o
# piso para o conteúdo dependente voltar a disputar a fila (reteste) —
# não declara domínio de nada.
_MIN_EVIDENCIA_DESBLOQUEIO = 1

# Prioridade de recomendação: onde o estudante parou vem primeiro; o que foi
# adiado entra depois de tudo que está pendente; pulado/concluído nunca.
_PRIORIDADE_BLOCO: dict[str, int] = {
    "em_andamento": 0,
    "interrompido": 0,
    "pendente": 1,
    "adiado": 2,
}

_ESTADOS_FINALIZADOS = ("concluido", "pulado")

# Duração padrão de um bloco de REVISÃO incluído no ciclo (Etapa 2)
DURACAO_REVISAO_MIN = 30


class ErroCiclo(Exception):
    """Ação recusada pelo ciclo, com motivo claro para o usuário."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _como_utc(momento: datetime) -> datetime:
    """Normaliza para UTC consciente (o SQLite devolve data/hora sem fuso)."""
    if momento.tzinfo is None:
        return momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc)


def _inicio_legivel(momento: datetime | date | None) -> str | None:
    """`dd/mm HH:MM` no fuso local da máquina.

    O ISO cru com microssegundos (`2026-12-13T15:25:21.222429`) aparecia
    na GUI e no CLI como "desde ..." (validação de uso real 13/12/2026).
    Aceita `date` puro (caminhos de teste/legacy) devolvendo só `dd/mm`.
    """
    if momento is None:
        return None
    if isinstance(momento, datetime):
        return _como_utc(momento).astimezone().strftime("%d/%m %H:%M")
    return momento.strftime("%d/%m")


def _data_hora_legivel(momento: datetime | None) -> str:
    """`dd/mm/aaaa HH:MM` no fuso local — mesmo relógio de `_inicio_legivel`.

    Datas gravadas no SQLite voltam sem fuso (UTC): exibir com `strftime`
    direto mostrava a dificuldade 3h à frente do início da sessão (B2-002-UI-01).
    """
    if momento is None:
        return ""
    return _como_utc(momento).astimezone().strftime("%d/%m/%Y %H:%M")


# ---------- Consultas ----------


def plano_ativo(
    db: Session, journey_id: int | None = None
) -> PreparationPlan | None:
    """Plano que é o ciclo em uso (estado 'ativo', mais recente).

    Fase 2 (ADR-015 Etapa 2): `journey_id` opcional restringe à jornada
    informada. Sem o argumento, o comportamento legado (plano ativo
    global único) está preservado para os chamadores atuais — a seleção
    entre jornadas simultâneas é a Etapa 3 da ADR-015.
    """
    stmt = (
        select(PreparationPlan)
        .where(PreparationPlan.estado == "ativo")
        .order_by(PreparationPlan.atualizado_em.desc())
    )
    if journey_id is not None:
        stmt = stmt.where(PreparationPlan.journey_id == journey_id)
    return db.execute(stmt).scalars().first()


def sessao_aberta(db: Session, plano: PreparationPlan) -> StudySession | None:
    """Sessão em andamento do ciclo (no máximo uma por vez)."""
    stmt = (
        select(StudySession)
        .join(StudyBlock, StudySession.block_id == StudyBlock.id)
        .where(StudyBlock.plano_id == plano.id)
        .where(StudySession.estado == "em_andamento")
        .order_by(StudySession.inicio)
    )
    return db.execute(stmt).scalars().first()


def proximo_bloco(db: Session, plano: PreparationPlan) -> StudyBlock | None:
    """Próximo bloco recomendado — regra determinística e explicável.

    Ordem de escolha (invariantes das Etapas 1–2 preservadas):
    1. bloco da sessão aberta — é de lá que o estudante continua;
    2. interrompido mais antigo (`ordem`) — interromper nunca avança a
       sequência, nem para outro bloco interrompido;
    3. pendentes, depois adiados — dentro de cada estado desempata a
       prioridade por evidência persistida (`prioridade_evidencia`,
       Etapa 3: maior lacuna medida primeiro; sem medição, por último) e
       então a posição original (`ordem`).

    Etapa 1 da ADR-015 (correção da B2b/B2) + Fase 2 (sob demanda):
    conteúdo dependente só fica atrás de todos os demais do grupo 3
    quando há BLOQUEIO OBSERVADO (erro independente ou dificuldade no
    dependente) e o pré-requisito ainda não atingiu a evidência mínima
    de desbloqueio (`pre_requisitos_bloqueantes`). Sem dificuldade
    observada, o pré-requisito não bloqueia a recomendação; desbloqueado,
    o dependente volta a disputar pela prioridade (reteste do alvo).
    Estudar continua livre: sessão aberta e interrompido mais antigo
    não são afetados; o bloqueado só é recomendado quando não há outro
    candidato.

    A evidência NUNCA desempata dentro dos grupos 1–2 (auditoria QA do
    prompt 01: com os dois no mesmo grupo, um interrompido de maior
    lacuna vencia a sessão aberta e o ponteiro divergia da sessão).
    Sem nenhuma evidência persistida, o resultado é exatamente a regra
    de ordem das Etapas 1–2.

    Fonte única da escolha: `estado_ciclo`, `_atualizar_ponteiro` e
    `_bloco_alvo` passam todos por aqui (prompt 01, lote 4 — antes a
    prioridade por evidência existia isolada em
    `recomendar_proximo_bloco_evidencia` e o fluxo principal a ignorava).
    """
    candidatos = [
        b for b in plano.sequencia if b.estado in _PRIORIDADE_BLOCO
    ]
    if not candidatos:
        return None

    sessao = sessao_aberta(db, plano)
    if sessao is not None:
        for bloco in candidatos:
            if bloco.id == sessao.block_id:
                return bloco

    interrompidos = [b for b in candidatos if b.estado == "interrompido"]
    if interrompidos:
        return min(interrompidos, key=lambda b: b.ordem)

    # Pré-requisito BLOQUEANTE (Fase 2, sob demanda): só prende a
    # recomendação quem já observou dificuldade no dependente e cujo
    # pré-requisito ainda não atingiu a evidência mínima. Sem bloqueio
    # observado, o dependente disputa normalmente — o pré-requisito não
    # é investigado antes da necessidade aparecer. Resolvido UMA vez
    # por candidato: a chave do sort só consulta o conjunto.
    bloqueados = {
        b.topico_id
        for b in candidatos
        if b.topico_id is not None
        and pre_requisitos_bloqueantes(db, b.topico_id)
    }

    def chave(bloco: StudyBlock) -> tuple[int, int, float, int]:
        pri_ev = bloco.topico.prioridade_evidencia if bloco.topico else None
        return (
            1 if bloco.topico_id in bloqueados else 0,
            _PRIORIDADE_BLOCO[bloco.estado],
            -(pri_ev if pri_ev is not None else -1.0),
            bloco.ordem,
        )

    candidatos.sort(key=chave)
    return candidatos[0]


def posicoes_do_edital(
    db: Session, chave: str, versao: int | None = None
) -> list[Position]:
    """Cargos do edital — versão utilizável, não a mero mais recente.

    Sem isto, a versão mais recente (`pendente`, sem `Position`) era escolhida
    e o ciclo informava "cargo não encontrado" mesmo com o edital conferido.
    """
    from athenai.contests.edital import buscar_versao_util

    nv = buscar_versao_util(
        db, chave, versao=versao, exigir_posicoes=versao is None
    )
    if nv is None:
        return []
    return list(db.query(Position).filter_by(notice_version_id=nv.id).order_by(Position.id))


def posicoes_disponiveis(db: Session) -> list[dict]:
    """Cargos de editais conferidos, com rótulo legível para a interface.

    A interface mostra o rótulo; o número é detalhe interno, nunca algo que
    o estudante precise digitar.
    """
    stmt = (
        select(Position)
        .join(NoticeVersion, Position.notice_version_id == NoticeVersion.id)
        .where(NoticeVersion.extracao_estado == "conferido")
        .order_by(NoticeVersion.criado_em.desc(), Position.id)
    )
    resultado = []
    for pos in db.execute(stmt).scalars():
        edital = pos.edital
        identificacao = (edital.identificacao or edital.chave) if edital else "edital"
        datas = _extrair_datas_edital(edital) if edital else {}
        resultado.append(
            {
                "id": pos.id,
                "rotulo": f"{identificacao} — {pos.nome}",
                "edital": edital.chave if edital else None,
                "cargo": pos.nome,
                "data_prova": datas["prova_objetiva"].isoformat()
                if "prova_objetiva" in datas
                else None,
            }
        )
    return resultado


# ---------- Criação do ciclo ----------


def _disciplinas_ordenadas(pos: Position) -> list[Discipline]:
    """Disciplinas por peso no edital (maior primeiro), desempate por id."""
    return sorted(pos.disciplinas, key=lambda d: (-(d.peso or 0.0), d.id))


def _gerar_sequencia(
    disciplinas: list[Discipline], duracao_padrao_min: int
) -> list[tuple[Discipline, Topic | None]]:
    """Intercala os tópicos das disciplinas em rodízio.

    Sem rodízio, uma disciplina com 40 tópicos ocuparia o começo inteiro do
    ciclo. Com ele, cada disciplina aparece cedo e a sequência não fica
    dominada por uma matéria só.
    """
    filas: list[list[tuple[Discipline, Topic | None]]] = []
    for disc in disciplinas:
        topicos = sorted(disc.topicos, key=lambda t: t.id)
        if topicos:
            filas.append([(disc, t) for t in topicos])
        else:
            # Disciplina sem conteúdo programático materializado: o bloco
            # existe (a disciplina importa), mas sem tópico atribuído.
            filas.append([(disc, None)])

    sequencia: list[tuple[Discipline, Topic | None]] = []
    while filas:
        proximas: list[list[tuple[Discipline, Topic | None]]] = []
        for fila in filas:
            if not fila:
                continue
            disc, topico = fila.pop(0)
            sequencia.append((disc, topico))
            if fila:
                proximas.append(fila)
        filas = proximas
    return sequencia


def _vincular_jornada(
    db: Session,
    plano: PreparationPlan,
    pos: Position,
    data_prova: date,
    journey_id: int | None,
) -> None:
    """Liga o plano à sua jornada de concurso (ADR-015 Etapa 2, Fase 2).

    Mesma transação do plano (o chamador comita): usa a jornada
    informada, reutiliza a jornada já ancorada neste cargo ou cria a
    jornada de concurso do cargo. Sem a tabela `learning_journey`
    (banco anterior à migration 0029 em testes com `create_all`
    parcial), não faz nada — o plano segue sem jornada, como antes.
    """
    from sqlalchemy import text

    presente = db.execute(
        text(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='learning_journey'"
        )
    ).first()
    if presente is None:
        return
    from athenai.profile.jornadas import criar_jornada_concurso, jornada_de_position
    from athenai.profile.models import LearningJourney

    if journey_id is not None:
        jornada = db.get(LearningJourney, journey_id)
        if jornada is None:
            raise ErroCiclo(f"jornada não encontrada (id {journey_id})")
        if jornada.position_id is not None and jornada.position_id != pos.id:
            raise ErroCiclo(
                "a jornada informada está ancorada em outro cargo — "
                "informe uma jornada deste cargo ou nenhuma"
            )
    elif plano.journey_id is not None:
        return  # já vinculada (plano retomado)
    else:
        jornada = jornada_de_position(db, pos.id) or criar_jornada_concurso(
            db,
            nome=(pos.nome or "Concurso")[:200],
            prazo=data_prova,
            position_id=pos.id,
        )
    plano.journey_id = jornada.id
    db.flush()


def criar_ciclo(
    db: Session,
    position_id: int,
    *,
    duracao_padrao_min: int = DURACAO_PADRAO_MIN,
    hoje: date | None = None,
    journey_id: int | None = None,
) -> PreparationPlan:
    """Cria (ou retoma) o ciclo contínuo para um cargo.

    Reaproveita o planejamento reverso existente para as horas/dias — este
    módulo não recalcula nada que já esteja em `contests.planejamento`.

    `journey_id` (Fase 2): jornada à qual o plano pertence; sem ele, o
    ciclo cria (ou reutiliza) automaticamente a jornada de concurso do
    cargo na mesma transação.
    """
    pos = db.get(Position, position_id)
    if pos is None:
        raise ErroCiclo(f"cargo não encontrado (id {position_id})")
    if duracao_padrao_min <= 0:
        raise ErroCiclo("duração do bloco deve ser maior que zero minutos")

    hoje = hoje or date.today()
    disciplinas = _disciplinas_ordenadas(pos)
    if not disciplinas:
        raise ErroCiclo(
            "nenhuma disciplina materializada para este cargo — "
            "extraia e revise o edital antes de montar o ciclo"
        )

    edital = pos.edital
    datas = _extrair_datas_edital(edital) if edital else {}
    data_prova = datas.get("prova_objetiva")
    if data_prova is None:
        raise ErroCiclo(
            "data da prova não encontrada no edital — extraia e confirme "
            "o campo 'datas.prova_objetiva' na revisão"
        )

    existente = plano_ativo(db)
    if existente is not None:
        if existente.sequencia:
            raise ErroCiclo(
                "já existe um ciclo ativo — conclua ou encerre o atual "
                "antes de criar outro"
            )
        if existente.position_id != pos.id:
            raise ErroCiclo(
                "já existe um ciclo ativo para outro cargo — conclua-o "
                "antes de iniciar este"
            )
        plano = existente  # aproveita plano existente sem sequência
    else:
        plano = PreparationPlan(
            position_id=pos.id,
            versao_parametros=ParametrosPlanejamento.VERSAO,
            estado="ativo",
            data_inicio=hoje,
            data_prova=data_prova,
            dias_restantes=0,
            horas_liquidas_total=0.0,
            horas_estudo_novo=0.0,
            horas_revisao=0.0,
            horas_simulados=0.0,
            horas_folga=0.0,
        )
        db.add(plano)
        db.flush()

    _vincular_jornada(db, plano, pos, data_prova, journey_id)

    # Números do planejamento reverso (reuso, não reimplementação)
    semanal = gerar_plano_semanal(db, pos, hoje=hoje)
    plano.data_prova = data_prova
    plano.dias_restantes = semanal.dias_restantes
    plano.horas_liquidas_total = semanal.horas_liquidas_totais
    plano.horas_estudo_novo = semanal.horas_estudo_novo
    plano.horas_revisao = semanal.horas_revisao
    plano.horas_simulados = semanal.horas_simulado
    plano.horas_folga = semanal.horas_folga
    deficit = next(
        (a for a in semanal.avisos if "Horas necessárias" in a), None
    )
    plano.deficit_horas = deficit is not None
    plano.aviso_deficit = deficit

    sequencia = _gerar_sequencia(disciplinas, duracao_padrao_min)
    for ordem, (disc, topico) in enumerate(sequencia, start=1):
        # `plano=plano` (e não só plano_id): mantém a coleção `sequencia`
        # consistente na sessão, inclusive quando o plano já existia.
        db.add(
            StudyBlock(
                plano=plano,
                ordem=ordem,
                tipo="estudo",
                disciplina_nome=disc.nome,
                topico_texto=topico.texto if topico is not None else None,
                discipline_id=disc.id,
                topico_id=topico.id if topico is not None else None,
                duracao_planejada_min=duracao_padrao_min,
                estado="pendente",
            )
        )
    db.flush()

    _atualizar_ponteiro(db, plano)
    db.flush()
    return plano


def _atualizar_ponteiro(db: Session, plano: PreparationPlan) -> None:
    proximo = proximo_bloco(db, plano)
    plano.bloco_atual_id = proximo.id if proximo is not None else None


# ---------- Execução dos blocos ----------


def _bloco_alvo(
    db: Session, plano: PreparationPlan, block_id: int | None
) -> StudyBlock:
    if block_id is None:
        atual = proximo_bloco(db, plano)
        if atual is None:
            raise ErroCiclo("não há blocos em aberto no ciclo")
        return atual
    bloco = db.get(StudyBlock, block_id)
    if bloco is None:
        raise ErroCiclo(f"bloco não encontrado (id {block_id})")
    if bloco.plano_id != plano.id:
        raise ErroCiclo("este bloco pertence a outro ciclo")
    return bloco


def _sessao_aberta_do_bloco(db: Session, bloco: StudyBlock) -> StudySession | None:
    stmt = (
        select(StudySession)
        .where(StudySession.block_id == bloco.id)
        .where(StudySession.estado == "em_andamento")
    )
    return db.execute(stmt).scalars().first()


def iniciar_bloco(
    db: Session,
    block_id: int | None = None,
    *,
    agora: datetime | None = None,
) -> StudySession:
    """Abre uma sessão de estudo no bloco (o próximo, por padrão)."""
    plano = plano_ativo(db)
    if plano is None:
        raise ErroCiclo("nenhum ciclo ativo — inicie um ciclo primeiro")

    aberta = sessao_aberta(db, plano)
    if aberta is not None:
        em = db.get(StudyBlock, aberta.block_id)
        rotulo = _rotulo(em) if em is not None else "?"
        raise ErroCiclo(
            f"já há uma sessão em andamento em «{rotulo}» — "
            "encerre-a antes de iniciar outra"
        )

    bloco = _bloco_alvo(db, plano, block_id)
    if bloco.estado in _ESTADOS_FINALIZADOS:
        raise ErroCiclo(f"bloco já finalizado com estado '{bloco.estado}'")

    sessao = StudySession(
        block_id=bloco.id,
        inicio=agora or _utcnow(),
        estado="em_andamento",
    )
    db.add(sessao)
    bloco.estado = "em_andamento"
    plano.bloco_atual_id = bloco.id
    db.flush()
    return sessao


# --- Etapa 1 da ADR-015: progressão por evidência (gate de conclusão) ---


def _questoes_praticaveis_topico(db: Session, topico: Topic) -> int:
    """Quantas questões com gabarito existem para praticar o tópico.

    O gate de conclusão só pode exigir tentativas quando o banco permite
    praticar: tópico sem questões praticáveis fica pela regra mínima do R8
    (exigir tentativas impossíveis de fazer seria mentir sobre o que o
    sistema consegue medir).
    """
    stmt = (
        select(func.count())
        .select_from(Question)
        .where(Question.assunto == topico.texto)
        .where(Question.gabarito.is_not(None))
    )
    disciplina = topico.disciplina.nome if topico.disciplina is not None else None
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)
    return int(db.execute(stmt).scalar_one())


def aviso_conclusao_sem_evidencia(
    db: Session, bloco: StudyBlock, *, agora: datetime | None = None
) -> str | None:
    """Etapa 1 da ADR-015 — progressão por evidência.

    Concluir um bloco de conteúdo exige:

    - >= `_MIN_TENTATIVAS_CONCLUSAO` tentativas independentes no tópico, OU
    - tópico `em_desenvolvimento` com >= 1 acerto independente nos últimos
      `_DIAS_ACERTO_RECENTE` dias.

    Devolve o aviso honesto (com os números) quando a conclusão não tem
    essa evidência, ou `None` quando é permitida. Acerto com assistência
    nunca conta (nível `independente`/`avaliacao` apenas). Tópico sem
    questões praticáveis no banco fica pela regra mínima do R8.
    """
    if bloco.topico_id is None:
        return None
    topico = db.get(Topic, bloco.topico_id)
    if topico is None:
        return None
    if _questoes_praticaveis_topico(db, topico) == 0:
        return None

    independentes = _tentativas_independentes_topico(db, topico.id)
    if len(independentes) >= _MIN_TENTATIVAS_CONCLUSAO:
        return None

    if topico.estado_pedagogico == "em_desenvolvimento":
        limite = _como_utc(agora or _utcnow()) - timedelta(
            days=_DIAS_ACERTO_RECENTE
        )
        if any(
            t.acerto is True and _como_utc(t.data) >= limite
            for t in independentes
        ):
            return None

    return (
        f"conclusão sem evidência mínima no tópico '{topico.texto}': "
        f"{len(independentes)} tentativa(s) independente(s) "
        f"(mínimo {_MIN_TENTATIVAS_CONCLUSAO}) e nenhum acerto "
        f"independente nos últimos {_DIAS_ACERTO_RECENTE} dias com o tópico "
        f"em desenvolvimento (estado atual: '{topico.estado_pedagogico}'). "
        "Pratique mais questões do assunto neste bloco ou interrompa; "
        "para seguir mesmo assim, pule o bloco com justificativa."
    )


def aviso_evidencia_fraca(
    db: Session,
    plano: PreparationPlan,
    proximo: StudyBlock,
    sessao: StudySession | None,
) -> str | None:
    """Aviso honesto de evidência fraca no tópico recomendado (Etapa 1 da
    ADR-015 — correção da lacuna #1/B2b da auditoria: "3 tentativas bastam
    para criar domínio e pôr o tópico na frente de todos os não medidos").

    O ranking é por lacuna medida e qualquer medição vence não medido —
    mudança de ordem não é o remédio (mataria o B2c, onde a ordem
    adaptativa está certa). O remédio é dizer na cara, com dois gatilhos:

    1. **amostra mínima**: até `_AMOSTRA_MINIMA_EVIDENCIA_FRACA`
       tentativas independentes no tópico recomendado;
    2. **ultrapassou maior-peso não medido**: algum bloco do MESMO estado,
       de disciplina de MAIOR peso, com `ordem` menor e sem medição — o
       recomendado passou na frente dele só porque mediu primeiro.

    Só faz sentido sem sessão aberta e para estado que disputa a fila
    (pendente/adiado/em_andamento — nunca para onde o estudante já parou).
    `None` = nada a avisar; a ordem do ciclo NUNCA muda aqui.
    """
    if sessao is not None:
        return None
    if proximo.estado not in ("pendente", "adiado", "em_andamento"):
        return None
    topico = proximo.topico
    if topico is None:
        return None

    gatilhos: list[str] = []
    amostra = len(_tentativas_independentes_topico(db, proximo.topico_id))
    if amostra <= _AMOSTRA_MINIMA_EVIDENCIA_FRACA:
        gatilhos.append(
            f"amostra mínima: {amostra} tentativa(s) independente(s) "
            f"(até {_AMOSTRA_MINIMA_EVIDENCIA_FRACA} não sustenta domínio)"
        )

    peso = topico.disciplina.peso if topico.disciplina else 0.0
    maiores_nao_medidos = [
        b
        for b in plano.sequencia
        if b.estado == proximo.estado
        and b.ordem < proximo.ordem
        and b.topico is not None
        and b.topico.disciplina is not None
        and b.topico.disciplina.peso > peso
        and b.topico.dominio is None  # não medido = nunca valorado
    ]
    if maiores_nao_medidos:
        # menor `ordem` primeiro: o que foi ultrapassado mais cedo
        ultrapassado = min(maiores_nao_medidos, key=lambda b: b.ordem)
        gatilhos.append(
            f"ultrapassou '{_rotulo(ultrapassado)}' (maior peso, sem "
            "medição — qualquer medição vence não medido)"
        )

    if not gatilhos:
        return None
    return (
        f"Evidência fraca no recomendado: {_rotulo(proximo)} — "
        + "; ".join(gatilhos)
        + ". A ordem segue a lacuna medida (a mais forte disputa primeiro), "
        "mas esta amostra ainda não sustenta domínio: pratique mais antes "
        "de concluir."
    )


def _pre_requisito_consolidado(db: Session, topico: Topic) -> bool:
    """O pré-requisito atingiu o critério (ADR-015, mantém o ADR-010).

    Critério: base de `_MIN_TENTATIVAS_INDEPENDENTES` tentativas
    independentes + uma segunda evidência medida (retenção ou
    transferência). Não há limiar de VALOR aprovado para `consolidado`
    (ADR-010 §6) — o critério é de evidência completa, não de nota.
    """
    tentativas = _tentativas_independentes_topico(db, topico.id)
    if len(tentativas) < _MIN_TENTATIVAS_INDEPENDENTES:
        return False
    return (
        _calcular_retencao(tentativas) is not None
        or _calcular_transferencia(db, topico.id) is not None
    )


def pre_requisitos_pendentes(db: Session, topico_id: int | None) -> list[str]:
    """Pré-requisitos do tópico que ainda NÃO atingiram o critério.

    Etapa 1 da ADR-015 (correção da B2b/B2 — `proximo_bloco` ignorava
    `TopicPreRequisito`): devolve os rótulos dos pré-requisitos pendentes
    (`[]` = nada pendente, tópico sem aresta ou sem bloco). Estudar o
    conteúdo dependente continua livre; o que fica retido é a
    **consolidação** (`encerrar_bloco`). A fila (`proximo_bloco`) usa,
    desde a Fase 2, o subconjunto `pre_requisitos_bloqueantes` — só
    prende a recomendação quem já observou dificuldade no dependente.
    Aresta vale pelo que está declarado (mesma leitura de
    `questions/grafo.py` — sem filtro de `estado`).
    """
    if topico_id is None:
        return []
    arestas = db.execute(
        select(TopicPreRequisito).where(
            TopicPreRequisito.topico_id == topico_id
        )
    ).scalars()
    pendentes: list[str] = []
    for aresta in arestas:
        pre = db.get(Topic, aresta.pre_requisito_id)
        if pre is not None and not _pre_requisito_consolidado(db, pre):
            pendentes.append(pre.texto)
    return pendentes


def bloqueio_observado(db: Session, topico_id: int | None) -> bool:
    """Há dificuldade OBSERVADA no conteúdo-alvo (Fase 2, gatilho sob demanda)?

    Derivado dos dados, sem tabela nova: erro em tentativa independente
    no tópico OU dificuldade registrada no tópico. Sem isso, o
    pré-requisito não é investigado — o sistema não exige domínio
    anterior de quem ainda nem tentou o conteúdo-alvo.
    """
    if topico_id is None:
        return False
    if any(not t.acerto for t in _tentativas_independentes_topico(db, topico_id)):
        return True
    return (
        db.execute(
            select(StudyDifficulty.id).where(
                StudyDifficulty.topico_id == topico_id
            )
        ).first()
        is not None
    )


def _pre_requisito_desbloqueado(db: Session, topico: Topic) -> bool:
    """Critério MÍNIMO de desbloqueio (Fase 2): evidência inicial no pré-requisito.

    `_MIN_EVIDENCIA_DESBLOQUEIO` tentativas independentes avaliadas OU
    uma intervenção registrada sobre o assunto do pré-requisito. Não é
    consolidação (essa segue o critério completo de
    `_pre_requisito_consolidado`) — é apenas o piso para o dependente
    voltar a disputar a fila e ser retestado.
    """
    if len(_tentativas_independentes_topico(db, topico.id)) >= _MIN_EVIDENCIA_DESBLOQUEIO:
        return True
    try:
        from athenai.questions.integracao_memoria import tem_tabelas_memoria

        if not tem_tabelas_memoria(db):
            return False
        from athenai.questions.competencias import LearningIntervention

        stmt = (
            select(LearningIntervention.id)
            .join(Question, LearningIntervention.target_question_id == Question.id)
            .where(Question.assunto == topico.texto)
        )
        if topico.disciplina is not None:
            stmt = stmt.where(Question.disciplina == topico.disciplina.nome)
        return db.execute(stmt.limit(1)).first() is not None
    except Exception:
        logger.warning(
            "verificação de intervenção no pré-requisito %s falhou",
            topico.id,
            exc_info=True,
        )
        return False


# Fase 5 (ADR-015 Etapa 3): pesos da camada estratégica — heurística
# transparente v1, nunca probabilidade. Urgência e lacuna dominam;
# revisões vencidas e importância declarada entram como reforço.
_RANK_PESOS = {"urgencia": 0.35, "lacuna": 0.35, "revisoes": 0.15, "importancia": 0.15}
_RANK_HORIZONTE_DIAS = 180


def rankear_jornadas(db: Session, *, hoje: date | None = None) -> list[dict]:
    """Ranking determinístico de atenção entre jornadas ativas (ADR-015 Etapa 3).

    Para cada jornada ativa: urgência (prazo), lacuna medida (snapshot
    com precedência sobre o domínio legado; desconhecida = neutra 0,5),
    cartões de revisão vencidos dos tópicos do plano, bloqueio sob
    demanda observado, importância declarada e sobreposição de conteúdo
    com outra jornada. Retorna lista ordenada (score desc) com os
    motivos legíveis — o código escolhe, o LLM nunca.
    """
    from athenai.profile.jornadas import jornadas_ativas

    hoje = hoje or date.today()
    jornadas = jornadas_ativas(db)
    itens: list[dict] = []

    textos_por_jornada: dict[int, set[str]] = {}
    dados: list[dict] = []
    for jornada in jornadas:
        plano = plano_ativo(db, journey_id=jornada.id)
        topicos = []
        if plano is not None:
            vistos: set[int] = set()
            for bloco in plano.sequencia:
                if bloco.topico_id is not None and bloco.topico_id not in vistos:
                    vistos.add(bloco.topico_id)
                    if bloco.topico is not None:
                        topicos.append(bloco.topico)
        textos = {(t.disciplina.nome if t.disciplina else "", t.texto) for t in topicos}
        textos_por_jornada[jornada.id] = {texto for _d, texto in textos}
        dados.append({"jornada": jornada, "plano": plano, "topicos": topicos})

    for item in dados:
        jornada, plano, topicos = item["jornada"], item["plano"], item["topicos"]
        motivos: list[str] = []

        if jornada.prazo is None:
            urgencia = 0.2
            motivos.append("sem prazo definido")
        else:
            dias = (jornada.prazo - hoje).days
            urgencia = max(0.1, min(1.0, 1.0 - dias / _RANK_HORIZONTE_DIAS)) if dias > 0 else 1.0
            motivos.append(f"prazo em {dias} dia(s)" if dias >= 0 else "prazo vencido")

        lacunas: list[float] = []
        for topico in topicos:
            valor = None
            try:
                from athenai.questions.integracao_memoria import (
                    snapshot_desempenho_por_assunto,
                )

                valor = snapshot_desempenho_por_assunto(db, topico.texto)
            except Exception:
                valor = None
            if valor is None and topico.dominio is not None:
                valor = topico.dominio
            if valor is not None:
                lacunas.append(1.0 - valor)
        if lacunas:
            lacuna_fator = max(0.0, min(1.0, sum(lacunas) / len(lacunas)))
            motivos.append(f"lacuna medida de {lacuna_fator:.0%}")
        else:
            lacuna_fator = 0.5
            motivos.append("sem medição ainda")

        chaves = {
            f"assunto:{t.disciplina.nome}:{t.texto}"
            for t in topicos
            if t.disciplina is not None
        }
        vencidos = 0
        if chaves:
            vencidos = len(
                db.execute(
                    select(SpacedRepetitionCard).where(
                        SpacedRepetitionCard.escopo_tipo == "assunto",
                        SpacedRepetitionCard.escopo_chave.in_(chaves),
                        SpacedRepetitionCard.proxima_revisao <= hoje,
                    )
                ).scalars().all()
            )
        revisoes_fator = min(vencidos / 10, 1.0)
        if vencidos:
            motivos.append(f"{vencidos} revisão(ões) vencida(s)")

        bloqueios = sum(
            1 for t in topicos if pre_requisitos_bloqueantes(db, t.id)
        )
        if bloqueios:
            motivos.append("bloqueio de pré-requisito observado")

        importancia = 1.0 / max(1, jornada.prioridade_declarada or 1)
        if (jornada.prioridade_declarada or 1) <= 1:
            motivos.append("prioridade declarada máxima")

        sobrepoe = any(
            textos_por_jornada[jornada.id] & outros
            for oid, outros in textos_por_jornada.items()
            if oid != jornada.id
        )
        if sobrepoe:
            motivos.append("conteúdo compartilhado com outra jornada")

        score = (
            _RANK_PESOS["urgencia"] * urgencia
            + _RANK_PESOS["lacuna"] * lacuna_fator
            + _RANK_PESOS["revisoes"] * revisoes_fator
            + _RANK_PESOS["importancia"] * importancia
            + (0.1 if bloqueios else 0.0)
            + (0.05 if sobrepoe else 0.0)
        )
        itens.append(
            {
                "journey_id": jornada.id,
                "nome": jornada.nome,
                "tipo": jornada.tipo,
                "prazo": jornada.prazo.isoformat() if jornada.prazo else None,
                "prioridade_declarada": jornada.prioridade_declarada,
                "plano_id": plano.id if plano else None,
                "score": round(min(score, 1.0), 4),
                "motivos": motivos,
            }
        )

    itens.sort(
        key=lambda i: (
            -i["score"],
            i["prazo"] is None,
            i["prazo"] or "9999-12-31",
            i["prioridade_declarada"],
            i["journey_id"],
        )
    )
    return itens


def atividade_sugerida_topico(db: Session, topico: Topic | None) -> str:
    """Atividade sugerida pelo estado de evidência do tópico (Fase 3.2).

    `diagnosticar` (sem medição) → `explicar`/`guiada` (dificuldade
    recorrente) → `independente` (evidência limitada) → `variacao`
    (evidência consistente: reteste em problema novo). Lê o snapshot
    mais recente da fundação quando existe; sem tabelas/snapshot, cai
    para as tentativas independentes legadas do tópico. Determinístico.
    """
    if topico is None:
        return "diagnosticar"
    valor, interpretacao = None, None
    try:
        from athenai.questions.integracao_memoria import (
            interpretacao_desempenho_por_assunto,
        )

        valor, interpretacao = interpretacao_desempenho_por_assunto(db, topico.texto)
    except Exception:
        logger.warning(
            "leitura de snapshot para atividade falhou (tópico %s)",
            topico.id,
            exc_info=True,
        )
    if interpretacao == "dificuldade_recorrente":
        return "guiada"
    if interpretacao == "evidencia_consistente":
        return "variacao"
    if interpretacao == "evidencia_limitada":
        return "independente"
    tentativas = _tentativas_independentes_topico(db, topico.id)
    if not tentativas:
        return "diagnosticar"
    taxa = sum(1 for t in tentativas if t.acerto) / len(tentativas)
    if len(tentativas) >= 2 and taxa >= 0.8:
        return "independente"
    return "guiada"


def pre_requisitos_bloqueantes(db: Session, topico_id: int | None) -> list[str]:
    """Pré-requisitos que EFETIVAMENTE bloqueiam a recomendação (Fase 2).

    Sob demanda: só bloqueia quem (a) teve dificuldade observada no
    dependente (`bloqueio_observado`) e (b) ainda não atingiu nem o
    critério mínimo de desbloqueio. Desbloqueado o pré-requisito, o
    dependente volta a disputar a fila pela prioridade por evidência —
    o reteste do alvo acontece naturalmente, sem exigir consolidação
    do pré-requisito antes de retomar o conteúdo-alvo.
    """
    if topico_id is None or not bloqueio_observado(db, topico_id):
        return []
    arestas = db.execute(
        select(TopicPreRequisito).where(TopicPreRequisito.topico_id == topico_id)
    ).scalars()
    bloqueantes: list[str] = []
    for aresta in arestas:
        pre = db.get(Topic, aresta.pre_requisito_id)
        if pre is not None and not _pre_requisito_desbloqueado(db, pre):
            bloqueantes.append(pre.texto)
    return bloqueantes


def encerrar_bloco(
    db: Session,
    block_id: int | None = None,
    *,
    resultado: str,
    motivo: str | None = None,
    agora: datetime | None = None,
) -> StudyBlock:
    """Encerra a atividade do bloco.

    - `concluido`: fecha a sessão (se houver) e AVANÇA para o próximo —
      exceto sem a evidência mínima do tópico (Etapa 1 da ADR-015): nesse
      caso vira `interrompido` com aviso honesto em `justificativa`;
    - `interrompido`: fecha a sessão e NÃO avança — o ciclo volta exatamente
      a este bloco. Exige sessão aberta.
    """
    if resultado not in RESULTADOS_SESSAO:
        raise ErroCiclo(
            f"resultado inválido: {resultado!r} (use {', '.join(RESULTADOS_SESSAO)})"
        )

    plano = plano_ativo(db)
    if plano is None:
        raise ErroCiclo("nenhum ciclo ativo")
    bloco = _bloco_alvo(db, plano, block_id)
    if bloco.estado in _ESTADOS_FINALIZADOS:
        raise ErroCiclo(f"bloco já finalizado com estado '{bloco.estado}'")

    sessao = _sessao_aberta_do_bloco(db, bloco)
    if resultado == "interrompido" and sessao is None:
        raise ErroCiclo(
            "não há sessão em andamento neste bloco — interromper exige "
            "uma sessão aberta"
        )

    fim = _como_utc(agora or _utcnow()) if sessao is not None else None
    minutos = (
        max(0, int(round((fim - _como_utc(sessao.inicio)).total_seconds() / 60)))
        if sessao is not None
        else None
    )

    if resultado == "concluido":
        # R8 (pós-freeze 20/12/2026): concluir AVANÇA a sequência, então
        # exige prova de estudo — sessão aberta no bloco E pelo menos uma
        # evidência nela (tentativa vinculada, dificuldade ou tempo).
        # Recusa ANTES de qualquer escrita (nada é gravado, nada avança).
        if sessao is None:
            raise ErroCiclo(
                "não há sessão aberta neste bloco — concluir exige ter "
                "estudado aqui: inicie a sessão antes de encerrar; sem "
                "sessão, interrompa ou pule o bloco."
            )
        tentativas = len(
            list(
                db.execute(
                    select(Attempt).where(Attempt.study_session_id == sessao.id)
                ).scalars()
            )
        )
        dificuldades = len(
            list(
                db.execute(
                    select(StudyDifficulty).where(
                        StudyDifficulty.session_id == sessao.id
                    )
                ).scalars()
            )
        )
        if tentativas == 0 and dificuldades == 0 and (minutos or 0) < 1:
            raise ErroCiclo(
                "bloco sem evidência de estudo: esta sessão tem "
                f"{tentativas} tentativa(s) vinculada(s), {dificuldades} "
                f"dificuldade(s) e {minutos} min. Concluir só avanca com "
                "prova de estudo — resolva questões do assunto (passo 2) ou "
                "registre uma dificuldade (passo 3); para sair sem avançar, "
                "interrompa."
            )

        # Etapa 1 da ADR-015 — progressão por evidência: sem a evidência
        # mínima do tópico, `concluido` VIRA `interrompido` com aviso
        # honesto (não avança em silêncio sobre conteúdo não praticado;
        # o estudante pode pular com justificativa se quiser seguir).
        aviso = aviso_conclusao_sem_evidencia(db, bloco, agora=fim)
        if aviso is not None:
            resultado = "interrompido"
            motivo = f"{motivo} — {aviso}" if motivo else aviso

    if sessao is not None:
        sessao.fim = fim
        sessao.estado = "encerrada"
        sessao.resultado = resultado
        if motivo:
            sessao.motivo = motivo
        sessao.minutos = minutos
        bloco.duracao_realizada_min += minutos

    bloco.estado = resultado
    if motivo:
        bloco.justificativa = motivo

    if resultado == "concluido":
        # Etapa 2: estudar move o tópico de `novo` para `em_desenvolvimento`
        # — nunca para `consolidado` (aprender não é ter estudado).
        # Etapa 1 da ADR-015 — pré-requisito: a conclusão NÃO promove o
        # estado pedagógico do tópico dependente enquanto o pré-requisito
        # não atingir o critério. Estudar continua livre (sessão,
        # tentativas e dificuldade funcionam); só a consolidação fica
        # retida até a base + segunda evidência do pré-requisito.
        if not pre_requisitos_pendentes(db, bloco.topico_id):
            _avancar_estado_topico(db, bloco)
        # Fase 2 (sob demanda): com dificuldade observada neste tópico e
        # pré-requisito ainda sem evidência mínima, o encerramento avisa
        # o bloqueio e orienta estudar só o pré-requisito — depois o
        # dependente volta à fila para reteste (sem exigir consolidação).
        bloqueantes = pre_requisitos_bloqueantes(db, bloco.topico_id)
        if bloqueantes:
            aviso_bloqueio = (
                f"Bloqueio observado: pré-requisito(s) "
                f"{', '.join(bloqueantes)} ainda sem evidência mínima — "
                "estude-os e retome este conteúdo."
            )
            bloco.justificativa = (
                f"{bloco.justificativa} — {aviso_bloqueio}"
                if bloco.justificativa
                else aviso_bloqueio
            )
        # Dificuldade registrada aqui vira recomendação de retomada/reforço
        # no fim da sequência (cenário 8), sem travar o ciclo no assunto.
        _recomendar_reforco(db, plano, bloco)

    # Etapa 3 integrada: ao encerrar, o domínio medido pelas tentativas
    # feitas durante a sessão é recalculado e as prioridades por evidência
    # são refeitas ANTES do ponteiro — o próximo bloco já nasce da regra
    # única (estado → evidência → ordem). Sem tentativas novas, os valores
    # persistem e `proximo_bloco` cai na ordem original.
    atualizar_dominio_todos_topicos(db, plano)

    # Fundação 0030 (Fase 1): snapshot imutável das competências do tópico
    # ANTES de recalcular as prioridades — a prioridade passa a ler o
    # desempenho do snapshot mais recente quando ele existe (ver
    # `calcular_prioridade_evidencia`). Em savepoint: falha aqui nunca
    # derruba o encerramento do bloco.
    try:
        with db.begin_nested():
            from athenai.questions.integracao_memoria import (
                gerar_snapshots_para_topico,
            )

            if bloco.topico is not None:
                gerar_snapshots_para_topico(db, bloco.topico.texto)
    except Exception:
        logger.warning(
            "snapshot por competência falhou ao encerrar bloco %s",
            bloco.id,
            exc_info=True,
        )

    recalcular_prioridades_evidencia(db, plano)

    # Aqui está a regra que impede avanço silencioso: o ponteiro é sempre
    # recalculado a partir do estado real. Interrompido → o próprio bloco
    # continua sendo o próximo.
    _atualizar_ponteiro(db, plano)
    db.flush()
    return bloco


def resumir_sessao(db: Session, sessao: StudySession) -> dict:
    """Resumo factual de UMA sessão encerrada (prompt 02, lote 7).

    Só conta o que está gravado: tentativas VINCULADAS a esta sessão
    (contexto de execução do ADR-010 §7 — tentativas independentes do
    mesmo assunto não entram), causas dos erros com análise e as
    dificuldades registradas nela. Tempo vem de `sessao.minutos`
    (relógio do encerramento), nunca de presença inferida. Sem LLM.
    """
    bloco = db.get(StudyBlock, sessao.block_id)
    tentativas = list(
        db.execute(
            select(Attempt)
            .where(Attempt.study_session_id == sessao.id)
            .order_by(Attempt.id)
        ).scalars()
    )
    causas: dict[str, int] = {}
    for t in tentativas:
        if t.acerto is False and t.erro is not None and t.erro.causa:
            causas[t.erro.causa] = causas.get(t.erro.causa, 0) + 1

    dificuldades = [
        d.motivo
        for d in _dificuldades_do_bloco(db, bloco)
        if bloco is not None and d.session_id == sessao.id
    ] if bloco is not None else []

    return {
        "rotulo": _rotulo(bloco),
        "resultado": sessao.resultado,
        "minutos": sessao.minutos or 0,
        "tentativas_total": len(tentativas),
        "acertos": sum(1 for t in tentativas if t.acerto is True),
        "erros": sum(1 for t in tentativas if t.acerto is False),
        "pulos": sum(1 for t in tentativas if t.acerto is None),
        "causas": causas,
        "dificuldades": dificuldades,
    }


def resumo_sessao_texto(resumo: dict) -> str:
    """Linha legível do resumo da sessão (terminal e mensagens)."""
    partes = [f"Resumo da sessão: {resumo['minutos']} min"]
    if resumo["tentativas_total"]:
        partes.append(
            f"{resumo['tentativas_total']} tentativa(s) vinculadas "
            f"({resumo['acertos']} acerto(s), {resumo['erros']} erro(s), "
            f"{resumo['pulos']} pulo(s))"
        )
    else:
        partes.append("nenhuma tentativa vinculada")
    if resumo["causas"]:
        causas = ", ".join(
            f"{c} ×{n}" for c, n in sorted(resumo["causas"].items())
        )
        partes.append(f"causas dos erros: {causas}")
    if resumo["dificuldades"]:
        partes.append(f"{len(resumo['dificuldades'])} dificuldade(s) registrada(s)")
    return " · ".join(partes) + "."


def adiar_bloco(
    db: Session,
    block_id: int | None = None,
    *,
    motivo: str | None = None,
) -> StudyBlock:
    """Tira o bloco da frente; ele volta para a fila depois dos pendentes."""
    plano = plano_ativo(db)
    if plano is None:
        raise ErroCiclo("nenhum ciclo ativo")
    bloco = _bloco_alvo(db, plano, block_id)
    if bloco.estado in _ESTADOS_FINALIZADOS:
        raise ErroCiclo(f"bloco já finalizado com estado '{bloco.estado}'")
    if _sessao_aberta_do_bloco(db, bloco) is not None:
        raise ErroCiclo("encerre a sessão antes de adiar este bloco")

    bloco.estado = "adiado"
    if motivo:
        bloco.justificativa = motivo
    _atualizar_ponteiro(db, plano)
    db.flush()
    return bloco


def pular_bloco(
    db: Session,
    block_id: int | None = None,
    *,
    motivo: str,
) -> StudyBlock:
    """Descarta o bloco — exige justificativa e preserva o histórico."""
    if not motivo or not motivo.strip():
        raise ErroCiclo("pular um bloco exige uma justificativa")
    plano = plano_ativo(db)
    if plano is None:
        raise ErroCiclo("nenhum ciclo ativo")
    bloco = _bloco_alvo(db, plano, block_id)
    if bloco.estado in _ESTADOS_FINALIZADOS:
        raise ErroCiclo(f"bloco já finalizado com estado '{bloco.estado}'")
    if _sessao_aberta_do_bloco(db, bloco) is not None:
        raise ErroCiclo("encerre a sessão antes de pular este bloco")

    bloco.estado = "pulado"
    bloco.justificativa = motivo.strip()
    _atualizar_ponteiro(db, plano)
    db.flush()
    return bloco


# ---------- Estados pedagógicos, dificuldades e revisões (Etapa 2) ----------


def _avancar_estado_topico(db: Session, bloco: StudyBlock) -> None:
    """Avança o tópico do bloco ao estudar/registrar dificuldade (ver abaixo)."""
    _avancar_estado_do_topico(db, bloco.topico_id)


def _avancar_estado_do_topico(db: Session, topico_id: int | None) -> None:
    """`novo` ou `nao_avaliado` → `em_desenvolvimento` quando o tópico é estudado.

    `consolidado` **nunca** é definido aqui: estudar não é ter aprendido
    (cenário 7) — promover depende de evidência de domínio (Etapa 3).

    Ambos `novo` (tópico nunca iniciado no AthenAI) e `nao_avaliado` (tópico
    legado sem evidências no sistema) progridem para `em_desenvolvimento`
    ao registrar estudo ou dificuldade.
    """
    if topico_id is None:
        return
    topico = db.get(Topic, topico_id)
    if topico is None:
        return
    if topico.estado_pedagogico in ("novo", "nao_avaliado"):
        topico.estado_pedagogico = "em_desenvolvimento"


def _resolver_alvo_dificuldade(
    db: Session,
    plano: PreparationPlan,
    bloco: StudyBlock,
    disciplina: str | None,
    topico: str | None,
) -> tuple[str, str | None, int | None]:
    """Resolve a disciplina/tópico da dificuldade (padrão: os do bloco).

    Quando o estudante informa outro alvo (ex.: dificuldade de Raciocínio
    percebida durante um bloco de Informática), o alvo precisa existir no
    cargo do ciclo; nunca inventa tópico fora do edital.
    """
    disc_informada = disciplina.strip() if isinstance(disciplina, str) else ""
    top_informado = topico.strip() if isinstance(topico, str) else ""
    if not disc_informada and not top_informado:
        return bloco.disciplina_nome, bloco.topico_texto, bloco.topico_id

    pos = db.get(Position, plano.position_id)
    if pos is None:
        raise ErroCiclo("cargo do ciclo não encontrado para resolver a dificuldade")

    alvo_disc = _normalizar(disc_informada) if disc_informada else None
    alvo_top = _normalizar(top_informado) if top_informado else None

    disciplinas = [
        d for d in pos.disciplinas
        if alvo_disc is None or _normalizar(d.nome) == alvo_disc
    ]
    if alvo_disc is not None and not disciplinas:
        raise ErroCiclo(
            f"disciplina «{disc_informada}» não pertence ao edital deste ciclo"
        )

    if alvo_top is not None:
        candidatos = [
            (disc, top)
            for disc in disciplinas
            for top in disc.topicos
            if _normalizar(top.texto) == alvo_top
        ]
        if not candidatos:
            onde = f" na disciplina «{disc_informada}»" if disc_informada else ""
            raise ErroCiclo(
                f"tópico «{top_informado}» não encontrado{onde} neste ciclo"
            )
        nomes = {(disc.nome, top.texto) for disc, top in candidatos}
        if len(nomes) > 1:
            raise ErroCiclo(
                f"tópico «{top_informado}» existe em mais de uma disciplina — "
                "informe também a disciplina da dificuldade"
            )
        disc, top = candidatos[0]
        return disc.nome, top.texto, top.id

    if len(disciplinas) > 1:
        raise ErroCiclo(f"disciplina «{disc_informada}» ambígua no edital")
    disc = disciplinas[0]
    # Disciplina do próprio bloco sem tópico informado: mantém o tópico atual.
    if _normalizar(bloco.disciplina_nome) == _normalizar(disc.nome):
        top = db.get(Topic, bloco.topico_id) if bloco.topico_id is not None else None
        if top is not None and top.discipline_id == disc.id:
            return disc.nome, top.texto, top.id
    return disc.nome, None, None


def registrar_dificuldade(
    db: Session,
    block_id: int | None = None,
    *,
    motivo: str,
    disciplina: str | None = None,
    topico: str | None = None,
) -> StudyDifficulty:
    """Registra dificuldade na sessão aberta do bloco (cenário 7).

    A dificuldade fica ligada ao bloco, à sessão e ao alvo informado
    (`disciplina`/`topico`; padrão: os do bloco). É histórico preservado
    (retomadas não apagam registros anteriores) e move o tópico do alvo de
    `novo` ou `nao_avaliado` para `em_desenvolvimento` — nunca para
    `consolidado`.
    """
    if not motivo or not motivo.strip():
        raise ErroCiclo("registrar dificuldade exige um motivo")

    plano = plano_ativo(db)
    if plano is None:
        raise ErroCiclo("nenhum ciclo ativo")
    bloco = _bloco_alvo(db, plano, block_id)
    if bloco.estado in _ESTADOS_FINALIZADOS:
        raise ErroCiclo(f"bloco já finalizado com estado '{bloco.estado}'")
    sessao = _sessao_aberta_do_bloco(db, bloco)
    if sessao is None:
        raise ErroCiclo(
            "inicie uma sessão antes de registrar dificuldade neste bloco"
        )

    disciplina_nome, topico_texto, topico_id = _resolver_alvo_dificuldade(
        db, plano, bloco, disciplina, topico
    )
    dificuldade = StudyDifficulty(
        block_id=bloco.id,
        session_id=sessao.id,
        topico_id=topico_id,
        disciplina_nome=disciplina_nome,
        topico_texto=topico_texto,
        motivo=motivo.strip(),
    )
    db.add(dificuldade)
    _avancar_estado_do_topico(db, topico_id)
    db.flush()

    # Fase 3.5 (consolidação): a dificuldade entra na sequência como
    # intervenção registrada — savepoint, nunca derruba o registro.
    try:
        with db.begin_nested():
            from athenai.questions.integracao_memoria import (
                registrar_intervencao_dificuldade,
            )

            registrar_intervencao_dificuldade(db, dificuldade)
    except Exception:
        logger.warning(
            "intervenção de dificuldade falhou (sessão %s)",
            dificuldade.session_id,
            exc_info=True,
        )
    return dificuldade


def _dificuldades_do_bloco(db: Session, bloco: StudyBlock) -> list[StudyDifficulty]:
    stmt = (
        select(StudyDifficulty)
        .where(StudyDifficulty.block_id == bloco.id)
        .order_by(StudyDifficulty.id)
    )
    return list(db.execute(stmt).scalars())


def _recomendar_reforco(
    db: Session, plano: PreparationPlan, bloco: StudyBlock
) -> StudyBlock | None:
    """Com dificuldade registrada, acrescenta `reforco` no fim da sequência.

    É a "recomendação de retomada ou reforço" do cenário 8: o assunto difícil
    continua pendente (com um bloco próprio), mas o ciclo avança — o
    estudante não é obrigado a permanecer no mesmo assunto.

    O reforço segue o ALVO da dificuldade (`disciplina_nome`/`topico_texto`
    registrados), não necessariamente a disciplina do bloco em que ela foi
    relatada. Sem alvo explícito, o alvo é o próprio bloco (comportamento
    original). Um reforço em aberto para o mesmo alvo não é duplicado.
    """
    dificuldades = _dificuldades_do_bloco(db, bloco)
    if not dificuldades:
        return None

    abertos = [
        b for b in db.execute(
            select(StudyBlock).where(
                StudyBlock.plano_id == plano.id,
                StudyBlock.tipo == "reforco",
                StudyBlock.estado.notin_(_ESTADOS_FINALIZADOS),
            )
        ).scalars()
    ]
    vistos: set[tuple[str, str | None]] = set()
    criado: StudyBlock | None = None
    pos = db.get(Position, plano.position_id)
    proxima_ordem = max((b.ordem for b in plano.sequencia), default=0) + 1

    for dificuldade in dificuldades:
        alvo = (
            _normalizar(dificuldade.disciplina_nome),
            _normalizar(dificuldade.topico_texto)
            if dificuldade.topico_texto
            else None,
        )
        if alvo in vistos:
            continue
        vistos.add(alvo)
        ja_existe = any(
            (
                _normalizar(b.disciplina_nome),
                _normalizar(b.topico_texto) if b.topico_texto else None,
            ) == alvo
            for b in abertos
        )
        if ja_existe:
            continue

        topico = (
            db.get(Topic, dificuldade.topico_id)
            if dificuldade.topico_id is not None
            else None
        )
        discipline_id = topico.discipline_id if topico is not None else None
        if discipline_id is None and pos is not None:
            for disc in pos.disciplinas:
                if _normalizar(disc.nome) == alvo[0]:
                    discipline_id = disc.id
                    break

        recomendado = StudyBlock(
            plano=plano,
            ordem=proxima_ordem,
            tipo="reforco",
            disciplina_nome=dificuldade.disciplina_nome,
            topico_texto=dificuldade.topico_texto,
            discipline_id=discipline_id,
            topico_id=dificuldade.topico_id,
            duracao_planejada_min=DURACAO_PADRAO_MIN,
            estado="pendente",
            justificativa=(
                "Retomada recomendada: dificuldade registrada em "
                f"{date.today().isoformat()} em "
                f"«{dificuldade.disciplina_nome}»"
                + (
                    f" — {dificuldade.topico_texto}"
                    if dificuldade.topico_texto
                    else ""
                )
            ),
        )
        db.add(recomendado)
        db.flush()
        abertos.append(recomendado)
        proxima_ordem += 1
        criado = recomendado
    return criado


def _normalizar(texto: str) -> str:
    """Minúsculas e sem acento — casa 'Porcentagem' com 'porcentagem'."""
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFD", texto)
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(sem_acento.casefold().split())


def _interpretar_cartao(card) -> tuple[str | None, str | None]:
    """`(disciplina, assunto)` de um cartão SM-2 (`assunto:Disciplina:Assunto`)."""
    if card.escopo_tipo != "assunto":
        return None, None
    partes = (card.escopo_chave or "").split(":", 2)
    if len(partes) != 3:
        return None, None
    _, disciplina, assunto = partes
    disciplina, assunto = disciplina.strip(), assunto.strip()
    if not disciplina or not assunto:
        return None, None
    return disciplina, assunto


def _topic_para_assunto(
    db: Session, disciplina: str, topico: str
) -> Topic | None:
    """Casa o assunto do cartão com um `Topic` real (normalizado)."""
    alvo_disciplina = _normalizar(disciplina)
    alvo_topico = _normalizar(topico)
    for t in db.scalars(select(Topic)):
        if _normalizar(t.texto) != alvo_topico:
            continue
        if t.disciplina is not None and _normalizar(t.disciplina.nome) == alvo_disciplina:
            return t
    return None


def _revisao_coberta(db: Session, plano: PreparationPlan, card) -> bool:
    """Idempotência da sincronização: este cartão já tem atividade?

    - bloco em aberto (pendente/em andamento/interrompido/adiado) → coberto;
    - bloco concluído criado **na vigência atual** da revisão (mesma data
      de vencimento) → coberto (não refaz a cada chamada);
    - revisão vencida de novo mais tarde → não coberto → nova atividade,
      preservando a anterior no histórico.
    """
    for b in plano.sequencia:
        if b.card_id != card.id or b.estado == "pulado":
            continue
        if b.estado not in _ESTADOS_FINALIZADOS:
            return True
        if b.criado_em is not None:
            if _como_utc(b.criado_em).date() >= card.proxima_revisao:
                return True
    return False


def sincronizar_revisoes(db: Session) -> list[StudyBlock]:
    """Inclui revisões SM-2 vencidas como atividades próprias (cenário 9).

    Reaproveita `obter_revisoes_pendentes` (mecanismo de revisão já
    existente) — não cria um segundo. Idempotente; só acrescenta o que
    ainda não está na sequência e nunca mexe no cartão nem no histórico.
    """
    from athenai.questions.tentativas import obter_revisoes_pendentes

    plano = plano_ativo(db)
    if plano is None:
        raise ErroCiclo("nenhum ciclo ativo")

    criados: list[StudyBlock] = []
    proxima_ordem = max((b.ordem for b in plano.sequencia), default=0) + 1

    for card in obter_revisoes_pendentes(db):
        if _revisao_coberta(db, plano, card):
            continue
        disciplina, assunto = _interpretar_cartao(card)
        if disciplina is None:
            continue  # cartão sem chave interpretável: sem atividade a criar
        topico = _topic_para_assunto(db, disciplina, assunto)
        bloco = StudyBlock(
            plano=plano,
            ordem=proxima_ordem,
            tipo="revisao",
            disciplina_nome=disciplina,
            topico_texto=assunto,
            discipline_id=topico.discipline_id if topico is not None else None,
            topico_id=topico.id if topico is not None else None,
            card_id=card.id,
            duracao_planejada_min=DURACAO_REVISAO_MIN,
            estado="pendente",
            justificativa=(
                f"Revisão espaçada vencida em "
                f"{card.proxima_revisao.isoformat()} (SM-2 — mecanismo existente)"
            ),
        )
        db.add(bloco)
        criados.append(bloco)
        proxima_ordem += 1

    db.flush()
    # sem blocos em aberto, a revisão passa a ser o próximo
    _atualizar_ponteiro(db, plano)
    db.flush()
    return criados


def concluir_ciclo(db: Session) -> PreparationPlan:
    """Encerra o ciclo — só com todos os blocos resolvidos."""
    plano = plano_ativo(db)
    if plano is None:
        raise ErroCiclo("nenhum ciclo ativo")
    abertos = [
        b for b in plano.sequencia if b.estado not in _ESTADOS_FINALIZADOS
    ]
    if abertos:
        raise ErroCiclo(
            f"{len(abertos)} bloco(s) ainda em aberto — conclua, interrompa, "
            "adi ou pule cada um antes de encerrar o ciclo"
        )
    plano.estado = "concluido"
    plano.bloco_atual_id = None
    db.flush()
    return plano


# ---------- Etapa 3: Domínio, Retenção, Transferência e Priorização (ADR-010) ----------
#
# Cenários:
#  10. Domínio exige acertos independentes + retenção (reaplicação) + transferência (variações)
#  11. Priorização por lacuna medida × peso × tempo restante (não por "dificuldade declarada")
#  12. Retenção medida por reaplicação após intervalo
#  13. Transferência medida por acerto em variação de questão
#  14. Ajuste de plano recalcula horas/dias com base em desempenho real
#
# Regras:
# - Ausência de evidência = None (nunca domínio presumido).
# - Domínio = combinação ponderada: independentes (50%) + retenção (30%) + transferência (20%)
# - Retenção = acerto em reaplicação após intervalo mínimo (ex.: 3 dias)
# - Transferência = acerto em questões diferentes do mesmo assunto (variações)
# - Prioridade = (1 - dominio) * peso * urgencia; urgencia = dias_restantes / horizonte
# - Ajuste de plano = recalcula horas restantes com ritmo real e domínio medido


# Limiares de evidência (configuráveis, mas em código — não em prompt)
_MIN_TENTATIVAS_INDEPENDENTES = 3      # mínimo para considerar domínio por acertos
# Amostra mínima para o aviso de "evidência fraca" no ranking (Etapa 1 da
# ADR-015, correção da lacuna #1/B2b da auditoria): abaixo disso a lacuna
# medida é ruído — o aviso é de transparência, a ordem não muda (B2c).
_AMOSTRA_MINIMA_EVIDENCIA_FRACA = _MIN_TENTATIVAS_INDEPENDENTES
_MIN_TENTATIVAS_RETENCAO = 2           # mínimo de pares (antes/depois) para retenção
_MIN_TENTATIVAS_TRANSFERENCIA = 2      # mínimo de questões diferentes para transferência
_INTERVALO_MINIMO_RETENCAO_DIAS = 3    # intervalo mínimo entre tentativas para contar como retenção

# Pesos na composição do domínio
_PESO_INDEPENDENTES = 0.5
_PESO_RETENCAO = 0.3
_PESO_TRANSFERENCIA = 0.2


def _tentativas_independentes_topico(db: Session, topico_id: int) -> list[Attempt]:
    """Tentativas independentes/avaliação ligadas ao tópico (via questão.assunto)."""
    # Buscar tópico para obter o assunto
    topico = db.get(Topic, topico_id)
    if topico is None:
        return []
    
    # O Topic tem `texto` que corresponde ao assunto da questão
    assunto = topico.texto
    disciplina = topico.disciplina.nome if topico.disciplina else None
    
    stmt = (
        select(Attempt)
        .join(Question)
        .where(Attempt.acerto.is_not(None))
        .where(Attempt.nivel_assistencia.in_(["independente", "avaliacao"]))
        .where(Question.assunto == assunto)
    )
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)
    
    return list(db.execute(stmt.order_by(Attempt.data)).scalars())


def _calcular_dominio_independentes(tentativas: list[Attempt]) -> float | None:
    """Taxa de acerto em tentativas independentes (cenário 10 - parte 1).
    
    Retorna None se amostra < _MIN_TENTATIVAS_INDEPENDENTES.
    """
    if len(tentativas) < _MIN_TENTATIVAS_INDEPENDENTES:
        return None
    acertos = sum(1 for t in tentativas if t.acerto)
    return acertos / len(tentativas)


def _calcular_retencao(tentativas: list[Attempt]) -> float | None:
    """Retenção medida por reaplicação após intervalo (cenário 12).
    
    Procura pares de tentativas no mesmo assunto separadas por >= 
    _INTERVALO_MINIMO_RETENCAO_DIAS dias. Conta quantas vezes o acerto
    se manteve na segunda tentativa do par.
    
    Retorna None se pares válidos < _MIN_TENTATIVAS_RETENCAO.
    """
    if len(tentativas) < 2:
        return None
    
    pares_validos = 0
    retencoes = 0
    
    for i in range(len(tentativas) - 1):
        t1 = tentativas[i]
        t2 = tentativas[i + 1]

        if t1.data is None or t2.data is None:
            continue
        # SQLite devolve datetime naive; objetos frescos em memória são
        # aware — normalizar dos dois lados (encerrar com tentativas
        # vinculadas quebrava aqui com TypeError de fuso misto).
        delta_dias = (_como_utc(t2.data) - _como_utc(t1.data)).days
        if delta_dias >= _INTERVALO_MINIMO_RETENCAO_DIAS:
            pares_validos += 1
            # Retenção: acertou na primeira E acertou na segunda após intervalo
            if t1.acerto and t2.acerto:
                retencoes += 1
    
    if pares_validos < _MIN_TENTATIVAS_RETENCAO:
        return None
    
    return retencoes / pares_validos


def _calcular_transferencia(db: Session, topico_id: int) -> float | None:
    """Transferência medida por acerto em variação de questão (cenário 13).
    
    Conta questões DIFERENTES do mesmo assunto onde houve tentativa
    independente/avaliação. Se o estudante acerta questões variadas,
    demonstra transferência.
    
    Retorna None se questões distintas < _MIN_TENTATIVAS_TRANSFERENCIA.
    """
    topico = db.get(Topic, topico_id)
    if topico is None:
        return None
    
    assunto = topico.texto
    disciplina = topico.disciplina.nome if topico.disciplina else None
    
    stmt = (
        select(Attempt)
        .join(Question)
        .where(Attempt.acerto.is_not(None))
        .where(Attempt.nivel_assistencia.in_(["independente", "avaliacao"]))
        .where(Question.assunto == assunto)
    )
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)
    
    tentativas = list(db.execute(stmt).scalars())
    
    # Agrupar por questão distinta
    questoes_distintas: dict[int, list[Attempt]] = {}
    for t in tentativas:
        questoes_distintas.setdefault(t.question_id, []).append(t)
    
    if len(questoes_distintas) < _MIN_TENTATIVAS_TRANSFERENCIA:
        return None
    
    # Para cada questão, considerar a melhor tentativa (última independente)
    acertos_questoes = 0
    for q_id, t_list in questoes_distintas.items():
        # Pega a última tentativa independente/avaliação desta questão
        ultima = max(t_list, key=lambda x: x.data)
        if ultima.acerto:
            acertos_questoes += 1
    
    return acertos_questoes / len(questoes_distintas)


def calcular_dominio_topico(db: Session, topico_id: int) -> float | None:
    """Domínio consolidado do tópico (cenário 10).
    
    Combina três evidências ponderadas:
    - Acertos independentes (50%): taxa em tentativas independentes/avaliação
    - Retenção (30%): manutenção do acerto após intervalo mínimo
    - Transferência (20%): acerto em questões variadas do mesmo assunto
    
    Requer evidência de acertos independentes (base) + pelo menos uma outra
    evidência. Se NENHUMA evidência tem amostra mínima → retorna None (não 0.5).
    """
    tentativas = _tentativas_independentes_topico(db, topico_id)
    
    if not tentativas:
        return None
    
    # 1. Independentes (base obrigatória)
    dom_ind = _calcular_dominio_independentes(tentativas)
    if dom_ind is None:
        return None  # Sem base de independentes → não calcula domínio
    
    comps = [dom_ind]
    pesos = [_PESO_INDEPENDENTES]
    
    # 2. Retenção (opcional)
    ret = _calcular_retencao(tentativas)
    if ret is not None:
        comps.append(ret)
        pesos.append(_PESO_RETENCAO)
    
    # 3. Transferência (opcional)
    trans = _calcular_transferencia(db, topico_id)
    if trans is not None:
        comps.append(trans)
        pesos.append(_PESO_TRANSFERENCIA)
    
    # Normalizar pesos para somar 1
    total_peso = sum(pesos)
    pesos_norm = [p / total_peso for p in pesos]
    
    dominio = sum(c * w for c, w in zip(comps, pesos_norm))
    return round(dominio, 3)


def atualizar_dominio_topico(db: Session, topico_id: int) -> float | None:
    """Calcula e persiste domínio, retenção e transferência do tópico.

    As três colunas guardam exatamente o que foi medido (None = sem
    amostra mínima) — antes retenção/transferência eram calculadas só
    para compor o domínio e nunca persistidas (prompt 01, lote 4).
    """
    dominio = calcular_dominio_topico(db, topico_id)
    topico = db.get(Topic, topico_id)
    if topico is not None:
        topico.dominio = dominio
        tentativas = _tentativas_independentes_topico(db, topico_id)
        topico.retencao = _calcular_retencao(tentativas)
        topico.transferencia = _calcular_transferencia(db, topico_id)
        db.flush()
    return dominio


def atualizar_dominio_todos_topicos(db: Session, plano: PreparationPlan) -> dict[int, float | None]:
    """Atualiza domínio de todos os tópicos do ciclo ativo.
    
    Retorna dict {topico_id: dominio} apenas dos tópicos que têm blocos no ciclo.
    """
    resultado = {}
    for bloco in plano.sequencia:
        if bloco.topico_id is not None and bloco.topico_id not in resultado:
            resultado[bloco.topico_id] = atualizar_dominio_topico(db, bloco.topico_id)
    return resultado


def calcular_prioridade_evidencia(
    db: Session,
    plano: PreparationPlan,
    topico_id: int,
    disciplina_nome: str,
    peso_disciplina: float,
) -> float | None:
    """Prioridade por evidência: lacuna × peso × urgência (cenário 11).
    
    lacuna = 1 - dominio (se dominio=None, não calcula — retorna None)
    peso = peso da disciplina no edital
    urgencia = dias_restantes / horizonte_total (horizonte = dias da prova - hoje_inicio)
    
    Retorna None se não há domínio medido (evita priorizar por "dificuldade declarada").
    """
    topico = db.get(Topic, topico_id)
    if topico is None:
        return None

    # Fase 1 (fundação 0030): o desempenho do snapshot mais recente da
    # competência do tópico tem precedência sobre o domínio legado
    # persistido; sem snapshot (ou sem tabelas), vale o legado.
    dominio = topico.dominio
    try:
        from athenai.questions.integracao_memoria import (
            snapshot_desempenho_por_assunto,
        )

        do_snapshot = snapshot_desempenho_por_assunto(db, topico.texto)
        if do_snapshot is not None:
            dominio = do_snapshot
    except Exception:
        logger.warning(
            "leitura de snapshot para prioridade falhou (tópico %s)",
            topico_id,
            exc_info=True,
        )
    if dominio is None:
        return None

    lacuna = 1.0 - dominio
    
    # Urgência: quão perto da prova estamos, normalizado pelo horizonte total
    if plano.dias_restantes <= 0:
        urgencia = 1.0
    else:
        horizonte_total = (plano.data_prova - plano.data_inicio).days
        if horizonte_total <= 0:
            urgencia = 1.0
        else:
            urgencia = 1.0 - (plano.dias_restantes / horizonte_total)
            urgencia = max(0.1, min(1.0, urgencia))  # clamp 0.1-1.0
    
    prioridade = lacuna * peso_disciplina * urgencia
    return round(prioridade, 4)


def recalcular_prioridades_evidencia(db: Session, plano: PreparationPlan) -> dict[int, float | None]:
    """Recalcula prioridade_evidencia de todos os tópicos do ciclo.
    
    Usa os pesos das disciplinas do plano. Retorna {topico_id: prioridade}.
    """
    # Mapear disciplina -> peso
    pesos = {}
    pos = db.get(Position, plano.position_id)
    if pos is not None:
        for disc in pos.disciplinas:
            pesos[disc.nome] = disc.peso or 1.0
    
    resultado = {}
    for bloco in plano.sequencia:
        if bloco.topico_id is not None and bloco.topico_id not in resultado:
            prioridade = calcular_prioridade_evidencia(
                db, plano, bloco.topico_id,
                bloco.disciplina_nome,
                pesos.get(bloco.disciplina_nome, 1.0)
            )
            # Grava também None: domínio que volta a não-medido limpa a
            # prioridade obsoleta (senão ordena por evidência morta).
            topico = db.get(Topic, bloco.topico_id)
            if topico is not None:
                topico.prioridade_evidencia = prioridade
            resultado[bloco.topico_id] = prioridade
    
    db.flush()
    return resultado


def ajustar_plano_desempenho_real(db: Session, plano: PreparationPlan) -> dict:
    """Ajuste de plano baseado em desempenho real (cenário 14).
    
    NÃO reescreve o planejamento reverso — apenas calcula projeção ajustada:
    - Ritmo real = tempo_realizado / tempo_planejado (dos blocos concluídos)
    - Domínio médio dos tópicos estudados
    - Projeção: horas restantes / ritmo_real = dias necessários
    - Compara com dias_restantes reais
    
    Retorna dict com métricas de ajuste para a interface.
    """
    blocos_concluidos = [b for b in plano.sequencia if b.estado == "concluido"]
    if not blocos_concluidos:
        return {
            "ritmo_real": None,
            "dominio_medio": None,
            "horas_restantes_projetadas": None,
            "dias_necessarios_projetados": None,
            "dias_restantes": plano.dias_restantes,
            "alerta": "Nenhum bloco concluído ainda — sem base para ajuste",
        }
    
    # Ritmo real
    tempo_planejado = sum(b.duracao_planejada_min for b in blocos_concluidos)
    tempo_realizado = sum(b.duracao_realizada_min for b in blocos_concluidos)
    ritmo_real = tempo_realizado / tempo_planejado if tempo_planejado > 0 else 1.0
    
    # Domínio médio dos tópicos concluídos
    topicos_com_dominio = []
    for b in blocos_concluidos:
        if b.topico_id is not None:
            topico = db.get(Topic, b.topico_id)
            if topico is not None and topico.dominio is not None:
                topicos_com_dominio.append(topico.dominio)
    
    dominio_medio = sum(topicos_com_dominio) / len(topicos_com_dominio) if topicos_com_dominio else None
    
    # Horas restantes do planejamento original
    horas_restantes = plano.horas_liquidas_total - (tempo_realizado / 60.0)
    
    # Projeção com ritmo real
    if ritmo_real > 0:
        horas_necessarias_projetadas = horas_restantes / ritmo_real
    else:
        horas_necessarias_projetadas = float('inf')
    
    # Dias necessários (assumindo horas/dia do planejamento)
    if plano.dias_restantes > 0:
        horas_por_dia_planejado = plano.horas_liquidas_total / max(1, (plano.data_prova - plano.data_inicio).days)
        dias_necessarios = horas_necessarias_projetadas / max(0.1, horas_por_dia_planejado)
    else:
        dias_necessarios = float('inf')
    
    alerta = None
    if dias_necessarios > plano.dias_restantes * 1.2:
        alerta = (
            f"Ritmo atual ({ritmo_real:.1%}) projeta {dias_necessarios:.0f} dias necessários "
            f"vs {plano.dias_restantes} restantes — considere aumentar horas/semana ou priorizar"
        )
    elif ritmo_real < 0.5:
        alerta = f"Ritmo real baixo ({ritmo_real:.1%}) — blocos levam mais que o planejado"
    
    return {
        "ritmo_real": round(ritmo_real, 2),
        "dominio_medio": round(dominio_medio, 3) if dominio_medio is not None else None,
        "horas_restantes_projetadas": round(horas_necessarias_projetadas, 1),
        "dias_necessarios_projetados": round(dias_necessarios, 1),
        "dias_restantes": plano.dias_restantes,
        "alerta": alerta,
    }


def recomendar_proximo_bloco_evidencia(db: Session, plano: PreparationPlan) -> StudyBlock | None:
    """Próximo bloco após recalcular as prioridades por evidência (cenário 11).

    Recalcula domínio/prioridade persistidos a partir das tentativas e
    delega a escolha a `proximo_bloco` — fonte única, sem lógica de
    ordenação duplicada. Útil como comando explícito (CLI
    `proximo-evidencia`); o fluxo principal (`estado_ciclo`/ponteiro)
    usa as prioridades já persistidas, recalculadas no `encerrar_bloco`.
    """
    recalcular_prioridades_evidencia(db, plano)
    return proximo_bloco(db, plano)


# ---------- Leitura para CLI/GUI ----------


def _rotulo(bloco: StudyBlock | None) -> str:
    if bloco is None:
        return "—"
    if bloco.topico_texto:
        return f"{bloco.disciplina_nome} — {bloco.topico_texto}"
    return bloco.disciplina_nome


def _motivo_recomendacao(
    bloco: StudyBlock, sessao: StudySession | None
) -> str:
    if sessao is not None:
        return "Sessão em andamento — é de lá que você continua."
    if bloco.estado == "interrompido":
        return "Retomar: a última sessão foi interrompida neste bloco."
    if bloco.estado == "adiado":
        return "Bloco adiado voltou para a fila."
    # Etapa 3: com domínio medido, o motivo declara a evidência (lacuna,
    # prioridade calculada) em vez de fingir certeza genérica.
    topico = bloco.topico
    if topico is not None and topico.dominio is not None:
        lacuna = 1.0 - topico.dominio
        motivo = (
            f"Prioridade por evidência: domínio medido {topico.dominio:.0%} "
            f"(lacuna {lacuna:.0%})"
        )
        if topico.prioridade_evidencia is not None:
            motivo += f" · prioridade {topico.prioridade_evidencia:.2f}"
        return motivo + "."
    return "Próximo bloco da sequência do ciclo."


def estado_ciclo(db: Session, journey_id: int | None = None) -> dict:
    """Estado completo do ciclo para a interface (`--json`)."""
    plano = plano_ativo(db, journey_id=journey_id)

    if plano is None:
        return {
            "ciclo": None,
            "proximo": None,
            "sessao_em_andamento": None,
            "sequencia": [],
            "posicoes_disponiveis": posicoes_disponiveis(db),
            "revisoes_pendentes": [],
            "revisoes_pendentes_total": 0,
            "avisos": ["Nenhum ciclo ativo."],
        }

    sessao = sessao_aberta(db, plano)
    atual = (
        db.get(StudyBlock, plano.bloco_atual_id)
        if plano.bloco_atual_id is not None
        else None
    )
    proximo = proximo_bloco(db, plano)

    sequencia = [
        {
            "id": b.id,
            "ordem": b.ordem,
            "tipo": b.tipo,
            "disciplina": b.disciplina_nome,
            "topico": b.topico_texto,
            "rotulo": _rotulo(b),
            "estado": b.estado,
            "duracao_planejada_min": b.duracao_planejada_min,
            "duracao_realizada_min": b.duracao_realizada_min,
            "justificativa": b.justificativa,
        }
        for b in plano.sequencia
    ]

    total = len(sequencia)
    concluidos = sum(1 for b in sequencia if b["estado"] == "concluido")
    pulados = sum(1 for b in sequencia if b["estado"] == "pulado")
    resolvidos = concluidos + pulados

    pos = db.get(Position, plano.position_id)
    edital = pos.edital if pos is not None else None

    sessao_info = None
    if sessao is not None:
        bloco_sessao = db.get(StudyBlock, sessao.block_id)
        sessao_info = {
            "block_id": sessao.block_id,
            "rotulo": _rotulo(bloco_sessao),
            # Contexto estruturado (prompt 02): a interface monta links
            # filtrados (questões do assunto) sem parsing do rótulo.
            "disciplina": bloco_sessao.disciplina_nome if bloco_sessao else None,
            "topico": bloco_sessao.topico_texto if bloco_sessao else None,
            "inicio": _inicio_legivel(sessao.inicio),
            # Dificuldades DESTA sessão (prompt 02, lote 5): a interface
            # lista o que foi registrado — só a sessão aberta, nunca o
            # histórico inteiro do bloco. Mais recentes primeiro.
            "dificuldades": [
                {
                    "motivo": d.motivo,
                    "disciplina": d.disciplina_nome,
                    "topico": d.topico_texto,
                    "criado_em": _data_hora_legivel(d.criado_em),
                }
                for d in reversed(_dificuldades_do_bloco(db, bloco_sessao))
                if bloco_sessao is not None and d.session_id == sessao.id
            ]
            if bloco_sessao is not None
            else [],
        }

    proximo_info = None
    if proximo is not None:
        topico_proximo = proximo.topico
        proximo_info = {
            "id": proximo.id,
            "ordem": proximo.ordem,
            "tipo": proximo.tipo,
            "disciplina": proximo.disciplina_nome,
            "topico": proximo.topico_texto,
            "rotulo": _rotulo(proximo),
            "estado": proximo.estado,
            "duracao_planejada_min": proximo.duracao_planejada_min,
            "duracao_realizada_min": proximo.duracao_realizada_min,
            "motivo": _motivo_recomendacao(proximo, sessao),
            # Evidência declarada (Etapa 3): None = não medido, nunca 0/falseado
            "dominio": topico_proximo.dominio if topico_proximo else None,
            "prioridade_evidencia": (
                topico_proximo.prioridade_evidencia if topico_proximo else None
            ),
            "amostra_tentativas": (
                len(_tentativas_independentes_topico(db, proximo.topico_id))
                if proximo.topico_id is not None
                else None
            ),
            # Fase 3.2: atividade pelo estado de evidência (diagnosticar →
            # guiada → independente → variacao), nunca por posição na fila
            "atividade_sugerida": (
                atividade_sugerida_topico(db, topico_proximo)
                if topico_proximo is not None
                else None
            ),
        }

    avisos: list[str] = []
    if plano.aviso_deficit:
        avisos.append(plano.aviso_deficit)
    if proximo is None:
        avisos.append(
            "Todos os blocos foram resolvidos — encerre o ciclo quando quiser."
        )

    # Avisos honestos (Etapa 1 da ADR-015 + Fase 2 sob demanda): dois
    # níveis distintos, sem misturar os critérios —
    # 1. BLOQUEANTE: dificuldade observada no dependente + pré-requisito
    #    sem evidência mínima: a recomendação fica retida (fim da fila)
    #    e o aviso orienta estudar o pré-requisito e retomar o alvo;
    # 2. apenas NÃO CONSOLIDADO: sem dificuldade observada, estudar é
    #    livre e o pré-requisito não bloqueia a recomendação — só a
    #    promoção do estado pedagógico aguarda o critério completo.
    bloqueados = [
        b
        for b in plano.sequencia
        if b.estado in _PRIORIDADE_BLOCO
        and b.topico_id is not None
        and pre_requisitos_bloqueantes(db, b.topico_id)
    ]
    pendentes = [
        b
        for b in plano.sequencia
        if b.estado in _PRIORIDADE_BLOCO
        and b.topico_id is not None
        and b not in bloqueados
        and pre_requisitos_pendentes(db, b.topico_id)
    ]
    if bloqueados:
        rotulos = ", ".join(_rotulo(b) for b in bloqueados[:3])
        resto = f" e mais {len(bloqueados) - 3}" if len(bloqueados) > 3 else ""
        avisos.append(
            f"Pré-requisito bloqueando {len(bloqueados)} bloco(s) com "
            f"dificuldade observada: {rotulos}{resto} — não consolida nem "
            "é recomendado antes do pré-requisito; estude o pré-requisito "
            "(evidência mínima) e retome o conteúdo-alvo."
        )
    if pendentes:
        rotulos = ", ".join(_rotulo(b) for b in pendentes[:3])
        resto = f" e mais {len(pendentes) - 3}" if len(pendentes) > 3 else ""
        avisos.append(
            f"Pré-requisito não consolidado em {len(pendentes)} bloco(s): "
            f"{rotulos}{resto} — estudar é livre e, sem dificuldade "
            "observada, não bloqueia a recomendação; só a consolidação "
            "aguarda o critério completo do pré-requisito."
        )

    # Etapa 1 da ADR-015 (C3): evidência fraca no recomendado — o aviso
    # explica por que a ordem é frágil SEM mudá-la (B2c preservado).
    if proximo is not None:
        aviso_fraco = aviso_evidencia_fraca(db, plano, proximo, sessao)
        if aviso_fraco:
            avisos.append(aviso_fraco)

    # Revisões vencidas para o passo 4 da sessão (prompt 02, lote 5):
    # total real + teto de exibição — a lista completa continua no
    # `questoes revisao`; aqui é contexto da sessão, não gestão.
    from athenai.questions.tentativas import obter_revisoes_pendentes

    pendentes = obter_revisoes_pendentes(db)
    revisoes_info = []
    for card in pendentes[:10]:
        disciplina_c, assunto_c = _interpretar_cartao(card)
        revisoes_info.append(
            {
                "disciplina": disciplina_c,
                "assunto": assunto_c or card.escopo_chave,
                "proxima_revisao": (
                    card.proxima_revisao.isoformat()
                    if card.proxima_revisao is not None
                    else None
                ),
            }
        )

    return {
        "revisoes_pendentes": revisoes_info,
        "revisoes_pendentes_total": len(pendentes),
        "ciclo": {
            "estado": plano.estado,
            "edital": edital.chave if edital is not None else None,
            "edital_identificacao": (edital.identificacao or edital.chave)
            if edital is not None
            else None,
            "cargo": pos.nome if pos is not None else None,
            "data_inicio": plano.data_inicio.isoformat(),
            "data_prova": plano.data_prova.isoformat(),
            "dias_restantes": plano.dias_restantes,
            "horas_liquidas_total": plano.horas_liquidas_total,
            "horas_revisao": plano.horas_revisao,
            "horas_simulados": plano.horas_simulados,
            "deficit_horas": plano.deficit_horas,
            "total_blocos": total,
            "concluidos": concluidos,
            "pulados": pulados,
            "em_aberto": total - resolvidos,
            "percentual": round(resolvidos / total * 100, 1) if total else 0.0,
            "tempo_planejado_min": sum(b["duracao_planejada_min"] for b in sequencia),
            "tempo_realizado_min": sum(b["duracao_realizada_min"] for b in sequencia),
            "bloco_atual": _rotulo(atual),
        },
        "proximo": proximo_info,
        "sessao_em_andamento": sessao_info,
        "sequencia": sequencia,
        "posicoes_disponiveis": [],
        "avisos": avisos,
    }


def resumo_texto(estado: dict) -> str:
    """Resumo legível para o CLI (sem `--json`)."""
    if estado["ciclo"] is None:
        linhas = ["Nenhum ciclo ativo."]
        for p in estado["posicoes_disponiveis"]:
            linhas.append(f"  Cargo disponível: {p['rotulo']}")
        linhas.append("Use: athenai ciclo iniciar <chave-do-edital> [--cargo NOME]")
        return "\n".join(linhas)

    c = estado["ciclo"]
    linhas = [
        f"CICLO — {c['edital_identificacao']} / {c['cargo']}",
        f"Estado: {c['estado']} | prova {c['data_prova']} "
        f"({c['dias_restantes']} dia(s) restante(s))",
        f"Progresso: {c['concluidos']}/{c['total_blocos']} concluído(s) "
        f"({c['percentual']}%) | {c['pulados']} pulado(s)",
        f"Tempo: {c['tempo_realizado_min']} min realizados de "
        f"{c['tempo_planejado_min']} min planejados",
    ]
    if estado["sessao_em_andamento"]:
        s = estado["sessao_em_andamento"]
        linhas.append(f"Sessão em andamento: {s['rotulo']} (desde {s['inicio']})")
    if estado["proximo"]:
        p = estado["proximo"]
        linhas.append(
            f"Próximo: [{p['ordem']}] {p['rotulo']} — {p['duracao_planejada_min']} min "
            f"({p['tipo']}, {p['estado']})"
        )
        linhas.append(f"  Motivo: {p['motivo']}")
    for aviso in estado["avisos"]:
        linhas.append(f"Aviso: {aviso}")

    linhas.append("")
    linhas.append("Sequência:")
    for b in estado["sequencia"]:
        marca = {
            "concluido": "✓",
            "pulado": "✗",
            "interrompido": "⏸",
            "adiado": "↷",
            "em_andamento": "▶",
            "pendente": "·",
        }.get(b["estado"], "?")
        tempo = f"{b['duracao_realizada_min']}/{b['duracao_planejada_min']} min"
        linha = (
            f"  {marca} [{b['ordem']:>3}] {b['rotulo']} — {b['estado']} ({tempo})"
        )
        if b["justificativa"] and b["estado"] in ("interrompido", "adiado", "pulado"):
            linha += f" — {b['justificativa']}"
        linhas.append(linha)
    return "\n".join(linhas)
