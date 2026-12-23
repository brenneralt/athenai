"""Fase 3.0b: popular conceitos/competências a partir dos tópicos do edital.

Banco temporário via Alembic até a head — nunca o banco real. Cobre:
criação como proposta (nunca validada), idempotência, recusa de edital
não conferido no CLI e a cadeia completa (população → tentativa
classificada pela fundação).
"""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def db_session(tmp_path, monkeypatch):
    db_path = tmp_path / "popular.db"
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
def cargo(db_session):
    from athenai.contests.models import Discipline, NoticeVersion, Position, Topic

    db = db_session
    nv = NoticeVersion(
        chave="ibge-teste",
        arquivo="edital.pdf",
        hash_sha256="cd" * 32,
        versao=1,
        texto_por_pagina=[],
        extracao_estado="conferido",
    )
    db.add(nv)
    db.flush()
    pos = Position(
        notice_version_id=nv.id,
        nome="Recenseador",
        origem="declarado e conferido",
        estado_revisao="confirmado",
    )
    db.add(pos)
    db.flush()
    lp = Discipline(position_id=pos.id, nome="Língua Portuguesa", peso=1.0)
    mat = Discipline(position_id=pos.id, nome="Matemática", peso=1.0)
    db.add_all([lp, mat])
    db.flush()
    db.add_all([
        Topic(discipline_id=lp.id, texto="Compreensão de texto"),
        Topic(discipline_id=lp.id, texto="Concordância verbal"),
        Topic(discipline_id=mat.id, texto="Porcentagem"),
    ])
    db.commit()
    return pos


class TestPopularCompetencias:
    def test_popula_propostas_sem_duplicar(self, db_session, cargo):
        from sqlalchemy import select

        from athenai.questions.competencias import (
            Competency,
            CompetencyConcept,
            Concept,
        )
        from athenai.questions.integracao_memoria import popular_conceitos_competencias

        db = db_session
        criados = popular_conceitos_competencias(db, cargo.id)
        db.commit()
        assert criados == {"conceitos": 3, "competencias": 3, "vinculos": 3}

        for conceito in db.execute(select(Concept)).scalars().all():
            assert conceito.origem == "proposta_documento"
            assert conceito.estado == "proposta"
        for comp in db.execute(select(Competency)).scalars().all():
            assert comp.estado == "proposta"

        # idempotente: segunda rodada não cria nada
        de_novo = popular_conceitos_competencias(db, cargo.id)
        db.commit()
        assert de_novo == {"conceitos": 0, "competencias": 0, "vinculos": 0}
        assert len(db.execute(select(CompetencyConcept)).scalars().all()) == 3

    def test_cadeia_tentativa_classificada_apos_popular(self, db_session, cargo):
        from sqlalchemy import select

        from athenai.questions.competencias import EvidenceClassification
        from athenai.questions.integracao_memoria import popular_conceitos_competencias
        from athenai.questions.models import Question
        from athenai.questions.tentativas import registrar_tentativa

        db = db_session
        popular_conceitos_competencias(db, cargo.id)
        q = Question(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina="Matemática", assunto="Porcentagem",
            enunciado="10% de 200 = ?", gabarito="A", origem="oficial",
        )
        db.add(q)
        db.flush()
        tentativa = registrar_tentativa(db, q.id, "A")
        db.commit()

        assertivas = db.execute(
            select(EvidenceClassification).where(
                EvidenceClassification.attempt_id == tentativa.id
            )
        ).scalars().all()
        assert len(assertivas) == 1
        assert assertivas[0].direcao == "sustenta"

    def test_validar_propostas_ativa_sem_apagar_origem(self, db_session, cargo):
        from sqlalchemy import select

        from athenai.questions.competencias import Competency, Concept
        from athenai.questions.integracao_memoria import (
            popular_conceitos_competencias,
            validar_propostas,
        )

        db = db_session
        popular_conceitos_competencias(db, cargo.id)
        db.commit()

        contagem = validar_propostas(db)
        db.commit()
        assert contagem == {"conceitos": 3, "competencias": 3, "vinculos": 3}
        assert all(
            c.estado == "ativa" and c.origem == "proposta_documento"
            for c in db.execute(select(Concept)).scalars().all()
        )
        assert all(
            c.estado == "ativa"
            for c in db.execute(select(Competency)).scalars().all()
        )
        # idempotente: nada pendente na segunda rodada
        assert validar_propostas(db) == {
            "conceitos": 0, "competencias": 0, "vinculos": 0
        }

    def test_cli_recusa_edital_nao_conferido(self, db_session, cargo, capsys):
        from types import SimpleNamespace

        from sqlalchemy import select

        from athenai.contests.models import NoticeVersion
        from athenai.knowledge.cli import cmd_popular_competencias

        db = db_session
        nv = db.execute(select(NoticeVersion)).scalars().first()
        nv.extracao_estado = "extraido"
        db.commit()

        codigo = cmd_popular_competencias(SimpleNamespace(chave="ibge-teste"))
        assert codigo == 1
        assert "não está conferido" in capsys.readouterr().err
