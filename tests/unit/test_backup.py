"""Testes do backup local do banco (GEMINI 8: backup antes de cada migração)."""

import sqlite3

from athenai.core.backup import criar_backup


def _criar_banco_com_dados(path):
    con = sqlite3.connect(str(path))
    try:
        con.execute("CREATE TABLE t (x TEXT)")
        con.execute("INSERT INTO t (x) VALUES ('conteudo_real')")
        con.commit()
    finally:
        con.close()


def test_sem_banco_devolve_none(tmp_path):
    assert criar_backup(tmp_path / "nao_existe.db") is None


def test_backup_preserva_conteudo(tmp_path):
    db = tmp_path / "banco.db"
    _criar_banco_com_dados(db)

    destino = criar_backup(db)

    assert destino is not None and destino.is_file()
    con = sqlite3.connect(str(destino))
    try:
        assert con.execute("SELECT x FROM t").fetchone() == ("conteudo_real",)
    finally:
        con.close()


def test_rotacao_mantem_apenas_os_mais_recentes(tmp_path):
    db = tmp_path / "banco.db"
    _criar_banco_com_dados(db)

    for _ in range(5):
        criar_backup(db, manter=3)

    arquivos = list((tmp_path / "backups").glob("athenai-*.db"))
    assert len(arquivos) == 3
