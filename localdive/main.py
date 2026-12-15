"""Entry point: warm the model, then launch the HUD."""

import threading

from .model import OllamaBackend


def main():
    backend = OllamaBackend()
    threading.Thread(target=_warm, args=(backend,), daemon=True).start()
    from .hud import HUD
    HUD(backend).run()


def _warm(backend):
    try:
        backend.warmup()
    except Exception:
        pass  # Ollama may still be starting; first command will just be slower


if __name__ == "__main__":
    main()
