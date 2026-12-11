"""Versão **utilizável** de um edital (`buscar_versao_util` / `melhor_versao_util`).

Regra de estabilização: plano, simulados e ciclo precisam de uma versão
`conferido` **com cargos materializados**. No caso real do banco do usuário a
v25 está `pendente` sem documento, a v18 está `conferida` sem `Position` e só
a v11 é conferida com o cargo Recenseador — escolher "a mais recente" (ou a
conferida mais recente) quebrava tudo.

Banco temporário (`tmp_path`): nenhum toque no banco real.
"""

import pytest

from athenai.contests.edital import buscar_versao_util, melhor_versao_util
from athenai.contests.models import NoticeVersion, Position
from athenai.core.database import Base, make_engine, make_session_factory


@pytest.fixture()
def sessao(tmp_path):
    engine = make_engine(tmp_path / "versao_util.db")
    Base.metadata.create_all(engine)
    yield make_session_factory(engine)
    engine.dispose()


def _criar_versao(db, *, chave: str, versao: int, estado: str) -> NoticeVersion:
    nv = NoticeVersion(
        chave=chave,
        arquivo=f"{chave}-v{versao}.pdf",
        hash_sha256=f"{chave}{versao:04d}".ljust(64, "0"),
        versao=versao,
        texto_por_pagina=[{"pagina": 1, "texto": "texto"}],
        extracao_estado=estado,
    )
    db.add(nv)
    db.commit()
    return nv


def _criar_cargo(db, nv: NoticeVersion, nome: str) -> Position:
    pos = Position(
        notice_version_id=nv.id,
        nome=nome,
        origem="declarado e conferido",
        estado_revisao="confirmado",
    )
    db.add(pos)
    db.commit()
    return pos


def test_conferido_com_cargos_vence_conferido_sem_cargos(sessao):
    """Sem `exigir_posicoes`, a v2 (conferida, sem cargos) vence; com, a v1."""
    with sessao() as db:
        v1 = _criar_versao(db, chave="ibge-03-2026", versao=1, estado="conferido")
        _criar_cargo(db, v1, "Recenseador")
        _criar_versao(db, chave="ibge-03-2026", versao=2, estado="conferido")

        assert buscar_versao_util(db, "ibge-03-2026").versao == 2
        assert (
            buscar_versao_util(db, "ibge-03-2026", exigir_posicoes=True).versao == 1
        )


def test_nunca_escolhe_pendente_quando_existe_conferido(sessao):
    """A mais recente `pendente` (v25) não pode vencer uma `conferido` utilizável."""
    with sessao() as db:
        _criar_versao(db, chave="ibge-03-2026", versao=11, estado="conferido")
        _criar_versao(db, chave="ibge-03-2026", versao=25, estado="pendente")

        escolhida = buscar_versao_util(db, "ibge-03-2026", exigir_posicoes=True)
        assert escolhida is not None
        assert escolhida.versao == 11
        assert escolhida.extracao_estado == "conferido"


def test_versao_exata_e_respeitada_mesmo_sem_cargos(sessao):
    """Escolha explícita do usuário vale acima de qualquer prioridade."""
    with sessao() as db:
        _criar_versao(db, chave="ibge-03-2026", versao=11, estado="conferido")
        v18 = _criar_versao(db, chave="ibge-03-2026", versao=18, estado="conferido")

        escolhida = buscar_versao_util(db, "ibge-03-2026", versao=18, exigir_posicoes=True)
        assert escolhida is not None
        assert escolhida.id == v18.id


def test_edital_inexistente_devolve_none(sessao):
    with sessao() as db:
        assert buscar_versao_util(db, "nao-existe") is None


def test_sem_cargos_em_nenhuma_versao_devolve_a_melhor_conferida(sessao):
    """`exigir_posicoes` não joga para uma versão `pendente` por falta de cargos."""
    with sessao() as db:
        _criar_versao(db, chave="ibge-03-2026", versao=11, estado="conferido")
        _criar_versao(db, chave="ibge-03-2026", versao=25, estado="pendente")

        escolhida = buscar_versao_util(db, "ibge-03-2026", exigir_posicoes=True)
        assert escolhida is not None
        assert escolhida.versao == 11


def test_melhor_versao_util_pula_duplicado_pendente(sessao):
    """`resumo`/Plano nunca apontam para o duplicado pendente importado depois."""
    with sessao() as db:
        boa = _criar_versao(db, chave="ibge-03-2026", versao=11, estado="conferido")
        _criar_cargo(db, boa, "Recenseador")
        # duplicado importado depois (versão maior, pendente, sem cargos)
        _criar_versao(db, chave="ibge-2026", versao=30, estado="pendente")

        melhor = melhor_versao_util(db, exigir_posicoes=True)
        assert melhor is not None
        assert melhor.chave == "ibge-03-2026"
        assert melhor.versao == 11


def test_melhor_versao_util_sem_nada_devolve_none(sessao):
    with sessao() as db:
        assert melhor_versao_util(db) is None
