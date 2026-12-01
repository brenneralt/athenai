#!/bin/bash
# Atalho da interface web local do AthenAI.
# Sobe o servidor (uvicorn) a partir do .venv do projeto e abre o navegador.
set -euo pipefail

PROJETO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ ! -x "$PROJETO/.venv/bin/athenai" ]; then
    echo "Ambiente do AthenAI não encontrado em $PROJETO/.venv" >&2
    echo "Execute primeiro:  uv sync --extra gui" >&2
    exit 1
fi

# Banco: o padrão já é <projeto>/storage/athenai.db (Settings.from_env),
# mas fixamos o caminho para o atalho não depender do diretório de origem.
export ATHENAI_DB_PATH="${ATHENAI_DB_PATH:-$PROJETO/storage/athenai.db}"

cd "$PROJETO"
exec "$PROJETO/.venv/bin/athenai" gui --abrir "$@"
