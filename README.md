# LocalDive

A free, fully-local voice-controlled computer-use agent for macOS. Speak (or type)
a task; LocalDive looks at your screen and clicks/types using a local vision model.
No cloud calls — Ollama + Qwen2.5-VL for decisions, MLX Whisper for speech.

## Setup

```bash
# one-time: start the model server (leave running)
~/Applications/Ollama.app/Contents/Resources/ollama serve &

# model already pulled: qwen2.5vl:7b
cd ~/localdive
uv sync   # or: source .venv/bin/activate
```

## Run

```bash
cd ~/localdive
uv run localdive
```

A small HUD appears top-right. Use it three ways:

- **Hold to talk** button (or global hotkey `Ctrl+Option+Space`, press once to
  start, again to stop and run) — speak your task.
- Type a command in the entry box and hit Enter.
- `Stop` button or `Esc` cancels a running task.

"open X" / "launch X" / "start X" commands take a fast path and skip the model.

Actions the model marks as `risky` (sending messages, purchases, deleting data,
…) pop a Yes/No confirmation in the HUD — default is No after 20 s.

## macOS permissions

Grant these to the **terminal app** you run `uv run localdive` from
(e.g. Terminal / iTerm / your editor) in System Settings → Privacy & Security:

- **Screen Recording** — required for `screencapture` (real screenshots).
- **Accessibility** — required for pyautogui clicks/keystrokes.
- **Microphone** — required for push-to-talk.
- **Input Monitoring** — required for the global hotkeys (pynput).

Without Screen Recording, screenshots are blank/denied; without Accessibility,
the agent can see and think but cannot click or type. Voice and typed commands
still work if Microphone/Input Monitoring are missing.

## Logs

`~/localdive/logs/<timestamp>.jsonl` — one JSON record per step (model reply +
latency). `<timestamp>_shots/` holds the exact screenshots sent to the model.

## Layout

- `localdive/config.py` — model, whisper repo, limits, hotkeys
- `localdive/prompts.py` — system prompt (Qwen2.5-VL coordinate contract)
- `localdive/screen.py` — capture, 28-multiple resizing, image→points mapping
- `localdive/model.py` — pluggable backend interface; Ollama implementation
- `localdive/actions.py` — action executor (clicks, typing via clipboard, etc.)
- `localdive/agent.py` — the step loop, confirmations, logging
- `localdive/voice.py` — recording + mlx-whisper transcription
- `localdive/hud.py` — tkinter HUD + global hotkeys
- `scripts/` — synthetic-screen generator + grounding evaluation
- `tests/` — unit tests (`pytest tests`)
