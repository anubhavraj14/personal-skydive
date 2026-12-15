#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"

# shellcheck source=_ollama.sh
. scripts/_ollama.sh
OLLAMA_BIN="$(find_ollama)" || { echo "ollama not found — run ./scripts/install.sh first" >&2; exit 1; }
start_ollama "$OLLAMA_BIN"

# Models are downloaded by install.sh; never hit the network mid-command.
export HF_HUB_OFFLINE=1
exec uv run localdive
