"""Testes do perfil: fatos com origem, metas e disponibilidade (GEMINI 8/9.3)."""

from datetime import date

import pytest

from athenai.core.database import Base, make_engine, make_session_factory
from athenai.profile import (
    SlotDeclarado,
    criar_ou_atualizar_meta,
    fato_ativo,
    metas_ativas,
    parse_horas,
    registrar_fato,
    slots_da_semana,
    substituir_slots,
    valor_fato,
)
from athenai.profile.models import AvailabilitySlot, Goal, ProfileFact


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "perfil.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao


def test_fato_novo_substitui_o_anterior_e_preserva_historico(db):
    registrar_fato(db, chave="objetivo.cargos", valor="analista", origem="declarado")
    novo = registrar_fato(db, chave="objetivo.cargos", valor="técnico", origem="declarado")
    db.commit()

    assert valor_fato(db, "objetivo.cargos") == "técnico"
    estados = sorted(f.estado for f in db.query(ProfileFact).all())
    assert estados == ["ativo", "substituido"]
    assert fato_ativo(db, "objetivo.cargos").id == novo.id


def test_fato_guarda_origem_data_e_pergunta(db):
    registrar_fato(
        db, chave="rotina.compromissos", valor="trabalho", origem="declarado",
        pergunta_ou_fonte="C1: Quais compromissos fixos você tem durante a semana?",
    )
    db.commit()

    fato = fato_ativo(db, "rotina.compromissos")
    assert fato.origem == "declarado"
    assert fato.estado == "ativo"
    assert fato.data is not None
    assert fato.pergunta_ou_fonte.startswith("C1:")


def test_fato_ausente_e_none_nunca_zero(db):
    assert fato_ativo(db, "nao.existe") is None
    assert valor_fato(db, "nao.existe") is None


def test_meta_e_atualizada_nao_duplicada(db):
    primeira = criar_ou_atualizar_meta(
        db, descricao="Estar pronto para a primeira prova", prazo=date(2026, 12, 25)
    )
    db.commit()
    segunda = criar_ou_atualizar_meta(
        db, descricao="Estar pronto para a primeira prova", prazo=date(2027, 1, 31)
    )
    db.commit()

    assert primeira.id == segunda.id
    assert len(db.query(Goal).all()) == 1
    assert segunda.prazo == date(2027, 1, 31)
    assert [m.id for m in metas_ativas(db)] == [primeira.id]


def test_parse_horas_aceita_formatos_comuns_e_rejeita_resto():
    assert parse_horas("2") == 2.0
    assert parse_horas("2,5") == 2.5
    assert parse_horas("2.5") == 2.5
    assert parse_horas("2 horas") == 2.0
    assert parse_horas("muito") is None
    assert parse_horas(None) is None
    assert parse_horas("0") is None      # zero não é disponibilidade
    assert parse_horas("30") is None     # > 24 h é impossível


def test_slots_da_semana_cobre_seg_a_dom():
    slots = slots_da_semana(
        SlotDeclarado(horas_semana=2.0, horas_fim_semana=4.0, melhor_horario="manhã")
    )
    assert sorted(s.dia_semana for s in slots) == [0, 1, 2, 3, 4, 5, 6]
    assert all(s.janela == "manhã" and s.tipo == "flexivel" for s in slots)


def test_slots_sem_horas_nao_inventam_dias():
    slots = slots_da_semana(
        SlotDeclarado(horas_semana=None, horas_fim_semana=None, melhor_horario=None)
    )
    assert slots == []


def test_substituir_slots_e_estado_atual_nao_historico(db):
    substituir_slots(
        db, slots_da_semana(SlotDeclarado(2.0, None, "tarde"))
    )
    db.commit()
    assert len(db.query(AvailabilitySlot).all()) == 5

    substituir_slots(
        db, slots_da_semana(SlotDeclarado(3.0, 1.0, "noite"))
    )
    db.commit()
    linhas = db.query(AvailabilitySlot).all()
    assert len(linhas) == 7  # substituiu, não acumulou
    assert all(s.janela == "noite" for s in linhas)
