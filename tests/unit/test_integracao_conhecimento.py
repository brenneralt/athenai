"""Testes para a integração Knowledge Engine ↔ Planejamento Reverso (GEMINI 14.5)."""

import tempfile
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import text

from athenai.contests.integracao_conhecimento import (
    _sanitizar_termo_busca,
    buscar_materiais_por_disciplina,
    enriquecer_plano_com_conhecimento,
)
from athenai.contests.models import (
    Discipline,
    NoticeVersion,
    Position,
    Topic,
)
from athenai.contests.planejamento import gerar_plano_semanal
from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.knowledge import importar_documento
from athenai.profile.fatos import registrar_fato
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401


def test_sanitizar_termo_remove_caracteres_fts5():
    """Nomes com aspas, hífens e parênteses viram termos FTS5 seguros."""
    termo = (
        'Conteúdo do documento "Estudo dos conhecimentos técnicos" '
        "(apostila - www.cesgranrio.org.br)"
    )
    seguro = _sanitizar_termo_busca(termo)
    # Não deve conter caracteres de sintaxe FTS5
    for ch in ['"', "-", "(", ")", ".", "/"]:
        assert ch not in seguro
    # Deve preservar palavras relevantes
    assert "Conteúdo" in seguro
    assert "conhecimentos" in seguro
    assert "técnicos" in seguro


def test_sanitizar_termo_limpo_permanece():
    """Termo já simples é preservado."""
    assert _sanitizar_termo_busca("Língua Portuguesa") == "Língua Portuguesa"
    assert _sanitizar_termo_busca("Matemática") == "Matemática"


def test_sanitizar_termo_vazio():
    """Termo só com pontuação vira string vazia (não quebra a busca)."""
    assert _sanitizar_termo_busca('"""---()') == ""


@pytest.fixture
def db_session():
    """Sessão em memória com FTS5 para testes de integração."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE VIRTUAL TABLE document_chunk_fts USING fts5(
                chunk_id UNINDEXED,
                document_id UNINDEXED,
                chunk_index UNINDEXED,
                page_start UNINDEXED,
                page_end UNINDEXED,
                text_clean,
                tokenize='unicode61'
            );
        """))
        conn.commit()
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        yield db


@pytest.fixture
def temp_dir():
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


def _criar_edital_com_disciplinas(db):
    """Cria edital conferido com disciplinas e tópicos (inclui nome com aspas/hífen)."""
    nv = NoticeVersion(
        chave="teste-01-2026",
        versao=1,
        arquivo="edital-teste.pdf",
        hash_sha256="a" * 64,
        texto_por_pagina=[],
        extracao_estado="conferido",
        extracao={
            "datas": {"prova_objetiva": {"valor": "2027-01-31"}},
        },
    )
    db.add(nv)
    db.flush()

    pos = Position(notice_version_id=nv.id, nome="Cargo Teste", origem="conferido", estado_revisao="confirmado")
    db.add(pos)
    db.flush()

    disc = Discipline(
        position_id=pos.id,
        nome="Conhecimentos Técnicos",
        quantidade_questoes=30,
        peso=1.0,
    )
    db.add(disc)
    db.flush()
    db.add(Topic(
        discipline_id=disc.id,
        texto='Conteúdo do documento "Estudo dos conhecimentos técnicos" (apostila - www.site.org.br)',
        pagina=10,
    ))
    db.commit()
    return nv, pos


def test_busca_materiais_nao_quebra_com_caracteres_especiais(db_session, temp_dir):
    """Regressão: tópico com aspas/hífens não pode gerar erro de sintaxe FTS5."""
    nv, pos = _criar_edital_com_disciplinas(db_session)

    arquivo = temp_dir / "edital.txt"
    arquivo.write_text(
        "EDITAL DE TESTE\n\n"
        "Conhecimentos Técnicos: conteúdo do documento de estudo dos "
        "conhecimentos técnicos aplicados na prova. Apostila disponível no site.",
        encoding="utf-8",
    )
    importar_documento(db_session, arquivo, notice_version_id=nv.id)
    db_session.commit()

    # Não deve lançar sqlite3.OperationalError de sintaxe FTS5
    materiais = buscar_materiais_por_disciplina(
        db_session,
        disciplina_nome="Conhecimentos Técnicos",
        topicos=['Conteúdo do documento "Estudo dos conhecimentos técnicos" (apostila - www.site.org.br)'],
        notice_version_id=nv.id,
    )
    assert isinstance(materiais, list)


def test_enriquecer_plano_com_materiais(db_session, temp_dir):
    """Plano enriquecido carrega materiais para a disciplina com conteúdo ingerido."""
    nv, pos = _criar_edital_com_disciplinas(db_session)

    arquivo = temp_dir / "edital.txt"
    arquivo.write_text(
        "EDITAL DE TESTE\n\n"
        "Conhecimentos Técnicos: conteúdo do documento de estudo dos "
        "conhecimentos técnicos aplicados na prova. Apostila disponível no site.",
        encoding="utf-8",
    )
    importar_documento(db_session, arquivo, notice_version_id=nv.id)
    db_session.commit()

    # Declara horas para o plano ter disciplinas
    registrar_fato(db_session, chave="tempo.semana_horas", valor=10)
    registrar_fato(db_session, chave="tempo.fim_semana_horas", valor=6)
    db_session.commit()

    plano = gerar_plano_semanal(db_session, pos)
    assert len(plano.disciplinas) == 1

    enriquecido = enriquecer_plano_com_conhecimento(db_session, plano, notice_version_id=nv.id)
    assert len(enriquecido.disciplinas_enriquecidas) == 1
    disc = enriquecido.disciplinas_enriquecidas[0]
    assert disc.nome == "Conhecimentos Técnicos"
    # Deve ter encontrado ao menos uma referência no documento ingerido
    assert len(disc.materiais) >= 1
    assert disc.materiais[0].document_filename == "edital.txt"