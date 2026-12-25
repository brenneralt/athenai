"""Integração da fundação 0030 aos fluxos reais (Fase 1).

Banco temporário via Alembic até a head — nunca `storage/athenai.db`.
Cobre: versionamento automático da questão ao tentar, classificação
automática tentativa→competência, intervenção por assistência e por
causa de erro, snapshot gerado a partir das evidências, leitura da
interpretação no resumo do Professor e prioridade do ciclo pelo
desempenho do snapshot mais recente.
"""

from datetime import date, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def db_session(tmp_path, monkeypatch):
    db_path = tmp_path / "integracao_memoria.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(cfg, "head")

    from athenai.core.database import make_engine, make_session_factory
    import athenai.contests.models  # noqa: F401
    import athenai.profile.models  # noqa: F401
    import athenai.questions.competencias  # noqa: F401
    import athenai.questions.models  # noqa: F401

    engine = make_engine(db_path)
    factory = make_session_factory(engine)
    sessao = factory()
    yield sessao
    sessao.close()
    engine.dispose()


@pytest.fixture()
def universo(db_session):
    from athenai.questions.competencias import Competency, CompetencyConcept, Concept
    from athenai.questions.models import Question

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
    conceito = Concept(nome="Frações", origem="validada", estado="ativa")
    comp = Competency(
        nome="Somar frações",
        descricao="Somar frações de mesmo denominador sem ajuda",
        origem="validada",
        estado="ativa",
    )
    db.add_all([conceito, comp])
    db.flush()
    db.add(
        CompetencyConcept(
            competency_id=comp.id,
            concept_id=conceito.id,
            papel="principal",
            origem="validada",
            estado="ativa",
        )
    )
    db.commit()
    return {"q": q, "comp": comp, "conceito": conceito}


class TestTelemetriaTentativa:
    def test_registrar_tentativa_versiona_e_classifica(self, db_session, universo):
        from athenai.questions.competencias import EvidenceClassification, QuestionVersion
        from athenai.questions.tentativas import registrar_tentativa

        db = db_session
        tentativa = registrar_tentativa(db, universo["q"].id, "A")
        db.commit()

        versoes = db.execute(
            select(QuestionVersion).where(QuestionVersion.question_id == universo["q"].id)
        ).scalars().all()
        assert len(versoes) == 1
        assert versoes[0].versao == 1
        assert versoes[0].gabarito == "A"

        assertivas = db.execute(
            select(EvidenceClassification).where(
                EvidenceClassification.attempt_id == tentativa.id
            )
        ).scalars().all()
        assert len(assertivas) == 1
        assert assertivas[0].competency_id == universo["comp"].id
        assert assertivas[0].direcao == "sustenta"
        assert assertivas[0].origem_classificacao == "automatica"

    def test_erro_classifica_contradiz_e_causa_vira_intervencao(self, db_session, universo):
        from athenai.questions.competencias import EvidenceClassification, LearningIntervention
        from athenai.questions.tentativas import registrar_causa_erro, registrar_tentativa

        db = db_session
        tentativa = registrar_tentativa(db, universo["q"].id, "B")
        registrar_causa_erro(db, tentativa.id, "desconhecimento", origem_causa="confirmada")
        db.commit()

        assertiva = db.execute(
            select(EvidenceClassification).where(
                EvidenceClassification.attempt_id == tentativa.id
            )
        ).scalar_one()
        assert assertiva.direcao == "contradiz"

        intervencoes = db.execute(
            select(LearningIntervention).where(
                LearningIntervention.target_attempt_id == tentativa.id
            )
        ).scalars().all()
        assert len(intervencoes) == 1
        assert intervencoes[0].tipo == "feedback"
        assert intervencoes[0].origem == "usuario"

    def test_assistencia_registra_intervencao_sem_classificar_como_independente(
        self, db_session, universo
    ):
        from athenai.questions.competencias import LearningIntervention
        from athenai.questions.tentativas import registrar_tentativa

        db = db_session
        tentativa = registrar_tentativa(
            db, universo["q"].id, "A", nivel_assistencia="explicacao"
        )
        db.commit()

        intervencao = db.execute(
            select(LearningIntervention).where(
                LearningIntervention.target_attempt_id == tentativa.id
            )
        ).scalar_one()
        assert intervencao.tipo == "explicacao"
        assert intervencao.competency_id == universo["comp"].id


class TestTipoTransferencia:
    """Fase 3.4: derivação determinística persistida na tentativa.

    Primeiro contato → None; acerto independente anterior em questão
    distinta do mesmo assunto → 1 (T1); repetir a mesma questão → 0 (T0).
    """

    def test_derivacao_t0_t1_e_primeiro_contato(self, db_session, universo):
        from athenai.questions.models import Question
        from athenai.questions.tentativas import registrar_tentativa

        db = db_session
        q1 = universo["q"]
        q2 = Question(
            banca="cesgranrio", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina="Matemática", assunto="Frações",
            enunciado="3/4 + 1/4 = ?", gabarito="A", origem="oficial",
        )
        db.add(q2)
        db.flush()

        t1 = registrar_tentativa(db, q1.id, "A")   # primeiro contato
        t2 = registrar_tentativa(db, q2.id, "A")   # questão distinta, mesmo assunto
        t3 = registrar_tentativa(db, q1.id, "A")   # repetida
        db.commit()

        assert t1.tipo_transferencia is None
        assert t2.tipo_transferencia == 1
        assert t3.tipo_transferencia == 0


class TestSnapshotELeituras:
    def _semear_tentativas(self, db_session, universo):
        # 3 questões DISTINTAS do mesmo assunto: o avaliador deduplica
        # repetidas por questão, então a mesma questão 3x daria amostra 1.
        from athenai.questions.models import Question
        from athenai.questions.tentativas import registrar_tentativa

        db = db_session
        questoes = [universo["q"]]
        for enunciado in ("2/3 + 1/3 = ?", "3/4 + 1/4 = ?"):
            q = Question(
                banca="cesgranrio",
                ano=2026,
                orgao="IBGE",
                cargo="Recenseador",
                disciplina="Matemática",
                assunto="Frações",
                enunciado=enunciado,
                gabarito="A",
                origem="oficial",
            )
            db.add(q)
            questoes.append(q)
        db.flush()
        registrar_tentativa(db, questoes[0].id, "A")
        registrar_tentativa(db, questoes[1].id, "A")
        registrar_tentativa(db, questoes[2].id, "B")
        db.commit()

    def test_gerar_snapshot_persiste_seis_dimensoes(self, db_session, universo):
        from athenai.questions.integracao_memoria import gerar_snapshot_competencia
        from athenai.questions.snapshots import reconstruir_resultado

        db = db_session
        self._semear_tentativas(db, universo)
        snap = gerar_snapshot_competencia(db, universo["comp"].id)
        db.commit()

        assert snap is not None
        assert len(snap.resultados) == 6
        reconstruido = reconstruir_resultado(db, snap.id)
        assert reconstruido is not None
        desempenho = reconstruido.obter_dimensao("desempenho")
        assert desempenho is not None
        assert desempenho.valor == pytest.approx(2 / 3, abs=0.01)
        assert desempenho.amostra == 3

    def test_interpretacao_desempenho_para_atividade(self, db_session, universo):
        """Fase 3.2: o helper expõe (valor, interpretação) do snapshot por assunto."""
        from athenai.questions.integracao_memoria import (
            gerar_snapshot_competencia,
            interpretacao_desempenho_por_assunto,
        )

        db = db_session
        self._semear_tentativas(db, universo)
        gerar_snapshot_competencia(db, universo["comp"].id)
        db.commit()

        valor, interpretacao = interpretacao_desempenho_por_assunto(db, "Frações")
        assert valor == pytest.approx(2 / 3, abs=0.01)
        assert interpretacao == "evidencia_limitada"

    def test_professor_le_interpretacao_do_snapshot(self, db_session, universo):
        from athenai.questions.integracao_memoria import gerar_snapshot_competencia
        from athenai.questions.teaching.professor import montar_resumo_historico

        db = db_session
        self._semear_tentativas(db, universo)
        gerar_snapshot_competencia(db, universo["comp"].id)
        db.commit()

        resumo = montar_resumo_historico(db, "Matemática", "Frações")
        assert "INTERPRETAÇÃO ATUAL POR COMPETÊNCIA" in resumo
        assert "Somar frações" in resumo
        assert "interpretação revisável, não fato" in resumo

    def test_prioridade_do_ciclo_usa_desempenho_do_snapshot(self, db_session, universo):
        from athenai.contests.ciclo import calcular_prioridade_evidencia
        from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
        from athenai.questions.integracao_memoria import gerar_snapshot_competencia
        from athenai.questions.models import PreparationPlan

        db = db_session
        self._semear_tentativas(db, universo)
        gerar_snapshot_competencia(db, universo["comp"].id)

        edital = NoticeVersion(
            chave="teste-integracao-memoria",
            arquivo="edital.pdf",
            hash_sha256="ab" * 32,
            versao=1,
            texto_por_pagina=[],
            extracao_estado="conferido",
        )
        db.add(edital)
        db.flush()
        posicao = Position(
            notice_version_id=edital.id,
            nome="Recenseador",
            origem="oficial",
            estado_revisao="confirmado",
        )
        db.add(posicao)
        db.flush()
        disciplina = Discipline(position_id=posicao.id, nome="Matemática", peso=2.0)
        db.add(disciplina)
        db.flush()
        # Tópico SEM domínio legado medido (None): sem o snapshot a
        # prioridade seria None; com desempenho 2/3 no snapshot, calcula.
        topico = Topic(discipline_id=disciplina.id, texto="Frações")
        db.add(topico)
        db.flush()
        hoje = date.today()
        plano = PreparationPlan(
            position_id=posicao.id,
            versao_parametros="v1",
            estado="ativo",
            data_inicio=hoje,
            data_prova=hoje + timedelta(days=30),
            dias_restantes=30,
            horas_liquidas_total=60.0,
            horas_estudo_novo=40.0,
            horas_revisao=12.0,
            horas_simulados=6.0,
            horas_folga=2.0,
        )
        db.add(plano)
        db.commit()

        assert topico.dominio is None
        prioridade = calcular_prioridade_evidencia(db, plano, topico.id, "Matemática", 2.0)
        assert prioridade is not None
        # lacuna = 1 - 2/3, peso 2, urgência ~0 -> piso 0.1 => ~0.0667
        assert prioridade == pytest.approx((1 - 2 / 3) * 2.0 * 0.1, abs=0.01)
