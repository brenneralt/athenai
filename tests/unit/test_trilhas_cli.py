"""Testes unitários para comandos CLI de trilhas (ADR-006)."""

import json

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


class TestCuringasNoNome:
    """`%` e `_` em nomes são literais; a busca parcial é preservada (Correção 4)."""

    def test_percentual_nao_vira_curinga(self, banco, capsys):
        """Nome com `%` não casa com trilhas que só contêm o prefixo."""
        assert main(["trilha", "criar", "100"]) == 0
        capsys.readouterr()
        # Sem escape, o padrão "%100%%" casaria com "100" e bloquearia a criação.
        codigo = main(["trilha", "criar", "100%"])
        assert codigo == 0

        Sessao = _sessoes(banco)
        with Sessao() as db:
            nomes = {t.nome for t in db.query(CargoTrack).all()}
        assert nomes == {"100", "100%"}

    def test_underline_nao_vira_curinga(self, banco, capsys):
        """Nome com `_` não casa com trilhas de mesmo comprimento."""
        assert main(["trilha", "criar", "Nivel"]) == 0
        capsys.readouterr()
        # Sem escape, "N_vel" casaria com "Nivel" (curinga `_`).
        codigo = main(["trilha", "criar", "N_vel"])
        assert codigo == 0

        Sessao = _sessoes(banco)
        with Sessao() as db:
            nomes = {t.nome for t in db.query(CargoTrack).all()}
        assert nomes == {"Nivel", "N_vel"}

    def test_busca_parcial_continua_funcionando(self, banco, capsys):
        """Nomes comuns continuam bloqueando duplicata parcial (comportamento atual)."""
        assert main(["trilha", "criar", "Analista Fiscal"]) == 0
        capsys.readouterr()
        codigo = main(["trilha", "criar", "fiscal"])
        assert codigo == 2
        assert "Já existe trilha" in capsys.readouterr().out

    def test_buscar_trilha_e_literal(self, banco):
        """`buscar_trilha` trata `%` do nome como caractere comum, não curinga."""
        from athenai.contests import trilhas as mod_trilhas

        Sessao = _sessoes(banco)
        with Sessao() as db:
            mod_trilhas.criar_trilha(db, nome="100")
            mod_trilhas.criar_trilha(db, nome="100%")
            db.commit()

            encontrada = mod_trilhas.buscar_trilha(db, "100%")
            assert encontrada is not None
            assert encontrada.nome == "100%"
            assert mod_trilhas.buscar_trilha(db, "1000") is None


class TestPosicoesDisponiveis:
    """`athenai trilha posicoes` — quadro consumido pela interface (Correção 3)."""

    def test_lista_posicoes_com_dados_do_edital(self, banco, capsys):
        from athenai.contests.models import NoticeVersion, Position

        Sessao = _sessoes(banco)
        with Sessao() as db:
            nv = NoticeVersion(
                chave="IBGE-2026",
                arquivo="ibge.pdf",
                hash_sha256="a" * 64,
                versao=1,
                identificacao="IBGE — Recenseador",
                escaneado=False,
                texto_por_pagina=[{"pagina": 1, "texto": "x"}],
            )
            db.add(nv)
            db.flush()
            db.add(
                Position(
                    notice_version_id=nv.id,
                    nome="Recenseador",
                    escolaridade_exigida="Ensino Médio",
                    origem="conferido",
                    estado_revisao="conferido",
                )
            )
            db.commit()

        codigo = main(["trilha", "posicoes", "--json"])
        assert codigo == 0
        dados = json.loads(capsys.readouterr().out.strip())
        assert len(dados) == 1
        assert dados[0]["nome"] == "Recenseador"
        assert dados[0]["edital"] == "IBGE-2026"
        assert dados[0]["orgao"] == "IBGE — Recenseador"
        assert dados[0]["versao"] == 1
        assert dados[0]["escolaridade_exigida"] == "Ensino Médio"

    def test_sem_posicoes_retorna_lista_vazia(self, banco, capsys):
        codigo = main(["trilha", "posicoes", "--json"])
        assert codigo == 0
        assert json.loads(capsys.readouterr().out.strip()) == []