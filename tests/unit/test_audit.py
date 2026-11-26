"""Testes de auditoria e das PRAGMAs do SQLite (GEMINI 8 e 12.2)."""

import sqlite3

from athenai.core.audit import registrar_auditoria
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog


def test_engine_ativa_wal_e_foreign_keys(tmp_path):
    engine = make_engine(tmp_path / "wal.db")
    with engine.connect() as conn:
        journal = conn.exec_driver_sql("PRAGMA journal_mode").scalar()
        fk = conn.exec_driver_sql("PRAGMA foreign_keys").scalar()
    assert journal == "wal"
    assert fk == 1


def test_registrar_auditoria_persiste_todos_os_campos(tmp_path):
    engine = make_engine(tmp_path / "auditoria.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    with Sessao() as sessao:
        linha = registrar_auditoria(
            sessao,
            ator="sistema",
            acao="migracao_aplicada",
            entrada={"revisao": "0001"},
            resultado={"tabelas": 2},
            reversivel=True,
        )
        sessao.commit()
        identificador = linha.id

    with Sessao() as sessao:
        r = sessao.get(AuditLog, identificador)
        assert r is not None
        assert r.ator == "sistema"
        assert r.acao == "migracao_aplicada"
        assert r.entrada == {"revisao": "0001"}
        assert r.resultado == {"tabelas": 2}
        assert r.reversivel is True
        assert r.data is not None
        assert r.criado_em is not None
        assert r.atualizado_em is not None


def test_banco_gravado_e_lido_fora_da_sessao(tmp_path):
    """A linha sobrevive à sessão e é visível por outra conexão (prova de gravação real)."""
    db = tmp_path / "banco.db"
    engine = make_engine(db)
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    with Sessao() as sessao:
        registrar_auditoria(sessao, ator="usuario", acao="teste", reversivel=False)
        sessao.commit()

    con = sqlite3.connect(str(db))
    try:
        assert con.execute("SELECT ator, acao FROM audit_log").fetchone() == (
            "usuario",
            "teste",
        )
    finally:
        con.close()
