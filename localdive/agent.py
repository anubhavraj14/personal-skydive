"""Agent loop: screenshot -> model -> confirm -> act -> repeat."""

import json
import resource
import subprocess
import threading
import time
from typing import Callable, List, Optional

import pyautogui

from . import actions, config
from .intents import fast_path, is_browser, literal_intent, wait_frontmost
from .screen import capture_screen, model_image_size, screen_size_points

LOG_DIR = config.LOG_DIR


def _stamp() -> str:
    return time.strftime("%H:%M:%S")


def diag(msg: str) -> None:
    """One-line progress marker on stdout so a hang has a last-known location."""
    print(f"[{_stamp()}] {msg}", flush=True)


def rss_bytes() -> int:
    """Process peak RSS (bytes on macOS)."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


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

    def _abort(self) -> bool:
        """Stop requested or time budget exceeded."""
        if self.stop_flag.is_set():
            self._finish("Stopped.", say_it=False)
            return True
        if time.time() - self._started > config.TASK_TIME_LIMIT:
            self._finish("Reached the time limit.")
            return True
        return False

    def _marker(self, act: dict, img_w: int, img_h: int,
                screen_w: int, screen_h: int) -> None:
        """Show the user where the next action will land, briefly."""
        desc = actions.friendly(act)
        marker = {"kind": act.get("type"), "desc": desc}
        if "x" in act or "y" in act:
            from .screen import image_to_points
            marker["x"], marker["y"] = image_to_points(
                act.get("x", 0), act.get("y", 0), img_w, img_h, screen_w, screen_h)
        self.ui.put(("marker", marker))
        time.sleep(config.MARKER_DELAY)

    def _execute(self, act: dict, img_w: int, img_h: int,
                 screen_w: int, screen_h: int) -> Optional[str]:
        """Confirm, mark, execute one action. Returns desc, 'FAILED', or None
        when the whole task must stop (failsafe/stop flag)."""
        if self.stop_flag.is_set():
            return None
        if act.get("risky"):
            self.ui.put(("status", "Confirming"))
            if not self.confirm(actions.describe(act)):
                return f"user declined risky action: {actions.describe(act)}"
        self._marker(act, img_w, img_h, screen_w, screen_h)
        try:
            desc = actions.execute(act, img_w, img_h, screen_w, screen_h)
            if act.get("type") == "open_app":
                # Don't fire follow-up keystrokes before the app is frontmost.
                wait_frontmost(act["name"])
                if is_browser(act["name"]):
                    self._last_browser = act["name"].strip().lower()
            return desc
        except pyautogui.FailSafeException:
            self._finish("Stopped: mouse moved to a screen corner.", say_it=False)
            return None
        except Exception as exc:
            return f"error in {actions.describe(act)}: {exc}"

    def _note_fast(self, res) -> None:
        """After a fast path: wait for the opened app / settle the browser."""
        if res.app:
            wait_frontmost(res.app)
            if is_browser(res.app):
                self._last_browser = res.app
        elif res.url:
            time.sleep(config.OPEN_URL_SETTLE)

    def _run(self):
        diag(f"task start: {self.task!r} (model={config.MODEL}, rss={rss_bytes()//2**20}MB)")
        self._started = time.time()
        self._last_browser = None
        res = fast_path(self.task)
        if res:
            self._log({"fast_path": self.task, "result": res.msg})
            self._note_fast(res)
            self._finish(res.msg)
            return

        self.ui.put(("status", "Planning"))
        t0 = time.time()
        steps = self.backend.plan(self.task) or [self.task]
        diag(f"plan ({(time.time()-t0):.1f}s): {steps}")
        self._log({"plan": steps, "plan_s": round(time.time() - t0, 2)})
        self.ui.put(("plan", steps))

        screen_w, screen_h = screen_size_points()
        img_w, img_h = model_image_size(screen_w, screen_h)
        diag(f"screen {screen_w}x{screen_h}pt -> model image {img_w}x{img_h}px")

        self._vision_iters = 0
        last_msg = "Done."
        for i, step in enumerate(steps, 1):
            if self._abort():
                return
            self.ui.put(("plan_step", {"i": i, "n": len(steps), "step": step}))
            diag(f"step {i}/{len(steps)}: {step!r}")
            res = fast_path(step, browser=self._last_browser)
            if res:
                self._log({"step": i, "step_text": step, "fast_path": res.msg})
                diag(f"  -> instant: {res.msg}")
                self._note_fast(res)
                last_msg = res.msg
                continue
            act = literal_intent(step)
            if act:
                desc = self._execute(act, img_w, img_h, screen_w, screen_h)
                if desc is None:
                    return
                self._log({"step": i, "step_text": step, "literal": desc})
                diag(f"  -> typed/key: {desc}")
                last_msg = "Done."
                continue
            outcome = self._vision_step(i, step, len(steps),
                                        img_w, img_h, screen_w, screen_h)
            if outcome is None:        # aborted/stopped
                return
            last_msg = outcome
        self._finish(last_msg)

    def _vision_step(self, step_i: int, step_text: str, step_n: int,
                     img_w: int, img_h: int,
                     screen_w: int, screen_h: int) -> Optional[str]:
        """Run screenshot->model->act for one plan step. Returns the step's done
        message, or None when the task must stop entirely."""
        history: List[str] = []
        consecutive_errors = 0
        last_descs = ""
        repeat_count = 0

        for it in range(1, config.MAX_STEP_ITERS + 1):
            if self._abort():
                return None
            self._vision_iters += 1
            if self._vision_iters > config.MAX_STEPS:
                self._finish("Reached the step limit.")
                return None

            self.ui.put(("status", "Thinking"))
            t0 = time.time()
            png = capture_screen(img_w, img_h)
            shot_ms = (time.time() - t0) * 1000
            (self.shot_dir / f"s{step_i}_it{it}.png").write_bytes(png)
            t1 = time.time()
            reply = self.backend.decide(self.task, self._history(history),
                                        png, img_w, img_h,
                                        step=step_text, step_i=step_i, step_n=step_n)
            model_ms = (time.time() - t1) * 1000
            diag(f"step {step_i}.{it}: shot={shot_ms:.0f}ms model={model_ms:.0f}ms "
                 f"rss={rss_bytes()//2**20}MB")
            self._log({"step": step_i, "iter": it, "step_text": step_text,
                       "shot_ms": round(shot_ms), "model_ms": round(model_ms),
                       "rss_mb": rss_bytes() // 2**20, "reply": reply})

            acts = [a for a in reply.get("actions", [])
                    if isinstance(a, dict) and isinstance(a.get("type"), str)][:3]
            if not acts and "error" not in reply:
                reply = {"error": f"reply had no valid actions: {str(reply)[:150]}"}
            if "error" in reply:
                consecutive_errors += 1
                history.append(f"iter {it}: model error: {reply['error'][:200]}")
                if consecutive_errors >= config.MAX_CONSECUTIVE_ERRORS:
                    self._finish("Model too slow / not responding — check RAM.")
                    return None
                self.ui.put(("step", {"thought": "model error",
                                      "action": reply["error"][:60]}))
                continue
            consecutive_errors = 0

            thought = reply.get("thought", "")
            dropped = len(reply.get("actions", [])) - len(acts)
            self.ui.put(("step", {"thought": thought,
                                  "action": actions.friendly(acts[0]) if acts else "—"}))
            descs = []
            done_msg = None
            self.ui.put(("status", "Acting"))
            for act in acts:
                if self.stop_flag.is_set():
                    break
                if act.get("type") == "done":
                    done_msg = act.get("message", "Done.")
                    continue
                desc = self._execute(act, img_w, img_h, screen_w, screen_h)
                if desc is None:
                    return None
                descs.append(desc)
                time.sleep(config.SETTLE_SECONDS)
            diag(f"step {step_i}.{it} actions: {descs}")
            step_summary = f"iter {it}: thought={thought} actions={descs}"
            if dropped:
                step_summary += f" ({dropped} malformed/overflow actions dropped)"
            history.append(step_summary)

            if done_msg is not None:
                return done_msg

            this_descs = ",".join(actions.describe(a) for a in acts)
            if this_descs and this_descs == last_descs:
                repeat_count += 1
            else:
                repeat_count = 1 if this_descs else 0
            last_descs = this_descs
            if repeat_count >= config.MAX_REPEAT_ACTION:
                self._finish("I seem to be stuck repeating the same action.")
                return None
        # Step never declared done — count it as complete-ish and move on.
        return history[-1] if history else "Done."
