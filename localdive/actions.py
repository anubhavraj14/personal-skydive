"""Execute a single action dict on macOS."""

import subprocess
import time

import pyautogui

from . import config
from .screen import image_to_points

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.05


def _pbcopy(text: str) -> None:
    subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)


def _pbpaste() -> str:
    return subprocess.run(["pbpaste"], capture_output=True, check=True).stdout.decode("utf-8")


def _type_via_clipboard(text: str) -> None:
    try:
        previous = _pbpaste()
    except Exception:
        previous = None
    _pbcopy(text)
    pyautogui.hotkey("command", "v")
    time.sleep(0.15)
    if previous is not None:
        _pbcopy(previous)


def execute(action: dict, img_w: int, img_h: int,
            screen_w_pt: int, screen_h_pt: int) -> str:
    """Run one action; returns a short human-readable description."""
    kind = action.get("type")

    if kind == "open_app":
        subprocess.run(["open", "-a", action["name"]], check=True)
        return f"open app {action['name']}"
    if kind == "open_url":
        subprocess.run(["open", action["url"]], check=True)
        return f"open url {action['url']}"

    if kind in ("click", "double_click", "right_click", "scroll"):
        x_pt, y_pt = image_to_points(action.get("x", 0), action.get("y", 0),
                                     img_w, img_h, screen_w_pt, screen_h_pt)
        if kind == "click":
            pyautogui.click(x_pt, y_pt)
            return f"click ({x_pt},{y_pt})"
        if kind == "double_click":
            pyautogui.doubleClick(x_pt, y_pt)
            return f"double click ({x_pt},{y_pt})"
        if kind == "right_click":
            pyautogui.rightClick(x_pt, y_pt)
            return f"right click ({x_pt},{y_pt})"
        pyautogui.moveTo(x_pt, y_pt)
        amount = int(action.get("amount", 5))
        pyautogui.scroll(-amount)  # positive amount = scroll down
        return f"scroll {amount} at ({x_pt},{y_pt})"

    if kind == "type":
        _type_via_clipboard(action["text"])
        return f"type {action['text'][:40]!r}"
    if kind == "hotkey":
        pyautogui.hotkey(*action["keys"])
        return f"hotkey {'+'.join(action['keys'])}"
    if kind == "press":
        pyautogui.press(action["key"])
        return f"press {action['key']}"
    if kind == "wait":
        secs = min(float(action.get("seconds", 1)), config.WAIT_CAP)
        time.sleep(secs)
        return f"wait {secs}s"
    if kind == "done":
        return f"done: {action.get('message', '')}"

    raise ValueError(f"unknown action type: {kind!r}")


def describe(action: dict) -> str:
    kind = action.get("type")
    if kind in ("click", "double_click", "right_click"):
        return f"{kind} at ({action.get('x')},{action.get('y')})"
    if kind == "scroll":
        return f"scroll {action.get('amount')} at ({action.get('x')},{action.get('y')})"
    if kind == "type":
        return f"type {action.get('text', '')[:60]!r}"
    if kind == "hotkey":
        return "hotkey " + "+".join(action.get("keys", []))
    if kind == "press":
        return f"press {action.get('key')}"
    if kind == "wait":
        return f"wait {action.get('seconds')}s"
    if kind == "open_app":
        return f"open app {action.get('name')}"
    if kind == "open_url":
        return f"open {action.get('url')}"
    if kind == "done":
        return "finish"
    return str(action)[:80]


_KEY_GLYPH = {"command": "⌘", "option": "⌥", "control": "⌃", "ctrl": "⌃",
              "shift": "⇧", "enter": "⏎", "return": "⏎", "escape": "⎋",
              "esc": "⎋", "tab": "⇥", "space": "Space", "delete": "⌫",
              "backspace": "⌫", "up": "↑", "down": "↓", "left": "←", "right": "→"}


def _key(k: str) -> str:
    k = str(k)
    return _KEY_GLYPH.get(k.lower(), k.upper() if len(k) == 1 else k)


def friendly(act: dict) -> str:
    """Human phrasing for the UI — no raw coordinates."""
    kind = act.get("type")
    if kind == "open_app":
        return f"Opening {act.get('name')}"
    if kind == "open_url":
        return f"Opening {act.get('url', '')[:50]}"
    if kind == "click":
        return "Clicking…"
    if kind == "double_click":
        return "Double-clicking…"
    if kind == "right_click":
        return "Right-clicking…"
    if kind == "type":
        return f"Typing “{act.get('text', '')[:30]}”"
    if kind == "hotkey":
        return "Pressing " + "".join(_key(k) for k in act.get("keys", []))
    if kind == "press":
        return f"Pressing {_key(act.get('key', '?'))}"
    if kind == "scroll":
        return "Scrolling"
    if kind == "wait":
        return "Waiting"
    if kind == "done":
        return "Finishing"
    return str(act)[:60]
