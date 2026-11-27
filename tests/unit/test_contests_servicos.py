"""Testes dos serviços de oportunidades (GEMINI 9.1): regras determinísticas."""

import pytest

from athenai.contests.models import SITUACOES, Opportunity
from athenai.contests.servicos import (
    ErroOportunidade,
    buscar_por_orgao,
    cadastrar_oportunidade,
    listar_oportunidades,
    mudar_situacao,
    registrar_falha_coleta,
    registrar_fonte,
    registrar_retificacao,
)
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "oportunidades.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao


def test_cadastrar_valida_situacao_e_orgao(db):
    with pytest.raises(ErroOportunidade, match="Situação inválida"):
        cadastrar_oportunidade(
            db, orgao="IBGE", localidade="CE", situacao="qualquer"
        )
    with pytest.raises(ErroOportunidade, match="Órgão"):
        cadastrar_oportunidade(db, orgao="  ", localidade=None, situacao="previsto")


def test_cadastrar_audita_e_lista(db):
    op = cadastrar_oportunidade(
        db, orgao="IBGE", localidade="CE/ PB", situacao="previsto",
        cargo="Recenseador", banca="Cesgranrio",
    )
    db.commit()

    assert buscar_por_orgao(db, "IBGE").id == op.id
    assert [o.orgao for o in listar_oportunidades(db)] == ["IBGE"]
    acoes = [a.acao for a in db.query(AuditLog).all()]
    assert "oportunidade_cadastrada" in acoes


def test_mudar_situacao_so_avanca_e_preserva_historico(db):
    op = cadastrar_oportunidade(
        db, orgao="IFPB", localidade="PB", situacao="previsto"
    )
    db.commit()

    # avanço permitido: previsto → edital_publicado
    linha1 = mudar_situacao(
        db, op, nova_situacao="edital_publicado", descricao="edital publicado"
    )
    db.commit()

    # ida para trás é proibida (encerrado → previsto)
    with pytest.raises(ErroOportunidade, match="para trás"):
        mudar_situacao(db, op, nova_situacao="previsto")
    # mesma situação não gera linha vazia
    with pytest.raises(ErroOportunidade, match="nada mudou"):
        mudar_situacao(db, op, nova_situacao="edital_publicado")

    mudar_situacao(db, op, nova_situacao="inscricoes_abertas")
    db.commit()

    assert op.situacao == "inscricoes_abertas"
    historico = sorted(op.historico, key=lambda h: h.id)
    assert [(h.situacao_anterior, h.situacao_nova) for h in historico] == [
        ("previsto", "edital_publicado"),
        ("edital_publicado", "inscricoes_abertas"),
    ]
    assert linha1.descricao == "edital publicado"


def test_retificacao_entra_no_historico_sem_trocar_situacao(db):
    op = cadastrar_oportunidade(
        db, orgao="IGECAP", localidade="PB", situacao="inscricoes_abertas"
    )
    db.commit()

    registrar_retificacao(db, op, descricao="prorrogação do prazo")
    db.commit()

    assert op.situacao == "inscricoes_abertas"  # não mudou
    assert op.historico[0].descricao == "prorrogação do prazo"
    assert op.historico[0].situacao_anterior == op.historico[0].situacao_nova


def test_fonte_valida_tipo_e_guarda_verificacao(db):
    op = cadastrar_oportunidade(
        db, orgao="IBGE", localidade=None, situacao="previsto"
    )
    db.commit()

    with pytest.raises(ErroOportunidade, match="Tipo de fonte"):
        registrar_fonte(db, op, url="https://x", tipo="boleto")

    fonte = registrar_fonte(
        db, op, url="https://ibge.gov.br/edital.pdf", tipo="oficial",
        confiabilidade=0.9,
    )
    db.commit()

    assert fonte.data_verificacao is not None
    assert fonte.confiabilidade == 0.9
    assert op.fontes[0].tipo == "oficial"


def test_rumor_nao_e_oportunidade_seria(db):
    """9.1: previsão, especulação e não confirmado ficam de fora por padrão."""
    seria = cadastrar_oportunidade(
        db, orgao="IBGE", localidade="CE", situacao="previsto"
    )
    rumor = cadastrar_oportunidade(
        db, orgao="Boato XYZ", localidade=None, situacao="previsto"
    )
    db.commit()
    registrar_fonte(db, rumor, url="https://noticia.teste/x", tipo="especulacao")
    db.commit()

    nomes = [o.orgao for o in listar_oportunidades(db)]
    assert "IBGE" in nomes            # sem fonte = declaração do usuário
    assert "Boato XYZ" not in nomes   # só fonte especulativa
    todos = [o.orgao for o in listar_oportunidades(db, apenas_serias=False)]
    assert "Boato XYZ" in todos


def test_falha_de_coleta_e_registrada_nunca_silenciada(db):
    registrar_falha_coleta(db, fonte="Triunfo-PB", erro="HTTP 503")
    db.commit()

    linha = db.query(AuditLog).one()
    assert linha.acao == "falha_coleta_monitor"
    assert linha.entrada == {"fonte": "Triunfo-PB", "erro": "HTTP 503"}
    assert linha.reversivel is False


def test_situacoes_sao_conjunto_fechado_em_ordem():
    assert SITUACOES == (
        "previsto", "autorizado", "edital_publicado", "inscricoes_abertas", "encerrado",
    )
    op = Opportunity(orgao="x", localidade=None, situacao="previsto")
    assert op.situacao in SITUACOES
