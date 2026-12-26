"""Local SQLite store for templates, signatures, the suppression list and the send ledger.

The ledger never holds message content or recipient addresses, only salted hashes. That is
enough to stop duplicates and to count sends in the last 24 hours.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set

from dispatcher.recipients import clean_text, email_key

ATTEMPTING, ACCEPTED, FAILED, UNKNOWN = "attempting", "accepted", "failed", "unknown"
_COUNTED = (ATTEMPTING, ACCEPTED, UNKNOWN)
DAY = 24 * 60 * 60
LEDGER_RETENTION = 365 * DAY

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS saved (kind TEXT, name TEXT, value TEXT NOT NULL, PRIMARY KEY (kind, name));
CREATE TABLE IF NOT EXISTS suppression (email TEXT PRIMARY KEY, reason TEXT, added_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT, message_key TEXT NOT NULL, sender_key TEXT NOT NULL,
    status TEXT NOT NULL, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ledger_message ON ledger (message_key);
CREATE INDEX IF NOT EXISTS ledger_sender ON ledger (sender_key, created_at);
"""


@dataclass(frozen=True)
class Claim:
    """Permission to send one message, or the reason it was refused."""

    id: Optional[int] = None
    previous_status: str = ""
    limit_reached: bool = False


class Store:
    def __init__(self, directory: str | Path) -> None:
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "dispatcher.sqlite3"
        if not self.path.exists():
            os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
        with closing(self._connect()) as db, db:
            db.executescript(_SCHEMA)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('salt', ?)", (secrets.token_hex(32),))
            db.execute("DELETE FROM ledger WHERE created_at < ?", (time.time() - LEDGER_RETENTION,))
            self._salt = db.execute("SELECT value FROM meta WHERE key = 'salt'").fetchone()[0].encode()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=15)

    def _hash(self, value: str) -> str:
        return hmac.new(self._salt, value.encode("utf-8"), hashlib.sha256).hexdigest()

    # Saved templates and signatures
    def save_item(self, kind: str, name: str, value: object) -> str:
        name = clean_text(name, 80)
        if not name:
            raise ValueError("Enter a name first.")
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO saved VALUES (?, ?, ?)", (kind, name, json.dumps(value)))
        return name

    def items(self, kind: str) -> Dict[str, object]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT name, value FROM saved WHERE kind = ? ORDER BY name", (kind,)).fetchall()
        return {name: json.loads(value) for name, value in rows}

    def delete_item(self, kind: str, name: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM saved WHERE kind = ? AND name = ?", (kind, name))

    # Suppression list
    def suppress(self, email: str, reason: str = "") -> bool:
        with closing(self._connect()) as db, db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO suppression VALUES (?, ?, ?)",
                (email_key(email), clean_text(reason, 200), time.time()),
            )
            return cursor.rowcount == 1

    def unsuppress(self, email: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM suppression WHERE email = ?", (email_key(email),))

    def suppressed(self) -> List[dict]:
        with closing(self._connect()) as db:
            rows = db.execute("SELECT email, reason, added_at FROM suppression ORDER BY email").fetchall()
        return [{"email": e, "reason": r, "added_at": t} for e, r, t in rows]

    def suppressed_keys(self) -> Set[str]:
        return {row["email"] for row in self.suppressed()}

    def is_suppressed(self, email: str) -> bool:
        with closing(self._connect()) as db:
            return db.execute("SELECT 1 FROM suppression WHERE email = ?", (email_key(email),)).fetchone() is not None

    # Send ledger
    def previous_status(self, message_key: str) -> str:
        with closing(self._connect()) as db:
            return self._previous(db, self._hash(message_key))

    @staticmethod
    def _previous(db: sqlite3.Connection, hashed: str) -> str:
        row = db.execute(
            "SELECT status FROM ledger WHERE message_key = ? AND status != ? ORDER BY id DESC LIMIT 1",
            (hashed, FAILED),
        ).fetchone()
        return row[0] if row else ""

    def _count(self, db: sqlite3.Connection, sender: str) -> int:
        marks = ",".join("?" * len(_COUNTED))
        return db.execute(
            f"SELECT COUNT(*) FROM ledger WHERE sender_key = ? AND created_at > ? AND status IN ({marks})",
            (self._hash(email_key(sender)), time.time() - DAY, *_COUNTED),
        ).fetchone()[0]

    def sent_last_24h(self, sender: str) -> int:
        with closing(self._connect()) as db:
            return self._count(db, sender)

    def claim(self, message_key: str, sender: str, daily_limit: int, allow_resend: bool = False) -> Claim:
        """Record the intent to send before sending.

        The check and the insert share one write transaction, so two runs cannot both claim the
        same message or both take the last slot under the daily limit.
        """
        hashed = self._hash(message_key)
        with closing(self._connect()) as db:
            db.isolation_level = None
            db.execute("BEGIN IMMEDIATE")
            try:
                previous = self._previous(db, hashed)
                if previous and not allow_resend:
                    claim = Claim(previous_status=previous)
                elif self._count(db, sender) >= daily_limit:
                    claim = Claim(limit_reached=True)
                else:
                    cursor = db.execute(
                        "INSERT INTO ledger (message_key, sender_key, status, created_at) VALUES (?, ?, ?, ?)",
                        (hashed, self._hash(email_key(sender)), ATTEMPTING, time.time()),
                    )
                    claim = Claim(id=cursor.lastrowid)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
        return claim

    def finish(self, claim_id: int, status: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("UPDATE ledger SET status = ? WHERE id = ?", (status, claim_id))
