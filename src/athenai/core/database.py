"""Banco de dados: SQLite (WAL + foreign keys) acessado só via SQLAlchemy 2.

Decisão: ADR-002. O arquivo fica em `storage/athenai.db` (fora do Git).
Todo acesso do negócio passa por aqui — trocar o backend não altera regras.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Base declarativa única para todos os módulos (GEMINI 7)."""


def _configure_sqlite(dbapi_connection, _connection_record) -> None:
    """PRAGMAs exigidos: WAL (concorrência leitura/escrita) e FKs ligadas."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def make_engine(db_path: Path) -> Engine:
    """Cria o engine apontando para `db_path` (pai criado sob demanda)."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}", future=True)
    event.listens_for(engine, "connect")(_configure_sqlite)
    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Fábrica de sessões com autoflush desligado por padrão (previsibilidade)."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Session:
    """Cria uma sessão direta usando o banco padrão do ambiente.
    Útil para scripts/CLIs que não usam o padrão de factory do cli.py.
    """
    from athenai.core.config import Settings
    settings = Settings.from_env()
    engine = make_engine(settings.db_path)
    factory = make_session_factory(engine)
    return factory()
