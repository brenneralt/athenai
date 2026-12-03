"""Testes de integração do CLI `athenai trilha` (ADR-006).

Fluxo completo: criar → listar → adicionar-posicao → listar com posições → remover-posicao.
"""

import pytest

from athenai.cli import (
    cmd_trilha_criar,
    cmd_trilha_listar,
    cmd_trilha_adicionar_posicao,
    cmd_trilha_remover_posicao,
)
from athenai.contests.models import CargoTrack, CargoTrackPosition, NoticeVersion, Position
from athenai.core.database import Base, make_engine, make_session_factory


@pytest.fixture()
def db(tmp_path):
    """Banco temporário com todas as tabelas."""
    engine = make_engine(tmp_path / "cli_trilhas.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        # Criar notice version de teste (campos obrigatórios)
        nv = NoticeVersion(
            id=1,
            chave="TESTE-01-2026",
            arquivo="teste.pdf",
            hash_sha256="abc123hash00000000000000000000000000000",
            versao=1,
            identificacao="Teste Concurso",
            escaneado=False,
            texto_por_pagina=[{"pagina": 1, "texto": "Cargo de teste"}],
        )
        sessao.add(nv)
        sessao.flush()

        # Criar posição de teste
        pos = Position(
            id=100,
            notice_version_id=1,
            nome="Analista de Sistemas",
            escolaridade_exigida="Superior",
            origem="conferido",
            estado_revisao="confirmado",
        )
        sessao.add(pos)
        sessao.commit()
        yield sessao, Sessao


class Args:
    """Namespace simples para simular argparse."""
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        defaults = {
            'escolaridade': None,
            'arquivada': False,
            'papel': None,
            'estado': None,
            'observacao': None,
            'origem': None,
        }
        for key, value in defaults.items():
            if key not in self.__dict__:
                setattr(self, key, value)


def test_fluxo_completo_criar_listar_associar_remover(db):
    """Fluxo completo: criar trilha → listar → associar posição → remover."""
    sessao, Sessao = db

    outputs = []
    def mock_print(s): outputs.append(s)

    # 1) Criar trilha
    cmd_trilha_criar(Args(nome="Engenheiro", escolaridade="Superior", arquivada=False), escrever=mock_print, Sessao=Sessao)
    assert any("Trilha criada: Engenheiro" in o for o in outputs)

    # 2) Listar trilhas ativas
    outputs.clear()
    cmd_trilha_listar(Args(arquivadas=False), escrever=mock_print, Sessao=Sessao)
    assert any("[ativa] Engenheiro" in o for o in outputs)

    # 3) Associar posição à trilha
    outputs.clear()
    cmd_trilha_adicionar_posicao(Args(trilha="Engenheiro", posicao_id=100, papel="principal", estado="pendente", observacao=None, origem="usuario"), escrever=mock_print, Sessao=Sessao)
    assert any("associada" in o for o in outputs)

    # 4) Verificar que posição foi associada
    with Sessao() as db_session:
        trilha = db_session.query(CargoTrack).filter_by(nome="Engenheiro").first()
        assert trilha is not None
        assert len(trilha.posicoes) == 1
        assert trilha.posicoes[0].position_id == 100

    # 5) Remover posição
    outputs.clear()
    cmd_trilha_remover_posicao(Args(trilha="Engenheiro", posicao_id=100), escrever=mock_print, Sessao=Sessao)
    assert any("removida" in o for o in outputs)

    # 6) Verificar que posição foi removida, mas trilha ainda existe
    with Sessao() as db_session:
        trilha = db_session.query(CargoTrack).filter_by(nome="Engenheiro").first()
        assert trilha is not None
        assert len(trilha.posicoes) == 0


def test_criar_trilha_arquivada(db):
    """Criar trilha arquivada."""
    sessao, Sessao = db

    outputs = []
    def mock_print(s): outputs.append(s)

    cmd_trilha_criar(Args(nome="Cargo Antigo", arquivada=True), escrever=mock_print, Sessao=Sessao)

    with Sessao() as db_session:
        trilha = db_session.query(CargoTrack).filter_by(nome="Cargo Antigo").first()
        assert trilha.arquivada is True


def test_cria_trilha_duplicada_erro(db):
    """Trilha com nome semelhante já existente deve gerar erro."""
    sessao, Sessao = db

    outputs = []
    def mock_print(s): outputs.append(s)

    # Criar primeira trilha
    cmd_trilha_criar(Args(nome="Analista"), escrever=mock_print, Sessao=Sessao)
    outputs.clear()

    # Tentar criar novamente (case-insensitive)
    result = cmd_trilha_criar(Args(nome="analista"), escrever=mock_print, Sessao=Sessao)
    assert result == 2
    assert any("Já existe trilha" in o for o in outputs)


def test_lista_filter_arquivadas(db):
    """Listar com flag --arquivadas mostra todas (ativas + arquivadas)."""
    sessao, Sessao = db

    outputs = []
    def mock_print(s): outputs.append(s)

    # Criar trilhas mistas
    cmd_trilha_criar(Args(nome="Ativa1"), escrever=mock_print, Sessao=Sessao)
    cmd_trilha_criar(Args(nome="Arquivada1", arquivada=True), escrever=mock_print, Sessao=Sessao)
    outputs.clear()

    # Listar ativas apenas
    cmd_trilha_listar(Args(arquivadas=False), escrever=mock_print, Sessao=Sessao)
    assert "[ativa] Ativa1" in outputs[0]
    assert "Arquivada1" not in outputs[0]

    # Listar todas (com --arquivadas)
    cmd_trilha_listar(Args(arquivadas=True), escrever=mock_print, Sessao=Sessao)
    assert any("Ativa1" in o for o in outputs)
    assert any("Arquivada1" in o for o in outputs)


def test_adiciona_posicao_duplicada_erro(db):
    """Associação duplicada deve gerar erro."""
    sessao, Sessao = db

    outputs = []
    def mock_print(s): outputs.append(s)

    # Criar trilha
    cmd_trilha_criar(Args(nome="Engenheiro"), escrever=mock_print, Sessao=Sessao)

    # Primeira associação
    cmd_trilha_adicionar_posicao(Args(trilha="Engenheiro", posicao_id=100, papel="principal", estado="pendente", observacao=None, origem="usuario"), escrever=mock_print, Sessao=Sessao)

    # Tentativa de duplicata
    outputs.clear()
    result = cmd_trilha_adicionar_posicao(Args(trilha="Engenheiro", posicao_id=100, papel="principal", estado="pendente", observacao=None, origem="usuario"), escrever=mock_print, Sessao=Sessao)
    assert result == 2
    assert any("já associada" in o for o in outputs)


def test_papel_estado_personalizado(db):
    """Adicionar posição com papel e estado customizados."""
    sessao, Sessao = db

    outputs = []
    def mock_print(s): outputs.append(s)

    cmd_trilha_criar(Args(nome="Tecnico"), escrever=mock_print, Sessao=Sessao)

    # Adicionar com papel histórico e estado confirmado
    cmd_trilha_adicionar_posicao(Args(
        trilha="Tecnico",
        posicao_id=100,
        papel="historico",
        estado="confirmado",
        observacao="Cargo anterior",
        origem="ia"
    ), escrever=mock_print, Sessao=Sessao)

    with Sessao() as db_session:
        trilha = db_session.query(CargoTrack).filter_by(nome="Tecnico").first()
        assoc = db_session.query(CargoTrackPosition).filter_by(track_id=trilha.id).first()
        assert assoc.papel == "historico"
        assert assoc.estado == "confirmado"
        assert assoc.observacao == "Cargo anterior"
        assert assoc.origem == "ia"