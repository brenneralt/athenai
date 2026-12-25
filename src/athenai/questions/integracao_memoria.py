"""Integração da fundação de aprendizagem aos fluxos reais (Fase 1).

Liga os acontecimentos que já existiam (`Attempt`, `ErrorAnalysis`,
`Question`) às estruturas da migration 0030 — sem criar tabelas novas:

- `QuestionVersion`: garante a versão imutável do conteúdo corrente da
  questão na primeira tentativa (ou quando o conteúdo mudou desde a
  última versão registrada);
- `EvidenceClassification`: assertiva automática tentativa→competência
  quando a competência está vinculada (via `CompetencyConcept`) a um
  conceito cujo nome casa com o `assunto` da questão. Direção:
  acerto sustenta, erro contradiz, pulo contextualiza. Idempotente:
  tentativa já classificada (inclusive manualmente) não é reclassificada;
- `LearningIntervention`: registra a sequência — tentativa com
  assistência vira intervenção do tipo correspondente; registrar causa
  de erro vira intervenção `feedback`. Sem alegação causal;
- Snapshots: `gerar_snapshot_competencia` avalia as 6 dimensões
  (`avaliacao.avaliar_competencia`) sobre as classificações vigentes e
  persiste via `snapshots.registrar_snapshot`, com entradas incluídas/
  excluídas motivadas por dimensão.

Tudo aqui é best-effort nos chamadores: os hooks rodam em savepoint
(`begin_nested`) e bancos anteriores à 0030 (sem as tabelas) são
detectados por `tem_tabelas_memoria` — a integração nunca derruba o
registro da tentativa nem o encerramento do bloco.
"""

from __future__ import annotations

from datetime import timezone
from typing import Iterable

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from athenai.questions.avaliacao import (
    TentativaAvaliacao,
    avaliar_competencia,
)
from athenai.questions.competencias import (
    Competency,
    CompetencyAssessmentSnapshot,
    CompetencyConcept,
    Concept,
    EvidenceClassification,
    JourneyCompetency,
    LearningIntervention,
    QuestionVersion,
)
from athenai.questions.models import Attempt, ErrorAnalysis, Question
from athenai.questions.snapshots import (
    EntradaSnapshot,
    registrar_snapshot,
    snapshot_mais_recente,
)

# Nível de assistência da tentativa -> tipo de intervenção registrada.
_TIPO_POR_ASSISTENCIA = {
    "demonstracao": "demonstracao",
    "explicacao": "explicacao",
    "pistas": "pista",
    "tentativa_guiada": "orientacao",
}

_TABELAS_MEMORIA = ("evidence_classification", "competency_assessment_snapshot")


def _norm(texto: object) -> str:
    return " ".join(str(texto or "").split()).casefold()


def _como_utc(momento):
    if momento is None:
        return None
    if momento.tzinfo is None:
        return momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc)


def tem_tabelas_memoria(db: Session) -> bool:
    """True se o banco já passou pela migration 0030 (tabelas presentes).

    Via SQL na conexão da própria sessão — nunca `inspect(engine)`:
    abrir conexão nova do engine no meio da transação pode desfazer o
    trabalho já flushado pelo chamador.
    """
    try:
        presentes = set(
            db.execute(
                text(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name IN ('evidence_classification', "
                    "'competency_assessment_snapshot')"
                )
            ).scalars().all()
        )
        return set(_TABELAS_MEMORIA) <= presentes
    except Exception:
        return False


def competencias_do_assunto(db: Session, assunto: str | None) -> list[Competency]:
    """Competências (não deprecadas) vinculadas a conceito de mesmo nome do assunto.

    É a única ponte automática questão→competência hoje: conceito e
    assunto são ambos texto livre; o casamento é normalizado
    (espaços/caixa). Sem vínculo cadastrado, nenhuma classificação nasce.
    """
    alvo = _norm(assunto)
    if not alvo:
        return []
    stmt = (
        select(Competency)
        .join(CompetencyConcept, CompetencyConcept.competency_id == Competency.id)
        .join(Concept, Concept.id == CompetencyConcept.concept_id)
        .where(Competency.estado != "deprecada")
        .where(Concept.estado != "deprecada")
        .where(CompetencyConcept.estado != "deprecada")
        .order_by(Competency.id)
    )
    vistas: dict[int, Competency] = {}
    for comp in db.execute(stmt).scalars().all():
        if _norm(comp.nome) == alvo or any(
            _norm(c.conceito.nome) == alvo for c in comp.conceitos if c.conceito
        ):
            vistas[comp.id] = comp
    return list(vistas.values())


def garantir_versao_questao(db: Session, questao: Question) -> QuestionVersion | None:
    """Versão imutável do conteúdo corrente; cria se ausente ou divergente."""
    atual = db.execute(
        select(QuestionVersion)
        .where(QuestionVersion.question_id == questao.id)
        .order_by(QuestionVersion.versao.desc())
    ).scalars().first()
    if (
        atual is not None
        and atual.enunciado == questao.enunciado
        and atual.gabarito == questao.gabarito
        and atual.alternativas == questao.alternativas
        and atual.texto_apoio == questao.texto_apoio
    ):
        return atual
    alternativas = questao.alternativas
    if alternativas is not None and not isinstance(alternativas, (dict, list, str)):
        alternativas = str(alternativas)
    versao = QuestionVersion(
        question_id=questao.id,
        versao=(atual.versao + 1) if atual is not None else 1,
        enunciado=questao.enunciado,
        alternativas=alternativas,
        gabarito=questao.gabarito,
        texto_apoio=questao.texto_apoio,
        origem="importacao" if atual is None else "edicao_conteudo",
    )
    db.add(versao)
    db.flush()
    return versao


def _classificacao_vigente(db: Session, attempt_id: int, competency_id: int):
    return db.execute(
        select(EvidenceClassification).where(
            EvidenceClassification.attempt_id == attempt_id,
            EvidenceClassification.competency_id == competency_id,
            EvidenceClassification.superseded_by_id.is_(None),
        )
    ).scalars().first()


def classificar_tentativa(db: Session, tentativa: Attempt) -> list[EvidenceClassification]:
    """Assertivas automáticas da tentativa para as competências do assunto."""
    questao = db.get(Question, tentativa.question_id)
    if questao is None:
        return []
    if tentativa.acerto is True:
        direcao = "sustenta"
    elif tentativa.acerto is False:
        direcao = "contradiz"
    else:
        direcao = "contextualiza"
    criadas: list[EvidenceClassification] = []
    for comp in competencias_do_assunto(db, questao.assunto):
        if _classificacao_vigente(db, tentativa.id, comp.id) is not None:
            continue
        assertiva = EvidenceClassification(
            attempt_id=tentativa.id,
            competency_id=comp.id,
            direcao=direcao,
            origem_classificacao="automatica",
            justificativa=(
                f"assunto '{questao.assunto}' vinculado à competência "
                f"'{comp.nome}'; assistência={tentativa.nivel_assistencia}"
            ),
        )
        db.add(assertiva)
        criadas.append(assertiva)
    db.flush()
    return criadas


def registrar_intervencao_tentativa(
    db: Session, tentativa: Attempt, competency_id: int | None = None
) -> LearningIntervention | None:
    """Intervenção correspondente ao nível de assistência (se houver)."""
    tipo = _TIPO_POR_ASSISTENCIA.get(tentativa.nivel_assistencia)
    if tipo is None:
        return None
    existente = db.execute(
        select(LearningIntervention).where(
            LearningIntervention.target_attempt_id == tentativa.id,
            LearningIntervention.tipo == tipo,
        )
    ).scalars().first()
    if existente is not None:
        return existente
    intervencao = LearningIntervention(
        tipo=tipo,
        origem="sistema",
        descricao=f"tentativa com assistência '{tentativa.nivel_assistencia}'",
        ocorrido_em=_como_utc(tentativa.data),
        session_id=tentativa.study_session_id,
        target_attempt_id=tentativa.id,
        target_question_id=tentativa.question_id,
        competency_id=competency_id,
    )
    db.add(intervencao)
    db.flush()
    return intervencao


def derivar_tipo_transferencia(db: Session, tentativa: Attempt) -> int | None:
    """Tipo de transferência derivável da tentativa (Fase 3.4, determinístico).

    0 (T0): já houve tentativa anterior nesta mesma questão.
    1 (T1): já houve acerto independente anterior em questão distinta
    do mesmo assunto. Caso contrário, None — primeiro contato não é
    transferência, e T2/T3 (variação de contexto/combinação) não são
    derivados automaticamente: ficam não classificados, declarados na
    dimensão de transferência do snapshot.
    """
    questao = db.get(Question, tentativa.question_id)
    if questao is None:
        return None
    anterior_mesma = db.execute(
        select(Attempt.id).where(
            Attempt.question_id == tentativa.question_id,
            Attempt.id < tentativa.id,
        )
    ).first()
    if anterior_mesma is not None:
        return 0
    anterior_t1 = db.execute(
        select(Attempt.id)
        .join(Question, Question.id == Attempt.question_id)
        .where(Question.assunto == questao.assunto)
        .where(Attempt.question_id != tentativa.question_id)
        .where(Attempt.id < tentativa.id)
        .where(Attempt.acerto.is_(True))
        .where(Attempt.nivel_assistencia.in_(["independente", "avaliacao"]))
    ).first()
    return 1 if anterior_t1 is not None else None


def registrar_telemetria_tentativa(db: Session, tentativa: Attempt) -> dict[str, int]:
    """Versiona a questão, classifica e registra a intervenção da tentativa."""
    if not tem_tabelas_memoria(db):
        return {"versoes": 0, "classificacoes": 0, "intervencoes": 0}
    # Fase 3.4: persiste a derivação (sem coluna — banco pré-0032 — o
    # flush falha e o chamador desfaz só a telemetria via savepoint).
    if getattr(tentativa, "tipo_transferencia", None) is None:
        tentativa.tipo_transferencia = derivar_tipo_transferencia(db, tentativa)
    questao = db.get(Question, tentativa.question_id)
    versoes = 0
    if questao is not None:
        antes = db.execute(
            select(QuestionVersion.id).where(QuestionVersion.question_id == questao.id)
        ).scalars().all()
        garantir_versao_questao(db, questao)
        depois = db.execute(
            select(QuestionVersion.id).where(QuestionVersion.question_id == questao.id)
        ).scalars().all()
        versoes = len(depois) - len(antes)
    classificacoes = classificar_tentativa(db, tentativa)
    competency_id = classificacoes[0].competency_id if classificacoes else None
    intervencao = registrar_intervencao_tentativa(db, tentativa, competency_id)
    return {
        "versoes": versoes,
        "classificacoes": len(classificacoes),
        "intervencoes": 1 if intervencao is not None else 0,
    }


def registrar_intervencao_causa_erro(db: Session, erro: ErrorAnalysis) -> None:
    """Causa de erro registrada vira intervenção `feedback` (sequência, sem causalidade)."""
    if not tem_tabelas_memoria(db):
        return
    existente = db.execute(
        select(LearningIntervention).where(
            LearningIntervention.target_attempt_id == erro.attempt_id,
            LearningIntervention.tipo == "feedback",
        )
    ).scalars().first()
    if existente is not None:
        return
    vigente = db.execute(
        select(EvidenceClassification)
        .where(
            EvidenceClassification.attempt_id == erro.attempt_id,
            EvidenceClassification.superseded_by_id.is_(None),
        )
        .order_by(EvidenceClassification.id)
    ).scalars().first()
    db.add(
        LearningIntervention(
            tipo="feedback",
            origem="usuario" if erro.origem_causa == "confirmada" else "sistema",
            descricao=f"causa de erro registrada: {erro.causa} ({erro.origem_causa})",
            target_attempt_id=erro.attempt_id,
            target_question_id=erro.question_id,
            competency_id=vigente.competency_id if vigente else None,
        )
    )
    db.flush()


def _motivo_exclusao(tentativa: Attempt) -> str:
    if tentativa.acerto is None:
        return "tentativa sem avaliação (pulo) — não é evidência de acerto nem de erro"
    if tentativa.nivel_assistencia not in ("independente", "avaliacao"):
        return (
            f"tentativa com assistência '{tentativa.nivel_assistencia}' — "
            "não conta como evidência independente nesta dimensão"
        )
    return "não incluída no cálculo desta dimensão"


def gerar_snapshot_competencia(
    db: Session, competencia_id: int, *, contexto: dict | None = None
) -> CompetencyAssessmentSnapshot | None:
    """Avalia e persiste um snapshot da competência a partir das assertivas vigentes.

    Retorna None sem tabelas da 0030 ou sem evidência classificada.
    """
    if not tem_tabelas_memoria(db):
        return None
    assertivas = db.execute(
        select(EvidenceClassification)
        .where(
            EvidenceClassification.competency_id == competencia_id,
            EvidenceClassification.superseded_by_id.is_(None),
        )
        .order_by(EvidenceClassification.attempt_id, EvidenceClassification.id)
    ).scalars().all()
    if not assertivas:
        return None
    classificacao_por_tentativa: dict[int, EvidenceClassification] = {}
    for assertiva in assertivas:
        classificacao_por_tentativa.setdefault(assertiva.attempt_id, assertiva)

    tentativas_brutas = [
        t
        for t in db.execute(
            select(Attempt).where(Attempt.id.in_(classificacao_por_tentativa))
        ).scalars().all()
    ]
    tentativas_brutas.sort(key=lambda t: (_como_utc(t.data), t.id))

    intervencoes = db.execute(
        select(LearningIntervention).where(
            LearningIntervention.competency_id == competencia_id
        )
    ).scalars().all()
    causas = {
        e.attempt_id: e.causa
        for e in db.execute(
            select(ErrorAnalysis).where(
                ErrorAnalysis.attempt_id.in_(classificacao_por_tentativa)
            )
        ).scalars().all()
    }

    vistas: set[int] = set()
    tentativas: list[TentativaAvaliacao] = []
    for t in tentativas_brutas:
        com_instrucao = any(
            iv.target_attempt_id == t.id
            or (
                iv.session_id is not None
                and t.study_session_id is not None
                and iv.session_id == t.study_session_id
                and _como_utc(iv.ocorrido_em) is not None
                and _como_utc(t.data) is not None
                and _como_utc(iv.ocorrido_em) < _como_utc(t.data)
            )
            for iv in intervencoes
        )
        tentativas.append(
            TentativaAvaliacao(
                id=t.id,
                question_id=t.question_id,
                data=_como_utc(t.data),
                acerto=t.acerto,
                nivel_assistencia=t.nivel_assistencia,
                tempo_segundos=t.tempo_segundos,
                confianca_declarada=t.confianca_declarada,
                tipo_transferencia=getattr(t, "tipo_transferencia", None),
                instrucao_intermediaria=com_instrucao,
                repetida=t.question_id in vistas,
            )
        )
        vistas.add(t.question_id)

    linhas_jornada = db.execute(
        select(JourneyCompetency).where(
            JourneyCompetency.competency_id == competencia_id
        )
    ).scalars().all()
    from athenai.profile.models import LearningJourney

    total_jornadas = len(
        db.execute(
            select(LearningJourney).where(LearningJourney.estado == "ativa")
        ).scalars().all()
    )
    sustenta = sum(
        1
        for t in tentativas
        if t.acerto is True and t.nivel_assistencia in ("independente", "avaliacao")
    )
    jornadas_demonstradas = (
        {linha.journey_id: sustenta for linha in linhas_jornada} if linhas_jornada else {}
    )

    resultado = avaliar_competencia(
        competencia_id,
        tentativas,
        causas_erro=causas,
        jornadas_demonstradas=jornadas_demonstradas,
        total_jornadas=total_jornadas,
    )

    versao_por_questao: dict[int, QuestionVersion | None] = {}
    for t in tentativas_brutas:
        if t.question_id not in versao_por_questao:
            versao_por_questao[t.question_id] = db.execute(
                select(QuestionVersion)
                .where(QuestionVersion.question_id == t.question_id)
                .order_by(QuestionVersion.versao.desc())
            ).scalars().first()

    entradas: list[EntradaSnapshot] = []
    por_id = {t.id: t for t in tentativas_brutas}
    for dim in resultado.dimensoes:
        for tid in dim.evidencia_suporte:
            t = por_id[tid]
            entradas.append(_entrada(dim.dimensao, t, classificacao_por_tentativa, versao_por_questao, "incluido", "suporte"))
        for tid in dim.evidencia_contraria:
            t = por_id[tid]
            entradas.append(_entrada(dim.dimensao, t, classificacao_por_tentativa, versao_por_questao, "incluido", "contraria"))
        incluidos = set(dim.evidencia_suporte) | set(dim.evidencia_contraria)
        for t in tentativas_brutas:
            if t.id not in incluidos:
                entradas.append(
                    _entrada(
                        dim.dimensao, t, classificacao_por_tentativa, versao_por_questao,
                        "excluido", "neutro", _motivo_exclusao(t),
                    )
                )

    return registrar_snapshot(
        db,
        competencia_id,
        resultado,
        entradas,
        contexto=contexto or {"origem": "integracao_memoria"},
    )


def _entrada(dimensao, tentativa, classificacoes, versoes, uso, papel, motivo=None):
    questao = tentativa.questao
    versao = versoes.get(tentativa.question_id)
    assertiva = classificacoes.get(tentativa.id)
    return EntradaSnapshot(
        dimensao=dimensao,
        attempt_id=tentativa.id,
        classification_id=assertiva.id if assertiva else None,
        question_id=tentativa.question_id,
        question_version_id=versao.id if versao else None,
        uso=uso,
        papel=papel,
        gabarito_utilizado=questao.gabarito if questao else None,
        motivo_exclusao=motivo,
        dados_snapshot={
            "resposta": tentativa.resposta,
            "acerto": tentativa.acerto,
            "nivel_assistencia": tentativa.nivel_assistencia,
            "data": _como_utc(tentativa.data).isoformat() if tentativa.data else None,
        },
    )


def gerar_snapshots_para_topico(
    db: Session, assunto: str | None
) -> list[CompetencyAssessmentSnapshot]:
    """Gera snapshot para cada competência vinculada ao assunto (tópico)."""
    if not tem_tabelas_memoria(db):
        return []
    gerados = []
    for comp in competencias_do_assunto(db, assunto):
        snap = gerar_snapshot_competencia(db, comp.id)
        if snap is not None:
            gerados.append(snap)
    return gerados


def snapshot_desempenho_por_assunto(db: Session, assunto: str | None) -> float | None:
    """Desempenho do snapshot mais recente das competências do assunto (ou None)."""
    if not tem_tabelas_memoria(db):
        return None
    for comp in competencias_do_assunto(db, assunto):
        snap = snapshot_mais_recente(db, comp.id)
        if snap is None:
            continue
        for linha in snap.resultados:
            if linha.dimensao == "desempenho" and linha.valor is not None:
                return linha.valor
    return None


def popular_conceitos_competencias(db: Session, position_id: int) -> dict[str, int]:
    """Cria conceitos/competências propostos a partir dos tópicos do cargo (Fase 3.0b).

    Para cada `Topic` das disciplinas do cargo: um `Concept` e uma
    `Competency` de mesmo nome (origem `proposta_documento`, estado
    `proposta` — nascem como proposta revisável, nunca validados) ligados
    por `CompetencyConcept` papel `principal`. Idempotente por nome
    normalizado: rodar de novo não duplica. Sem tópicos, retorna zeros.
    """
    from athenai.contests.models import Discipline, Position, Topic

    pos = db.get(Position, position_id)
    if pos is None:
        raise ValueError(f"cargo não encontrado (id {position_id})")
    topicos = (
        db.execute(
            select(Topic)
            .join(Discipline, Discipline.id == Topic.discipline_id)
            .where(Discipline.position_id == pos.id)
            .order_by(Discipline.id, Topic.id)
        )
        .scalars()
        .all()
    )
    conceitos_por_nome = {
        _norm(c.nome): c for c in db.execute(select(Concept)).scalars().all()
    }
    competencias_por_nome = {
        _norm(c.nome): c for c in db.execute(select(Competency)).scalars().all()
    }
    vinculos_existentes = {
        (v.competency_id, v.concept_id)
        for v in db.execute(select(CompetencyConcept)).scalars().all()
    }
    criados = {"conceitos": 0, "competencias": 0, "vinculos": 0}
    for topico in topicos:
        nome = (topico.texto or "").strip()
        if not nome:
            continue
        conceito = conceitos_por_nome.get(_norm(nome))
        if conceito is None:
            conceito = Concept(
                nome=nome,
                descricao=f"Tópico do edital: {topico.disciplina.nome if topico.disciplina else ''}".strip(),
                origem="proposta_documento",
                estado="proposta",
            )
            db.add(conceito)
            db.flush()
            conceitos_por_nome[_norm(nome)] = conceito
            criados["conceitos"] += 1
        competencia = competencias_por_nome.get(_norm(nome))
        disc_nome = topico.disciplina.nome if topico.disciplina else ""
        if competencia is None:
            competencia = Competency(
                nome=nome,
                descricao=f"Resolver questões sobre {nome} ({disc_nome}) sem assistência",
                origem="proposta_documento",
                estado="proposta",
            )
            db.add(competencia)
            db.flush()
            competencias_por_nome[_norm(nome)] = competencia
            criados["competencias"] += 1
        if (competencia.id, conceito.id) not in vinculos_existentes:
            db.add(
                CompetencyConcept(
                    competency_id=competencia.id,
                    concept_id=conceito.id,
                    papel="principal",
                    origem="proposta_documento",
                    estado="proposta",
                )
            )
            vinculos_existentes.add((competencia.id, conceito.id))
            criados["vinculos"] += 1
    db.flush()
    return criados


def interpretacao_desempenho_por_assunto(
    db: Session, assunto: str | None
) -> tuple[float | None, str | None]:
    """(valor, interpretação) do desempenho no snapshot mais recente do assunto."""
    if not tem_tabelas_memoria(db):
        return None, None
    for comp in competencias_do_assunto(db, assunto):
        snap = snapshot_mais_recente(db, comp.id)
        if snap is None:
            continue
        for linha in snap.resultados:
            if linha.dimensao == "desempenho":
                return linha.valor, linha.interpretacao
    return None, None


def registrar_intervencao_dificuldade(db: Session, dificuldade) -> None:
    """Dificuldade registrada em sessão vira ocorrência de orientação (Fase 3.5).

    Sequência sem causalidade: registra QUE houve a dificuldade, quando
    e em que sessão — o efeito é interpretação posterior (snapshots).
    """
    if not tem_tabelas_memoria(db):
        return
    descricao = f"dificuldade registrada: {dificuldade.motivo}"
    existente = db.execute(
        select(LearningIntervention).where(
            LearningIntervention.session_id == dificuldade.session_id,
            LearningIntervention.tipo == "orientacao",
            LearningIntervention.descricao == descricao,
        )
    ).scalars().first()
    if existente is not None:
        return
    competency_id = None
    comps = competencias_do_assunto(db, getattr(dificuldade, "topico_texto", None))
    if comps:
        competency_id = comps[0].id
    db.add(
        LearningIntervention(
            tipo="orientacao",
            origem="sistema",
            descricao=descricao,
            ocorrido_em=_como_utc(getattr(dificuldade, "criado_em", None)),
            session_id=dificuldade.session_id,
            competency_id=competency_id,
        )
    )
    db.flush()


def validar_propostas(db: Session) -> dict[str, int]:
    """Valida todas as propostas da fundação (usuário aprovou a lista).

    Conceitos, competências e vínculos em estado `proposta` passam a
    `ativa` — a origem (`proposta_documento` etc.) é preservada como
    proveniência de criação; quem valida é o estado, não a origem.
    Idempotente: sem propostas, retorna zeros.
    """
    contagem = {"conceitos": 0, "competencias": 0, "vinculos": 0}
    for conceito in db.execute(
        select(Concept).where(Concept.estado == "proposta")
    ).scalars().all():
        conceito.estado = "ativa"
        contagem["conceitos"] += 1
    for competencia in db.execute(
        select(Competency).where(Competency.estado == "proposta")
    ).scalars().all():
        competencia.estado = "ativa"
        contagem["competencias"] += 1
    for vinculo in db.execute(
        select(CompetencyConcept).where(CompetencyConcept.estado == "proposta")
    ).scalars().all():
        vinculo.estado = "ativa"
        contagem["vinculos"] += 1
    db.flush()
    return contagem


def linhas_interpretacao(db: Session, assuntos: Iterable[str]) -> list[str]:
    """Linhas rotuladas da interpretação atual (snapshots) para o prompt do Professor."""
    if not tem_tabelas_memoria(db):
        return []
    linhas: list[str] = []
    vistas: set[int] = set()
    for assunto in assuntos:
        for comp in competencias_do_assunto(db, assunto):
            if comp.id in vistas:
                continue
            vistas.add(comp.id)
            snap = snapshot_mais_recente(db, comp.id)
            if snap is None:
                continue
            partes = []
            for linha in snap.resultados:
                if linha.dimensao in ("desempenho", "retencao") and linha.valor is not None:
                    partes.append(
                        f"{linha.dimensao} {linha.valor:.2f} "
                        f"({linha.interpretacao}, amostra {linha.amostra})"
                    )
            if partes:
                quando = _como_utc(snap.calculado_em)
                linhas.append(
                    f"- Competência '{comp.nome}': {'; '.join(partes)}"
                    + (f" — snapshot de {quando.date()}" if quando else "")
                    + " (interpretação revisável, não fato)."
                )
    return linhas
