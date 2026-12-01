#!/bin/bash
# Atalho do terminal para a CLI do AthenAI.
#
# Usa o .venv do projeto (código-fonte + .env do repositório), para o comando
# `athenai` do terminal apontar para o mesmo banco e a mesma versão da GUI.
#
# Instalar:
#   ln -sf "<projeto>/scripts/athenai.sh" ~/.local/bin/athenai
#
# (O executável standalone `dist/athenai` continua disponível para rodar em
# máquinas sem Python — ele usa ~/.local/share/athenai ou ATHENAI_DB_PATH.)
set -euo pipefail

ALVO="$(readlink -f "${BASH_SOURCE[0]}")"
PROJETO="$(cd "$(dirname "$ALVO")/.." && pwd)"

if [ ! -x "$PROJETO/.venv/bin/athenai" ]; then
    echo "Ambiente do AthenAI não encontrado em $PROJETO/.venv" >&2
    echo "Execute primeiro:  uv sync --all-extras" >&2
    exit 1
fi

exec "$PROJETO/.venv/bin/athenai" "$@"
