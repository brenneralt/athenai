"""Revisão não-interativa do edital (Fase C — ADR-006, GEMINI 9.2).

Fluxo da interface: `--listar --json` → `--confirmar`/`--correcoes` →
`--finalizar --nao-interativo`. Sem rede, sem LLM: extração vem do fixture.
"""

from pathlib import Path

import pytest
from pymupdf import pymupdf

from athenai.cli import cmd_edital_extrair, cmd_edital_importar, cmd_edital_revisar
from athenai.contests.models import NoticeVersion, Position
from athenai.core.database import Base, make_engine, make_session_factory

FIXTURE_JSON = Path(__file__).resolve().parents[1] / "fixtures" / "extracao_exemplo.json"


def gerar_pdf(caminho: Path, textos: list[str]) -> Path:
    doc = pymupdf.open()
    for texto in textos:
        pagina = doc.new_page()
        if texto:
            pagina.insert_text((72, 72), texto, fontsize=11)
    doc.save(str(caminho))
    doc.close()
    return caminho


class Args:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        self.__dict__.setdefault("versao", None)


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "revisao.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao, Sessao


@pytest.fixture()
def edital_extraido(db, tmp_path):
    """Edital importado e com extração registrada (estado 'extraido')."""
    sessao, Sessao = db
    pdf = gerar_pdf(
        tmp_path / "edital.pdf",
        ["EDITAL N.º 03/2026 — IBGE. " * 20, "Cargo Recenseador. " * 15],
    )
    saidas: list[str] = []
    cmd_edital_importar(
        Args(arquivo=pdf, chave="ibge-03-2026"), escrever=saidas.append, Sessao=Sessao
    )
    cmd_edital_extrair(
        Args(chave="ibge-03-2026", json=FIXTURE_JSON),
        escrever=saidas.append,
        Sessao=Sessao,
    )
    return Sessao, saidas


def _revisar(Sessao, saidas, **kwargs):
    """Chama `edital revisar` com o Sessao do teste (nunca o banco real)."""
    saidas.clear()
    return cmd_edital_revisar(
        Args(chave="ibge-03-2026", **kwargs),
        escrever=saidas.append,
        Sessao=Sessao,
    )


def _campos_json(saidas) -> dict:
    import json

    return json.loads(saidas[-1])


def test_listar_devolve_campos_com_estado(edital_extraido):
    Sessao, saidas = edital_extraido
    rc = _revisar(Sessao, saidas, listar=True, json=True)

    assert rc == 0
    dados = _campos_json(saidas)
    assert dados["chave"] == "ibge-03-2026"
    assert dados["estado"] == "extraido"
    assert dados["total"] > 0
    assert dados["resolvidos"] == 0
    assert all(c["estado"] == "pendente" for c in dados["campos"])
    # cada campo carrega valor, página e trecho — nada de ID numérico
    assert all("valor_final" in c and "caminho" in c for c in dados["campos"])


def test_confirmar_todos_e_finalizar_sem_prompt(edital_extraido):
    Sessao, saidas = edital_extraido

    rc = _revisar(Sessao, saidas, confirmar_todos=True)
    assert rc == 0
    assert any("conferido(s)" in s for s in saidas)

    # progresso real lido do banco (novo `--listar --json`)
    rc = _revisar(Sessao, saidas, listar=True, json=True)
    dados = _campos_json(saidas)
    assert rc == 0
    assert dados["resolvidos"] == dados["total"] > 0

    rc = _revisar(Sessao, saidas, finalizar=True, nao_interativo=True)
    assert rc == 0
    assert any("conferido" in s for s in saidas)

    with Sessao() as db:
        ev = db.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        assert ev.extracao_estado == "conferido"
        assert db.query(Position).count() >= 1


def test_finalizar_com_campos_pendentes_e_recusado(edital_extraido):
    Sessao, saidas = edital_extraido

    rc = _revisar(Sessao, saidas, finalizar=True, nao_interativo=True)

    assert rc == 2
    assert any("revisão incompleta" in s for s in saidas)
    assert any("Nada foi materializado" in s for s in saidas)

    with Sessao() as db:
        ev = db.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        assert ev.extracao_estado == "extraido"  # continua revisável
        assert db.query(Position).count() == 0  # nada materializado


def test_correcao_entra_no_overlay_com_tipo_preservado(edital_extraido):
    Sessao, saidas = edital_extraido

    rc = _revisar(
        Sessao,
        saidas,
        correcoes='{"edital.orgao": "IBGE — Instituto de Geografia", '
        '"cargo[0].vagas_ampla": "40"}',
    )
    assert rc == 0, saidas

    with Sessao() as db:
        ev = db.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        assert ev.correcoes["edital.orgao"] == "IBGE — Instituto de Geografia"
        assert ev.correcoes["cargo[0].vagas_ampla"] == 40  # número, não texto
        assert ev.revisoes["edital.orgao"] == "corrigido"
        # evidência bruta do modelo intacta (4.4)
        assert ev.extracao["edital"]["orgao"]["valor"].startswith("Instituto")


def test_correcao_invalida_e_recusada_sem_gravar(edital_extraido):
    Sessao, saidas = edital_extraido

    rc = _revisar(Sessao, saidas, correcoes='{"cargo[0].vagas_ampla": "muitas"}')

    assert rc == 2
    assert any("valor numérico esperado" in s for s in saidas)

    with Sessao() as db:
        ev = db.query(NoticeVersion).filter_by(chave="ibge-03-2026").first()
        assert not ev.correcoes  # nada foi gravado


def test_caminho_desconhecido_e_recusado(edital_extraido):
    Sessao, saidas = edital_extraido

    rc = _revisar(Sessao, saidas, confirmar=["edital.orgao.inexistente"])

    assert rc == 2
    assert any("campo crítico desconhecido" in s for s in saidas)


def test_listar_funciona_em_qualquer_estado(edital_extraido):
    """`--listar` é leitura: funciona até em edital conferido (sem retrabalho)."""
    Sessao, saidas = edital_extraido
    _revisar(Sessao, saidas, confirmar_todos=True)
    _revisar(Sessao, saidas, finalizar=True, nao_interativo=True)

    rc = _revisar(Sessao, saidas, listar=True, json=True)
    dados = _campos_json(saidas)

    assert rc == 0
    assert dados["estado"] == "conferido"
    assert dados["resolvidos"] == dados["total"]
