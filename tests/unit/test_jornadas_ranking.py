"""Fase 5 (ADR-015 Etapa 3): ranking determinístico de atenção entre jornadas.

Banco temporário via `create_all` — nunca o banco real. Cobre a ordem
(prazo + lacuna + revisões vencidas), jornada sem plano, o CLI
`jornadas listar` e o prefixo da jornada prioritária no passo do
dashboard.
"""

import json
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.questions.competencias  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401

HOJE = date(2026, 12, 23)


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "ranking.db")
    Base.metadata.create_all(engine)
    sessao = make_session_factory(engine)()
    yield sessao
    sessao.close()
    engine.dispose()


def _semear_jornada(db, *, nome, prazo, prioridade, dominio, vencidos=0, chave):
    from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
    from athenai.profile.models import LearningJourney
    from athenai.questions.models import PreparationPlan, SpacedRepetitionCard, StudyBlock

    nv = NoticeVersion(
        chave=chave, arquivo="edital.pdf", hash_sha256=(chave * 8)[:64],
        versao=1, texto_por_pagina=[], extracao_estado="conferido",
    )
    db.add(nv)
    db.flush()
    pos = Position(
        notice_version_id=nv.id, nome=nome, origem="oficial",
        estado_revisao="confirmado",
    )
    db.add(pos)
    db.flush()
    disc = Discipline(position_id=pos.id, nome="Matemática", peso=1.0)
    db.add(disc)
    db.flush()
    topico = Topic(discipline_id=disc.id, texto=f"Tópico de {nome}", dominio=dominio)
    db.add(topico)
    db.flush()
    jornada = LearningJourney(
        tipo="concurso", nome=nome, prazo=prazo, estado="ativa",
        prioridade_declarada=prioridade, position_id=pos.id,
    )
    db.add(jornada)
    db.flush()
    plano = PreparationPlan(
        position_id=pos.id,
        journey_id=jornada.id,
        versao_parametros="v1",
        estado="ativo",
        data_inicio=HOJE - timedelta(days=30),
        data_prova=prazo or (HOJE + timedelta(days=180)),
        dias_restantes=max((prazo - HOJE).days, 0) if prazo else 180,
        horas_liquidas_total=60.0,
        horas_estudo_novo=40.0,
        horas_revisao=12.0,
        horas_simulados=6.0,
        horas_folga=2.0,
    )
    db.add(plano)
    db.flush()
    db.add(StudyBlock(
        plano_id=plano.id, ordem=1, tipo="estudo",
        disciplina_nome="Matemática", topico_texto=topico.texto,
        discipline_id=disc.id, topico_id=topico.id,
        duracao_planejada_min=45, estado="pendente",
    ))
    for i in range(vencidos):
        db.add(SpacedRepetitionCard(
            # unique (escopo_tipo, escopo_id): cada cartão vencido com id próprio
            escopo_tipo="assunto", escopo_id=9000 + i * 7 + topico.id,
            escopo_chave=f"assunto:Matemática:{topico.texto}",
            intervalo_dias=1, facilidade=2.5, repeticoes=1,
            proxima_revisao=HOJE - timedelta(days=1), ultima_qualidade=0,
        ))
    db.commit()
    return jornada


class TestRankearJornadas:
    def test_urgente_e_fraca_primeiro(self, db):
        from athenai.contests.ciclo import rankear_jornadas

        urgente = _semear_jornada(
            db, nome="Urgente", prazo=HOJE + timedelta(days=10),
            prioridade=1, dominio=0.2, vencidos=3, chave="urgente2027",
        )
        tranquila = _semear_jornada(
            db, nome="Tranquila", prazo=HOJE + timedelta(days=170),
            prioridade=3, dominio=0.9, vencidos=0, chave="tranquila2027",
        )

        ranking = rankear_jornadas(db, hoje=HOJE)

        assert [i["journey_id"] for i in ranking] == [urgente.id, tranquila.id]
        assert 0 < ranking[0]["score"] <= 1.0
        assert ranking[0]["score"] > ranking[1]["score"]
        assert any("prazo em 10" in m for m in ranking[0]["motivos"])
        assert any("3 revisão" in m for m in ranking[0]["motivos"])
        assert any("lacuna medida" in m for m in ranking[0]["motivos"])

    def test_jornada_sem_plano_rankia_sem_medicao(self, db):
        from athenai.contests.ciclo import rankear_jornadas
        from athenai.profile.models import LearningJourney

        db.add(LearningJourney(
            tipo="academico", nome="Cálculo I", prazo=None, estado="ativa",
            prioridade_declarada=2,
        ))
        db.commit()

        ranking = rankear_jornadas(db, hoje=HOJE)
        assert len(ranking) == 1
        assert ranking[0]["plano_id"] is None
        assert "sem medição ainda" in ranking[0]["motivos"]


class TestCliJornadasListar:
    def test_listar_json(self, db):
        from athenai.cli import cmd_jornadas

        _semear_jornada(
            db, nome="Urgente", prazo=HOJE + timedelta(days=10),
            prioridade=1, dominio=0.2, vencidos=0, chave="urgente2027",
        )
        factory = make_session_factory(db.get_bind())
        linhas: list[str] = []
        codigo = cmd_jornadas(
            SimpleNamespace(subcomando="listar", json=True),
            escrever=linhas.append,
            Sessao=lambda: _ctx(factory),
        )
        assert codigo == 0
        dados = json.loads("\n".join(linhas))
        assert dados["jornadas"][0]["nome"] == "Urgente"


def _ctx(factory):
    import contextlib

    @contextlib.contextmanager
    def _gerenciador():
        sessao = factory()
        try:
            yield sessao
        finally:
            sessao.close()

    return _gerenciador()


class TestPassoComJornadaPrioritaria:
    def test_detalhe_prefixa_jornada_e_motivo(self):
        from athenai.gui.main import _proximo_passo

        ciclo = {
            "sessao_em_andamento": None,
            "proximo": {
                "rotulo": "Matemática — Porcentagem",
                "duracao_planejada_min": 45,
                "motivo": "Próximo bloco da sequência.",
            },
        }
        passo = _proximo_passo(
            {"revisoes": {"pendentes": 0}},
            ciclo,
            jornada_prioritaria={
                "nome": "IBGE Recenseador",
                "motivos": ["prazo em 10 dia(s)", "lacuna medida de 80%"],
            },
        )
        assert passo["detalhe"].startswith(
            "Jornada prioritária: IBGE Recenseador — prazo em 10 dia(s). "
        )
