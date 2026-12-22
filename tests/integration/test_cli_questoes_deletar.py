"""Testes de integração do CLI `athenai questoes deletar` (Lote 1).

Verifica remoção de questão com e sem tentativas associadas,
confirmação interativa e flag --forcar.
"""

import pytest

from athenai.cli import cmd_questoes_deletar
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions import registrar_tentativa
from athenai.questions.models import Question


class Args:
    """Namespace simples para simular argparse."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        defaults = {
            "forcar": False,
        }
        for key, value in defaults.items():
            if key not in self.__dict__:
                setattr(self, key, value)


@pytest.fixture()
def db(tmp_path):
    """Banco temporário com uma questão."""
    engine = make_engine(tmp_path / "cli_questoes_deletar.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        questao = Question(
            banca="Cebraspe",
            ano=2026,
            orgao="IBGE",
            cargo="Recenseador",
            disciplina="Língua Portuguesa",
            assunto="Concordância verbal",
            enunciado="Assinale a opção correta.",
            gabarito="C",
            alternativas={
                "A": "Opção A",
                "B": "Opção B",
                "C": "Opção C",
            },
            origem="importado",
        )
        sessao.add(questao)
        sessao.commit()
        yield sessao, Sessao, questao


def _capturar():
    saidas: list[str] = []
    return saidas.append, saidas


def test_deletar_questao_sem_tentativas(db):
    """Questão sem tentativas pode ser deletada com --forcar."""
    _, Sessao, questao = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_deletar(
        Args(questao_id=questao.id, forcar=True), escrever=escrever, Sessao=Sessao
    )

    assert rc == 0
    assert "removida com sucesso" in "\n".join(saidas)

    # Verificar que a questão não existe mais
    with Sessao() as sessao:
        assert sessao.get(Question, questao.id) is None


def test_deletar_questao_com_tentativas_sem_forcar_retorna_erro(db):
    """Questão com tentativas exige --forcar (não interativo)."""
    _, Sessao, questao = db
    with Sessao() as sessao:
        registrar_tentativa(
            sessao,
            questao.id,
            "A",
            nivel_assistencia="independente",
            tipo_sessao="estudo",
        )
        sessao.commit()

    escrever, saidas = _capturar()

    rc = cmd_questoes_deletar(
        Args(questao_id=questao.id, forcar=False), escrever=escrever, Sessao=Sessao
    )

    assert rc == 2
    assert "tem" in "\n".join(saidas).lower()
    assert "tentativa" in "\n".join(saidas).lower()

    # Questão ainda deve existir
    with Sessao() as sessao:
        assert sessao.get(Question, questao.id) is not None


def test_deletar_questao_com_tentativas_com_forcar_e_recusado(db):
    """Questão com tentativas NÃO é deletada nem com --forcar (preserva histórico)."""
    _, Sessao, questao = db
    with Sessao() as sessao:
        registrar_tentativa(
            sessao,
            questao.id,
            "A",
            nivel_assistencia="independente",
            tipo_sessao="estudo",
        )
        sessao.commit()

    escrever, saidas = _capturar()

    rc = cmd_questoes_deletar(
        Args(questao_id=questao.id, forcar=True), escrever=escrever, Sessao=Sessao
    )

    assert rc == 2
    assert "não pode ser removida" in "\n".join(saidas)

    # Questão, tentativa e erro permanecem — nada foi apagado em cascata
    with Sessao() as sessao:
        assert sessao.get(Question, questao.id) is not None
        from athenai.questions.models import Attempt
        tentativas = sessao.query(Attempt).filter(Attempt.question_id == questao.id).all()
        assert len(tentativas) == 1


def test_deletar_questao_inexistente_retorna_erro(db):
    """Questão inexistente retorna código 2 com mensagem clara."""
    _, Sessao, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_deletar(
        Args(questao_id=999, forcar=True), escrever=escrever, Sessao=Sessao
    )

    assert rc == 2
    assert "não encontrada" in "\n".join(saidas)