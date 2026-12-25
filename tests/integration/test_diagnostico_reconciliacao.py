"""Reconciliação diagnóstico → tentativas (migration 0034).

Banco temporário via Alembic até a head — nunca `storage/athenai.db`.
Cobre: itens respondidos viram tentativas `avaliacao`/`diagnostico`
uma única vez (idempotência por `attempt_id`), PULEI sem acerto/erro,
item sem resposta ignorado, telemetria da fundação 0030 disparada e o
hook em `concluir_diagnostico`.
"""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def db_session(tmp_path, monkeypatch):
    db_path = tmp_path / "diagnostico_reconciliacao.db"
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
    """Sessão com 4 itens de Porcentagem: acerto, erro, PULEI, sem resposta."""
    from athenai.questions.competencias import (
        Competency,
        CompetencyConcept,
        Concept,
    )
    from athenai.questions.models import (
        DiagnosticItem,
        DiagnosticSession,
        Question,
    )

    db = db_session
    conceito = Concept(nome="Porcentagem", origem="validada", estado="ativa")
    comp = Competency(
        nome="Calcular porcentagem",
        descricao="Aplicar porcentagem em situações-problema",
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

    questoes = []
    for i in range(4):
        q = Question(
            banca="Banca Teste",
            ano=2026,
            orgao="Órgão Teste",
            cargo="Analista",
            disciplina="Matemática",
            assunto="Porcentagem",
            enunciado=f"Questão {i + 1} de porcentagem (gabarito B).",
            gabarito="B",
            origem="oficial",
        )
        questoes.append(q)
    db.add_all(questoes)
    db.flush()

    sessao = DiagnosticSession(
        edital_chave="teste-reconciliacao",
        disciplinas=["Matemática"],
        questoes_por_disciplina=4,
        estado="concluido",
    )
    db.add(sessao)
    db.flush()

    itens = [
        DiagnosticItem(
            sessao_id=sessao.id, question_id=questoes[0].id,
            disciplina="Matemática", resposta="B", acerto=True,
            tempo_segundos=30, confianca="certeza",
        ),
        DiagnosticItem(
            sessao_id=sessao.id, question_id=questoes[1].id,
            disciplina="Matemática", resposta="A", acerto=False,
            tempo_segundos=45,
        ),
        DiagnosticItem(
            sessao_id=sessao.id, question_id=questoes[2].id,
            disciplina="Matemática", resposta="PULEI", acerto=None,
        ),
        DiagnosticItem(
            sessao_id=sessao.id, question_id=questoes[3].id,
            disciplina="Matemática",
        ),
    ]
    db.add_all(itens)
    db.commit()
    return {"sessao": sessao, "itens": itens, "comp": comp}


def test_reconciliacao_cria_tentativas_e_idempotente(db_session, universo):
    from athenai.questions.competencias import (
        EvidenceClassification,
        QuestionVersion,
    )
    from athenai.questions.models import Attempt, ErrorAnalysis
    from athenai.questions.tentativas import (
        reconciliar_diagnostico_para_tentativas,
    )

    db = db_session
    resumo = reconciliar_diagnostico_para_tentativas(db, universo["sessao"].id)
    db.commit()

    assert resumo == {"criadas": 3, "ignoradas": 1}

    tentativas = db.execute(select(Attempt)).scalars().all()
    assert len(tentativas) == 3
    assert all(t.nivel_assistencia == "avaliacao" for t in tentativas)
    assert all(t.tipo_sessao == "diagnostico" for t in tentativas)
    por_resposta = {t.resposta: t for t in tentativas}
    assert por_resposta["B"].acerto is True
    assert por_resposta["B"].tempo_segundos == 30
    assert por_resposta["A"].acerto is False
    assert por_resposta["PULEI"].acerto is None

    # Vínculo item → tentativa; item sem resposta segue sem tentativa.
    itens = db.execute(select(type(universo["itens"][0]))).scalars().all()
    vinculados = {i.attempt_id for i in itens if i.attempt_id is not None}
    assert vinculados == {t.id for t in tentativas}

    # Telemetria da fundação: versão da questão + classificação por direção.
    assert db.execute(select(QuestionVersion)).scalars().all() != []
    classificacoes = db.execute(select(EvidenceClassification)).scalars().all()
    direcoes = {c.attempt_id: c.direcao for c in classificacoes}
    assert direcoes[por_resposta["B"].id] == "sustenta"
    assert direcoes[por_resposta["A"].id] == "contradiz"
    assert direcoes[por_resposta["PULEI"].id] == "contextualiza"

    # Erro gera análise pendente; acerto e PULEI não.
    erros = db.execute(select(ErrorAnalysis)).scalars().all()
    assert [e.attempt_id for e in erros] == [por_resposta["A"].id]

    # Segunda execução: nenhuma tentativa nova.
    resumo2 = reconciliar_diagnostico_para_tentativas(db, universo["sessao"].id)
    db.commit()
    assert resumo2 == {"criadas": 0, "ignoradas": 4}
    assert db.execute(select(Attempt)).scalars().all().__len__() == 3


def test_concluir_diagnostico_reconcilia(db_session):
    from athenai.questions.models import Attempt, DiagnosticItem, DiagnosticSession, Question
    from athenai.questions.tentativas import concluir_diagnostico

    db = db_session
    q = Question(
        banca="Banca Teste", ano=2026, orgao="Órgão Teste", cargo="Analista",
        disciplina="Matemática", assunto="Assunto Sem Competência",
        enunciado="Questão da conclusão (gabarito A).", gabarito="A",
        origem="oficial",
    )
    db.add(q)
    db.flush()
    sessao = DiagnosticSession(
        edital_chave="teste-conclusao", disciplinas=["Matemática"],
        questoes_por_disciplina=1, estado="em_andamento",
    )
    db.add(sessao)
    db.flush()
    db.add(DiagnosticItem(
        sessao_id=sessao.id, question_id=q.id, disciplina="Matemática",
        resposta="A", acerto=True, tempo_segundos=10,
    ))
    db.commit()

    concluir_diagnostico(db, sessao.id)
    db.commit()
    tentativas = db.execute(select(Attempt)).scalars().all()
    assert len(tentativas) == 1
    assert tentativas[0].tipo_sessao == "diagnostico"

    # Re-concluir não duplica.
    concluir_diagnostico(db, sessao.id)
    db.commit()
    assert len(db.execute(select(Attempt)).scalars().all()) == 1
