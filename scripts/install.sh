#!/usr/bin/env bash
# LocalDive installer — idempotent, no sudo. Safe to re-run.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ "$(uname -s)" != "Darwin" ] || [ "$(uname -m)" != "arm64" ]; then
    echo "ERROR: LocalDive requires an Apple Silicon (arm64) Mac." >&2
    exit 1
fi

# --- uv ---
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    echo "Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
echo "uv: $(uv --version)"

# --- ollama ---
# shellcheck source=_ollama.sh
. scripts/_ollama.sh
OLLAMA_BIN="$(ensure_ollama_app)"
echo "ollama: $OLLAMA_BIN"
start_ollama "$OLLAMA_BIN"

# --- python deps ---
# Use uv-managed Python so native deps (PyObjC, MLX) install cleanly.
uv python install 3.12
uv sync
if ! uv run python -c "import AppKit, Quartz" >/dev/null 2>&1; then
    echo "Existing .venv cannot load AppKit; recreating it with uv-managed Python..."
    rm -rf .venv
    uv sync
    uv run python -c "import AppKit, Quartz" || { echo "ERROR: AppKit still unavailable" >&2; exit 1; }
fi

# --- models ---
MODEL="$(uv run python -c "from localdive import config; print(config.MODEL)")"
WHISPER="$(uv run python -c "from localdive import config; print(config.WHISPER_REPO)")"
echo "Selected model for this machine: $MODEL"
echo "Selected whisper repo:           $WHISPER"
"$OLLAMA_BIN" pull "$MODEL"
uv run python -c "
from huggingface_hub import snapshot_download
snapshot_download('$WHISPER')
print('whisper model cached')
"

cat <<'MSG'

============================================================
Install complete. Before running LocalDive, grant these to your
TERMINAL app (Terminal / iTerm / VS Code) in:

  System Settings -> Privacy & Security

  * Screen Recording   (screenshots)
  * Accessibility      (mouse/keyboard control)
  * Microphone         (push-to-talk)
  * Input Monitoring   (global hotkeys Ctrl+Option+Space, Esc)

Restart the terminal after granting permissions.

Then run:
  ./scripts/run.sh
============================================================
MSG
