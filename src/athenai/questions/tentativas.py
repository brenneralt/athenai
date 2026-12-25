"""Registro de tentativas, análise de erros e revisão espaçada (GEMINI 10.1–10.3).

Funções puras, determinísticas, testáveis.
"""
from __future__ import annotations

import logging
import random
from datetime import date, datetime, timezone, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.questions.models import (
    Attempt,
    Question,
    ErrorAnalysis,
    SpacedRepetitionCard,
    DiagnosticSession,
    DiagnosticItem,
    StudySession,
    NIVEL_ASSISTENCIA,
    CAUSA_ERRO,
    ORIGEM_CAUSA,
    TIPO_SESSAO,
    NivelAssistencia,
    CausaErro,
    OrigemCausa,
    TipoSessao,
)

logger = logging.getLogger(__name__)

# ========== Constantes do SM-2 simplificado ==========

# Qualidade da resposta no SM-2 (0–5):
# 0 = falha total, 1 = falha com dificuldade, 2 = falha mas fácil,
# 3 = acerto com dificuldade, 4 = acerto, 5 = acerto perfeito
QUALIDADE_MINIMA_SUCESSO = 3  # >= 3 considera sucesso para repetição
EF_INICIAL = 2.5
EF_MINIMO = 1.3

# Intervalos iniciais (dias) por repetição bem-sucedida
INTERVALOS_INICIAIS = [1, 6]  # 1ª repetição = 1 dia, 2ª = 6 dias
# Depois: intervalo_anterior * EF


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ========== Tentativas ==========

class ErroTentativa(Exception):
    pass


class ErroVinculoSessao(ErroTentativa):
    """Vínculo tentativa ↔ StudySession recusado (ADR-010 §7).

    É subclasse de ErroTentativa, mas separada para a interface distinguir
    "recusa do vínculo" de outros erros de registro: a resposta pode ser
    reenviada pela modalidade independente (sem study_session_id) e o
    motivo precisa ser claro.
    """


def _normalizar_texto(texto: str) -> str:
    """Igualdade normalizada disciplina/assunto: minúsculas + espaços únicos.

    Comparação determinística (decisão do prompt 02, lote 2): sem fuzzy —
    divergência recusa apenas o vínculo, nunca a resposta independente.
    """
    return " ".join((texto or "").split()).casefold()


def validar_vinculo_sessao(
    db: Session, study_session_id: int, questao: Question
) -> StudySession:
    """Valida o vínculo de uma tentativa à StudySession (ADR-010 §7).

    Exige: sessão existente, `em_andamento`, bloco em execução de ciclo
    com plano `ativo`, e questão compatível com a disciplina e o assunto
    do bloco (igualdade normalizada). Levanta `ErroVinculoSessao` — o
    chamador pode responder pela modalidade independente.
    """
    sessao = db.get(StudySession, study_session_id)
    if sessao is None:
        raise ErroVinculoSessao(
            f"sessão de estudo {study_session_id} não encontrada"
        )
    if sessao.estado != "em_andamento":
        raise ErroVinculoSessao(
            f"sessão de estudo {study_session_id} está "
            f"'{sessao.estado}' — só sessão em andamento aceita vínculo "
            "(nunca retroativo)"
        )
    bloco = sessao.bloco
    if bloco is None:
        raise ErroVinculoSessao(
            f"sessão de estudo {study_session_id} sem bloco associado"
        )
    if bloco.estado != "em_andamento":
        raise ErroVinculoSessao(
            f"bloco do assunto não está em execução (estado '{bloco.estado}')"
        )
    plano = bloco.plano
    if plano is None or plano.estado != "ativo":
        raise ErroVinculoSessao(
            "o ciclo da sessão não está mais ativo — responda pela "
            "modalidade independente"
        )
    if bloco.disciplina_nome and _normalizar_texto(
        bloco.disciplina_nome
    ) != _normalizar_texto(questao.disciplina):
        raise ErroVinculoSessao(
            f"a questão é de '{questao.disciplina}' e a sessão estuda "
            f"'{bloco.disciplina_nome}' — respondida pela modalidade "
            "independente"
        )
    if bloco.topico_texto and _normalizar_texto(
        bloco.topico_texto
    ) != _normalizar_texto(questao.assunto):
        raise ErroVinculoSessao(
            f"a questão é do assunto '{questao.assunto}' e a sessão estuda "
            f"'{bloco.topico_texto}' — respondida pela modalidade "
            "independente"
        )
    return sessao


def registrar_tentativa(
    db: Session,
    question_id: int,
    resposta: str,
    *,
    tempo_segundos: int | None = None,
    confianca_declarada: int | None = None,
    nivel_assistencia: NivelAssistencia = "independente",
    tipo_sessao: TipoSessao = "estudo",
    study_session_id: int | None = None,
) -> Attempt:
    """Registra uma tentativa do usuário em uma questão.

    `study_session_id` é contexto de execução opcional (ADR-010 §7):
    validado antes de gravar; se recusado, levanta `ErroVinculoSessao`
    e o chamador pode reenviar sem o vínculo (modalidade independente).
    Sem vínculo, nada muda em relação ao comportamento anterior.
    """
    if nivel_assistencia not in NIVEL_ASSISTENCIA:
        raise ErroTentativa(f"Nível de assistência inválido: {nivel_assistencia}")
    if tipo_sessao not in TIPO_SESSAO:
        raise ErroTentativa(f"Tipo de sessão inválido: {tipo_sessao}")

    questao = db.get(Question, question_id)
    if questao is None:
        raise ErroTentativa(f"Questão {question_id} não encontrada")

    if study_session_id is not None:
        validar_vinculo_sessao(db, study_session_id, questao)

    resposta_norm = resposta.upper().strip()
    acerto = None
    if resposta_norm != "PULEI":
        acerto = (resposta_norm == questao.gabarito.upper().strip())

    # Validar confiança (0-100)
    if confianca_declarada is not None and not (0 <= confianca_declarada <= 100):
        raise ErroTentativa("Confiança deve ser 0–100")

    tentativa = Attempt(
        question_id=question_id,
        resposta=resposta_norm,
        acerto=acerto,
        tempo_segundos=tempo_segundos,
        confianca_declarada=confianca_declarada,
        nivel_assistencia=nivel_assistencia,
        tipo_sessao=tipo_sessao,
        study_session_id=study_session_id,
        data=_utcnow(),
    )
    db.add(tentativa)
    db.flush()

    # Se errou e não pulou, criar análise de erro pendente (causa a ser preenchida)
    if acerto is False:
        erro = ErrorAnalysis(
            attempt_id=tentativa.id,
            question_id=question_id,
            causa="desconhecimento",  # placeholder, será atualizado
            origem_causa="inferida",
        )
        db.add(erro)
        db.flush()  # Garantir que o ErrorAnalysis esteja visível para consultas posteriores

    # Atualizar/criar cartão de revisão espaçada para o assunto
    _atualizar_cartao_revisao(db, questao, acerto, nivel_assistencia)

    # Fundação 0030 (Fase 1): versionar a questão, classificar a evidência
    # e registrar a intervenção — em savepoint, para nunca derrubar o
    # registro da tentativa (banco pré-0030 ou falha de integração viram
    # apenas aviso em log).
    try:
        with db.begin_nested():
            from athenai.questions.integracao_memoria import (
                registrar_telemetria_tentativa,
            )

            registrar_telemetria_tentativa(db, tentativa)
    except Exception:
        logger.warning(
            "telemetria da fundação de aprendizagem falhou (tentativa %s)",
            tentativa.id,
            exc_info=True,
        )

    return tentativa


def _atualizar_cartao_revisao(
    db: Session,
    questao: Question,
    acerto: bool | None,
    nivel_assistencia: str,
) -> None:
    """Atualiza o cartão de revisão espaçada para o assunto da questão."""
    # Só conta para revisão se foi tentativa independente ou avaliação
    if nivel_assistencia not in ("independente", "avaliacao"):
        return

    from sqlalchemy import select
    stmt = select(SpacedRepetitionCard).where(
        SpacedRepetitionCard.escopo_tipo == "assunto",
        SpacedRepetitionCard.escopo_chave == f"assunto:{questao.disciplina}:{questao.assunto}",
    )
    card = db.execute(stmt).scalar_one_or_none()

    hoje = date.today()

    if card is None:
        # Primeiro cartão para este assunto
        if acerto is True:
            intervalo = 1
            repeticoes = 1
        else:
            intervalo = 0
            repeticoes = 0
        card = SpacedRepetitionCard(
            escopo_tipo="assunto",
            escopo_id=questao.id,  # usar ID da questão como referência
            escopo_chave=f"assunto:{questao.disciplina}:{questao.assunto}",
            intervalo_dias=intervalo,
            facilidade=EF_INICIAL,
            repeticoes=repeticoes,
            proxima_revisao=hoje + timedelta(days=intervalo) if intervalo > 0 else hoje,
            ultima_qualidade=5 if acerto else 0,
        )
        db.add(card)
        return

    # Atualizar cartão existente (SM-2 simplificado)
    if acerto is True:
        qualidade = 5  # acerto independente = qualidade máxima
    elif acerto is False:
        qualidade = 0
    else:
        qualidade = 2  # pulou = qualidade baixa

    card.ultima_qualidade = qualidade

    if qualidade >= QUALIDADE_MINIMA_SUCESSO:
        # Sucesso: avançar intervalo
        if card.repeticoes == 0:
            card.intervalo_dias = INTERVALOS_INICIAIS[0]
        elif card.repeticoes == 1:
            card.intervalo_dias = INTERVALOS_INICIAIS[1]
        else:
            card.intervalo_dias = int(card.intervalo_dias * card.facilidade)
        card.repeticoes += 1
    else:
        # Falha: resetar para início
        card.intervalo_dias = 0
        card.repeticoes = 0
        # Reduzir facilidade (mínimo 1.3)
        card.facilidade = max(EF_MINIMO, card.facilidade - 0.2)

    card.proxima_revisao = hoje + timedelta(days=card.intervalo_dias) if card.intervalo_dias > 0 else hoje


# ========== Análise de Erros ==========

class ErroAnalise(Exception):
    pass


def registrar_causa_erro(
    db: Session,
    attempt_id: int,
    causa: CausaErro,
    *,
    origem_causa: OrigemCausa = "inferida",
    observacao: str | None = None,
) -> ErrorAnalysis:
    """Registra ou atualiza a causa de um erro.

    O sistema pode inferir (origem_causa='inferida') e depois o usuário confirma
    (origem_causa='confirmada').
    """
    if causa not in CAUSA_ERRO:
        raise ErroAnalise(f"Causa inválida: {causa}. Válidas: {CAUSA_ERRO}")
    if origem_causa not in ORIGEM_CAUSA:
        raise ErroAnalise(f"Origem da causa inválida: {origem_causa}")

    from sqlalchemy import select
    stmt = select(ErrorAnalysis).where(ErrorAnalysis.attempt_id == attempt_id)
    erro = db.execute(stmt).scalar_one_or_none()

    if erro is None:
        # Verificar se a tentativa existe e errou
        tentativa = db.get(Attempt, attempt_id)
        if tentativa is None:
            raise ErroAnalise(f"Tentativa {attempt_id} não encontrada")
        if tentativa.acerto is not False:
            raise ErroAnalise("Não se pode registrar causa de erro em acerto ou pulo")
        erro = ErrorAnalysis(
            attempt_id=attempt_id,
            question_id=tentativa.question_id,
            causa=causa,
            origem_causa=origem_causa,
            observacao=observacao,
        )
        db.add(erro)
    else:
        erro.causa = causa
        erro.origem_causa = origem_causa
        if observacao is not None:
            erro.observacao = observacao

    db.flush()

    # Fundação 0030: a causa registrada entra na sequência como
    # intervenção `feedback` (precedência temporal, sem causalidade).
    try:
        with db.begin_nested():
            from athenai.questions.integracao_memoria import (
                registrar_intervencao_causa_erro,
            )

            registrar_intervencao_causa_erro(db, erro)
    except Exception:
        logger.warning(
            "intervenção de causa de erro falhou (tentativa %s)",
            attempt_id,
            exc_info=True,
        )

    return erro


# ========== Revisão Espaçada ==========

def obter_revisoes_pendentes(db: Session, *, ate: date | None = None) -> list[SpacedRepetitionCard]:
    """Retorna cartões de revisão com data <= hoje (ou data limite)."""
    limite = ate or date.today()
    stmt = select(SpacedRepetitionCard).where(
        SpacedRepetitionCard.proxima_revisao <= limite
    ).order_by(SpacedRepetitionCard.proxima_revisao)
    return list(db.execute(stmt).scalars())


def registrar_revisao(
    db: Session,
    card: SpacedRepetitionCard,
    qualidade: int,  # 0–5 escala SM-2
) -> SpacedRepetitionCard:
    """Registra o resultado de uma revisão e atualiza o cartão (SM-2)."""
    if not (0 <= qualidade <= 5):
        raise ErroAnalise("Qualidade deve ser 0–5")

    card.ultima_qualidade = qualidade
    hoje = date.today()

    if qualidade >= QUALIDADE_MINIMA_SUCESSO:
        if card.repeticoes == 0:
            card.intervalo_dias = INTERVALOS_INICIAIS[0]
        elif card.repeticoes == 1:
            card.intervalo_dias = INTERVALOS_INICIAIS[1]
        else:
            card.intervalo_dias = int(card.intervalo_dias * card.facilidade)
        card.repeticoes += 1
    else:
        card.intervalo_dias = 0
        card.repeticoes = 0
        card.facilidade = max(EF_MINIMO, card.facilidade - 0.2)

    card.proxima_revisao = hoje + timedelta(days=card.intervalo_dias) if card.intervalo_dias > 0 else hoje
    db.flush()
    return card


# ========== Desempenho ==========

def calcular_desempenho_por_assunto(
    db: Session,
    disciplina: str | None = None,
    banca: str | None = None,
    *,
    apenas_independentes: bool = True,
) -> list[dict]:
    """Calcula taxa de acerto por assunto.

    Retorna lista de dicts: {disciplina, assunto, total, acertos, taxa, amostra}
    """
    stmt = select(Attempt).join(Question).where(Attempt.acerto.is_not(None))
    if apenas_independentes:
        stmt = stmt.where(Attempt.nivel_assistencia.in_(["independente", "avaliacao"]))
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)
    if banca:
        stmt = stmt.where(Question.banca == banca)

    tentativas = db.execute(stmt).scalars().all()

    # Agregar por (disciplina, assunto)
    from collections import defaultdict
    agg: dict[tuple[str, str], dict] = defaultdict(lambda: {"total": 0, "acertos": 0})

    for t in tentativas:
        q = t.questao
        chave = (q.disciplina, q.assunto)
        agg[chave]["total"] += 1
        if t.acerto:
            agg[chave]["acertos"] += 1

    resultado = []
    for (disc, ass), vals in agg.items():
        total = vals["total"]
        acertos = vals["acertos"]
        resultado.append({
            "disciplina": disc,
            "assunto": ass,
            "total": total,
            "acertos": acertos,
            "taxa": round(acertos / total * 100, 1) if total > 0 else 0.0,
            "amostra": total,
        })

    resultado.sort(key=lambda x: (x["disciplina"], x["assunto"]))
    return resultado


def calcular_desempenho_por_disciplina(
    db: Session,
    banca: str | None = None,
    *,
    apenas_independentes: bool = True,
) -> list[dict]:
    """Agrega por disciplina."""
    por_assunto = calcular_desempenho_por_assunto(db, banca=banca, apenas_independentes=apenas_independentes)
    from collections import defaultdict
    agg: dict[str, dict] = defaultdict(lambda: {"total": 0, "acertos": 0})
    for item in por_assunto:
        d = item["disciplina"]
        agg[d]["total"] += item["total"]
        agg[d]["acertos"] += item["acertos"]

    resultado = []
    for disc, vals in agg.items():
        total = vals["total"]
        acertos = vals["acertos"]
        resultado.append({
            "disciplina": disc,
            "total": total,
            "acertos": acertos,
            "taxa": round(acertos / total * 100, 1) if total > 0 else 0.0,
            "amostra": total,
        })
    resultado.sort(key=lambda x: x["disciplina"])
    return resultado


def calcular_desempenho_por_banca(
    db: Session,
    disciplina: str | None = None,
    *,
    apenas_independentes: bool = True,
) -> list[dict]:
    """Agrega por banca."""
    stmt = select(Attempt).join(Question).where(Attempt.acerto.is_not(None))
    if apenas_independentes:
        stmt = stmt.where(Attempt.nivel_assistencia.in_(["independente", "avaliacao"]))
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)

    tentativas = db.execute(stmt).scalars().all()

    from collections import defaultdict
    agg: dict[str, dict] = defaultdict(lambda: {"total": 0, "acertos": 0})
    for t in tentativas:
        b = t.questao.banca
        agg[b]["total"] += 1
        if t.acerto:
            agg[b]["acertos"] += 1

    resultado = []
    for banca_nome, vals in agg.items():
        total = vals["total"]
        acertos = vals["acertos"]
        resultado.append({
            "banca": banca_nome,
            "total": total,
            "acertos": acertos,
            "taxa": round(acertos / total * 100, 1) if total > 0 else 0.0,
            "amostra": total,
        })
    resultado.sort(key=lambda x: x["banca"])
    return resultado


# ========== Diagnóstico de Entrada ==========

class ErroDiagnostico(Exception):
    pass


def iniciar_diagnostico(
    db: Session,
    edital_chave: str,
    disciplinas: list[str],
    questoes_por_disciplina: int = 5,
    versao: int | None = None,
    *,
    criar_itens: bool = False,
) -> DiagnosticSession:
    """Cria uma sessão de diagnóstico de entrada.

    Args:
        criar_itens: Se True, cria os DiagnosticItem para todas as questões encontradas
                     (útil para modo não-interativo/GUI).
    """
    from athenai.contests.models import NoticeVersion

    # Versão explícita: mesma exigência de extração "conferido" da busca
    # automática — nunca pula a revisão humana por atalho de `--versao`.
    query = select(NoticeVersion).where(NoticeVersion.chave == edital_chave)
    if versao is not None:
        query = query.where(NoticeVersion.versao == versao)
    else:
        query = query.where(NoticeVersion.extracao_estado == "conferido")
    query = query.order_by(NoticeVersion.versao.desc())
    nv = db.execute(query.limit(1)).scalar_one_or_none()
    if nv is None:
        if versao is not None:
            raise ErroDiagnostico(
                f"Edital {edital_chave} versão {versao} não encontrado "
                "(ou sem extração 'conferido')"
            )
        raise ErroDiagnostico(f"Edital {edital_chave} não possui versão 'conferido'")
    if nv.extracao_estado != "conferido":
        raise ErroDiagnostico(
            f"Edital deve estar 'conferido' (atual: {nv.extracao_estado})"
        )

    sessao = DiagnosticSession(
        edital_chave=edital_chave,
        disciplinas=disciplinas,
        questoes_por_disciplina=questoes_por_disciplina,
        estado="em_andamento",
    )
    db.add(sessao)
    db.flush()

    if criar_itens:
        questoes, avisos = buscar_questoes_para_diagnostico(
            db, disciplinas, questoes_por_disciplina
        )
        for q in questoes:
            item = DiagnosticItem(
                sessao_id=sessao.id,
                question_id=q.id,
                disciplina=q.disciplina,
                resposta=None,
                acerto=None,
                tempo_segundos=None,
                confianca_declarada=None,
            )
            db.add(item)
        # Déficit por disciplina não é silenciado: atributo transitório
        # (mesmo padrão de `simulado.avisos`), exibido pelo CLI/JSON.
        sessao.avisos = avisos
        db.flush()

    return sessao


def _lacuna_por_assunto(
    db: Session, disciplina: str, cache: dict[str, dict[str, float | None]]
) -> dict[str, float | None]:
    """Lacuna conhecida por assunto: snapshot da fundação, senão taxa legada.

    Retorna dict completo para a disciplina (assuntos sem nenhuma
    tentativa independente avaliada ficam fora — desconhecidos).
    """
    from sqlalchemy import select as _select

    if disciplina in cache:
        return cache[disciplina]
    resultado: dict[str, float | None] = {}

    # 1) Desempenho do snapshot mais recente (fundação 0030), quando existe.
    try:
        from athenai.questions.integracao_memoria import (
            snapshot_desempenho_por_assunto,
        )

        def _do_snapshot(assunto: str) -> float | None:
            valor = snapshot_desempenho_por_assunto(db, assunto)
            return (1.0 - valor) if valor is not None else None

    except Exception:  # banco pré-0030 em testes parciais: legado abaixo
        def _do_snapshot(assunto: str) -> float | None:  # type: ignore[misc]
            return None

    # 2) Taxa legada de acertos independentes por assunto (amostra visível
    #    no relatório; aqui só ordena a sondagem).
    linhas = db.execute(
        _select(Question.assunto, Attempt.acerto)
        .join(Attempt, Attempt.question_id == Question.id)
        .where(Question.disciplina == disciplina)
        .where(Attempt.acerto.is_not(None))
        .where(Attempt.nivel_assistencia.in_(["independente", "avaliacao"]))
    ).all()
    agg: dict[str, list[int]] = {}
    for assunto, acerto in linhas:
        vals = agg.setdefault(assunto, [0, 0])
        vals[1] += 1
        if acerto:
            vals[0] += 1
    for assunto, (acertos, total) in agg.items():
        resultado[assunto] = 1.0 - (acertos / total)
    # snapshot tem precedência sobre o legado quando existe
    for assunto in list(resultado):
        do_snapshot = _do_snapshot(assunto)
        if do_snapshot is not None:
            resultado[assunto] = do_snapshot
    cache[disciplina] = resultado
    return resultado


def buscar_questoes_para_diagnostico(
    db: Session,
    disciplinas: list[str],
    questoes_por_disciplina: int,
    *,
    excluir_ids: list[int] | None = None,
) -> tuple[list[Question], list[str]]:
    """Busca questões do banco para o diagnóstico, balanceadas por disciplina.

    Fase 3.1 (adaptativo por lacuna): em vez de sorteio puro, as
    candidatas são ordenadas pela lacuna conhecida do assunto (snapshot
    da fundação; fallback taxa legada independente) — lacuna maior vem
    primeiro; assunto sem medição entra como lacuna média (0,5).
    Desempate aleatório dentro do mesmo nível.

    Returns:
        tuple: (lista de questões, lista de avisos sobre déficit por disciplina)
    """
    from sqlalchemy import select

    excluir = excluir_ids or []
    resultado = []
    avisos = []
    cache_lacunas: dict[str, dict[str, float | None]] = {}

    for disc in disciplinas:
        stmt = (
            select(Question)
            .where(Question.disciplina == disc)
            .where(Question.id.notin_(excluir))
            # Diagnóstico corrige respostas: sem gabarito ou anulada, fora
            # (prompt 01, lote 2.5 — anulada não contamina métricas).
            .where(Question.gabarito.is_not(None))
            .where(Question.anulada.is_(False))
        )
        candidatas = list(db.execute(stmt).scalars())
        lacunas = _lacuna_por_assunto(db, disc, cache_lacunas)

        def _chave(q: Question) -> tuple[float, float]:
            lacuna = lacunas.get(q.assunto)
            efetiva = lacuna if lacuna is not None else 0.5
            return (-efetiva, random.random())

        candidatas.sort(key=_chave)
        questoes = candidatas[:questoes_por_disciplina]
        if len(questoes) < questoes_por_disciplina:
            deficit = questoes_por_disciplina - len(questoes)
            avisos.append(
                f"Disciplina '{disc}': apenas {len(questoes)} de {questoes_por_disciplina} "
                f"questões disponíveis (déficit de {deficit})"
            )
        resultado.extend(questoes)

    return resultado, avisos


def registrar_item_diagnostico(
    db: Session,
    sessao_id: int,
    question_id: int,
    resposta: str,
    *,
    tempo_segundos: int | None = None,
    confianca_declarada: int | None = None,
    confianca: str | None = None,
) -> DiagnosticItem:
    """Registra resposta de um item do diagnóstico.

    Se o item já existir (pré-criado), atualiza; caso contrário, cria novo.

    `confianca` é a opção de 3 (QConcurso-style): "chutei" | "acho"
    | "certeza"; NULL = não declarada (opcional).
    """
    from sqlalchemy import select

    from athenai.questions.models import CONFIANCA_OPCOES

    sessao = db.get(DiagnosticSession, sessao_id)
    if sessao is None:
        raise ErroDiagnostico(f"Sessão {sessao_id} não encontrada")

    questao = db.get(Question, question_id)
    if questao is None:
        raise ErroDiagnostico(f"Questão {question_id} não encontrada")

    # Buscar item existente para esta questão nesta sessão. Ordena por id e
    # usa first() (não scalar_one_or_none) para não explodir com duplicatas
    # legadas — o mais recente prevalece.
    item = db.execute(
        select(DiagnosticItem)
        .where(
            DiagnosticItem.sessao_id == sessao_id,
            DiagnosticItem.question_id == question_id,
        )
        .order_by(DiagnosticItem.id.desc())
    ).scalars().first()

    resposta_norm = resposta.upper().strip()
    acerto = None
    if resposta_norm != "PULEI":
        acerto = (resposta_norm == questao.gabarito.upper().strip())

    if confianca is not None and confianca not in CONFIANCA_OPCOES:
        raise ErroDiagnostico(
            f"Confiança inválida: {confianca!r} (use um de {list(CONFIANCA_OPCOES)})"
        )

    if item is None:
        # Criar novo item (modo legado interativo)
        item = DiagnosticItem(
            sessao_id=sessao_id,
            question_id=question_id,
            disciplina=questao.disciplina,
            resposta=resposta_norm,
            acerto=acerto,
            tempo_segundos=tempo_segundos,
            confianca_declarada=confianca_declarada,
            confianca=confianca,
        )
        db.add(item)
    else:
        # Atualizar item existente (modo não-interativo/GUI)
        item.resposta = resposta_norm
        item.acerto = acerto
        item.tempo_segundos = tempo_segundos
        item.confianca_declarada = confianca_declarada
        item.confianca = confianca

    db.flush()
    return item


def reconciliar_diagnostico_para_tentativas(db: Session, sessao_id: int) -> dict[str, int]:
    """Converte itens respondidos em tentativas persistentes, uma vez por item.

    Idempotente por `DiagnosticItem.attempt_id` (migration 0034): item já
    vinculado ou sem resposta é ignorado. Cada conversão usa
    `registrar_tentativa` (único criador de `Attempt`): nível
    `avaliacao`, tipo `diagnostico`, confiança e tempo do item — o que
    dispara versionamento/classificação/intervenção da fundação 0030,
    análise de erro para erros e cartão de revisão. Resposta `PULEI`
    vira tentativa `acerto=None` (não conta como acerto nem erro).
    """
    sessao = db.get(DiagnosticSession, sessao_id)
    if sessao is None:
        raise ErroDiagnostico(f"Sessão {sessao_id} não encontrada")

    itens = list(db.execute(
        select(DiagnosticItem)
        .where(DiagnosticItem.sessao_id == sessao_id)
        .order_by(DiagnosticItem.id)
    ).scalars())
    criadas = 0
    ignoradas = 0
    for item in itens:
        if not item.resposta or item.attempt_id is not None or item.questao is None:
            ignoradas += 1
            continue
        tentativa = registrar_tentativa(
            db,
            item.question_id,
            item.resposta,
            tempo_segundos=item.tempo_segundos,
            confianca_declarada=item.confianca_declarada,
            nivel_assistencia="avaliacao",
            tipo_sessao="diagnostico",
        )
        item.attempt_id = tentativa.id
        criadas += 1
    db.flush()
    return {"criadas": criadas, "ignoradas": ignoradas}


def concluir_diagnostico(db: Session, sessao_id: int) -> DiagnosticSession:
    """Marca o diagnóstico como concluído e atualiza a prioridade do ciclo.

    O resultado entra na memória pedagógica por assunto: agrega acertos dos
    itens respondidos, atualiza `Topic.dominio` dos tópicos cujo texto casa
    com o assunto da questão, e recalcula `Topic.prioridade_evidencia` nos
    planos ativos do edital da sessão.

    Sem medição suficiente ou sem tópico correspondente, a mudança é NULL/honesta
    e nunca inventa domínio médio.
    """
    sessao = db.get(DiagnosticSession, sessao_id)
    if sessao is None:
        raise ErroDiagnostico(f"Sessão {sessao_id} não encontrada")

    sessao.estado = "concluido"
    sessao.concluido_em = _utcnow()
    db.flush()

    # Diagnóstico concluído gera tentativas persistentes uma vez por item
    # (fundação 0030 lê Attempt, não DiagnosticItem). Falha aqui não
    # desfaz a conclusão: rodar de novo é seguro (idempotente).
    try:
        reconciliar_diagnostico_para_tentativas(db, sessao_id)
    except Exception:
        logger.warning("reconciliação diagnóstico→tentativa falhou", exc_info=True)

    try:
        from collections import defaultdict

        from athenai.contests.models import NoticeVersion, Position, Topic
        from athenai.contests.ciclo import recalcular_prioridades_evidencia
        from athenai.questions.models import PreparationPlan

        por_assunto: dict[str, list[bool]] = defaultdict(list)
        itens = list(db.execute(
            select(DiagnosticItem).where(DiagnosticItem.sessao_id == sessao_id)
        ).scalars())
        for item in itens:
            if item.acerto is None:
                continue
            questao = item.questao
            if questao is not None:
                por_assunto[_normalizar_texto(questao.assunto)].append(bool(item.acerto))

        topics = list(db.execute(select(Topic)).scalars())
        for topico in topics:
            valores = por_assunto.get(_normalizar_texto(topico.texto))
            if valores:
                topico.dominio = round(sum(1 for valor in valores if valor) / len(valores), 3)

        versoes = list(db.execute(
            select(NoticeVersion).where(NoticeVersion.chave == sessao.edital_chave)
        ).scalars())
        versao_ids = [versao.id for versao in versoes]
        posicoes = list(db.execute(
            select(Position).where(Position.notice_version_id.in_(versao_ids))
        ).scalars()) if versao_ids else []
        posicao_ids = [posicao.id for posicao in posicoes]

        planos = list(db.execute(
            select(PreparationPlan).where(
                PreparationPlan.estado == "ativo",
                PreparationPlan.position_id.in_(posicao_ids),
            )
        ).scalars()) if posicao_ids else []
        for plano in planos:
            recalcular_prioridades_evidencia(db, plano)

        db.flush()
    except Exception:
        logger.warning("diagnóstico concluído, mas integração ao ciclo falhou", exc_info=True)

    return sessao


def obter_item_diagnostico(db: Session, sessao_id: int, ordem: int):
    """Obtém um item específico do diagnóstico pela ordem (1-based, baseado na ordem de criação)."""
    from sqlalchemy import select
    if ordem is None or ordem < 1:
        raise ErroDiagnostico(f"ordem inválida: {ordem} (use 1-based)")
    # Ordenar por ID (ordem de criação) e pegar o n-ésimo
    return db.execute(
        select(DiagnosticItem)
        .where(DiagnosticItem.sessao_id == sessao_id)
        .order_by(DiagnosticItem.id)
        .offset(ordem - 1)
        .limit(1)
    ).scalar_one_or_none()


def gerar_relatorio_diagnostico(db: Session, sessao_id: int) -> dict:
    """Gera relatório do diagnóstico: lacunas por disciplina com nível de evidência."""
    sessao = db.get(DiagnosticSession, sessao_id)
    if sessao is None:
        raise ErroDiagnostico(f"Sessão {sessao_id} não encontrada")

    stmt = select(DiagnosticItem).where(DiagnosticItem.sessao_id == sessao_id)
    itens = list(db.execute(stmt).scalars())

    from collections import defaultdict
    por_disc: dict[str, dict] = defaultdict(lambda: {"total": 0, "acertos": 0, "pulados": 0, "pendentes": 0})
    por_assunto: dict[str, dict] = defaultdict(lambda: {"total": 0, "acertos": 0, "pulados": 0, "pendentes": 0})

    for item in itens:
        d = item.disciplina
        por_disc[d]["total"] += 1
        if item.resposta is None:
            por_disc[d]["pendentes"] += 1
        elif item.resposta.upper().strip() == "PULEI":
            por_disc[d]["pulados"] += 1
        elif item.acerto is True:
            por_disc[d]["acertos"] += 1

        assunto = item.questao.assunto if item.questao is not None else "Não informado"
        por_assunto[assunto]["total"] += 1
        if item.resposta is None:
            por_assunto[assunto]["pendentes"] += 1
        elif item.resposta.upper().strip() == "PULEI":
            por_assunto[assunto]["pulados"] += 1
        elif item.acerto is True:
            por_assunto[assunto]["acertos"] += 1

    relatorio = {
        "edital_chave": sessao.edital_chave,
        "disciplinas": [],
        "assuntos": [],
        "resumo_geral": {"total": 0, "acertos": 0, "taxa": 0.0},
    }

    total_geral = 0
    acertos_geral = 0

    for disc in sessao.disciplinas:
        vals = por_disc.get(disc, {"total": 0, "acertos": 0, "pulados": 0, "pendentes": 0})
        total = vals["total"]
        acertos = vals["acertos"]
        pulados = vals["pulados"]
        taxa = round(acertos / total * 100, 1) if total > 0 else 0.0

        # Nível de evidência baseado no tamanho da amostra
        if total == 0:
            evidencia = "sem dados"
        elif total < 5:
            evidencia = f"muito baixa ({total} questões)"
        elif total < 10:
            evidencia = f"baixa ({total} questões)"
        elif total < 20:
            evidencia = f"moderada ({total} questões)"
        else:
            evidencia = f"alta ({total} questões)"

        relatorio["disciplinas"].append({
            "disciplina": disc,
            "total": total,
            "acertos": acertos,
            "pulados": pulados,
            "pendentes": vals["pendentes"],
            "taxa_acerto": taxa,
            "nivel_evidencia": evidencia,
        })

        total_geral += total
        acertos_geral += acertos

    for assunto, vals in sorted(por_assunto.items(), key=lambda par: par[0].casefold()):
        total = vals["total"]
        acertos = vals["acertos"]
        relatorio["assuntos"].append({
            "assunto": assunto,
            "total": total,
            "acertos": acertos,
            "pulados": vals["pulados"],
            "pendentes": vals["pendentes"],
            "taxa_acerto": round(acertos / total * 100, 1) if total > 0 else 0.0,
        })

    relatorio["resumo_geral"]["total"] = total_geral
    relatorio["resumo_geral"]["acertos"] = acertos_geral
    relatorio["resumo_geral"]["taxa"] = round(acertos_geral / total_geral * 100, 1) if total_geral > 0 else 0.0

    return relatorio