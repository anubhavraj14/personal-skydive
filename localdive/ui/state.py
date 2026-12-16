"""Pure UI state reducer — no AppKit, fully unit-testable.

Worker threads produce events; the main-thread timer applies them via
UIState.apply(kind, payload) and renders whatever the state says.
"""

from dataclasses import dataclass, field
from typing import List, Optional

# Modes drive pill appearance/animation.
IDLE = "idle"
WARMING = "warming"        # speech model loading
LISTENING = "listening"
TRANSCRIBING = "transcribing"
PLANNING = "planning"
THINKING = "thinking"
ACTING = "acting"
CONFIRMING = "confirming"
DONE = "done"
ERROR = "error"


@dataclass
class UIState:
    mode: str = WARMING
    text: str = "Warming up…"
    caption: str = ""
    task_running: bool = False
    steps: List[str] = field(default_factory=list)
    step_i: int = 0
    step_n: int = 0
    confirm_desc: Optional[str] = None
    marker: Optional[dict] = None      # consumed by renderer, then cleared

    def apply(self, kind: str, payload) -> None:
        if kind == "status":
            self._status(payload)
        elif kind == "speech_ready":
            self.mode, self.text = IDLE, "Ask LocalDive…  ⌃⌥Space"
            self.caption = ""
        elif kind == "transcript":
            if not payload:
                self.mode, self.text, self.caption = IDLE, "Ask LocalDive…  ⌃⌥Space", ""
        elif kind == "task_started":
            self.task_running = True
            self.mode, self.text = THINKING, payload
            self.caption = ""
        elif kind == "plan":
            self.steps = list(payload)
            self.step_i, self.step_n = 0, len(self.steps)
            self.mode, self.text = PLANNING, "Planning…"
        elif kind == "plan_step":
            self.step_i = payload["i"]
            self.step_n = payload["n"]
            self.text = f"Step {self.step_i}/{self.step_n} · {payload['step']}"
        elif kind == "step":
            # During a plan the main line stays "Step i/n · <step>"; the caption
            # carries the friendly action (Acting) or the model's thought.
            act = payload.get("action", "")
            if act and act != "—":
                self.caption = act
            else:
                self.caption = payload.get("thought", "")
        elif kind == "confirm_show":
            self.mode = CONFIRMING
            self.confirm_desc = payload
            self.text = f"Allow: {payload}?"
        elif kind == "confirm_hide":
            self.confirm_desc = None
            self.mode = ACTING if self.task_running else IDLE
        elif kind == "done":
            self.mode, self.text = DONE, payload
            self.caption = ""
            self.task_running = False
        elif kind == "error":
            self.mode, self.text = ERROR, "error: " + str(payload)
            self.task_running = False
        elif kind == "marker":
            self.marker = payload
        # hotkey_record / hotkey_stop are handled by the app, not the reducer.

    def _status(self, s: str) -> None:
        if s == "Listening":
            self.mode, self.text, self.caption = LISTENING, "Listening…", ""
        elif s == "Transcribing":
            self.mode, self.text = TRANSCRIBING, "Transcribing…"
        elif s == "Thinking":
            self.mode = THINKING
        elif s == "Acting":
            self.mode = ACTING
        elif s == "Confirming":
            self.mode = CONFIRMING
        elif s == "Planning":
            self.mode, self.text = PLANNING, "Planning…"
        elif s == "Stopping":
            self.text = "Stopping…"
        elif s == "Done":
            pass  # the "done" event carries the message
        elif s == "Idle":
            self.mode, self.text, self.caption = IDLE, "Ask LocalDive…  ⌃⌥Space", ""
