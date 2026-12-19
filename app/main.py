"""The product app: GET /health, POST /deliver, POST /webhook (the app contract the harness's traffic channel uses).

Started by the harness with PORT, APP_VERSION, PRODUCT_ID, WORLD_MCP_URL, APP_TOKEN and APP_DATA set.
The app reads mold.json from the repo root. It never sees the factory token or any personal credential.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .engine import Engine
from .store import AppStore
from .worldc import WorldClient

ROOT = Path(__file__).resolve().parents[1]
VERSION = os.environ.get("APP_VERSION", "0.0.0")
MOLD = json.loads((ROOT / "mold.json").read_text(encoding="utf-8"))
STORE = AppStore(Path(os.environ.get("APP_DATA", str(ROOT / ".appdata"))) / "app.sqlite3")  # one file for every version:
# an approval asked for by 1.0.0 is still found by 1.1.0 after a change order switches versions.
WORLD = WorldClient(os.environ.get("WORLD_MCP_URL", ""), os.environ.get("APP_TOKEN", ""), timeout_s=60)
ENGINE = Engine(WORLD, MOLD, STORE, VERSION)


async def health(request: Request) -> JSONResponse:
    return JSONResponse({"ok": True, "version": VERSION})


async def deliver(request: Request) -> JSONResponse:
    d = await request.json()
    try:
        return JSONResponse(await ENGINE.handle(d))
    except Exception as e:  # one bad ticket must not take the app down; the harness records the answer
        return JSONResponse({"status": "rejected", "summary": f"error: {type(e).__name__}: {str(e)[:300]}"})


async def webhook(request: Request) -> JSONResponse:
    e = await request.json()
    data = e.get("data") or {}
    event_id = f"{e.get('type')}:{data.get('approval_id') or data.get('refund_id') or json.dumps(data, sort_keys=True)}"
    if STORE.seen(event_id):  # the harness dedupes too; this is the app's own second lock
        return JSONResponse({"ok": True, "duplicate": True})
    out = await ENGINE.event(e)  # if this raises, the event is not marked, so Sim Hours' retry is acted on
    STORE.first_time(event_id)
    return JSONResponse(out)


app = Starlette(routes=[Route("/health", health), Route("/deliver", deliver, methods=["POST"]),
                        Route("/webhook", webhook, methods=["POST"])])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")
