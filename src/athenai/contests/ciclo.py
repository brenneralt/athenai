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

import unicodedata
from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.contests.planejamento import (
    ParametrosPlanejamento,
    _extrair_datas_edital,
    gerar_plano_semanal,
)
from athenai.questions.models import (
    RESULTADOS_SESSAO,
    PreparationPlan,
    StudyBlock,
    StudyDifficulty,
    StudySession,
)

# Duração padrão de um bloco quando o usuário não informa outra.
DURACAO_PADRAO_MIN = 45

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


# ---------- Consultas ----------


def plano_ativo(db: Session) -> PreparationPlan | None:
    """Plano que é o ciclo em uso (estado 'ativo', mais recente)."""
    stmt = (
        select(PreparationPlan)
        .where(PreparationPlan.estado == "ativo")
        .order_by(PreparationPlan.atualizado_em.desc())
    )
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

    Ordem: sessão em andamento / interrompido → pendente → adiado; desempate
    pela posição original na sequência (`ordem`).
    """
    candidatos = [
        b for b in plano.sequencia if b.estado in _PRIORIDADE_BLOCO
    ]
    candidatos.sort(key=lambda b: (_PRIORIDADE_BLOCO[b.estado], b.ordem))
    return candidatos[0] if candidatos else None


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


def criar_ciclo(
    db: Session,
    position_id: int,
    *,
    duracao_padrao_min: int = DURACAO_PADRAO_MIN,
    hoje: date | None = None,
) -> PreparationPlan:
    """Cria (ou retoma) o ciclo contínuo para um cargo.

    Reaproveita o planejamento reverso existente para as horas/dias — este
    módulo não recalcula nada que já esteja em `contests.planejamento`.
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


def encerrar_bloco(
    db: Session,
    block_id: int | None = None,
    *,
    resultado: str,
    motivo: str | None = None,
    agora: datetime | None = None,
) -> StudyBlock:
    """Encerra a atividade do bloco.

    - `concluido`: fecha a sessão (se houver) e AVANÇA para o próximo;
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

    if sessao is not None:
        fim = _como_utc(agora or _utcnow())
        sessao.fim = fim
        sessao.estado = "encerrada"
        sessao.resultado = resultado
        if motivo:
            sessao.motivo = motivo
        sessao.minutos = max(
            0, int(round((fim - _como_utc(sessao.inicio)).total_seconds() / 60))
        )
        bloco.duracao_realizada_min += sessao.minutos

    bloco.estado = resultado
    if motivo:
        bloco.justificativa = motivo

    if resultado == "concluido":
        # Etapa 2: estudar move o tópico de `novo` para `em_desenvolvimento`
        # — nunca para `consolidado` (aprender não é ter estudado).
        _avancar_estado_topico(db, bloco)
        # Dificuldade registrada aqui vira recomendação de retomada/reforço
        # no fim da sequência (cenário 8), sem travar o ciclo no assunto.
        _recomendar_reforco(db, plano, bloco)

    # Aqui está a regra que impede avanço silencioso: o ponteiro é sempre
    # recalculado a partir do estado real. Interrompido → o próprio bloco
    # continua sendo o próximo.
    _atualizar_ponteiro(db, plano)
    db.flush()
    return bloco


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
    """`novo` ou `nao_avaliado` → `em_desenvolvimento` quando o tópico é estudado.

    `consolidado` **nunca** é definido aqui: estudar não é ter aprendido
    (cenário 7) — promover depende de evidência de domínio (Etapa 3).

    Ambos `novo` (tópico nunca iniciado no AthenAI) e `nao_avaliado` (tópico
    legado sem evidências no sistema) progridem para `em_desenvolvimento`
    ao registrar estudo ou dificuldade.
    """
    if bloco.topico_id is None:
        return
    topico = db.get(Topic, bloco.topico_id)
    if topico is None:
        return
    if topico.estado_pedagogico in ("novo", "nao_avaliado"):
        topico.estado_pedagogico = "em_desenvolvimento"


def registrar_dificuldade(
    db: Session,
    block_id: int | None = None,
    *,
    motivo: str,
) -> StudyDifficulty:
    """Registra dificuldade na sessão aberta do bloco (cenário 7).

    A dificuldade fica ligada ao bloco, à sessão e ao tópico; é histórico
    preservado (retomadas não apagam registros anteriores) e move o tópico
    de `novo` ou `nao_avaliado` para `em_desenvolvimento` — nunca para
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

    dificuldade = StudyDifficulty(
        block_id=bloco.id,
        session_id=sessao.id,
        topico_id=bloco.topico_id,
        disciplina_nome=bloco.disciplina_nome,
        topico_texto=bloco.topico_texto,
        motivo=motivo.strip(),
    )
    db.add(dificuldade)
    _avancar_estado_topico(db, bloco)
    db.flush()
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
    """
    if not _dificuldades_do_bloco(db, bloco):
        return None
    # um reforço em aberto para o mesmo tópico já é a recomendação — não duplica
    for b in plano.sequencia:
        if (
            b.tipo == "reforco"
            and b.estado not in _ESTADOS_FINALIZADOS
            and b.topico_texto == bloco.topico_texto
            and b.disciplina_nome == bloco.disciplina_nome
        ):
            return None

    recomendado = StudyBlock(
        plano=plano,
        ordem=max((b.ordem for b in plano.sequencia), default=0) + 1,
        tipo="reforco",
        disciplina_nome=bloco.disciplina_nome,
        topico_texto=bloco.topico_texto,
        discipline_id=bloco.discipline_id,
        topico_id=bloco.topico_id,
        duracao_planejada_min=DURACAO_PADRAO_MIN,
        estado="pendente",
        justificativa=(
            "Retomada recomendada: dificuldade registrada em "
            f"{date.today().isoformat()} em «{bloco.disciplina_nome}»"
            + (f" — {bloco.topico_texto}" if bloco.topico_texto else "")
        ),
    )
    db.add(recomendado)
    db.flush()
    return recomendado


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
    return "Próximo bloco da sequência do ciclo."


def estado_ciclo(db: Session) -> dict:
    """Estado completo do ciclo para a interface (`--json`)."""
    plano = plano_ativo(db)

    if plano is None:
        return {
            "ciclo": None,
            "proximo": None,
            "sessao_em_andamento": None,
            "sequencia": [],
            "posicoes_disponiveis": posicoes_disponiveis(db),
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
            "inicio": sessao.inicio.isoformat() if sessao.inicio else None,
        }

    proximo_info = None
    if proximo is not None:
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
        }

    avisos: list[str] = []
    if plano.aviso_deficit:
        avisos.append(plano.aviso_deficit)
    if proximo is None:
        avisos.append(
            "Todos os blocos foram resolvidos — encerre o ciclo quando quiser."
        )

    return {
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
