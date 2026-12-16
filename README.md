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

A floating **pill** sits at the bottom-center of the screen (no Dock icon).

- Click the text area to type a command (Enter runs, Esc cancels), press
  `Ctrl+Option+Space` to start/stop voice, or click the mic button.
- The pill shows the plan ("Step 2/3 · Search for…"), the model's thought, and
  each action; a glowing screen ring marks a running task and an expanding ring
  shows exactly where it will click before it clicks.
- "open X" / "search for…" / "go to x.com" / "Type:" / "Press …" run instantly
  — no model call. Everything else is broken into steps by the planner, then
  the vision model handles whatever can't be done instantly.
- Actions the model marks as **risky** expand the pill into an Allow/Deny
  prompt — defaults to Deny after 20 s.
- `Stop` button or `Esc` cancels a running task. Emergency stop: slam the mouse
  into a screen corner (pyautogui failsafe).
- `LOCALDIVE_NO_HOTKEYS=1` disables the global keys; `LOCALDIVE_FAKE=1` runs a
  scripted backend for UI testing.

Logs: `logs/<timestamp>.jsonl` (plan, per-iteration timings, RSS) and
`logs/<timestamp>_shots/` (screenshots sent to the model).

