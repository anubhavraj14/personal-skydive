"""Agent loop: screenshot -> model -> confirm -> act -> repeat."""

import json
import re
import resource
import subprocess
import threading
import time
from typing import Callable, List, Optional

from . import actions, config
from .screen import capture_screen, model_image_size, screen_size_points

FAST_PATH = re.compile(r"^\s*(open|launch|start)\s+(.+?)\s*$", re.IGNORECASE)

LOG_DIR = config.LOG_DIR


def _stamp() -> str:
    return time.strftime("%H:%M:%S")


def diag(msg: str) -> None:
    """One-line progress marker on stdout so a hang has a last-known location."""
    print(f"[{_stamp()}] {msg}", flush=True)


def rss_bytes() -> int:
    """Process peak RSS (bytes on macOS)."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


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

    def _finish(self, msg: str, say_it: bool = True):
        self.ui.put(("status", "Done"))
        self.ui.put(("done", msg))
        diag(f"task ended: {msg}")
        if say_it:
            speak(msg)

    def run(self):
        try:
            self._run()
        except Exception as exc:
            self.ui.put(("error", f"{type(exc).__name__}: {exc}"))
            self.ui.put(("status", "Done"))
            diag(f"task crashed: {type(exc).__name__}: {exc}")

    def _run(self):
        diag(f"task start: {self.task!r} (model={config.MODEL}, rss={rss_bytes()//2**20}MB)")
        name = fast_path(self.task)
        if name:
            self._log({"fast_path": self.task})
            self._finish(f"Opened {name}.")
            return

        screen_w, screen_h = screen_size_points()
        img_w, img_h = model_image_size(screen_w, screen_h)
        diag(f"screen {screen_w}x{screen_h}pt -> model image {img_w}x{img_h}px")
        history: List[str] = []
        started = time.time()
        consecutive_errors = 0
        last_descs = ""
        repeat_count = 0

        for step in range(1, config.MAX_STEPS + 1):
            if self.stop_flag.is_set():
                self._finish("Stopped.", say_it=False)
                return
            if time.time() - started > config.TASK_TIME_LIMIT:
                self._finish("Reached the time limit.")
                return
            self.ui.put(("status", "Thinking"))
            t0 = time.time()
            png = capture_screen(img_w, img_h)
            shot_ms = (time.time() - t0) * 1000
            (self.shot_dir / f"step{step}.png").write_bytes(png)
            t1 = time.time()
            reply = self.backend.decide(self.task, self._history(history),
                                        png, img_w, img_h)
            model_ms = (time.time() - t1) * 1000
            diag(f"step {step}: shot={shot_ms:.0f}ms model={model_ms:.0f}ms "
                 f"rss={rss_bytes()//2**20}MB")

            self._log({"step": step, "shot_ms": round(shot_ms),
                       "model_ms": round(model_ms), "rss_mb": rss_bytes() // 2**20,
                       "reply": reply})

            if "error" in reply:
                consecutive_errors += 1
                history.append(f"step {step}: model error: {reply['error'][:200]}")
                if consecutive_errors >= config.MAX_CONSECUTIVE_ERRORS:
                    self._finish("Model too slow / not responding — check RAM.")
                    return
                self.ui.put(("step", {"thought": "model error",
                                      "action": reply["error"][:80]}))
                continue
            consecutive_errors = 0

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
            diag(f"step {step} actions: {descs}")
            step_summary = f"step {step}: thought={thought} actions={descs}"
            if dropped:
                step_summary += f" ({dropped} malformed/overflow actions dropped)"
            history.append(step_summary)

            if done_msg is not None:
                self._finish(done_msg)
                return

            this_descs = ",".join(actions.describe(a) for a in acts)
            if this_descs and this_descs == last_descs:
                repeat_count += 1
            else:
                repeat_count = 1 if this_descs else 0
            last_descs = this_descs
            if repeat_count >= config.MAX_REPEAT_ACTION:
                self._finish("I seem to be stuck repeating the same action.")
                return
        self._finish("Reached the step limit.")
