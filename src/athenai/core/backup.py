"""Backup local do banco antes de cada migração (GEMINI 8) com rotação (GEMINI 12.4).

Usa a API de backup do próprio SQLite (`Connection.backup`), que é segura
em modo WAL — uma cópia simples de arquivo perderia quadros do WAL ainda
não aplicados.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_KEEP = 10


def criar_backup(
    db_path: Path,
    backups_dir: Path | None = None,
    manter: int = DEFAULT_KEEP,
) -> Path | None:
    """Copia `db_path` para `backups_dir` com carimbo UTC e aplica rotação.

    Devolve o arquivo criado, ou `None` se o banco ainda não existe.
    Rotação: mantém os `manter` backups mais recentes (nomes ordenáveis).
    """
    db_path = Path(db_path)
    if not db_path.is_file():
        return None

    backups_dir = Path(backups_dir) if backups_dir else db_path.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    destino = backups_dir / f"athenai-{stamp}.db"
    contador = 1
    while destino.exists():
        destino = backups_dir / f"athenai-{stamp}-{contador}.db"
        contador += 1

    origem = sqlite3.connect(str(db_path))
    try:
        alvo = sqlite3.connect(str(destino))
        try:
            origem.backup(alvo)
        finally:
            alvo.close()
    finally:
        origem.close()

    _rotacionar(backups_dir, manter)
    return destino


def _rotacionar(backups_dir: Path, manter: int) -> None:
    backups = sorted(backups_dir.glob("athenai-*.db"))
    for antigo in backups[: max(0, len(backups) - manter)]:
        antigo.unlink(missing_ok=True)
