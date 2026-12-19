"""Client for the Sim Hours world, used by the app with the app token (copied from the harness).

The world is itself an MCP server at world.mcp_url. We speak to it with plain
JSON-RPC over HTTP, the same way Sim Hours speaks to our front door:
  1. initialize (once per client),
  2. tools/call for each tool, e.g. view, ask_person, payments_refund.

Which token goes with which call (from the brief):
  factory token: view, ask_person, practice services, mark_build_complete, report_change_live
  app token:     the live services the deployed app uses
How the token is carried is not stated in the brief. We send it as a bearer
header, and also as a `token` argument when the world's tool schema has one.
Check this against the real world as soon as Sim Hours turns harness runs on.
"""

from __future__ import annotations

import itertools
import json
from typing import Any

import asyncio

import httpx

PROTOCOL_VERSION = "2025-06-18"


class WorldError(Exception):
    pass


class WorldClient:
    def __init__(self, mcp_url: str, token: str, timeout_s: float = 30.0):
        self.mcp_url = mcp_url
        self.token = token
        self._ids = itertools.count(1)
        self._http = httpx.AsyncClient(timeout=timeout_s)
        self._initialized = False
        self._session_id: str | None = None
        self._token_arg: dict[str, str] = {}  # tool name -> argument name that carries the token

    async def close(self) -> None:
        await self._http.aclose()

    async def _rpc(self, method: str, params: dict[str, Any]) -> Any:
        body = {"jsonrpc": "2.0", "id": next(self._ids), "method": method, "params": params}
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Mcp-Protocol-Version": PROTOCOL_VERSION,
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        # A connection that never opened sent nothing, so trying again is always safe (practice run 4,
        # 16 Dec: one "ConnectError: All connection attempts failed" stopped a whole order in discovery).
        for attempt in range(4):
            try:
                r = await self._http.post(self.mcp_url, json=body, headers=headers)
                break
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
                if attempt == 3:
                    raise
                await asyncio.sleep(1.5 * (attempt + 1))
            except (httpx.ReadTimeout, httpx.RemoteProtocolError) as e:
                # Raised as a WorldError naming the timeout, so the engine retries it with growing waits like a 503
                # (Larkspur run 01a28e8a, 19 Dec: 116 of 122 tickets failed on their first ReadTimeout, never retried;
                # Sim Hours advice the same day: retry slow world calls with growing waits). Writes carry our
                # idempotency key, so a retried write is done once.
                raise WorldError(f"{method}: timeout: {type(e).__name__}") from e
        if r.status_code >= 400:
            raise WorldError(f"{method}: HTTP {r.status_code}: {r.text[:300]}")
        if sid := r.headers.get("mcp-session-id"):
            self._session_id = sid
        msg = _parse_response(r)
        if "error" in msg:
            raise WorldError(f"{method}: {msg['error']}")
        return msg.get("result")

    async def _ensure_init(self) -> None:
        if self._initialized:
            return
        await self._rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                       "clientInfo": {"name": "verified-delivery-harness", "version": "0.1.0"}})
        try:
            listed = await self._rpc("tools/list", {})
            for tool in (listed or {}).get("tools", []):
                props = (tool.get("inputSchema") or {}).get("properties") or {}
                for name in ("token", "factory_token", "app_token"):
                    if name in props:
                        self._token_arg[tool["name"]] = name
        except WorldError:
            pass
        self._initialized = True

    async def call(self, tool: str, args: dict[str, Any] | None = None) -> Any:
        """Call one world tool and return its result (structured content if present, else parsed text)."""
        await self._ensure_init()
        args = dict(args or {})
        if tool in self._token_arg:
            args.setdefault(self._token_arg[tool], self.token)
        result = await self._rpc("tools/call", {"name": tool, "arguments": args})
        if result is None:
            return None
        if result.get("isError"):
            raise WorldError(f"{tool}: {_text(result)[:500]}")
        if "structuredContent" in result and result["structuredContent"] is not None:
            return result["structuredContent"]
        text = _text(result)
        try:
            return json.loads(text)
        except ValueError:
            return text


def _text(result: dict[str, Any]) -> str:
    return "".join(c.get("text", "") for c in result.get("content", []) if c.get("type") == "text")


def _parse_response(r: httpx.Response) -> dict[str, Any]:
    """The world may answer with JSON or with a short SSE stream; accept both."""
    ctype = r.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        last: dict[str, Any] = {}
        for line in r.text.splitlines():
            if line.startswith("data:"):
                try:
                    obj = json.loads(line[5:].strip())
                except ValueError:
                    continue
                if "result" in obj or "error" in obj:
                    last = obj
        return last
    return r.json()
