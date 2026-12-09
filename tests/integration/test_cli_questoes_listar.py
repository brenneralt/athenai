"""Testes de integração do CLI `athenai questoes listar|tentativas` (Fase 3).

A GUI consome estes subcomandos com `--json`; aqui verificamos que a saída é
estruturada e legível (rótulo no lugar do ID numérico) em banco temporário,
sem rede e sem tocar no banco real.
"""

import json

import pytest

from athenai.cli import cmd_questoes_listar, cmd_questoes_tentativas
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions import registrar_causa_erro, registrar_tentativa
from athenai.questions.models import Question


class Args:
    """Namespace simples para simular argparse (mesmo padrão dos testes de trilha)."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        defaults = {
            "limite": 50,
            "disciplina": None,
            "json": False,
            "apenas_erros": False,
        }
        for key, value in defaults.items():
            if key not in self.__dict__:
                setattr(self, key, value)


@pytest.fixture()
def db(tmp_path):
    """Banco temporário com uma questão e duas tentativas (uma errada, uma certa)."""
    engine = make_engine(tmp_path / "cli_questoes_listar.db")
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
            enunciado="Assinale a opção em que há concordância verbal correta. "
            "O trecho do enunciado é longo para exercitar o corte do rótulo.",
            gabarito="C",
            origem="importado",
        )
        sessao.add(questao)
        sessao.flush()

        errada = registrar_tentativa(
            sessao,
            questao.id,
            "A",
            nivel_assistencia="independente",
            tipo_sessao="estudo",
        )
        certa = registrar_tentativa(
            sessao,
            questao.id,
            "C",
            nivel_assistencia="independente",
            tipo_sessao="estudo",
        )
        registrar_causa_erro(
            sessao, errada.id, "desconhecimento", origem_causa="confirmada"
        )
        # erro novo sem análise explícita: o sistema cria placeholder inferido
        pendente = registrar_tentativa(
            sessao,
            questao.id,
            "D",
            nivel_assistencia="independente",
            tipo_sessao="estudo",
        )
        sessao.commit()
        yield sessao, Sessao, questao, errada, certa, pendente


def _capturar():
    saidas: list[str] = []
    return saidas.append, saidas


def test_listar_json_devolve_rotulo_legivel(db):
    """A saída --json traz id para o valor e label legível para exibir."""
    _, Sessao, questao, _, _, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_listar(Args(json=True), escrever=escrever, Sessao=Sessao)

    assert rc == 0
    dados = json.loads(saidas[0])
    assert len(dados) == 1
    assert dados[0]["id"] == questao.id
    label = dados[0]["label"]
    assert "Concordância verbal" in label
    assert "Cebraspe" in label
    assert "2026" in label
    # rótulo é legível: disciplina e assunto aparecem antes do enunciado
    assert label.index("Língua Portuguesa") < label.index("Concordância verbal")


def test_listar_texto_sem_questoes_orienta_o_proximo_passo(db):
    """Estado vazio no texto é honesto e diz como importar."""
    _, Sessao, _, _, _, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_listar(
        Args(json=False, disciplina="Disciplina Inexistente"),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    texto = "\n".join(saidas)
    assert "Nenhuma questão no banco" in texto
    assert "questoes importar" in texto


def test_tentativas_apenas_erros_filtra_acertos(db):
    """--apenas-erros devolve só tentativas erradas (alvo do Registrar Erro)."""
    _, Sessao, _, errada, certa, pendente = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_tentativas(
        Args(json=True, apenas_erros=True), escrever=escrever, Sessao=Sessao
    )

    assert rc == 0
    dados = json.loads(saidas[0])
    ids = {d["id"] for d in dados}
    assert ids == {errada.id, pendente.id}
    assert certa.id not in ids

    por_id = {d["id"]: d for d in dados}
    # causa confirmada pelo usuário aparece como fato
    assert por_id[errada.id]["resultado"] == "ERRO"
    assert por_id[errada.id]["causa"] == "desconhecimento"
    assert por_id[errada.id]["origem_causa"] == "confirmada"
    assert "causa: desconhecimento (confirmada)" in por_id[errada.id]["label"]
    # causa criada automaticamente pelo sistema aparece como inferida
    assert por_id[pendente.id]["origem_causa"] == "inferida"
    assert "causa: desconhecimento (inferida)" in por_id[pendente.id]["label"]
    # rótulo legível: questão identificada por disciplina/assunto, não só ID
    assert "Concordância verbal" in por_id[errada.id]["label"]


def test_tentativas_sem_filtro_lista_tudo(db):
    """Sem --apenas-erros, acertos e erros aparecem (leitura geral)."""
    _, Sessao, _, errada, certa, pendente = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_tentativas(Args(json=True), escrever=escrever, Sessao=Sessao)

    assert rc == 0
    dados = json.loads(saidas[0])
    assert {d["id"] for d in dados} == {errada.id, certa.id, pendente.id}
    resultados = {d["id"]: d["resultado"] for d in dados}
    assert resultados[certa.id] == "ACERTO"
    assert resultados[errada.id] == "ERRO"
    assert resultados[pendente.id] == "ERRO"
    # acerto não tem causa: o rótulo não inventa estado pendente
    label_certa = next(d["label"] for d in dados if d["id"] == certa.id)
    assert "causa pendente" not in label_certa
    assert "causa:" not in label_certa


def test_tentativas_texto_sem_dados(db):
    """Estado vazio do modo texto é honesto."""
    _, Sessao, _, _, _, _ = db
    escrever, saidas = _capturar()

    rc = cmd_questoes_tentativas(
        Args(json=False, apenas_erros=True, limite=0),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    assert "Nenhuma tentativa registrada" in "\n".join(saidas)
