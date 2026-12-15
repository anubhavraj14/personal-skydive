# Shared ollama locate/start helpers. Source this file.

find_ollama() {
    if command -v ollama >/dev/null 2>&1; then
        OLLAMA_BIN="$(command -v ollama)"
    elif [ -x "/Applications/Ollama.app/Contents/Resources/ollama" ]; then
        OLLAMA_BIN="/Applications/Ollama.app/Contents/Resources/ollama"
    elif [ -x "$HOME/Applications/Ollama.app/Contents/Resources/ollama" ]; then
        OLLAMA_BIN="$HOME/Applications/Ollama.app/Contents/Resources/ollama"
    else
        return 1
    fi
    echo "$OLLAMA_BIN"
}

ensure_ollama_app() {
    # Prints the ollama binary path, installing the app if needed.
    if bin="$(find_ollama)"; then
        echo "$bin"
        return 0
    fi
    echo "Downloading Ollama..." >&2
    mkdir -p "$HOME/Applications"
    tmp="$(mktemp -d)"
    curl -L -o "$tmp/Ollama-darwin.zip" https://ollama.com/download/Ollama-darwin.zip
    unzip -oq "$tmp/Ollama-darwin.zip" -d "$HOME/Applications"
    rm -rf "$tmp"
    find_ollama
}

ollama_up() {
    curl -s -o /dev/null --max-time 2 http://localhost:11434/api/version
}

start_ollama() {
    # $1 = ollama binary. Starts serve if needed, waits up to 30s.
    local bin="$1"
    if ollama_up; then
        echo "ollama serve already running"
        return 0
    fi
    echo "Starting ollama serve (log: ~/.localdive-ollama.log)..."
    OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 \
        nohup "$bin" serve >"$HOME/.localdive-ollama.log" 2>&1 &
    for _ in $(seq 1 30); do
        if ollama_up; then
            echo "ollama serve is up"
            return 0
        fi
        sleep 1
    done
    echo "ERROR: ollama serve did not start within 30s (see ~/.localdive-ollama.log)" >&2
    return 1
}
