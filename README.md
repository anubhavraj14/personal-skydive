# LocalDive

A free, fully-local voice-controlled computer-use agent for macOS (Apple Silicon).
Speak or type a task; LocalDive looks at your screen and clicks/types using a local
vision model. No cloud calls — Ollama + Qwen2.5-VL for decisions, MLX Whisper for
speech.

## Quickstart (fresh Mac)

```bash
git clone <repo> localdive
cd localdive
./scripts/install.sh
```

Then grant permissions (below), restart the terminal, and:

```bash
./scripts/run.sh
```

## macOS permissions

Grant these to the **terminal app** you run from (Terminal / iTerm / VS Code) in
System Settings → Privacy & Security, then restart the terminal:

- **Screen Recording** — screenshots
- **Accessibility** — mouse/keyboard control
- **Microphone** — push-to-talk
- **Input Monitoring** — global hotkeys (Ctrl+Option+Space, Esc)

## Usage

- **Hold to talk** button or `Ctrl+Option+Space` (press to start, press again to
  stop and run the task). Or type a command in the entry box + Enter.
- `Stop` button or `Esc` cancels a running task.
- Instant commands (no model, work even on slow Macs): "open Chrome" (fuzzy app
  names), "open Safari and search for …", "search for …", "go to youtube.com".
  Everything else goes to the vision model.
- Actions the model marks as **risky** (sending messages, purchases, deleting
  data…) show a Yes/No prompt — defaults to No after 20 s.
- Emergency stop: slam the mouse into a screen corner (pyautogui failsafe).

Logs: `logs/<timestamp>.jsonl` (one record per step + latency) and
`logs/<timestamp>_shots/` (screenshots sent to the model).

## 8 GB Macs

RAM is auto-detected: ≤10 GB machines use `qwen2.5vl:3b` + `whisper-base` +
4k context; larger ones use `qwen2.5vl:7b` + `whisper-small` + 8k.

- Close heavy apps (browsers with many tabs) for speed.
- Override via env vars if needed:
  `LOCALDIVE_MODEL=qwen2.5vl:7b LOCALDIVE_WHISPER=mlx-community/whisper-small-mlx ./scripts/run.sh`
  (7b will swap badly on 8 GB — the 3b default is intentional.)

## Troubleshooting

- **Screenshots blank / wallpaper-only** → Screen Recording not granted.
- **Clicks and typing do nothing** → Accessibility not granted.
- **Hotkeys dead** → Input Monitoring not granted (HUD buttons still work).
- **Mic fails** → Microphone permission, or use the typed command box.
- **`ollama serve` errors** → see `~/.localdive-ollama.log`.
- **Mac freezes / beachball after a command** → run `LOCALDIVE_NO_HOTKEYS=1 ./scripts/run.sh` (disables the global key listener; use the HUD buttons). The terminal prints a timestamped line per phase — the last line shows where it hung.

## Layout

- `localdive/config.py` — RAM detection, model/whisper selection, limits
- `localdive/screen.py` — capture, 28-multiple resize, image→points mapping
- `localdive/model.py` — pluggable backend (Ollama now; swappable)
- `localdive/agent.py` / `actions.py` / `voice.py` / `hud.py` — loop, executor, Whisper, tkinter HUD
- `scripts/` — `install.sh`, `run.sh`, eval utilities
- `tests/` — `pytest tests`
