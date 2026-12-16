from pathlib import Path
import sys
from unittest import mock

import pytest

sys.path.insert(0, ".")
from localdive import actions, config
from localdive.intents import fast_path
from localdive.model import _extract_json
from localdive.screen import image_to_points, model_image_size


# ---- model image sizing ----

def test_model_image_size_1512x982():
    w, h = model_image_size(1512, 982)
    assert w % 28 == 0 and h % 28 == 0
    assert w * h <= 1_000_000
    assert abs(w / h - 1512 / 982) < 0.1

def test_model_image_size_small_screen():
    w, h = model_image_size(112, 56)
    assert w % 28 == 0 and h % 28 == 0

def test_multiple_28_and_max_pixels():
    for sw, sh in [(1512, 982), (1440, 900), (1280, 800), (1920, 1080)]:
        w, h = model_image_size(sw, sh)
        assert w % 28 == 0 and h % 28 == 0
        assert w * h <= config.MAX_IMAGE_PIXELS


# ---- coordinate mapping ----

def test_image_to_points_center():
    w, h = model_image_size(1512, 982)
    x, y = image_to_points(w / 2, h / 2, w, h, 1512, 982)
    assert x == 756 and y == 491

def test_image_to_points_corners_and_clamp():
    assert image_to_points(0, 0, 1000, 500, 1512, 982) == (0, 0)
    assert image_to_points(99999, 99999, 1000, 500, 1512, 982) == (1511, 981)


# ---- json parsing ----

def test_extract_json_clean():
    assert _extract_json('{"thought": "x", "actions": []}') == {"thought": "x", "actions": []}

def test_extract_json_fenced():
    t = 'Sure! ```json\n{"thought": "y", "actions": [{"type": "done"}]}\n```'
    assert _extract_json(t)["thought"] == "y"

def test_extract_json_wrapped_text():
    t = 'Here you go {"thought": "z", "actions": []} end'
    assert _extract_json(t)["thought"] == "z"

def test_extract_json_garbage():
    assert _extract_json("not json at all") is None


# ---- fast path ----

APPS = [Path(p) for p in ["/Applications/Google Chrome.app", "/Applications/Safari.app",
                          "/System/Applications/Notes.app", "/Applications/Visual Studio Code.app"]]

@pytest.fixture
def fake_apps(monkeypatch):
    from localdive import intents
    monkeypatch.setattr(intents, "installed_apps", lambda: iter(APPS))
    calls = []
    monkeypatch.setattr(intents, "_open", lambda *a: calls.append(a) or True)
    return calls

def test_resolve_app_fuzzy(fake_apps):
    from localdive.intents import resolve_app
    assert resolve_app("chrome") == "/Applications/Google Chrome.app"
    assert resolve_app("Safari") == "/Applications/Safari.app"
    assert resolve_app("vscode") is None
    assert resolve_app("visual studio code") == "/Applications/Visual Studio Code.app"
    assert resolve_app("photoshop") is None

def test_fast_path_open_app(fake_apps):
    r = fast_path("Open Chrome.")
    assert r.msg == "Opened Google Chrome." and r.app.endswith("Google Chrome.app")
    assert fake_apps == [("-a", "/Applications/Google Chrome.app")]

def test_fast_path_open_and_search(fake_apps):
    r = fast_path("open Safari and search for weather in Delhi")
    assert r.msg == "Searched weather in delhi in Safari." and r.app.endswith("Safari.app")
    assert fake_apps[0][2].endswith("q=weather+in+delhi")
    assert fast_path("Open Safari. Search for weather in Delhi.").msg == "Searched weather in delhi in Safari."
    assert fast_path("open chrome, and google cats").msg == "Searched cats in Google Chrome."
    assert (fast_path("Open Google Chrome and tell me the weather of Hyderabad.").msg
            == "Searched weather of hyderabad in Google Chrome.")
    assert (fast_path("Open Google Chrome and open a new tab and search the weather of Hyderabad.").msg
            == "Searched weather of hyderabad in Google Chrome.")

def test_fast_path_search_and_url(fake_apps):
    r = fast_path("search for cheap flights")
    assert r.msg == "Searched for cheap flights." and r.url
    r = fast_path("go to youtube.com")
    assert r.msg == "Opened https://youtube.com." and r.url

def test_fast_path_falls_back_to_model(fake_apps):
    assert fast_path("open photoshop") is None
    assert fast_path("click the red button") is None
    assert fast_path("open notes and write a shopping list") is None
    assert fast_path("please open Safari") is None
    assert fake_apps == []


# ---- action dispatch ----

@pytest.fixture
def geom():
    return dict(img_w=980, img_h=644, screen_w_pt=1512, screen_h_pt=982)

def test_click_maps_coordinates(geom):
    with mock.patch.object(actions.pyautogui, "click") as click:
        actions.execute({"type": "click", "x": 490, "y": 322}, **geom)
        click.assert_called_once_with(756, 491)

def test_click_clamped(geom):
    with mock.patch.object(actions.pyautogui, "click") as click:
        actions.execute({"type": "click", "x": 99999, "y": -5}, **geom)
        x, y = click.call_args[0]
        assert x == 1511 and y == 0

def test_type_uses_clipboard(geom):
    with mock.patch.object(actions, "_pbpaste", return_value="old"), \
         mock.patch.object(actions, "_pbcopy") as copy, \
         mock.patch.object(actions.pyautogui, "hotkey") as hk:
        actions.execute({"type": "type", "text": "héllo"}, **geom)
        copy.assert_any_call("héllo")
        hk.assert_called_once_with("command", "v")
        assert copy.call_args_list[-1][0][0] == "old"  # clipboard restored

def test_wait_capped(geom):
    with mock.patch.object(actions.time, "sleep") as slp:
        actions.execute({"type": "wait", "seconds": 99}, **geom)
        slp.assert_called_once_with(config.WAIT_CAP)

def test_open_url(geom):
    with mock.patch("subprocess.run") as run:
        actions.execute({"type": "open_url", "url": "https://x.com"}, **geom)
        assert run.call_args[0][0] == ["open", "https://x.com"]

def test_unknown_action_raises(geom):
    with pytest.raises(ValueError):
        actions.execute({"type": "explode"}, **geom)

def test_scroll_positive_is_down(geom):
    with mock.patch.object(actions.pyautogui, "scroll") as scr, \
         mock.patch.object(actions.pyautogui, "moveTo"):
        actions.execute({"type": "scroll", "x": 10, "y": 10, "amount": 5}, **geom)
        scr.assert_called_once_with(-5)


# ---- config selection ----

def test_select_defaults_high_ram():
    from localdive.config import select_defaults
    d = select_defaults(18 * 1024**3, {})
    assert d["MODEL"] == "qwen2.5vl:7b"
    assert d["WHISPER_REPO"] == "mlx-community/whisper-small-mlx"
    assert d["NUM_CTX"] == 8192
    assert d["LOW_RAM"] is False

def test_select_defaults_low_ram():
    from localdive.config import select_defaults
    d = select_defaults(8 * 1024**3, {})
    assert d["MODEL"] == "qwen2.5vl:3b"
    assert d["WHISPER_REPO"] == "mlx-community/whisper-base-mlx"
    assert d["NUM_CTX"] == 4096
    assert d["LOW_RAM"] is True

def test_select_defaults_env_override():
    from localdive.config import select_defaults
    d = select_defaults(8 * 1024**3, {"LOCALDIVE_MODEL": "qwen2.5vl:7b",
                                      "LOCALDIVE_WHISPER": "x/y"})
    assert d["MODEL"] == "qwen2.5vl:7b"
    assert d["WHISPER_REPO"] == "x/y"

def test_ram_fallback(monkeypatch):
    import subprocess as sp
    from localdive import config
    monkeypatch.setattr(sp, "run",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("no sysctl")))
    assert config.total_ram_bytes() == 16 * 1024**3


def test_normalize_actions_packed_xy():
    from localdive.model import _normalize_actions
    r = {"actions": [{"type": "click", "x": [1056, 117]}, "click", {"type": "wait"}]}
    _normalize_actions(r)
    assert r["actions"][0]["x"] == 1056 and r["actions"][0]["y"] == 117
    assert "x" not in r["actions"][2]

def test_normalize_actions_leaves_good_ones():
    from localdive.model import _normalize_actions
    r = {"actions": [{"type": "click", "x": 5, "y": 6}]}
    _normalize_actions(r)
    assert r["actions"][0] == {"type": "click", "x": 5, "y": 6}


# ---- UIState reducer ----

from localdive.ui import state as st


def test_state_warming_to_idle():
    s = st.UIState()
    assert s.mode == st.WARMING
    s.apply("speech_ready", None)
    assert s.mode == st.IDLE and "LocalDive" in s.text


def test_state_task_flow():
    s = st.UIState()
    s.apply("speech_ready", None)
    s.apply("task_started", "do a thing")
    assert s.task_running and s.mode == st.THINKING and s.text == "do a thing"
    s.apply("plan", ["Open Safari", "Type: hi"])
    assert s.mode == st.PLANNING and s.step_n == 2
    s.apply("plan_step", {"i": 2, "n": 2, "step": "Type: hi"})
    assert s.step_i == 2 and "Step 2/2" in s.text
    s.apply("step", {"thought": "typing now", "action": "Typing “hi”"})
    assert s.caption == "Typing “hi”" and "Step 2/2" in s.text
    s.apply("done", "All set.")
    assert s.mode == st.DONE and not s.task_running


def test_state_confirm_flow():
    s = st.UIState()
    s.apply("task_started", "send mail")
    s.apply("confirm_show", "click Send")
    assert s.mode == st.CONFIRMING and s.text == "Allow: click Send?"
    s.apply("confirm_hide", None)
    assert s.mode == st.ACTING and s.confirm_desc is None


def test_state_error():
    s = st.UIState()
    s.apply("task_started", "x")
    s.apply("error", "boom")
    assert s.mode == st.ERROR and not s.task_running


# ---- agent abort guards ----

import queue as _queue
import localdive.agent as agent_mod


class _FakeBackend:
    def __init__(self, replies, plan=None):
        self.replies = list(replies)
        self._plan = plan
    def plan(self, task):
        return self._plan if self._plan is not None else [task]
    def decide(self, *a, **k):
        return self.replies.pop(0) if self.replies else {"thought": "", "actions": []}


def _make_agent(monkeypatch, backend):
    monkeypatch.setattr(agent_mod, "capture_screen", lambda w, h: b"png")
    monkeypatch.setattr(agent_mod, "screen_size_points", lambda: (1512, 982))
    monkeypatch.setattr(agent_mod, "speak", lambda t: None)
    monkeypatch.setattr(agent_mod.config, "SETTLE_SECONDS", 0)
    monkeypatch.setattr(agent_mod.config, "MARKER_DELAY", 0)
    monkeypatch.setattr(agent_mod, "fast_path", lambda t, browser=None: None)
    monkeypatch.setattr(agent_mod, "wait_frontmost", lambda n, timeout=4.0: True)
    monkeypatch.setattr(agent_mod.config, "OPEN_URL_SETTLE", 0)
    monkeypatch.setattr(agent_mod.actions, "execute",
                        lambda a, *g: "click (1,1)")
    q = _queue.Queue()
    ag = agent_mod.Agent("test task", backend, q, lambda d: True)
    return ag, q


def _drain(q):
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except _queue.Empty:
            return out


def test_repeat_action_aborts(monkeypatch):
    reply = {"thought": "same", "actions": [{"type": "click", "x": 1, "y": 1}]}
    ag, q = _make_agent(monkeypatch, _FakeBackend([dict(reply) for _ in range(10)]))
    ag.run()
    dones = [p for k, p in _drain(q) if k == "done"]
    assert any("stuck repeating" in d for d in dones), dones

def test_two_consecutive_errors_abort(monkeypatch):
    backend = _FakeBackend([{"error": "timeout"}, {"error": "timeout"}])
    ag, q = _make_agent(monkeypatch, backend)
    ag.run()
    dones = [p for k, p in _drain(q) if k == "done"]
    assert any("not responding" in d for d in dones), dones


# ---- low-ram image budget ----

def test_low_ram_image_pixels():
    from localdive.config import select_defaults
    assert select_defaults(8 * 1024**3, {})["MAX_IMAGE_PIXELS"] == 850_000
    assert select_defaults(18 * 1024**3, {})["MAX_IMAGE_PIXELS"] == 1_000_000

def test_low_ram_image_sizes():
    for sw, sh in [(1440, 900), (1512, 982)]:
        w, h = model_image_size(sw, sh, max_pixels=850_000)
        assert w % 28 == 0 and h % 28 == 0
        assert w * h <= 850_000
        assert abs(w / h - sw / sh) < 0.12


def test_recorder_never_stops_stream(monkeypatch):
    import numpy as np
    from localdive import voice

    class FakeStream:
        def __init__(self, **kw):
            self.cb = kw["callback"]
            self.started = 0
        def start(self):
            self.started += 1
        def stop(self):
            raise AssertionError("stream.stop must not be called")
        def close(self):
            raise AssertionError("stream.close must not be called")

    monkeypatch.setattr(voice.sd, "InputStream", FakeStream)
    r = voice.Recorder()
    r._callback(np.ones((10, 1), np.float32), 10, None, None)  # before start: ignored
    r.start()
    r._callback(np.ones((160, 1), np.float32), 160, None, None)
    a = r.stop()
    assert a.shape == (160,) and not r.recording
    r._callback(np.ones((10, 1), np.float32), 10, None, None)  # after stop: ignored
    r.start()
    assert r._stream.started == 1 and r.stop().size == 0


# ---- planner flow ----

def test_plan_fast_path_step(monkeypatch):
    backend = _FakeBackend([], plan=["Open Safari"])
    ag, q = _make_agent(monkeypatch, backend)
    from localdive.intents import Result
    monkeypatch.setattr(agent_mod, "fast_path",
                        lambda t, browser=None: Result("Opened Safari.", app="/Applications/Safari.app") if t == "Open Safari" else None)
    ag.run()
    evts = _drain(q)
    assert any(k == "plan" for k, _ in evts)
    dones = [p for k, p in evts if k == "done"]
    assert dones == ["Opened Safari."]

def test_plan_type_step(monkeypatch):
    backend = _FakeBackend([], plan=["Type: hello world"])
    ag, q = _make_agent(monkeypatch, backend)
    executed = []
    monkeypatch.setattr(agent_mod.actions, "execute",
                        lambda a, *g: executed.append(a) or "typed")
    ag.run()
    assert executed == [{"type": "type", "text": "hello world"}]

def test_plan_press_step(monkeypatch):
    backend = _FakeBackend([], plan=["Press cmd+n"])
    ag, q = _make_agent(monkeypatch, backend)
    executed = []
    monkeypatch.setattr(agent_mod.actions, "execute",
                        lambda a, *g: executed.append(a) or "hotkey")
    ag.run()
    assert executed == [{"type": "hotkey", "keys": ["command", "n"]}]

def test_step_done_does_not_end_task(monkeypatch):
    done_reply = {"thought": "", "actions": [{"type": "done", "message": "a done"}]}
    backend = _FakeBackend([done_reply], plan=["Click a thing", "Type: hi"])
    ag, q = _make_agent(monkeypatch, backend)
    executed = []
    monkeypatch.setattr(agent_mod.actions, "execute",
                        lambda a, *g: executed.append(a) or "typed")
    ag.run()
    # step 1 vision done -> step 2 literal type still ran
    assert executed == [{"type": "type", "text": "hi"}]
    dones = [p for k, p in _drain(q) if k == "done"]
    assert dones  # task finishes once, after the last step

def test_planner_failure_falls_back(monkeypatch):
    reply = {"thought": "", "actions": [{"type": "done", "message": "ok"}]}
    backend = _FakeBackend([reply], plan=[])
    ag, q = _make_agent(monkeypatch, backend)
    ag.run()
    dones = [p for k, p in _drain(q) if k == "done"]
    assert dones == ["ok"]

def test_literal_intent_variants():
    from localdive.intents import literal_intent
    assert literal_intent("Type: Hello, world") == {"type": "type", "text": "Hello, world"}
    assert literal_intent("type hello") == {"type": "type", "text": "hello"}
    assert literal_intent("Press enter") == {"type": "press", "key": "enter"}
    assert literal_intent("Press escape") == {"type": "press", "key": "escape"}
    assert literal_intent("Press opt+cmd+space") == {
        "type": "hotkey", "keys": ["option", "command", "space"]}
    assert literal_intent("Click the button") is None


def test_fast_path_uses_tracked_browser(fake_apps):
    r = fast_path("search for weather", browser="Google Chrome")
    assert r and r.msg.endswith("in Google Chrome.")
    assert fake_apps[-1][0] == "-a" and "Google Chrome" in fake_apps[-1][1]
    # URL fast paths too
    fake_apps.clear()
    r = fast_path("go to example.com", browser="Safari")
    assert fake_apps[-1] == ("-a", "/Applications/Safari.app", "https://example.com")

def test_fast_path_no_browser_falls_back_to_default(fake_apps):
    r = fast_path("search for weather")
    assert r and fake_apps[-1][0] != "-a"  # bare `open <url>`

def test_friendly():
    from localdive.actions import friendly
    assert friendly({"type": "click", "x": 1, "y": 2}) == "Clicking…"
    assert friendly({"type": "type", "text": "hi"}) == "Typing “hi”"
    assert friendly({"type": "hotkey", "keys": ["command", "n"]}) == "Pressing ⌘N"
    assert friendly({"type": "press", "key": "enter"}) == "Pressing ⏎"
    assert friendly({"type": "open_app", "name": "Notes"}) == "Opening Notes"
    assert friendly({"type": "scroll", "x": 0, "y": 0, "amount": 3}) == "Scrolling"

def test_agent_waits_for_opened_app(monkeypatch):
    """Vision open_app triggers wait_frontmost before the next step."""
    from localdive.intents import Result
    backend = _FakeBackend([
        {"thought": "", "actions": [{"type": "open_app", "name": "Notes"}]},
        {"thought": "", "actions": [{"type": "done", "message": "ok"}]},
    ], plan=["Open Notes"])
    ag, q = _make_agent(monkeypatch, backend)
    waited = []
    monkeypatch.setattr(agent_mod, "wait_frontmost",
                        lambda n, timeout=4.0: waited.append(n) or True)
    ag.run()
    assert waited == ["Notes"]
