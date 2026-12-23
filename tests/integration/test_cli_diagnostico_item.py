"""Testes de integração do CLI `athenai diagnostico --item` (U3 - navegação questão-a-questão).

Verifica que o comando obtém um item específico da sessão de diagnóstico.
"""

import json

import pytest

from athenai.cli import cmd_diagnostico
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.tentativas import (
    iniciar_diagnostico,
    buscar_questoes_para_diagnostico,
    registrar_item_diagnostico,
    concluir_diagnostico,
)
from athenai.questions.models import Question
from athenai.contests.models import NoticeVersion, Position, Discipline


class Args:
    """Namespace simples para simular argparse."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        defaults = {
            "chave": None,
            "versao": None,
            "disciplinas": None,
            "qtd": 5,
            "iniciar": False,
            "continuar": None,
            "relatorio": None,
            "listar": False,
            "sessao": 1,
            "item": 1,
            "json": False,
        }
        for key, value in defaults.items():
            if key not in self.__dict__:
                setattr(self, key, value)


@pytest.fixture()
def db_com_sessao_diagnostico(tmp_path):
    """Banco temporário com uma sessão de diagnóstico e itens."""
    engine = make_engine(tmp_path / "cli_diagnostico_item.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        # Criar edital (NoticeVersion)
        import hashlib
        nv = NoticeVersion(
            chave="ibge-03-2026",
            arquivo="ibge-03-2026.pdf",
            nome_original="IBGE Recenseador 2026",
            identificacao="IBGE — Recenseador — 2026",
            hash_sha256=hashlib.sha256(b"test").hexdigest(),
            versao=1,
            data_publicacao=None,
            escaneado=False,
            texto_por_pagina=[],
            extracao={},
            correcoes={},
            revisoes={},
            extracao_estado="conferido",
        )
        sessao.add(nv)
        sessao.flush()

        # Criar cargos e disciplinas
        cargo = Position(
            notice_version_id=nv.id,
            nome="Recenseador",
            escolaridade_exigida="fundamental",
            vagas_ampla=100,
            origem="CONFERIDO",
            estado_revisao="confirmado",
        )
        sessao.add(cargo)
        sessao.flush()

        disc1 = Discipline(position_id=cargo.id, nome="Língua Portuguesa", peso=2.0, quantidade_questoes=5)
        disc2 = Discipline(position_id=cargo.id, nome="Matemática", peso=2.0, quantidade_questoes=5)
        sessao.add_all([disc1, disc2])
        sessao.flush()

        # Criar questões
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
            disciplina="Língua Portuguesa",
            assunto="Regência verbal",
            enunciado="Assinale a opção com regência verbal correta.",
            gabarito="A",
            origem="importado",
        )
        sessao.add_all([q1, q2, q3])
        sessao.flush()

        # Iniciar sessão de diagnóstico
        sessao_diag = iniciar_diagnostico(sessao, "ibge-03-2026", ["Língua Portuguesa", "Matemática"], 2)
        sessao.flush()
        sessao_id = sessao_diag.id

        # Buscar questões
        questoes, _ = buscar_questoes_para_diagnostico(sessao, ["Língua Portuguesa", "Matemática"], 2)
        assert len(questoes) >= 2

        # Registrar algumas respostas
        registrar_item_diagnostico(sessao, sessao_id, questoes[0].id, "C")  # acerto
        registrar_item_diagnostico(sessao, sessao_id, questoes[1].id, "A")  # erro
        registrar_item_diagnostico(sessao, sessao_id, questoes[2].id, "PULEI")  # pulou

        concluir_diagnostico(sessao, sessao_id)
        sessao.commit()

        yield sessao, Sessao, sessao_id


def _capturar():
    saidas: list[str] = []
    return saidas.append, saidas


def test_diagnostico_item_json(db_com_sessao_diagnostico):
    """Obtém item específico no formato JSON."""
    _, Sessao, sessao_id = db_com_sessao_diagnostico
    escrever, saidas = _capturar()

    rc = cmd_diagnostico(
        Args(sessao=sessao_id, item=1, json=True),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    dados = json.loads(saidas[0])
    assert dados["sessao_id"] == sessao_id
    assert dados["item_id"] == 1
    assert dados["disciplina"] in ["Língua Portuguesa", "Matemática"]
    # Verifica que a estrutura está correta (não importa qual questão veio primeiro)
    assert "enunciado" in dados
    assert "gabarito" in dados
    assert dados["acerto"] in ["acerto", "erro", "pulou"]


def test_diagnostico_item_segundo_item(db_com_sessao_diagnostico):
    """Obtém segundo item."""
    _, Sessao, sessao_id = db_com_sessao_diagnostico
    escrever, saidas = _capturar()

    rc = cmd_diagnostico(
        Args(sessao=sessao_id, item=2, json=True),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    dados = json.loads(saidas[0])
    assert dados["sessao_id"] == sessao_id
    assert dados["item_id"] == 2
    assert "resposta_usuario" in dados
    assert dados["acerto"] in ["acerto", "erro", "pulou"]


def test_diagnostico_item_terceiro_item_pulou(db_com_sessao_diagnostico):
    """Obtém terceiro item."""
    _, Sessao, sessao_id = db_com_sessao_diagnostico
    escrever, saidas = _capturar()

    rc = cmd_diagnostico(
        Args(sessao=sessao_id, item=3, json=True),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    dados = json.loads(saidas[0])
    assert dados["sessao_id"] == sessao_id
    assert dados["item_id"] == 3
    assert "resposta_usuario" in dados
    assert dados["acerto"] in ["acerto", "erro", "pulou", "pendente"]


def test_diagnostico_item_inexistente(db_com_sessao_diagnostico):
    """Item inexistente retorna erro."""
    _, Sessao, sessao_id = db_com_sessao_diagnostico
    escrever, saidas = _capturar()

    rc = cmd_diagnostico(
        Args(sessao=sessao_id, item=99, json=True),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 2
    texto = "\n".join(saidas)
    assert "não encontrado" in texto


def test_diagnostico_sessao_inexistente(db_com_sessao_diagnostico):
    """Sessão inexistente retorna erro."""
    _, Sessao, _ = db_com_sessao_diagnostico
    escrever, saidas = _capturar()

    rc = cmd_diagnostico(
        Args(sessao=999, item=1, json=True),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 2
    texto = "\n".join(saidas)
    assert "não encontrada" in texto


def test_diagnostico_item_texto(db_com_sessao_diagnostico):
    """Obtém item específico no formato texto."""
    _, Sessao, sessao_id = db_com_sessao_diagnostico
    escrever, saidas = _capturar()

    rc = cmd_diagnostico(
        Args(sessao=sessao_id, item=1, json=False),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    texto = "\n".join(saidas)
    assert "Sessão diagnóstico:" in texto
    # Status pode ser acerto, erro ou pulou
    assert "Status:" in texto
    assert "Gabarito:" in texto or "PULEI" in texto or "pendente" in texto


def test_iniciar_sem_disciplinas_explicitas(db_com_sessao_diagnostico):
    """Regressão (Fase 4): `diagnostico --iniciar` sem --disciplinas quebrava
    com UnboundLocalError (`select` só era importado no ramo --listar)."""
    _sessao, Sessao, _id_antiga = db_com_sessao_diagnostico
    escrever, saidas = _capturar()

    rc = cmd_diagnostico(
        Args(chave="ibge-03-2026", iniciar=True, disciplinas=None, criar_itens=True),
        escrever=escrever,
        Sessao=Sessao,
    )

    assert rc == 0
    texto = "\n".join(saidas)
    assert "iniciada para ibge-03-2026" in texto
    assert "Língua Portuguesa" in texto
    assert "Matemática" in texto