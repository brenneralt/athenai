"""Teste ORM da memória de aprendizagem: assertivas, intervenções, snapshots.

Cobre upgrade real em banco temporário (nunca `storage/athenai.db`) e as
invariantes da fundação revisada:

- classificações append-only: corrigir supersede, nunca edita/apaga;
- intervenção registrada como sequência (sem alegação causal);
- snapshot imutável com entradas/exclusão motivada; gabarito V2 gera
  snapshot novo sem tocar o snapshot da V1 ("concluiu então" ≠ "conclui hoje").
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

RAIZ = Path(__file__).resolve().parents[2]
UTC = timezone.utc


@pytest.fixture()
def db_session(tmp_path, monkeypatch):
    db_path = tmp_path / "memoria.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(cfg, "head")

    from athenai.core.database import make_engine, make_session_factory
    import athenai.profile.models  # noqa: F401
    import athenai.questions.competencias  # noqa: F401
    import athenai.questions.models  # noqa: F401

    engine = make_engine(db_path)
    factory = make_session_factory(engine)
    sessao = factory()
    yield sessao
    sessao.close()
    engine.dispose()


def _dt(dias: int) -> datetime:
    return datetime(2026, 1, 1, 12, tzinfo=UTC) + timedelta(days=dias)


@pytest.fixture()
def universo(db_session):
    from athenai.profile.models import LearningJourney
    from athenai.questions.competencias import (
        Competency,
        Concept,
        CompetencyConcept,
        JourneyCompetency,
        QuestionVersion,
    )
    from athenai.questions.models import Attempt, Question

    db = db_session
    q = Question(
        banca="cesgranrio",
        ano=2026,
        orgao="IBGE",
        cargo="Recenseador",
        disciplina="Matemática",
        assunto="Frações",
        enunciado="1/2 + 1/2 = ?",
        gabarito="A",
        origem="oficial",
    )
    db.add(q)
    db.flush()
    versao1 = QuestionVersion(
        question_id=q.id,
        versao=1,
        enunciado=q.enunciado,
        gabarito="A",
        origem="importacao",
        registrado_em=_dt(0),
    )
    versao2 = QuestionVersion(
        question_id=q.id,
        versao=2,
        enunciado=q.enunciado,
        gabarito="B",
        origem="correcao",
        motivo="gabarito retificado",
        registrado_em=_dt(30),
    )
    db.add_all([versao1, versao2])

    c1 = Concept(nome="Frações", origem="validada", estado="ativa")
    c2 = Concept(nome="Somatórios", origem="validada", estado="ativa")
    db.add_all([c1, c2])
    db.flush()

    comp = Competency(
        nome="Somar frações",
        descricao="Somar frações de mesmo denominador sem ajuda",
        origem="validada",
        estado="ativa",
    )
    comp2 = Competency(
        nome="Interpretar somatórios",
        descricao="Interpretar somatório simples em palavras",
        origem="proposta_llm",
        estado="proposta",
    )
    db.add_all([comp, comp2])
    db.flush()

    db.add_all(
        [
            CompetencyConcept(
                competency_id=comp.id,
                concept_id=c1.id,
                papel="principal",
                origem="validada",
                estado="ativa",
            ),
            CompetencyConcept(
                competency_id=comp.id,
                concept_id=c2.id,
                papel="mobilizado",
                origem="validada",
                estado="ativa",
            ),
        ]
    )

    jornada = LearningJourney(tipo="concurso", nome="IBGE 2027")
    db.add(jornada)
    db.flush()
    db.add(
        JourneyCompetency(
            journey_id=jornada.id,
            competency_id=comp.id,
            nivel_esperado=0.8,
            obrigatorio=True,
            estado="em_avaliacao",
        )
    )

    # Acontecimentos: erro dia 0, explicação dia 5, acerto probatório dia 10
    # (resposta "A": certa na V1, incorreta na V2 — o caso central).
    a1 = Attempt(
        question_id=q.id,
        resposta="C",
        acerto=False,
        nivel_assistencia="independente",
        tipo_sessao="estudo",
        data=_dt(0),
    )
    a2 = Attempt(
        question_id=q.id,
        resposta="A",
        acerto=True,
        nivel_assistencia="independente",
        tipo_sessao="estudo",
        data=_dt(10),
    )
    db.add_all([a1, a2])
    db.flush()
    db.commit()

    return {
        "q": q,
        "v1": versao1,
        "v2": versao2,
        "c1": c1,
        "c2": c2,
        "comp": comp,
        "comp2": comp2,
        "jornada": jornada,
        "a1": a1,
        "a2": a2,
    }


class TestMemoriaAprendizagem:
    def test_classificacao_antiga_preservada_ao_corrigir(self, db_session, universo):
        from athenai.questions.competencias import EvidenceClassification
        from athenai.questions.snapshots import classificacoes_vigentes

        db = db_session
        auto = EvidenceClassification(
            attempt_id=universo["a2"].id,
            competency_id=universo["comp"].id,
            direcao="sustenta",
            origem_classificacao="automatica",
            confianca=0.6,
            registrado_em=_dt(10),
        )
        db.add(auto)
        db.flush()
        manual = EvidenceClassification(
            attempt_id=universo["a2"].id,
            competency_id=universo["comp"].id,
            direcao="contextualiza",
            origem_classificacao="usuario",
            justificativa="questão anulável — só contextualiza",
            confianca=0.9,
            registrado_em=_dt(12),
        )
        db.add(manual)
        db.flush()
        auto.superseded_by_id = manual.id
        auto.substituido_em = _dt(12)
        db.commit()

        antigas = db.execute(
            select(EvidenceClassification).where(EvidenceClassification.id == auto.id)
        ).scalar_one()
        assert antigas.direcao == "sustenta"  # nunca editada
        assert antigas.superseded_by_id == manual.id

        vigentes = classificacoes_vigentes(db, attempt_id=universo["a2"].id)
        assert [c.id for c in vigentes] == [manual.id]

    def test_intervencao_registra_sequencia_sem_causalidade(self, db_session, universo):
        from athenai.questions.competencias import LearningIntervention

        db = db_session
        db.add(
            LearningIntervention(
                tipo="explicacao",
                origem="professor",
                descricao="Denominadores iguais somam os numeradores",
                ocorrido_em=_dt(5),
                target_question_id=universo["q"].id,
                competency_id=universo["comp"].id,
            )
        )
        db.commit()

        intervencoes = db.execute(select(LearningIntervention)).scalars().all()
        assert len(intervencoes) == 1
        ocorrido = intervencoes[0].ocorrido_em
        if ocorrido.tzinfo is None:  # SQLite devolve naive
            ocorrido = ocorrido.replace(tzinfo=UTC)
        assert ocorrido == _dt(5)
        assert _dt(0) < ocorrido < _dt(10)

    def test_snapshot_v1_intacto_apos_recalculo_com_v2(self, db_session, universo):
        from athenai.questions.avaliacao import (
            AvaliacaoDimensao,
            ResultadoAvaliacao,
        )
        from athenai.questions.snapshots import (
            EntradaSnapshot,
            reconstruir_resultado,
            registrar_snapshot,
            snapshot_mais_recente,
        )

        db = db_session
        resultado_v1 = ResultadoAvaliacao(
            competencia_id=universo["comp"].id,
            dimensoes=[
                AvaliacaoDimensao(
                    dimensao="desempenho",
                    valor=0.5,
                    interpretacao="evidencia_limitada",
                    amostra=2,
                    evidencia_suporte=[universo["a2"].id],
                    evidencia_contraria=[universo["a1"].id],
                    limitacoes="2 tentativas independentes",
                )
            ],
            calculado_em=_dt(15),
        )
        snap1 = registrar_snapshot(
            db,
            universo["comp"].id,
            resultado_v1,
            entradas=[
                EntradaSnapshot(
                    dimensao="desempenho",
                    attempt_id=universo["a2"].id,
                    question_id=universo["q"].id,
                    question_version_id=universo["v1"].id,
                    papel="suporte",
                    gabarito_utilizado="A",
                    dados_snapshot={"resposta": "A", "acerto": True},
                ),
                EntradaSnapshot(
                    dimensao="desempenho",
                    attempt_id=universo["a1"].id,
                    papel="contraria",
                    gabarito_utilizado="A",
                    dados_snapshot={"resposta": "C", "acerto": False},
                ),
                EntradaSnapshot(
                    dimensao="desempenho",
                    uso="excluido",
                    motivo_exclusao="fora do recorte temporal do snapshot",
                ),
            ],
            contexto={"titulo": "antes da retificação"},
        )
        db.commit()

        # Hoje: gabarito corrigido (V2=B) → a mesma resposta "A" é incorreta.
        resultado_v2 = ResultadoAvaliacao(
            competencia_id=universo["comp"].id,
            dimensoes=[
                AvaliacaoDimensao(
                    dimensao="desempenho",
                    valor=0.0,
                    interpretacao="dificuldade_recorrente",
                    amostra=2,
                    evidencia_suporte=[],
                    evidencia_contraria=[universo["a1"].id, universo["a2"].id],
                    limitacoes="segundo gabarito V2",
                )
            ],
            calculado_em=_dt(40),
        )
        snap2 = registrar_snapshot(
            db,
            universo["comp"].id,
            resultado_v2,
            entradas=[
                EntradaSnapshot(
                    dimensao="desempenho",
                    attempt_id=universo["a2"].id,
                    question_id=universo["q"].id,
                    question_version_id=universo["v2"].id,
                    papel="contraria",
                    gabarito_utilizado="B",
                    dados_snapshot={"resposta": "A", "acerto": False},
                )
            ],
            contexto={"titulo": "após retificação do gabarito"},
        )
        db.commit()

        # "O que concluiu na época" — snapshot V1 intacto e reconstruível.
        rec1 = reconstruir_resultado(db, snap1.id)
        assert rec1 is not None
        dim1 = rec1.obter_dimensao("desempenho")
        assert dim1 is not None
        assert dim1.valor == 0.5
        assert dim1.evidencia_suporte == [universo["a2"].id]

        # "O que conclui hoje" — projeção atual é o snapshot mais recente.
        assert snapshot_mais_recente(db, universo["comp"].id).id == snap2.id
        rec2 = reconstruir_resultado(db, snap2.id)
        assert rec2 is not None
        dim2 = rec2.obter_dimensao("desempenho")
        assert dim2 is not None
        assert dim2.valor == 0.0
        assert dim2.evidencia_contraria == [universo["a2"].id]

    def test_prerequisito_cruza_conceitos(self, db_session, universo):
        from athenai.questions.competencias import CompetencyPrerequisite

        db = db_session
        db.add(
            CompetencyPrerequisite(
                competency_id=universo["comp2"].id,
                prerequisite_id=universo["comp"].id,
                tipo="parcial",
                origem="proposta_llm",
                estado="proposta",
            )
        )
        db.commit()
        linhas = db.execute(select(CompetencyPrerequisite)).scalars().all()
        assert len(linhas) == 1
