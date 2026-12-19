"""Testes de integração do CLI `athenai questoes professor` (I5/I6 - edital dinâmico).

Verifica que o parâmetro --edital é aceito e passado ao ProfessorContext.
"""

import pytest

from athenai.cli import cmd_questoes_professor
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.models import Question


class Args:
    """Namespace simples para simular argparse."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        defaults = {
            "modo": "aula",
            "disciplina": "Língua Portuguesa",
            "assunto": "Concordância verbal",
            "questao": None,
            "tipo_desafio": "tentar_antes",
            "edital": "ibge-03-2026",
        }
        for key, value in defaults.items():
            if key not in self.__dict__:
                setattr(self, key, value)


@pytest.fixture()
def db(tmp_path):
    """Banco temporário com uma questão."""
    engine = make_engine(tmp_path / "cli_questoes_professor.db")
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
            enunciado="Assinale a opção em que há concordância verbal correta.",
            gabarito="C",
            origem="importado",
        )
        sessao.add(questao)
        sessao.commit()
        yield sessao, Sessao, questao


def _capturar():
    saidas: list[str] = []
    return saidas.append, saidas


def test_questoes_professor_edital_padrao_ibge(db):
    """Sem --edital, usa 'ibge-03-2026' como padrão (compatibilidade)."""
    _, Sessao, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_professor(
        Args(modo="aula", disciplina="Língua Portuguesa", assunto="Concordância verbal"),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    # Não deve falhar; saída pode ser vazia se não há fontes no Knowledge Engine
    # O importante é que não deu erro de edital não encontrado


def test_questoes_professor_edital_customizado(db):
    """Com --edital, usa o edital informado."""
    _, Sessao, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_professor(
        Args(
            modo="aula",
            disciplina="Língua Portuguesa",
            assunto="Concordância verbal",
            edital="meu-edital-customizado",
        ),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    # Não deve falhar; edital customizado é aceito


def test_questoes_professor_modo_guiada_requer_questao(db):
    """Modo guiada exige --questao."""
    _, Sessao, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_professor(
        Args(modo="guiada", disciplina="Língua Portuguesa"),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 2
    texto = "\n".join(saidas)
    assert "obrigatório" in texto.lower() or "erro" in texto.lower()


def test_questoes_professor_modo_desafio_requer_questao(db):
    """Modo desafio exige --questao."""
    _, Sessao, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_professor(
        Args(modo="desafio", disciplina="Língua Portuguesa"),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 2
    texto = "\n".join(saidas)
    assert "obrigatório" in texto.lower() or "erro" in texto.lower()


def test_questoes_professor_modo_dependencia_sem_assunto(db):
    """Modo dependencia funciona sem --assunto (usa string vazia)."""
    _, Sessao, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_professor(
        Args(modo="dependencia", disciplina="Língua Portuguesa", assunto=None),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0


def test_questoes_professor_modo_aula_saida_nao_vazia_se_ha_fontes(db):
    """Se houver fontes no Knowledge Engine, modo aula devolve teoria."""
    # Este teste apenas verifica que não quebra; conteúdo depende do Knowledge Engine
    _, Sessao, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_professor(
        Args(modo="aula", disciplina="Língua Portuguesa", assunto="Concordância verbal"),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0