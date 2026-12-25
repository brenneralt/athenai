"""Ambiente do Alembic (AthenAI).

- A URL vem do `Settings` (fonte única, GEMINI 6.1) — não do alembic.ini.
- Antes de qualquer migração de escrita, um backup local é criado (GEMINI 8)
  com rotação (GEMINI 12.4). Comandos somente leitura não geram backup.
"""

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import command as comandos_alembic
from alembic import context

# raiz do repositório no sys.path (execução via `uv run alembic` ou testes)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from athenai.core.backup import criar_backup  # noqa: E402
from athenai.core.config import Settings  # noqa: E402
from athenai.core.database import Base, make_engine  # noqa: E402
import athenai.core.models  # noqa: E402,F401  # registra as tabelas no metadata
import athenai.contests.models  # noqa: E402,F401
import athenai.interview.models  # noqa: E402,F401
import athenai.profile.models  # noqa: E402,F401
import athenai.questions.models  # noqa: E402,F401
import athenai.questions.competencias  # noqa: E402,F401
import athenai.knowledge.models  # noqa: E402,F401
import athenai.focus.models  # noqa: E402,F401
import athenai.coordenador.models  # noqa: E402,F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = Settings.from_env()
config.set_main_option("sqlalchemy.url", f"sqlite:///{settings.db_path}")

target_metadata = Base.metadata

# comandos que não alteram o banco → sem backup.
# O Alembic expõe o comando como função em `config.cmd_opts.cmd` (não como string);
# em chamadas programáticas `cmd_opts` é None → default seguro = gerar backup.
def _funcao_de_comando():
    opcoes = config.cmd_opts
    if opcoes is None:
        return None
    return getattr(opcoes, "cmd", (None,))[0]


SOMENTE_LEITURA = {
    funcao
    for funcao in (
        getattr(comandos_alembic, "branches", None),
        getattr(comandos_alembic, "check", None),
        getattr(comandos_alembic, "current", None),
        getattr(comandos_alembic, "heads", None),
        getattr(comandos_alembic, "history", None),
        getattr(comandos_alembic, "log", None),
        getattr(comandos_alembic, "revision", None),  # autogenerate não altera o schema
        getattr(comandos_alembic, "version", None),
    )
    if funcao is not None
}


def _backup_se_necessario() -> None:
    if _funcao_de_comando() in SOMENTE_LEITURA:
        return
    criar_backup(settings.db_path)


def run_migrations_offline() -> None:
    """Gera SQL sem tocar no banco (offline)."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Aplica as migrações no banco, com backup prévio quando aplicável."""
    _backup_se_necessario()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)  # storage/ pode não existir
    # make_engine aplica WAL + foreign keys (ADR-002) — mesma fonte do runtime
    connectable = make_engine(settings.db_path)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
