"""Configuração do AthenAI.

- Segredos ficam em variáveis de ambiente ou no arquivo `.env` (fora do Git).
- `.env` apenas completa variáveis ausentes: o ambiente real tem precedência.
- Sem dependência externa: o leitor de `.env` é intencionalmente mínimo (GEMINI 16.5).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def repo_root() -> Path:
    """Raiz do repositório (src/athenai/core/config.py → sobe 3 níveis)."""
    return Path(__file__).resolve().parents[3]


def load_env_file(path: Path) -> None:
    """Carrega `CHAVE=valor` de um arquivo `.env` sem sobrescrever o ambiente.

    Regras: linhas vazias e comentários (`#`) são ignorados; aspas são removidas;
    uma variável já definida no ambiente nunca é sobrescrita.
    """
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    """Configuração efetiva da sessão (imutável; sempre relida do ambiente)."""

    db_path: Path
    vault_path: Path | None = None

    @classmethod
    def from_env(cls, root: Path | None = None) -> "Settings":
        root = root or repo_root()
        load_env_file(root / ".env")

        home = Path(os.environ.get("ATHENAI_HOME", root))
        db_raw = os.environ.get("ATHENAI_DB_PATH", "").strip()
        db_path = Path(db_raw) if db_raw else home / "storage" / "athenai.db"
        if not db_path.is_absolute():
            db_path = (home / db_path).resolve()

        vault_raw = os.environ.get("ATHENAI_VAULT_PATH", "").strip()
        vault_path = Path(vault_raw).expanduser() if vault_raw else None

        return cls(db_path=db_path, vault_path=vault_path)
