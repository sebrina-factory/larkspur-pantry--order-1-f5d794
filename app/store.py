"""The app's own small database: approvals that are waiting, approvals already granted, model calls."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


class AppStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
        self._db.execute("PRAGMA journal_mode=WAL")  # two versions run side by side during a switch
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS pending (approval_id TEXT PRIMARY KEY, seed TEXT, tool TEXT, args TEXT,
                                            delivery TEXT, at REAL);
        CREATE TABLE IF NOT EXISTS approved (k TEXT PRIMARY KEY, at REAL);
        CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, at REAL);
        CREATE TABLE IF NOT EXISTS handled (seed TEXT PRIMARY KEY, result TEXT, version TEXT, at REAL);
        CREATE TABLE IF NOT EXISTS model_calls (at REAL, model TEXT, input_tokens INT, output_tokens INT, seconds REAL);
        CREATE TABLE IF NOT EXISTS tool_calls (at REAL, tool TEXT, seconds REAL, attempts INT, outcome TEXT);
        """)

    @staticmethod
    def _k(seed: str, tool: str, args: dict[str, Any]) -> str:
        return json.dumps([seed, tool, {k: v for k, v in args.items() if k != "idempotency_key"}], sort_keys=True)

    def add_pending(self, approval_id: str, seed: str, tool: str, args: dict[str, Any], d: dict[str, Any],
                    about: dict[str, Any] | None = None) -> None:
        """Save the action that waits for approval. Without an id from the world it is saved under a key of its
        own ("noid:<ticket>|<tool>"), never under "": in Halden run 1 every request had an empty id, so the
        primary key kept only the first one and the other four were silently dropped."""
        key = approval_id or f"noid:{seed}|{tool}"
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO pending VALUES (?,?,?,?,?,?)",
                             (key, seed, tool, json.dumps(args), json.dumps({**d, "_about": about or {}}),
                              time.time()))

    def take_pending(self, approval_id: str, data: dict[str, Any] | None = None
                     ) -> tuple[str, str, dict[str, Any], dict[str, Any]] | None:
        """Remove and return the waiting action; a second approval.decided for the same id finds nothing.
        Matched by the approval id first; if no saved action has that id, by what the decision is about
        (subject, ticket, order, amount) among actions saved without an id. The decision's id is then used up,
        so a duplicate approval.decided still finds nothing."""
        data = data or {}
        with self._lock:
            if approval_id and not self.first_time(f"decided:{approval_id}"):
                return None  # this decision was already used
            r = self._db.execute("SELECT approval_id, seed, tool, args, delivery FROM pending WHERE approval_id=?",
                                 (approval_id,)).fetchone() if approval_id else None
            if r is None:
                r = self._match(data)
            if r is None:
                return None
            self._db.execute("DELETE FROM pending WHERE approval_id=?", (r[0],))
        d = json.loads(r[4])
        d.pop("_about", None)
        return r[1], r[2], json.loads(r[3]), d

    def _match(self, data: dict[str, Any]):
        rows = self._db.execute("SELECT approval_id, seed, tool, args, delivery FROM pending "
                                "WHERE approval_id LIKE 'noid:%' ORDER BY at").fetchall()
        if not rows:
            return None
        flat = json.dumps(data, sort_keys=True, default=str)

        def about(row):
            return (json.loads(row[4]) or {}).get("_about") or {}

        subject = str(data.get("subject") or data.get("summary") or "")
        for test in (
            lambda a: subject and a.get("subject") == subject,
            lambda a: a.get("ticket_id") and f'"{a["ticket_id"]}"' in flat,
            lambda a: a.get("order_id") and f'"{a["order_id"]}"' in flat,
            lambda a: a.get("cents") is not None and data.get("amount") in (a.get("cents"), a.get("amount")),
        ):
            hits = [row for row in rows if test(about(row))]
            if len(hits) == 1:
                return hits[0]
        return rows[0] if len(rows) == 1 else None

    def mark_approved(self, seed: str, tool: str, args: dict[str, Any]) -> None:
        with self._lock:
            self._db.execute("INSERT OR IGNORE INTO approved VALUES (?,?)", (self._k(seed, tool, args), time.time()))

    def approved(self, seed: str, tool: str, args: dict[str, Any]) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM approved WHERE k=?", (self._k(seed, tool, args),)).fetchone() is not None

    def seen(self, event_id: str) -> bool:
        with self._lock:
            return self._db.execute("SELECT 1 FROM events WHERE id=?", (event_id,)).fetchone() is not None

    def first_time(self, event_id: str) -> bool:
        with self._lock:
            return self._db.execute("INSERT OR IGNORE INTO events VALUES (?,?)", (event_id, time.time())).rowcount == 1

    def log_tool(self, tool: str, seconds: float, attempts: int, outcome: str) -> None:
        """Timing only (Halden run 2 had 7 late answers and no record of where the time went)."""
        try:
            with self._lock:
                self._db.execute("INSERT INTO tool_calls VALUES (?,?,?,?,?)",
                                 (time.time(), tool, round(seconds, 3), attempts, outcome))
        except sqlite3.Error:
            pass

    def log_model(self, reply: Any) -> None:
        with self._lock:
            self._db.execute("INSERT INTO model_calls VALUES (?,?,?,?,?)",
                             (time.time(), reply.model, reply.input_tokens, reply.output_tokens, reply.seconds))

    def handled(self, seed: str) -> dict[str, Any] | None:
        """The answer already given for this ticket, if any (a repeat or re-delivery gets the same answer)."""
        with self._lock:
            r = self._db.execute("SELECT result FROM handled WHERE seed=?", (seed,)).fetchone()
        return json.loads(r[0]) if r else None

    def remember(self, seed: str, result: dict[str, Any], version: str) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO handled VALUES (?,?,?,?)",
                             (seed, json.dumps(result), version, time.time()))

    def work_log(self, limit: int = 60) -> list[dict[str, Any]]:
        """What this product did, newest last: the facts a daily summary is written from."""
        with self._lock:
            rows = self._db.execute("SELECT seed, result, version, at FROM handled ORDER BY at DESC LIMIT ?",
                                    (limit,)).fetchall()
        return [{"ticket": r[0].split("|")[0], **json.loads(r[1]), "version": r[2]} for r in reversed(rows)]
