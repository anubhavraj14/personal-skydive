"""Entry point: warm the vision model, then launch the UI."""

import threading

from .model import OllamaBackend


class _FakeBackend:
    """LOCALDIVE_FAKE=1: scripted backend for UI testing — click, then done."""
    def plan(self, task):
        return [task]

    def decide(self, *a, **k):
        import time
        if getattr(self, "_clicked", False):
            return {"thought": "the click worked",
                    "actions": [{"type": "done", "message": "Fake task complete."}]}
        self._clicked = True
        time.sleep(1)
        return {"thought": "I will click the middle of the screen",
                "actions": [{"type": "click", "x": 500, "y": 350}]}

    def warmup(self):
        pass


def main():
    import os
    backend = _FakeBackend() if os.environ.get("LOCALDIVE_FAKE") else OllamaBackend()
    threading.Thread(target=_warm, args=(backend,), daemon=True).start()
    from .ui.app import App
    App(backend).run()


def _warm(backend):
    try:
        backend.warmup()
    except Exception:
        pass  # Ollama may still be starting; first command will just be slower


if __name__ == "__main__":
    main()
