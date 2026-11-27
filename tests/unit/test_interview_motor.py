"""Testes do motor da entrevista (GEMINI 5.2): estado, retomada, resumo,
confirmação com efeitos (meta e disponibilidade) e correção de bloco."""

from datetime import date

import pytest

from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog
from athenai.interview import MotorEntrevista, eh_nao_sei, parse_data
from athenai.interview.catalogo import BLOCOS, PERGUNTAS, perguntas_do_bloco
from athenai.interview.models import InterviewAnswer
from athenai.profile.fatos import valor_fato
from athenai.profile.metas import metas_ativas
from athenai.profile.models import AvailabilitySlot, ProfileFact


@pytest.fixture()
def motor(tmp_path):
    engine = make_engine(tmp_path / "entrevista.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    sessao_db = Sessao()
    m = MotorEntrevista(sessao_db)
    m.iniciar()
    yield m
    sessao_db.close()


def _ir_ate(motor: MotorEntrevista, bloco: str) -> None:
    """Responde "não sei" no que falta e confirma até chegar ao bloco pedido."""
    while motor.bloco_atual != bloco and not motor.concluida:
        while motor.pergunta_atual is not None:
            motor.nao_sei()
        motor.confirmar_bloco()


def test_eh_nao_sei_e_parse_data():
    assert eh_nao_sei("não sei") and eh_nao_sei(" Nao Sei ")
    assert not eh_nao_sei("sei sim")
    assert parse_data("25/12/2026") == date(2026, 12, 25)
    assert parse_data("2027-01-31") == date(2027, 1, 31)
    assert parse_data("não sei") is None
    assert parse_data(None) is None


def test_fluxo_bloco_a_com_pular_e_nao_sei(motor):
    assert motor.pergunta_atual.id == "A1"

    motor.responder("Analista e técnico")   # A1 → fato
    motor.nao_sei()                         # A2 → resposta sem fato
    motor.pular()                           # A3 → pendente, sem fato
    motor.responder("Qualquer lugar do Brasil")  # A4 → fato

    assert motor.pergunta_atual.id == "A5"

    motor.responder("Estabilidade")   # A5
    motor.responder("Nenhuma")        # A6
    assert motor.pergunta_atual is None

    resumo = motor.resumo_bloco()
    assert [p.id for p, _ in resumo] == ["A1", "A2", "A3", "A4", "A5", "A6"]
    estados = {p.id: (r.estado if r else None) for p, r in resumo}
    assert estados["A1"] == "respondida"
    assert estados["A2"] == "respondida"   # respondeu "não sei"
    assert estados["A3"] == "pulada"       # pulou → pendente no resumo

    # fatos: A1, A4, A5, A6 ("não sei" e pulada não viram fato)
    chaves = {f.chave for f in motor._db.query(ProfileFact).all()}
    assert chaves == {
        "objetivo.cargos", "objetivo.regioes", "objetivo.prioridades", "objetivo.bancas",
    }
    assert valor_fato(motor._db, "objetivo.nivel") is None  # ausente → indeterminado


def test_confirmar_bloco_b_gera_meta_com_prazo(motor):
    _ir_ate(motor, "B")
    motor.responder("Sim, IBGE em 31/01/2027")   # B1
    motor.responder("25/12/2026")                # B2
    proximo = motor.confirmar_bloco()

    assert proximo == "C"
    metas = metas_ativas(motor._db)
    assert len(metas) == 1
    assert metas[0].prazo == date(2026, 12, 25)


def test_confirmar_bloco_b_sem_prazo_nao_inventa_meta(motor):
    _ir_ate(motor, "B")
    motor.responder("não sei")  # B1
    motor.responder("não sei")  # B2
    proximo = motor.confirmar_bloco()

    assert proximo == "C"
    assert metas_ativas(motor._db) == []


def test_confirmar_bloco_c_gera_disponibilidade_semanal(motor):
    _ir_ate(motor, "C")
    motor.responder("trabalho 8h")   # C1
    motor.responder("2")             # C2 horas seg-sex
    motor.responder("4")             # C3 horas fim de semana
    motor.responder("manhã")         # C4 melhor horário
    motor.responder("não sei")       # C5
    motor.responder("nenhum")        # C6
    motor.confirmar_bloco()

    slots = motor._db.query(AvailabilitySlot).all()
    assert sorted(s.dia_semana for s in slots) == [0, 1, 2, 3, 4, 5, 6]
    assert all(s.janela == "manhã" for s in slots)


def test_confirmar_bloco_c_sem_horas_nao_cria_slots(motor):
    _ir_ate(motor, "C")
    motor.responder("nada fixo")  # C1
    motor.responder("não sei")    # C2
    motor.responder("não sei")    # C3
    motor.responder("não sei")    # C4
    motor.responder("não sei")    # C5
    motor.responder("não sei")    # C6
    motor.confirmar_bloco()

    assert motor._db.query(AvailabilitySlot).all() == []


def test_confirmar_exige_bloco_fechado(motor):
    motor.responder("Analista")
    with pytest.raises(RuntimeError, match="perguntas abertas"):
        motor.confirmar_bloco()


def test_estado_e_salvo_e_entrevista_e_retomavel(tmp_path):
    engine = make_engine(tmp_path / "retomada.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    with Sessao() as db:
        m1 = MotorEntrevista(db)
        m1.iniciar()
        m1.responder("Analista")
        m1.pular()
        id_sessao = m1.sessao.id

    # nova instância (usuário fechou e voltou depois)
    with Sessao() as db:
        m2 = MotorEntrevista(db)
        sessao = m2.iniciar()
        assert sessao.id == id_sessao            # mesma sessão, sem duplicar
        assert m2.pergunta_atual.id == "A3"      # retoma na próxima em aberto
        assert sessao.estado == "em_andamento"


def test_refazer_bloco_apaga_respostas_e_fatos(motor):
    motor.responder("Analista")
    motor.responder("Superior")
    motor.pular()

    apagadas = motor.refazer_bloco()

    assert apagadas == 3
    assert motor.pergunta_atual.id == "A1"       # voltou ao início do bloco
    assert motor._db.query(InterviewAnswer).all() == []
    assert motor._db.query(ProfileFact).all() == []


def test_entrevista_completa_conclui_e_audita(motor):
    for bloco in BLOCOS:
        for pergunta in perguntas_do_bloco(bloco):
            motor.responder(f"resposta para {pergunta.id}")
        proximo = motor.confirmar_bloco()
        if bloco == "G":
            assert proximo is None
        else:
            assert proximo == BLOCOS[BLOCOS.index(bloco) + 1]

    assert motor.concluida
    assert motor.pergunta_atual is None
    acoes = [a.acao for a in motor._db.query(AuditLog).all()]
    assert "entrevista_iniciada" in acoes
    assert "entrevista_concluida" in acoes
    # um fato por pergunta respondida (nenhuma "não sei"/pulada)
    assert motor._db.query(ProfileFact).count() == len(PERGUNTAS)


def test_resumo_marcа_pulada_como_pendente(motor):
    motor.pular()
    _, resposta = motor.resumo_bloco()[0]
    assert resposta.estado == "pulada"  # 5.2: puladas ficam pendentes
