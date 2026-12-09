"""Configuração do AthenAI.

- Segredos ficam em variáveis de ambiente ou no arquivo `.env` (fora do Git).
- `.env` apenas completa variáveis ausentes: o ambiente real tem precedência.
- Sem dependência externa: o leitor de `.env` é intencionalmente mínimo (GEMINI 16.5).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def repo_root() -> Path:
    """Raiz do repositório (src/athenai/core/config.py → sobe 3 níveis).

    No executável congelado (PyInstaller onefile) não há código-fonte ao redor:
    `__file__` aponta para o diretório temporário de extração e os 3 níveis
    acima davam `/tmp`, criando o banco em `/tmp/storage/athenai.db` — que
    sumia no reboot e fazia todo comando falhar com "no such table". Sem
    repositório, a raiz passa a ser o diretório de dados do usuário
    (`$XDG_DATA_HOME/athenai` ou `~/.local/share/athenai`); `ATHENAI_HOME` e
    `ATHENAI_DB_PATH` continuam podendo sobrescrever (Settings.from_env).
    """
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        return base / "athenai"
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


def salvar_env_var(path: Path, chave: str, valor: str) -> None:
    """Grava/atualiza `CHAVE=valor` no `.env`, preservando as demais linhas.

    Usado pela GUI para salvar segredo colado pelo usuário (09/12/2026):
    - cria o arquivo se não existir; mantém comentários, ordem e outras chaves;
    - atualiza no lugar a linha existente (nunca duplica a chave);
    - permissões 0600 (segredo legível só pelo dono; `.env` fica fora do Git).
    """
    antigas: list[str] = []
    if path.is_file():
        antigas = path.read_text(encoding="utf-8").splitlines()

    nova = f"{chave}={valor}"
    saida: list[str] = []
    gravou = False
    for linha in antigas:
        k, sep, _ = linha.partition("=")
        if sep and k.strip() == chave:
            if not gravou:
                saida.append(nova)
                gravou = True
            # linhas duplicadas antigas da mesma chave são descartadas
        else:
            saida.append(linha)
    if not gravou:
        if saida and saida[-1].strip():
            saida.append("")
        saida.append(nova)

    path.write_text("\n".join(saida) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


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
