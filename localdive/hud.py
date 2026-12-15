"""Always-on-top tkinter HUD. Owns the main thread; agent/voice run in threads."""

import queue
import subprocess
import threading
import tkinter as tk

from . import config
from .agent import Agent
from .voice import Recorder, transcribe

WIDTH = 360


class HUD:
    def __init__(self, backend):
        self.backend = backend
        self.ui_q = queue.Queue()
        self.agent = None
        self.recorder = Recorder()
        self._confirm_event = None
        self._confirm_result = False
        self._hotkey_listener = None

        self.root = tk.Tk()
        self.root.title("LocalDive")
        self.root.attributes("-topmost", True)
        self.root.geometry(f"{WIDTH}x170+{self.root.winfo_screenwidth()-WIDTH-20}+40")

        self.status = tk.StringVar(value="Idle")
        self.task_var = tk.StringVar(value="")
        self.thought = tk.StringVar(value="")
        self.last_action = tk.StringVar(value="")

        tk.Label(self.root, textvariable=self.status, font=("Helvetica", 13, "bold"),
                 anchor="w").pack(fill="x", padx=8, pady=(6, 0))
        tk.Label(self.root, textvariable=self.task_var, anchor="w",
                 wraplength=WIDTH-16).pack(fill="x", padx=8)
        tk.Label(self.root, textvariable=self.thought, anchor="w",
                 wraplength=WIDTH-16, fg="#555").pack(fill="x", padx=8)
        tk.Label(self.root, textvariable=self.last_action, anchor="w",
                 wraplength=WIDTH-16, fg="#555").pack(fill="x", padx=8)

        row = tk.Frame(self.root)
        row.pack(fill="x", padx=8, pady=4)
        self.talk_btn = tk.Button(row, text="Hold to talk",
                                  command=self.toggle_record)
        self.talk_btn.pack(side="left")
        tk.Button(row, text="Stop", command=self.stop_agent).pack(side="left", padx=6)

        entry_row = tk.Frame(self.root)
        entry_row.pack(fill="x", padx=8, pady=4)
        self.entry = tk.Entry(entry_row)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", self._on_enter)

        self.confirm_row = tk.Frame(self.root)
        self.confirm_label = tk.Label(self.confirm_row, text="", wraplength=WIDTH-90,
                                      justify="left")
        self.confirm_label.pack(side="left", padx=4)
        tk.Button(self.confirm_row, text="Yes",
                  command=lambda: self._answer(True)).pack(side="left")
        tk.Button(self.confirm_row, text="No",
                  command=lambda: self._answer(False)).pack(side="left", padx=4)

        self.root.after(100, self._poll)
        self._setup_hotkeys()

    # ---------- hotkeys ----------
    def _setup_hotkeys(self):
        try:
            from pynput import keyboard

            def on_record():
                self.root.after(0, self.toggle_record)

            def on_stop():
                self.root.after(0, self.stop_agent)

            self._hotkey_listener = keyboard.GlobalHotKeys({
                "<ctrl>+<alt>+<space>": on_record,
                "<esc>": on_stop,
            })
            self._hotkey_listener.start()
        except Exception:
            self._hotkey_listener = None

    # ---------- UI events ----------
    def _on_enter(self, _evt=None):
        text = self.entry.get().strip()
        self.entry.delete(0, "end")
        if text:
            self.start_task(text)

    def _poll(self):
        try:
            while True:
                kind, payload = self.ui_q.get_nowait()
                if kind == "status":
                    self.status.set(payload)
                elif kind == "step":
                    self.thought.set(payload.get("thought", ""))
                    self.last_action.set(payload.get("action", ""))
                elif kind == "done":
                    self.last_action.set(payload)
                    self.agent = None
                elif kind == "error":
                    self.last_action.set("error: " + payload)
                    self.agent = None
                elif kind == "transcript":
                    if payload:
                        self.start_task(payload)
                    else:
                        self.status.set("Idle")
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    # ---------- voice ----------
    def toggle_record(self):
        if not self.recorder.recording:
            try:
                self.recorder.start()
            except Exception as exc:
                self.status.set(f"Mic error: {exc}")
                return
            self.status.set("Listening")
            self.talk_btn.config(text="Stop & run")
        else:
            audio = self.recorder.stop()
            self.talk_btn.config(text="Hold to talk")
            self.status.set("Transcribing")
            threading.Thread(target=self._transcribe_worker,
                             args=(audio,), daemon=True).start()

    def _transcribe_worker(self, audio):
        try:
            text = transcribe(audio)
        except Exception as exc:
            text = ""
            self.ui_q.put(("error", f"transcription failed: {exc}"))
        self.ui_q.put(("transcript", text))

    # ---------- agent ----------
    def start_task(self, task: str):
        if self.agent and self.agent.is_alive():
            return
        self.task_var.set("Task: " + task)
        self.thought.set("")
        self.last_action.set("")
        self.agent = Agent(task, self.backend, self.ui_q, self.ask_confirm)
        self.agent.start()

    def stop_agent(self):
        if self.agent and self.agent.is_alive():
            self.agent.stop()
            self.status.set("Stopping")
        if self._confirm_event is not None:
            self._confirm_result = False
            self._confirm_event.set()

    # ---------- risky confirmation ----------
    def ask_confirm(self, description: str) -> bool:
        self._confirm_event = threading.Event()
        self._confirm_result = False

        def show():
            self.confirm_label.config(text="Allow: " + description + "?")
            self.confirm_row.pack(fill="x", padx=8, pady=4)
        self.root.after(0, show)
        subprocess.Popen(["say", f"Should I {description}?"])
        got = self._confirm_event.wait(timeout=config.CONFIRM_TIMEOUT)
        self.root.after(0, self.confirm_row.pack_forget)
        ev = self._confirm_event
        self._confirm_event = None
        return got and self._confirm_result

    def _answer(self, yes: bool):
        self._confirm_result = yes
        if self._confirm_event is not None:
            self._confirm_event.set()

    def run(self):
        self.root.mainloop()
