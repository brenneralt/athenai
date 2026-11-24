"""Teste trivial da Fase 0: pacote importável e SQLite com FTS5 (requisito da seção 6.1)."""

import sqlite3

import athenai


def test_pacote_importavel():
    assert athenai.__version__ == "0.0.1"


def test_sqlite_com_suporte_a_fts5():
    con = sqlite3.connect(":memory:")
    try:
        con.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
        con.execute("INSERT INTO t (x) VALUES ('edital ibge')")
        rows = con.execute("SELECT x FROM t WHERE t MATCH 'ibge'").fetchall()
        assert rows == [("edital ibge",)]
    finally:
        con.close()
