"""Agent loop: screenshot -> model -> confirm -> act -> repeat."""

import json
import re
import subprocess
import threading
import time
from typing import Callable, List, Optional

from . import actions, config
from .screen import capture_screen, model_image_size, screen_size_points

FAST_PATH = re.compile(r"^\s*(open|launch|start)\s+(.+?)\s*$", re.IGNORECASE)

LOG_DIR = config.LOG_DIR


def fast_path(task: str) -> Optional[str]:
    """'open X' handled without the model. Returns app name or None."""
    m = FAST_PATH.match(task)
    if not m:
        return None
    name = m.group(2)
    try:
        subprocess.run(["open", "-a", name], check=True,
                       capture_output=True, timeout=10)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None
    return name


def speak(text: str) -> None:
    subprocess.Popen(["say", text])


class Agent(threading.Thread):
    def __init__(self, task: str, backend, ui_queue,
                 confirm_fn: Callable[[str], bool]):
        super().__init__(daemon=True)
        self.task = task
        self.backend = backend
        self.ui = ui_queue  # events: ("status"|"step"|"done"|"error", payload)
        self.confirm = confirm_fn
        self.stop_flag = threading.Event()
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.log_file = LOG_DIR / f"{int(time.time())}.jsonl"
        self.shot_dir = LOG_DIR / f"{int(time.time())}_shots"
        self.shot_dir.mkdir(exist_ok=True)

    def stop(self):
        self.stop_flag.set()

    def _log(self, record: dict):
        with open(self.log_file, "a") as f:
            f.write(json.dumps(record) + "\n")

    def _history(self, entries: List[str]) -> List[str]:
        return entries[-config.HISTORY_STEPS:]

    def run(self):
        try:
            self._run()
        except Exception as exc:
            self.ui.put(("error", f"{type(exc).__name__}: {exc}"))
            self.ui.put(("status", "Done"))

    def _run(self):
        name = fast_path(self.task)
        if name:
            self.ui.put(("status", "Done"))
            self.ui.put(("done", f"Opened {name}."))
            self._log({"fast_path": self.task})
            speak(f"Opened {name}")
            return

        screen_w, screen_h = screen_size_points()
        img_w, img_h = model_image_size(screen_w, screen_h)
        history: List[str] = []

        for step in range(1, config.MAX_STEPS + 1):
            if self.stop_flag.is_set():
                self.ui.put(("status", "Done"))
                return
            self.ui.put(("status", "Thinking"))
            t0 = time.time()
            png = capture_screen(img_w, img_h)
            shot_path = self.shot_dir / f"step{step}.png"
            shot_path.write_bytes(png)
            reply = self.backend.decide(self.task, self._history(history),
                                        png, img_w, img_h)
            latency = time.time() - t0

            record = {"step": step, "latency_s": round(latency, 2),
                      "reply": reply}
            self._log(record)

            if "error" in reply:
                history.append(f"step {step}: parse error: {reply['error'][:200]}")
                self.ui.put(("step", {"thought": "model output parse error",
                                      "action": "retrying next step"}))
                continue

            thought = reply.get("thought", "")
            acts = [a for a in reply.get("actions", [])
                    if isinstance(a, dict) and isinstance(a.get("type"), str)][:3]
            dropped = len(reply.get("actions", [])) - len(acts)
            self.ui.put(("step", {"thought": thought,
                                  "action": actions.describe(acts[0]) if acts else "—"}))
            descs = []
            done_msg = None
            self.ui.put(("status", "Acting"))
            for act in acts:
                if self.stop_flag.is_set():
                    break
                if act.get("type") == "done":
                    done_msg = act.get("message", "Done.")
                    continue
                if act.get("risky"):
                    self.ui.put(("status", "Confirming"))
                    ok = self.confirm(actions.describe(act))
                    if not ok:
                        descs.append(f"user declined risky action: {actions.describe(act)}")
                        continue
                try:
                    descs.append(actions.execute(act, img_w, img_h, screen_w, screen_h))
                except Exception as exc:
                    descs.append(f"error in {actions.describe(act)}: {exc}")
                time.sleep(config.SETTLE_SECONDS)
            history.append(
                f"step {step}: thought={thought} actions={descs}"
                + (f" ({dropped} malformed/overflow actions dropped)" if dropped else ""))
            if done_msg is not None:
                self.ui.put(("status", "Done"))
                self.ui.put(("done", done_msg))
                speak(done_msg)
                return
        self.ui.put(("status", "Done"))
        self.ui.put(("done", "Reached step limit."))
        speak("Reached the step limit.")
