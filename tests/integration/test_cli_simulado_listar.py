"""Testes de integração do CLI `athenai simulado listar --json` (Lote C).

A GUI consome este JSON para montar os seletor de Iniciar/Concluir/Relatório e
de navegação, eliminando ID digitado pelo usuário (ADR-005). Banco temporário
(`tmp_path`), sem rede e sem tocar em `storage/athenai.db`.
"""

import json

import pytest

from athenai.cli import cmd_simulado_listar
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.models import Question
from athenai.questions.simulados import DisciplinaComposicao, gerar_simulado


class Args:
    """Namespace simples para simular argparse."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        defaults = {
            "edital": None,
            "json": False,
        }
        for key, value in defaults.items():
            if key not in self.__dict__:
                setattr(self, key, value)


@pytest.fixture()
def db_com_simulado(tmp_path):
    """Banco temporário com um simulado de 2 questões (estado rascunho)."""
    engine = make_engine(tmp_path / "cli_simulado_listar.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        sessao.add_all(
            [
                Question(
                    banca="Cebraspe",
                    ano=2026,
                    orgao="IBGE",
                    cargo="Recenseador",
                    disciplina="Língua Portuguesa",
                    assunto="Concordância verbal",
                    enunciado=f"Assinale a opção correta ({i}):",
                    gabarito="C",
                    origem="importado",
                )
                for i in range(1, 3)
            ]
        )
        sessao.flush()
        gerar_simulado(
            sessao,
            edital_chave="ibge-03-2026",
            cargo="Recenseador",
            nome="Simulado Listar JSON",
            composicao=[
                DisciplinaComposicao(
                    disciplina="Língua Portuguesa", qtd=2, peso=1.0,
                    assuntos=["Concordância verbal"],
                ),
            ],
            seed=7,
        )
        sessao.commit()
        yield sessao, Sessao


def _capturar():
    saidas: list[str] = []
    return saidas.append, saidas


def test_listar_json_devolve_estrutura_para_seletores(db_com_simulado):
    """Cada simulado sai com id, nome, estado, total e taxa (só se concluído)."""
    _, Sessao = db_com_simulado
    escrever, saidas = _capturar()

    rc = cmd_simulado_listar(Args(json=True), escrever=escrever, Sessao=Sessao)

    assert rc == 0
    dados = json.loads(saidas[0])
    assert len(dados) == 1
    item = dados[0]
    assert item["id"] >= 1
    assert item["nome"] == "Simulado Listar JSON"
    assert item["estado"] == "rascunho"
    assert item["total_questoes"] == 2
    # sem conclusão não há taxa honesta a mostrar
    assert item["taxa_acerto"] is None
    # o seletor exibe o nome; o id só serve de value enviado ao CLI
    assert "Simulado Listar JSON" == item["nome"]


def test_listar_json_com_filtro_de_edital(db_com_simulado):
    """Filtro por edital vale também no modo JSON."""
    _, Sessao = db_com_simulado
    escrever, saidas = _capturar()

    rc = cmd_simulado_listar(
        Args(json=True, edital="ibge-03-2026"), escrever=escrever, Sessao=Sessao
    )

    assert rc == 0
    assert len(json.loads(saidas[0])) == 1

    escrever, saidas = _capturar()
    rc = cmd_simulado_listar(
        Args(json=True, edital="edital-inexistente"), escrever=escrever, Sessao=Sessao
    )

    assert rc == 0
    assert json.loads(saidas[0]) == []


def test_listar_json_sem_simulados_devolve_lista_vazia(tmp_path):
    """Estado vazio honesto: `[]` (não mensagem de texto no meio do JSON)."""
    engine = make_engine(tmp_path / "cli_simulado_listar_vazio.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    escrever, saidas = _capturar()

    rc = cmd_simulado_listar(Args(json=True), escrever=escrever, Sessao=Sessao)

    assert rc == 0
    assert json.loads(saidas[0]) == []


def test_listar_texto_continua_legivel(db_com_simulado):
    """Sem --json a saída segue em texto legível para o terminal."""
    _, Sessao = db_com_simulado
    escrever, saidas = _capturar()

    rc = cmd_simulado_listar(Args(json=False), escrever=escrever, Sessao=Sessao)

    assert rc == 0
    texto = "\n".join(saidas)
    assert "Simulado Listar JSON" in texto
    assert "rascunho" in texto
