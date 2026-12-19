"""Derivação modelo × migração: o schema migrado deve cobrir o modelo ORM.

Contexto (bug real, 2026-12-11): `Question.alternativas` entrou no modelo na
Etapa 3 (commit 4f79cbd) sem migração correspondente. Os testes usam
`Base.metadata.create_all` (modelo = verdade) e nunca pegaram isso; o banco
real ficou sem a coluna e `simulado gerar` quebrava com
`no such column: question.alternativas` — a GUI mostrava "falhou (exit 1)"
logo após imprimir a composição do simulado.

Regra em código (GEMINI 4.3 e 16.3): para cada coluna do modelo, a cadeia de
migração até o head precisa criar essa coluna com a mesma nullability.
Também garante que a cadeia tem exatamente uma head (linear).

O banco do teste é sempre temporário (`tmp_path`); `storage/athenai.db` não é
tocado.
"""

from __future__ import annotations

import importlib
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from athenai.core.database import Base

RAIZ = Path(__file__).resolve().parents[2]


def _importar_modulos_com_tabelas() -> None:
    """Importa todo módulo do pacote que define `__tablename__`.

    Assim qualquer modelo novo (hoje ou no futuro) entra na comparação sem
    depender de uma lista manual que pode esquecer de alguém.
    """
    raiz_src = RAIZ / "src"
    for caminho in sorted((raiz_src / "athenai").rglob("*.py")):
        if "__tablename__" not in caminho.read_text(encoding="utf-8"):
            continue
        partes = list(caminho.relative_to(raiz_src).with_suffix("").parts)
        if partes[-1] == "__init__":
            partes = partes[:-1]
        importlib.import_module(".".join(partes))


def _cfg_alembic() -> Config:
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    return cfg


def _banco_migrado(tmp_path: Path, monkeypatch) -> Path:
    """Banco novo em tmp_path, migrado até o head (padrão de test_ciclo_cli)."""
    db_path = tmp_path / "drift.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))
    command.upgrade(_cfg_alembic(), "head")
    return db_path


def test_cadeia_de_migracao_tem_uma_unica_head():
    """Cadeia linear: uma só head — duas heads = ramificação não prevista."""
    heads = ScriptDirectory.from_config(_cfg_alembic()).get_heads()
    assert len(heads) == 1, f"cadeia de migração ramificada: {heads}"


def test_modelo_orm_coberto_pela_migracao(tmp_path, monkeypatch):
    """Toda coluna do modelo existe na migração, com a mesma nullability."""
    db_path = _banco_migrado(tmp_path, monkeypatch)
    _importar_modulos_com_tabelas()

    engine = create_engine(f"sqlite:///{db_path}")
    insp = inspect(engine)
    try:
        problemas: list[str] = []
        for nome_tabela, tabela in Base.metadata.tables.items():
            if not insp.has_table(nome_tabela):
                problemas.append(f"tabela {nome_tabela} não existe na migração")
                continue
            colunas_db = {c["name"]: c for c in insp.get_columns(nome_tabela)}
            for coluna in tabela.columns:
                db_col = colunas_db.get(coluna.name)
                if db_col is None:
                    problemas.append(
                        f"coluna {nome_tabela}.{coluna.name} não existe na migração"
                    )
                elif bool(coluna.nullable) != bool(db_col["nullable"]):
                    problemas.append(
                        f"nullability divergente em {nome_tabela}.{coluna.name}: "
                        f"modelo nullable={bool(coluna.nullable)} "
                        f"vs migração nullable={bool(db_col['nullable'])}"
                    )
    finally:
        engine.dispose()

    assert not problemas, (
        "derivação modelo × migração (o modelo mudou sem migração):\n- "
        + "\n- ".join(problemas)
    )
