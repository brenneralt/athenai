"""Testes de integração do CLI `athenai simulado item` (U1 - navegação questão-a-questão).

Verifica que o comando obtém uma questão específica do simulado pela ordem.
"""

import json

import pytest

from athenai.cli import cmd_simulado_item
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.simulados import Simulado, SimuladoItem, gerar_simulado, iniciar_simulado
from athenai.questions.models import Question


class Args:
    """Namespace simples para simular argparse."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        defaults = {
            "simulado_id": 1,
            "ordem": 1,
            "json": False,
        }
        for key, value in defaults.items():
            if key not in self.__dict__:
                setattr(self, key, value)


@pytest.fixture()
def db_com_simulado(tmp_path):
    """Banco temporário com um simulado de 3 questões."""
    engine = make_engine(tmp_path / "cli_simulado_item.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        # Criar 3 questões no banco
        q1 = Question(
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
        q2 = Question(
            banca="Cebraspe",
            ano=2026,
            orgao="IBGE",
            cargo="Recenseador",
            disciplina="Matemática",
            assunto="Porcentagem",
            enunciado="Se 20% de um número é 40, qual é o número?",
            gabarito="B",
            origem="importado",
        )
        q3 = Question(
            banca="Cebraspe",
            ano=2026,
            orgao="IBGE",
            cargo="Recenseador",
            disciplina="Informática",
            assunto="Excel",
            enunciado="Qual função soma valores em um intervalo?",
            gabarito="A",
            origem="importado",
        )
        sessao.add_all([q1, q2, q3])
        sessao.flush()

        # Gerar simulado
        from athenai.questions.simulados import DisciplinaComposicao
        simulado = gerar_simulado(
            sessao,
            edital_chave="ibge-03-2026",
            cargo="Recenseador",
            nome="Simulado Teste Item",
            composicao=[
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=1, peso=1.0, assuntos=["Concordância verbal"]),
                DisciplinaComposicao(disciplina="Matemática", qtd=1, peso=1.0, assuntos=["Porcentagem"]),
                DisciplinaComposicao(disciplina="Informática", qtd=1, peso=1.0, assuntos=["Excel"]),
            ],
            seed=42,
        )
        sessao.commit()
        
        # Iniciar simulado para ficar em "em_andamento"
        iniciar_simulado(sessao, simulado.id)
        sessao.commit()

        yield sessao, Sessao, simulado


def _capturar():
    saidas: list[str] = []
    return saidas.append, saidas


def test_simulado_item_primeira_questao_texto(db_com_simulado):
    """Obtém a primeira questão no formato texto."""
    _, Sessao, simulado = db_com_simulado
    escrever, saidas = _capturar()

    rc = cmd_simulado_item(
        Args(simulado_id=simulado.id, ordem=1, json=False),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    texto = "\n".join(saidas)
    assert "Simulado:" in texto
    assert simulado.nome in texto
    assert "Questão 1/3" in texto
    # Deve conter alguma disciplina/assunto válido
    assert any(d in texto for d in ["Língua Portuguesa", "Matemática", "Informática"])
    assert "Status: ⏳ pendente" in texto


def test_simulado_item_segunda_questao_json(db_com_simulado):
    """Obtém a segunda questão no formato JSON."""
    _, Sessao, simulado = db_com_simulado
    escrever, saidas = _capturar()

    rc = cmd_simulado_item(
        Args(simulado_id=simulado.id, ordem=2, json=True),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    dados = json.loads(saidas[0])
    assert dados["simulado_id"] == simulado.id
    assert dados["ordem"] == 2
    assert dados["total"] == 3
    assert dados["disciplina"] in ["Língua Portuguesa", "Matemática", "Informática"]
    assert dados["resposta_usuario"] == ""
    assert dados["acerto"] == "pendente"


def test_simulado_item_ordem_invalida_retorna_erro(db_com_simulado):
    """Ordem maior que total retorna erro."""
    _, Sessao, simulado = db_com_simulado
    escrever, saidas = _capturar()

    rc = cmd_simulado_item(
        Args(simulado_id=simulado.id, ordem=5, json=False),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 2
    texto = "\n".join(saidas)
    assert "não encontrada" in texto or "erro" in texto.lower()


def test_simulado_item_simulado_inexistente_retorna_erro(db_com_simulado):
    """Simulado inexistente retorna erro."""
    _, Sessao, _ = db_com_simulado
    escrever, saidas = _capturar()

    rc = cmd_simulado_item(
        Args(simulado_id=999, ordem=1, json=False),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 2
    texto = "\n".join(saidas)
    assert "não encontrado" in texto


def test_simulado_item_apos_responder_mostra_status(db_com_simulado):
    """Após responder, mostra acerto/erro."""
    _, Sessao, simulado = db_com_simulado
    
    # Responder a primeira questão (qualquer resposta)
    from athenai.questions.simulados import responder_item_simulado
    with Sessao() as sessao:
        responder_item_simulado(sessao, simulado.id, 1, "C")
        sessao.commit()
    
    escrever, saidas = _capturar()

    rc = cmd_simulado_item(
        Args(simulado_id=simulado.id, ordem=1, json=False),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    texto = "\n".join(saidas)
    # Deve mostrar status de acerto ou erro (não mais pendente)
    assert "Status:" in texto
    assert "pendente" not in texto
    assert "Gabarito:" in texto


def test_simulado_item_pulei_mostra_status(db_com_simulado):
    """Resposta PULEI mostra status correto."""
    _, Sessao, simulado = db_com_simulado
    
    # Responder PULEI na segunda questão
    from athenai.questions.simulados import responder_item_simulado
    with Sessao() as sessao:
        responder_item_simulado(sessao, simulado.id, 2, "PULEI")
        sessao.commit()
    
    escrever, saidas = _capturar()

    rc = cmd_simulado_item(
        Args(simulado_id=simulado.id, ordem=2, json=False),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    texto = "\n".join(saidas)
    assert "Status: ⏭️ pulou" in texto