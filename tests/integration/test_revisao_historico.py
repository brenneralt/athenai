"""Rematerialização de edital preserva histórico de estudo (guarda de serviço)."""
from datetime import date

import pytest
from sqlalchemy import select

from athenai.contests.models import NoticeVersion, Position
from athenai.contests.revisao import materializar_positions
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.models import (
    Attempt,
    PreparationPlan,
    Question,
    StudyBlock,
    StudyDifficulty,
)

EXTRACAO = {
    "cargo": [{
        "nome": {"valor": "Recenseador"},
        "disciplinas": [{
            "nome": {"valor": "Matemática"},
            "conteudo_programatico": [{"valor": "Frações"}],
        }],
    }],
}


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "revisao_historico.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        edital = NoticeVersion(
            chave="edital-teste", arquivo="teste.pdf", hash_sha256="abc",
            versao=1, extracao_estado="conferido", extracao=EXTRACAO,
            correcoes={}, texto_por_pagina={},
        )
        sessao.add(edital)
        sessao.flush()
        pos = Position(
            notice_version_id=edital.id, nome="Recenseador",
            origem="declarado e conferido", estado_revisao="confirmado",
        )
        sessao.add(pos)
        sessao.flush()
        yield sessao, edital, pos
    engine.dispose()


def test_rematerializa_sem_historico(db):
    sessao, edital, _pos = db
    criados = materializar_positions(sessao, edital)
    assert len(criados) == 1
    assert criados[0].nome == "Recenseador"


def test_rematerializa_com_plano_e_bloco_e_recusado(db):
    sessao, edital, pos = db
    plano = PreparationPlan(
        position_id=pos.id, versao_parametros="v1", estado="ativo",
        data_inicio=date(2026, 1, 1), data_prova=date(2027, 1, 31),
        dias_restantes=365, horas_liquidas_total=100,
        horas_estudo_novo=60, horas_revisao=20, horas_simulados=10,
        horas_folga=10,
    )
    sessao.add(plano)
    sessao.flush()
    bloco = StudyBlock(
        plano_id=plano.id, ordem=1, disciplina_nome="Matemática",
        topico_texto="Frações", estado="concluido",
    )
    sessao.add(bloco)
    sessao.flush()
    sessao.add(
        StudyDifficulty(
            block_id=bloco.id, disciplina_nome="Matemática",
            topico_texto="Frações", motivo="dificuldade em frações",
        )
    )
    sessao.commit()

    with pytest.raises(ValueError, match="arquive o plano antes"):
        materializar_positions(sessao, edital)

    # Nada foi apagado
    assert sessao.get(Position, pos.id) is not None
    assert sessao.execute(select(StudyBlock).where(StudyBlock.plano_id == plano.id)).all()
