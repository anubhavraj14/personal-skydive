"""Pluggable model backend. Currently: Ollama + Qwen2.5-VL."""

import json
import re
from typing import List, Optional

import ollama

from . import config
from .prompts import (PLAN_SCHEMA, PLANNER_SYSTEM, PLANNER_USER,
                      SYSTEM_PROMPT, USER_PROMPT)

ACTION_TYPES = ["open_app", "open_url", "click", "double_click", "right_click",
                "type", "hotkey", "press", "scroll", "wait", "done"]

# Grammar-constrained output: Ollama only lets the model emit JSON matching this,
# so small models can't produce malformed actions like ["open_app", "name"].
REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "thought": {"type": "string"},
        "actions": {"type": "array", "minItems": 1, "maxItems": 3, "items": {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": ACTION_TYPES},
                "x": {"type": "integer"}, "y": {"type": "integer"},
                "name": {"type": "string"}, "url": {"type": "string"},
                "text": {"type": "string"}, "key": {"type": "string"},
                "keys": {"type": "array", "items": {"type": "string"}},
                "amount": {"type": "integer"}, "seconds": {"type": "number"},
                "message": {"type": "string"}, "risky": {"type": "boolean"},
            },
            "required": ["type"],
        }},
    },
    "required": ["thought", "actions"],
}


def _extract_json(text: str) -> Optional[dict]:
    """Best-effort JSON object extraction from model output."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # Strip markdown fences.
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    candidate = m.group(1) if m else None
    if candidate is None:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        candidate = m.group(0) if m else None
    if candidate:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            return None
    return None


def _normalize_actions(reply: dict) -> None:
    """Repair common model schema quirks in place (e.g. {"x": [x, y]})."""
    for act in reply.get("actions") or []:
        if not isinstance(act, dict):
            continue
        x, y = act.get("x"), act.get("y")
        if y is None and isinstance(x, (list, tuple)) and len(x) == 2:
            act["x"], act["y"] = x[0], x[1]


class OllamaBackend:
    def __init__(self, model: str = config.MODEL, timeout: int = 90):
        self.model = model
        self.client = ollama.Client(timeout=timeout)

    def decide(self, task: str, history: List[str], image_png: bytes,
               img_w: int, img_h: int,
               step: str = "", step_i: int = 1, step_n: int = 1) -> dict:
        """Return {"thought": str, "actions": [..]} or {"error": str}."""
        user = USER_PROMPT.format(task=task, step=step or task,
                                  i=step_i, n=step_n,
                                  history="\n".join(history) or "(none)")
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT.format(w=img_w, h=img_h)},
            {"role": "user", "content": user, "images": [image_png]},
        ]
        try:
            resp = self._chat(messages)
        except Exception as exc:
            return {"error": f"model call failed: {exc}"}
        parsed = _extract_json(resp)
        if parsed is not None:
            _normalize_actions(parsed)
            return parsed
        # One retry asking for clean JSON.
        messages.append({"role": "assistant", "content": resp})
        messages.append({"role": "user", "content": "Reply with valid JSON only."})
        try:
            resp2 = self._chat(messages)
        except Exception as exc:
            return {"error": f"model call failed: {exc}"}
        parsed = _extract_json(resp2)
        if parsed is not None:
            _normalize_actions(parsed)
            return parsed
        return {"error": f"could not parse model output: {resp2[:300]!r}"}

    def _chat(self, messages) -> str:
        r = self.client.chat(
            model=self.model,
            messages=messages,
            format=REPLY_SCHEMA,
            keep_alive=config.KEEP_ALIVE,
            options={"temperature": config.TEMPERATURE, "num_ctx": config.NUM_CTX},
        )
        return r.message.content

    def plan(self, task: str) -> List[str]:
        """Break a task into 1-6 simple steps (text-only call). [] on failure."""
        try:
            r = self.client.chat(
                model=self.model,
                messages=[
                    {"role": "system", "content": PLANNER_SYSTEM},
                    {"role": "user", "content": PLANNER_USER.format(task=task)},
                ],
                format=PLAN_SCHEMA,
                keep_alive=config.KEEP_ALIVE,
                options={"temperature": config.TEMPERATURE,
                         "num_ctx": config.NUM_CTX},
            )
            parsed = _extract_json(r.message.content) or {}
            steps = parsed.get("steps") or []
            return [s for s in steps if isinstance(s, str) and s.strip()][:6]
        except Exception:
            return []

    def warmup(self) -> None:
        self.client.chat(
            model=self.model,
            messages=[{"role": "user", "content": "hi"}],
            keep_alive=config.KEEP_ALIVE,
            options={"temperature": config.TEMPERATURE,
                     "num_ctx": config.NUM_CTX},
        )
