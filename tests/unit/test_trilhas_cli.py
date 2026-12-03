"""Testes unitários para comandos CLI de trilhas (ADR-006)."""

import pytest
from alembic import command
from alembic.config import Config

from athenai.cli import main
from athenai.core.database import make_engine, make_session_factory
from athenai.contests.models import CargoTrack
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture()
def banco(tmp_path, monkeypatch):
    """Banco temporário migrado + variáveis de ambiente controladas."""
    caminho = tmp_path / "trilhas.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(caminho))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(cfg, "head")
    return caminho


def _sessoes(caminho):
    engine = make_engine(caminho)
    return make_session_factory(engine)


class TestCriarTrilha:
    """Testes para `athenai trilha criar`."""

    def test_cria_trilha_com_nome(self, banco, capsys):
        """Criar trilha com nome obrigatório."""
        codigo = main(["trilha", "criar", "Analista"])
        assert codigo == 0
        saida = capsys.readouterr().out
        assert "Trilha criada: Analista" in saida

        Sessao = _sessoes(banco)
        with Sessao() as db:
            trilha = db.query(CargoTrack).first()
            assert trilha is not None
            assert trilha.nome == "Analista"

    def test_cria_trilha_com_escolaridade(self, banco, capsys):
        """Criar trilha com escolaridade opcional."""
        codigo = main(["trilha", "criar", "Engenheiro", "--escolaridade", "Superior"])
        assert codigo == 0
        saida = capsys.readouterr().out
        assert "Trilha criada: Engenheiro" in saida
        assert "escolaridade: Superior" in saida

        Sessao = _sessoes(banco)
        with Sessao() as db:
            trilha = db.query(CargoTrack).first()
            assert trilha.escolaridade == "Superior"

    def test_cria_trilha_arquivada(self, banco, capsys):
        """Criar trilha arquivada."""
        codigo = main(["trilha", "criar", "Cargo Antigo", "--arquivada"])
        assert codigo == 0
        saida = capsys.readouterr().out
        assert "Trilha criada: Cargo Antigo" in saida
        assert "arquivada" in saida

        Sessao = _sessoes(banco)
        with Sessao() as db:
            trilha = db.query(CargoTrack).first()
            assert trilha.arquivada is True

    def test_nome_vazio_erro(self, banco, capsys):
        """Nome vazio deve gerar erro."""
        codigo = main(["trilha", "criar", ""])
        assert codigo == 2
        saida = capsys.readouterr().out
        assert "Erro:" in saida

    def test_trilha_duplicada_erro(self, banco, capsys):
        """Trilha com nome semelhante já existente deve gerar erro."""
        # Criar primeira trilha
        codigo = main(["trilha", "criar", "Analista"])
        assert codigo == 0

        # Tentar criar novamente
        codigo = main(["trilha", "criar", "analista"])
        assert codigo == 2
        saida = capsys.readouterr().out
        assert "Já existe trilha" in saida


class TestListarTrilhas:
    """Testes para `athenai trilha listar`."""

    def test_lista_trilhas_ativas(self, banco, capsys):
        """Listar trilhas ativas pelo padrão."""
        Sessao = _sessoes(banco)
        with Sessao() as db:
            trilha = CargoTrack(nome="Analista", escolaridade="Superior", arquivada=False)
            db.add(trilha)
            db.commit()

        codigo = main(["trilha", "listar"])
        assert codigo == 0
        saida = capsys.readouterr().out
        assert "[ativa] Analista" in saida
        assert "Superior" in saida

    def test_lista_todas_com_arquividas(self, banco, capsys):
        """Listar todas (ativas e arquivadas) com flag."""
        Sessao = _sessoes(banco)
        with Sessao() as db:
            t1 = CargoTrack(nome="Cargo Antigo", arquivada=True)
            t2 = CargoTrack(nome="Cargo Ativo", arquivada=False)
            db.add_all([t1, t2])
            db.commit()

        codigo = main(["trilha", "listar", "--arquivadas"])
        assert codigo == 0
        saida = capsys.readouterr().out
        assert "Cargo Antigo" in saida
        assert "Cargo Ativo" in saida

    def test_nenhuma_trilha(self, banco, capsys):
        """Mensagem quando não há trilhas."""
        codigo = main(["trilha", "listar"])
        assert codigo == 0
        saida = capsys.readouterr().out
        assert "Nenhuma trilha encontrada" in saida
        assert "--arquivadas" in saida


class TestAdicionarPosicao:
    """Testes para `athenai trilha adicionar-posicao`."""

    def test_trilha_inexistente_erro(self, banco, capsys):
        """Trilha inexistente deve gerar erro."""
        codigo = main([
            "trilha", "adicionar-posicao",
            "CargoInexistente",
            "123",  # ID posição não importa, a trilha é verificada primeiro
        ])
        assert codigo == 2
        saida = capsys.readouterr().out
        assert "não encontrada" in saida

    def test_posicao_inexistente_erro(self, banco, capsys):
        """Posição inexistente deve gerar erro."""
        Sessao = _sessoes(banco)
        with Sessao() as db:
            trilha = CargoTrack(nome="Analista")
            db.add(trilha)
            db.commit()

        codigo = main([
            "trilha", "adicionar-posicao",
            "Analista",
            "99999",  # ID inexistente
        ])
        assert codigo == 2
        saida = capsys.readouterr().out
        assert "não encontrada" in saida


class TestRemoverPosicao:
    """Testes para `athenai trilha remover-posicao`."""

    def test_trilha_inexistente_erro(self, banco, capsys):
        """Remover de trilha inexistente deve gerar erro."""
        codigo = main([
            "trilha", "remover-posicao",
            "CargoInexistente",
            "123",
        ])
        assert codigo == 2
        saida = capsys.readouterr().out
        assert "não encontrada" in saida

    def test_posicao_inexistente_erro(self, banco, capsys):
        """Remover posição inexistente deve gerar erro."""
        Sessao = _sessoes(banco)
        with Sessao() as db:
            trilha = CargoTrack(nome="Analista")
            db.add(trilha)
            db.commit()

        codigo = main([
            "trilha", "remover-posicao",
            "Analista",
            "99999",
        ])
        assert codigo == 2
        saida = capsys.readouterr().out
        assert "não encontrada" in saida