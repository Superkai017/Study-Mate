"""SQLite storage: one file, one short-lived connection per call.

All times are stored as ISO 8601 UTC strings.
"""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS deadlines (
    uid TEXT PRIMARY KEY,          -- iCal event UID, so refreshes update rows
    course TEXT NOT NULL,
    title TEXT NOT NULL,
    due_at TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reminders (
    text TEXT NOT NULL,
    remind_at TEXT NOT NULL,
    sent INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS seen_announcements (
    id TEXT PRIMARY KEY,           -- Canvas announcement ID
    seen_at TEXT NOT NULL
);
"""

# Written on the first announcement check, so that check can stay silent
# (it would otherwise send every announcement of the last two weeks).
_INITIALIZED = "initialized"


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path)


def init_db(path: Path) -> None:
    with closing(_connect(path)) as conn:
        conn.executescript(SCHEMA)


def announcements_initialized(path: Path) -> bool:
    return not unseen_announcement_ids(path, [_INITIALIZED])


def mark_announcements_initialized(path: Path, now: datetime) -> None:
    mark_announcements_seen(path, [_INITIALIZED], now)


def unseen_announcement_ids(path: Path, ids: list[str]) -> set[str]:
    """Return the IDs in `ids` that are not in seen_announcements."""
    if not ids:
        return set()
    with closing(_connect(path)) as conn:
        placeholders = ",".join("?" * len(ids))
        rows = conn.execute(
            f"SELECT id FROM seen_announcements WHERE id IN ({placeholders})", ids
        ).fetchall()
    return set(ids) - {row[0] for row in rows}


def mark_announcements_seen(path: Path, ids: list[str], now: datetime) -> None:
    with closing(_connect(path)) as conn, conn:
        conn.executemany(
            "INSERT OR IGNORE INTO seen_announcements (id, seen_at) VALUES (?, ?)",
            [(i, now.isoformat()) for i in ids],
        )
