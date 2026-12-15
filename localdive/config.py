"""Shared configuration for LocalDive."""

MODEL = "qwen2.5vl:7b"
WHISPER_REPO = "mlx-community/whisper-small-mlx"

MAX_STEPS = 25
KEEP_ALIVE = "30m"
NUM_CTX = 8192
TEMPERATURE = 0

HISTORY_STEPS = 8
SETTLE_SECONDS = 0.4
WAIT_CAP = 3.0
CONFIRM_TIMEOUT = 20.0
MAX_IMAGE_PIXELS = 1_000_000
MULTIPLE_OF = 28

# Global hotkeys (pynput): Ctrl+Option+Space toggles recording, Esc stops a run.
HOTKEY_RECORD = "record"  # <ctrl>+<alt>+<space>
HOTKEY_STOP = "<esc>"

LOG_DIR_NAME = "logs"
