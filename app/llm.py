"""One small client for the models the harness uses (decision T5), with our own free-tier keys.

In Week 2 Sim Hours sends no model_gateway, so the harness calls models with its own keys.
Both providers speak the OpenAI chat-completions format:
  gemini  https://generativelanguage.googleapis.com/v1beta/openai/   key: GEMINI_API_KEY (or GOOGLE_API_KEY)
  groq    https://api.groq.com/openai/v1                             key: GROQ_API_KEY
Free tiers have low per-minute limits, so a 429 or 503 waits and retries (up to ~2 minutes).
Every call returns its token counts so the ledger can record them (Final 3: routing and cost).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any

import httpx

PROVIDERS = {
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
    "groq": ("https://api.groq.com/openai/v1", ("GROQ_API_KEY",)),
    # Final 2 (sandbox): Sim Hours' metered model service. Its address is only known at run time, so it is
    # read from SIMHOURS_MODEL_OPENAI_BASE_URL when a call is made. Used only by roles set to "simhours:<model>".
    "simhours": ("", ("SIMHOURS_MODEL_API_KEY",)),
}


def _base_url(provider: str) -> str:
    if provider == "simhours":
        base = os.environ.get("SIMHOURS_MODEL_OPENAI_BASE_URL", "").rstrip("/")
        if not base:
            raise LLMError("simhours model service: SIMHOURS_MODEL_OPENAI_BASE_URL is not set")
        return base
    return PROVIDERS[provider][0]

# Which model does which job (decision T5, 15 Dec). Overridable by environment variable.
ROLES = {
    # 16 Dec: Gemini 3.8 Flash took 155 s for one word and the practice shift did not wait, so the
    # build path uses the fast model; 3.8 Flash stays available by setting VDH_MODEL_MOLD.
    "discovery": os.environ.get("VDH_MODEL_DISCOVERY", "gemini:gemini-3.5-flash-lite"),
    "mold": os.environ.get("VDH_MODEL_MOLD", "gemini:gemini-3.5-flash-lite"),
    "builder": os.environ.get("VDH_MODEL_BUILDER", "gemini:gemini-3.5-flash-lite"),
    "builder_fallback": os.environ.get("VDH_MODEL_BUILDER_FALLBACK", "gemini:gemini-3.1-flash-lite"),
    "examiner": os.environ.get("VDH_MODEL_EXAMINER", "groq:openai/gpt-oss-120b"),
    "app": os.environ.get("VDH_MODEL_APP", "gemini:gemini-3.1-flash-lite"),
}

# When a model's free quota is used up (or it keeps failing), the role falls back once to another model
# with its own quota. Recorded in the ledger through Reply.model.
FALLBACKS = {
    "discovery": "builder_fallback", "mold": "builder_fallback", "builder": "builder_fallback",
    "examiner": "builder_fallback", "app": os.environ.get("VDH_MODEL_APP_FALLBACK", "gemini:gemma-4-31b-it"),
}


class LLMError(Exception):
    pass


@dataclass
class Reply:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    seconds: float


def _key(provider: str) -> str:
    for name in PROVIDERS[provider][1]:
        if os.environ.get(name):
            return os.environ[name]
    raise LLMError(f"no API key for {provider}: set {PROVIDERS[provider][1][0]} in .env")


async def chat(role_or_model: str, messages: list[dict[str, str]], *, temperature: float = 0.0,
               max_tokens: int = 4096, json_mode: bool = False, timeout_s: float = 90.0,
               max_wait_s: float = 60.0) -> Reply:
    """role_or_model is a role name from ROLES (e.g. "mold") or "provider:model". Falls back once (FALLBACKS)."""
    try:
        return await _chat(role_or_model, messages, temperature=temperature, max_tokens=max_tokens,
                           json_mode=json_mode, timeout_s=timeout_s, max_wait_s=max_wait_s)
    except LLMError:
        fb = FALLBACKS.get(role_or_model)
        if not fb:
            raise
        return await _chat(fb, messages, temperature=temperature, max_tokens=max_tokens,
                           json_mode=json_mode, timeout_s=timeout_s, max_wait_s=max_wait_s)


async def _chat(role_or_model: str, messages: list[dict[str, str]], *, temperature: float,
                max_tokens: int, json_mode: bool, timeout_s: float, max_wait_s: float) -> Reply:
    spec = ROLES.get(role_or_model, role_or_model)
    if os.environ.get("VDH_FAKE_LLM") == "1":
        return _fake(messages, spec)
    provider, _, model = spec.partition(":")
    if provider not in PROVIDERS:
        raise LLMError(f"unknown provider in {spec!r}")
    url = _base_url(provider) + "/chat/completions"
    body: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature,
                            "max_tokens": max_tokens}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {_key(provider)}", "Content-Type": "application/json"}
    t0 = time.monotonic()
    wait = 5.0
    async with httpx.AsyncClient(timeout=timeout_s) as http:
        while True:
            try:
                r = await http.post(url, json=body, headers=headers)
            except httpx.HTTPError as e:
                r = None
                err = f"{type(e).__name__}: {e}"
            if r is not None and r.status_code == 200:
                data = r.json()
                text = data["choices"][0]["message"].get("content") or ""
                usage = data.get("usage") or {}
                return Reply(text=text, model=spec, input_tokens=int(usage.get("prompt_tokens", 0)),
                             output_tokens=int(usage.get("completion_tokens", 0)),
                             seconds=round(time.monotonic() - t0, 3))
            if r is not None:
                err = f"HTTP {r.status_code}: {r.text[:300]}"
                if r.status_code not in (429, 500, 502, 503, 504):
                    raise LLMError(f"{spec}: {err}")
                if r.status_code == 429 and any(w in r.text.lower() for w in ("per day", "perday", "daily")):
                    raise LLMError(f"{spec}: daily quota used up: {err}")
            if time.monotonic() - t0 + wait > max_wait_s:
                raise LLMError(f"{spec}: gave up after retries: {err}")
            await asyncio.sleep(wait)
            wait = min(wait * 2, 30.0)


def parse_json(text: str) -> Any:
    """Models sometimes wrap JSON in ```json fences or add a sentence; take the first JSON object or list."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        start, end = text.find(open_c), text.rfind(close_c)
        if start != -1 and end > start:
            try:
                return json.loads(text[start:end + 1])
            except ValueError:
                continue
    raise LLMError("model answer is not JSON")


# ---------------------------------------------------------------------- test double (VDH_FAKE_LLM=1)
_FAKE_MOLD = {"client": "Halden Trail", "goal": "returns desk", "amounts_in": "cents",
              "approval": {"limit_cents": 25000, "limit_inclusive": False, "channel": "refund-approvals",
                           "source": "brief"},
              "rules": [{"id": "R1", "when": "within 30 days", "then": "refund", "source": "brief"}]}
_FAKE = [
    ("interviewing a client's staff", {"questions": []}),
    ("Turn this discovery into a MOLD", _FAKE_MOLD),
    ("change order for software", {**_FAKE_MOLD, "changes": ["approval limit 15000"],
                                   "approval": {**_FAKE_MOLD["approval"], "limit_cents": 15000}}),
    ("You design small, pure Python", {"contracts": [{"name": "add_cents", "signature": "def add_cents(a: int, b: int) -> int",
                                                      "doc": "a plus b", "rule_ids": ["R1"],
                                                      "examples": [{"args": {"a": 1, "b": 2}, "expected": 3}]}]}),
    ("You are the examiner", "def test_zero():\n    assert _f()(a=0, b=0) == 0\n"),
    ("Write ONE pure Python function", "@helper(\"a plus b\")\ndef add_cents(a: int, b: int) -> int:\n    return a + b\n"),
    ("decision engine", {"rule_ids": ["R1"], "decision": "test plan", "actions": [], "reply": "", "status": "solved"}),
]


def _fake(messages: list[dict[str, str]], spec: str) -> Reply:
    text = messages[-1]["content"]
    for marker, out in _FAKE:
        if marker in text:
            return Reply(out if isinstance(out, str) else json.dumps(out), "fake:" + spec, 10, 10, 0.0)
    return Reply("{}", "fake:" + spec, 1, 1, 0.0)
