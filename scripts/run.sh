#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"

# shellcheck source=_ollama.sh
. "$(dirname "$0")/_ollama.sh"
OLLAMA_BIN="$(find_ollama)" || { echo "ollama not found — run ./scripts/install.sh first" >&2; exit 1; }
start_ollama "$OLLAMA_BIN"

exec uv run localdive
