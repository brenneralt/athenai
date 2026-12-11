"""Testes de integração do CLI `athenai simulado gerar` (regra de 2026-12-11).

Cenário real que motivou a regra: o banco do usuário tinha 14 questões e a
composição do edital pedia 60 — a geração recusava tudo (exit 2) e o usuário
não conseguia gerar simulado algum. Decisão do usuário: gerar PARCIAL com
aviso do que faltou; falhar só quando o banco não tem NENHUMA questão.

Banco temporário (`tmp_path`), sem rede e sem tocar em `storage/athenai.db`.
"""

import pytest

from athenai.cli import cmd_simulado_gerar
from athenai.contests.models import Discipline, NoticeVersion, Position
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.models import Question
from athenai.questions.simulados import SimuladoItem


class Args:
    """Namespace simples para simular argparse."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


@pytest.fixture()
def Sessao(tmp_path):
    engine = make_engine(tmp_path / "cli_simulado_gerar.db")
    Base.metadata.create_all(engine)
    yield make_session_factory(engine)
    engine.dispose()


def _semear_edital(db, *, lp_qtd: int = 10, mat_qtd: int = 5) -> None:
    """Edital `ibge-03-2026` v1 conferido, cargo Recenseador, 2 disciplinas."""
    nv = NoticeVersion(
        chave="ibge-03-2026",
        arquivo="ibge-03-2026-v1.pdf",
        hash_sha256="0" * 64,
        versao=1,
        texto_por_pagina=[{"pagina": 1, "texto": "texto"}],
        extracao_estado="conferido",
    )
    db.add(nv)
    db.flush()
    pos = Position(
        notice_version_id=nv.id,
        nome="Recenseador",
        origem="declarado e conferido",
        estado_revisao="confirmado",
    )
    db.add(pos)
    db.flush()
    db.add_all(
        [
            Discipline(
                position_id=pos.id,
                nome="Língua Portuguesa",
                peso=1.0,
                quantidade_questoes=lp_qtd,
            ),
            Discipline(
                position_id=pos.id,
                nome="Matemática",
                peso=2.0,
                quantidade_questoes=mat_qtd,
            ),
        ]
    )
    db.commit()


def _semear_questoes(db, *, disciplina: str, quantidade: int) -> None:
    db.add_all(
        [
            Question(
                banca="Cebraspe",
                ano=2026,
                orgao="IBGE",
                cargo="Recenseador",
                disciplina=disciplina,
                assunto="Geral",
                enunciado=f"Questão {i} de {disciplina}",
                gabarito="C",
                origem="importado",
                questao_numero=i,
            )
            for i in range(1, quantidade + 1)
        ]
    )
    db.commit()


def _rodar(Sessao, **kwargs) -> tuple[int, str]:
    linhas: list[str] = []
    rc = cmd_simulado_gerar(
        Args(
            edital_chave="ibge-03-2026",
            versao=None,
            cargo="Recenseador",
            nome="Simulado 1",
            tempo=None,
            seed=None,
            **kwargs,
        ),
        escrever=linhas.append,
        Sessao=Sessao,
    )
    return rc, "\n".join(linhas)


def test_gerar_com_questoes_insuficientes_sai_parcial_com_aviso(Sessao):
    """10 LP pedidas, 4 no banco: exit 0, 4 itens e aviso do que faltou."""
    with Sessao() as db:
        _semear_edital(db)
        _semear_questoes(db, disciplina="Língua Portuguesa", quantidade=4)

    rc, saida = _rodar(Sessao)

    assert rc == 0
    assert "⚠" in saida
    assert "gerando parcial" in saida
    assert "faltam 6" in saida
    assert "✅ Simulado #1 gerado com 4 questões" in saida

    with Sessao() as db:
        itens = db.query(SimuladoItem).all()
        assert len(itens) == 4
        assert all(item.disciplina == "Língua Portuguesa" for item in itens)


def test_gerar_com_banco_vazio_falha_com_mensagem_honesta(Sessao):
    """Nenhuma questão em nenhuma disciplina: exit 2 e nada é criado."""
    with Sessao() as db:
        _semear_edital(db)

    rc, saida = _rodar(Sessao)

    assert rc == 2
    assert "nenhuma questão" in saida

    with Sessao() as db:
        from athenai.questions.simulados import Simulado

        assert db.query(Simulado).count() == 0


def test_gerar_disciplina_zero_outra_com_questoes(Sessao):
    """LP zera, Matemática tem: sai com as de Matemática + aviso de LP."""
    with Sessao() as db:
        _semear_edital(db, lp_qtd=10, mat_qtd=5)
        _semear_questoes(db, disciplina="Matemática", quantidade=3)

    rc, saida = _rodar(Sessao)

    assert rc == 0
    assert "Língua Portuguesa" in saida
    assert "nenhuma questão" in saida
    assert "✅ Simulado #1 gerado com 3 questões" in saida

    with Sessao() as db:
        itens = db.query(SimuladoItem).all()
        assert len(itens) == 3
        assert all(item.disciplina == "Matemática" for item in itens)
