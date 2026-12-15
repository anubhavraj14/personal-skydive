#!/usr/bin/env bash
# Isolates the voice pipeline without the HUD. Prints timings + memory.
set -uo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
. scripts/_ollama.sh
OLLAMA_BIN="$(find_ollama)" || { echo "ollama not found"; exit 1; }

echo "== machine"; sysctl -n machdep.cpu.brand_string hw.memsize; sw_vers -productVersion
echo "== memory pressure"; memory_pressure | tail -1
echo "== loaded ollama models"; "$OLLAMA_BIN" ps 2>&1

say -o /tmp/localdive_test.wav --data-format=LEI16@16000 "open safari and search for weather in delhi"

echo "== 1) whisper on a test file (Ollama model unloaded)"
MODEL="$(uv run python -c "from localdive import config; print(config.MODEL)")"
"$OLLAMA_BIN" stop "$MODEL" >/dev/null 2>&1 || true
HF_HUB_OFFLINE=1 uv run python -u - <<'EOF'
import time, resource
t = time.time(); print("importing mlx_whisper...", flush=True)
from localdive import voice, config
import mlx_whisper  # noqa
print(f"import ok {time.time()-t:.1f}s; whisper={config.WHISPER_REPO}", flush=True)
t = time.time(); print("transcribing...", flush=True)
print(repr(voice.transcribe_file("/tmp/localdive_test.wav")), f"{time.time()-t:.1f}s", flush=True)
print("peak rss MB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 2**20, flush=True)
EOF
echo "== memory pressure"; memory_pressure | tail -1

echo "== 2) microphone: speak for 3 seconds after 'recording...'"
HF_HUB_OFFLINE=1 uv run python -u - <<'EOF'
import time
from localdive.voice import Recorder
r = Recorder(); r.start(); print("recording...", flush=True); time.sleep(3)
t = time.time(); a = r.stop()
print(f"stopped in {time.time()-t:.2f}s, {a.size/16000:.1f}s audio, peak level {abs(a).max() if a.size else 0:.3f}", flush=True)
EOF
echo "== done"
