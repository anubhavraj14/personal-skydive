"""Model-free fast paths for common commands (instant, even on slow Macs)."""

import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import quote_plus

APP_DIRS = [Path("/Applications"), Path("/System/Applications"),
            Path("/System/Applications/Utilities"), Path.home() / "Applications",
            Path("/System/Library/CoreServices")]  # Finder.app lives here
BROWSERS = {"safari", "google chrome", "firefox", "arc", "brave browser", "microsoft edge"}

_OPEN = r"(?:open|launch|start)"
_SEARCH = (r"(?:(?:open |in )?a new tab and )?"
           r"(?:search(?: for)?|google|look up|find|tell me|show me|check|what is|what's)(?: the)?")
RE_OPEN_AND_SEARCH = re.compile(rf"^{_OPEN} (.+?) and {_SEARCH} (.+)$")
RE_SEARCH = re.compile(rf"^{_SEARCH} (.+)$")
RE_URL = re.compile(rf"^(?:{_OPEN}|go to|visit) ((?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?)$")
RE_OPEN = re.compile(rf"^{_OPEN} (?:the )?(.+?)(?: app)?$")


def normalize(task: str) -> str:
    t = task.strip().lower().rstrip(".!?")
    t = re.sub(r"[.,;!?]\s+(?:and\s+)?", " and ", t)  # "Open Safari. Search..." -> "... and search..."
    return re.sub(r"\s+", " ", t).strip()


def installed_apps():
    for d in APP_DIRS:
        if d.is_dir():
            yield from d.glob("*.app")


def resolve_app(query: str) -> Optional[str]:
    """Best installed .app for a spoken name: exact > prefix > word match."""
    q = query.lower().strip()
    apps = list(installed_apps())
    for rank in (lambda n: n == q, lambda n: n.startswith(q),
                 lambda n: q in n.split() or n.replace(" ", "") == q.replace(" ", "")):
        hits = sorted((a for a in apps if rank(a.stem.lower())), key=lambda a: len(a.stem))
        if hits:
            return str(hits[0])
    return None


def _open(*args: str) -> bool:
    try:
        subprocess.run(["open", *args], check=True, capture_output=True, timeout=10)
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return False


def _search_url(q: str) -> str:
    return "https://www.google.com/search?q=" + quote_plus(q)


@dataclass
class Result:
    """What a fast path did — lets the caller wait/track what it opened."""
    msg: str
    app: Optional[str] = None   # resolved .app path it opened, if any
    url: Optional[str] = None   # URL it opened, if any


def _open_url(url: str, browser: Optional[str] = None) -> bool:
    """open <url>, preferably in a specific browser (a resolved .app path or name)."""
    if browser:
        app = browser if browser.endswith(".app") else resolve_app(browser)
        if app:
            return _open("-a", app, url)
    return _open(url)


def fast_path(task: str, browser: Optional[str] = None) -> Optional[Result]:
    """Handle the command without the model if possible.

    `browser` = name/stem of the browser the user opened earlier in this task —
    searches and URLs go there instead of the system default.
    """
    t = normalize(task)
    if " then " in t:
        return None
    m = RE_OPEN_AND_SEARCH.match(t)
    if m:
        app = resolve_app(m.group(1))
        if app and Path(app).stem.lower() in BROWSERS \
                and _open("-a", app, _search_url(m.group(2))):
            return Result(f"Searched {m.group(2)} in {Path(app).stem}.",
                          app=app)
        return None
    if " and " in t:
        return None
    m = RE_SEARCH.match(t)
    if m:
        if _open_url(_search_url(m.group(1)), browser):
            where = f" in {browser}" if browser else ""
            return Result(f"Searched for {m.group(1)}{where}.",
                          url=_search_url(m.group(1)))
        return None
    m = RE_URL.match(t)
    if m:
        url = m.group(1) if m.group(1).startswith("http") else "https://" + m.group(1)
        if _open_url(url, browser):
            return Result(f"Opened {url}.", url=url)
        return None
    m = RE_OPEN.match(t)
    if m:
        name = m.group(1)
        app = resolve_app(name)
        if app and _open("-a", app):
            return Result(f"Opened {Path(app).stem}.", app=app)
        site = WEB_APPS.get(name.replace(" ", ""))
        if site and _open_url("https://" + site, browser):
            return Result(f"Opened {site}.", url="https://" + site)
    return None


def wait_frontmost(name: str, timeout: float = 4.0) -> bool:
    """Wait until the app `name` (.app stem or localized name, case-insensitive)
    is frontmost, then settle 0.3 s. Returns False on timeout."""
    from AppKit import NSWorkspace
    target = Path(name).stem.lower()
    deadline = time.time() + timeout
    while time.time() < deadline:
        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        if front and front.localizedName() and \
                front.localizedName().lower() == target:
            time.sleep(0.3)
            return True
        time.sleep(0.1)
    return False


def is_browser(app_path_or_name: str) -> bool:
    return Path(app_path_or_name).stem.lower() in BROWSERS


# Web-only services people call "apps" — open the site if no .app exists.
WEB_APPS = {"youtube": "youtube.com", "gmail": "mail.google.com",
            "googlemaps": "maps.google.com", "maps": "maps.google.com",
            "github": "github.com", "chatgpt": "chatgpt.com",
            "netflix": "netflix.com", "spotify": "open.spotify.com",
            "whatsapp": "web.whatsapp.com", "googledocs": "docs.google.com",
            "googlesheets": "sheets.google.com"}


RE_TYPE = re.compile(r"^\s*type:?\s+(.+)$", re.IGNORECASE | re.DOTALL)
RE_PRESS = re.compile(r"^\s*press\s+(.+?)\s*$", re.IGNORECASE)

_KEY_ALIASES = {"cmd": "command", "command": "command", "opt": "option",
                "option": "option", "ctrl": "ctrl", "control": "ctrl",
                "return": "enter", "esc": "escape"}


def literal_intent(step: str) -> Optional[dict]:
    """Steps like 'Type: hello' / 'Press enter' / 'Press cmd+n' that don't need
    the vision model. Returns an action dict or None."""
    m = RE_TYPE.match(step)
    if m:
        return {"type": "type", "text": m.group(1)}
    m = RE_PRESS.match(step)
    if m:
        keys = [k.strip() for k in re.split(r"[+\-]", m.group(1)) if k.strip()]
        keys = [_KEY_ALIASES.get(k.lower(), k.lower()) for k in keys]
        if not keys:
            return None
        if len(keys) == 1:
            return {"type": "press", "key": keys[0]}
        return {"type": "hotkey", "keys": keys}
    return None
