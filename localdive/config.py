"""Shared configuration for LocalDive."""

import os
import subprocess
from pathlib import Path

MAX_STEPS = 25
KEEP_ALIVE = "30m"
TEMPERATURE = 0

HISTORY_STEPS = 8
SETTLE_SECONDS = 0.4
WAIT_CAP = 3.0
CONFIRM_TIMEOUT = 20.0
TASK_TIME_LIMIT = 300.0
MAX_CONSECUTIVE_ERRORS = 2
MAX_REPEAT_ACTION = 3
MAX_STEP_ITERS = 8
MARKER_DELAY = 0.25
OPEN_URL_SETTLE = 1.0
MULTIPLE_OF = 28

# Global hotkeys (NSEvent monitors): Ctrl+Option+Space toggles recording, Esc stops a run.
HOTKEY_RECORD = "record"  # <ctrl>+<alt>+<space>
HOTKEY_STOP = "<esc>"

# Repo-relative, gitignored.
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"

LOW_RAM_GIB = 10
_FALLBACK_RAM_BYTES = 16 * 1024 ** 3


def total_ram_bytes() -> int:
    try:
        out = subprocess.run(["sysctl", "-n", "hw.memsize"],
                             capture_output=True, check=True, text=True)
        return int(out.stdout.strip())
    except Exception:
        return _FALLBACK_RAM_BYTES


def select_defaults(ram_bytes: int, env: dict) -> dict:
    """Pick model/whisper/context defaults for a given RAM size + environment."""
    low_ram = ram_bytes <= LOW_RAM_GIB * 1024 ** 3
    return {
        "LOW_RAM": low_ram,
        "MODEL": env.get("LOCALDIVE_MODEL")
                 or ("qwen2.5vl:3b" if low_ram else "qwen2.5vl:7b"),
        "WHISPER_REPO": env.get("LOCALDIVE_WHISPER")
                        or ("mlx-community/whisper-base-mlx" if low_ram
                            else "mlx-community/whisper-small-mlx"),
        "NUM_CTX": 4096 if low_ram else 8192,
        # Must stay above ~814k: below that floor Ollama's qwen2.5vl preprocessor
        # upscales the image and the model answers in the UPSCALED pixel space,
        # breaking coordinate mapping (measured: 980x644 sent -> ~1124x724 space).
        "MAX_IMAGE_PIXELS": 850_000 if low_ram else 1_000_000,
    }


_sel = select_defaults(total_ram_bytes(), os.environ)
LOW_RAM = _sel["LOW_RAM"]
MODEL = _sel["MODEL"]
WHISPER_REPO = _sel["WHISPER_REPO"]
NUM_CTX = _sel["NUM_CTX"]
MAX_IMAGE_PIXELS = _sel["MAX_IMAGE_PIXELS"]
