"""
storage.py - SQLite storage for pricewatch.

Two tables:
  watches: which product URL a user wants to track.
  prices:  every price reading, with its date.
"""

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

# Separate database file, so pricewatch can work without the assistant.
DB_PATH = Path("memory") / "pricewatch.db"


def _connect() -> sqlite3.Connection:
    """Opens a connection. Rows can be read like dicts (row["price"])."""
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # Needed for ON DELETE CASCADE.
    return conn


def init_db() -> None:
    """Creates the tables the first time."""
    with closing(_connect()) as conn, conn:  # `with conn` commits on success.
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS watches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                query TEXT DEFAULT '',
                store TEXT DEFAULT '',
                url TEXT NOT NULL,
                title TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE (user_id, url)  -- A user cannot watch the same URL twice.
            );
            CREATE TABLE IF NOT EXISTS prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                watch_id INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
                price REAL NOT NULL,
                currency TEXT DEFAULT '',
                in_stock INTEGER,          -- 1, 0 or NULL (unknown)
                checked_at TEXT NOT NULL   -- ISO format: 2026-11-02T09:30:00
            );
            CREATE TABLE IF NOT EXISTS state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_prices_watch ON prices (watch_id, checked_at);
            """
        )


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def add_watch(user_id: int, url: str, title: str = "", query: str = "", store: str = "") -> int:
    """Starts watching a URL for a user. Returns the watch id (existing or new)."""
    with closing(_connect()) as conn, conn:
        # INSERT OR IGNORE does nothing if (user_id, url) already exists.
        conn.execute(
            "INSERT OR IGNORE INTO watches (user_id, query, store, url, title, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, query, store, url, title, _now()),
        )
        row = conn.execute(
            "SELECT id FROM watches WHERE user_id = ? AND url = ?", (user_id, url)
        ).fetchone()
        return row["id"]


def record_price(
    watch_id: int,
    price: float,
    currency: str = "",
    in_stock: bool | None = None,
    checked_at: str | None = None,
) -> None:
    """Saves one price reading. `checked_at` is only set manually in tests."""
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO prices (watch_id, price, currency, in_stock, checked_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (watch_id, price, currency, None if in_stock is None else int(in_stock),
             checked_at or _now()),
        )


def list_watches(user_id: int) -> list[dict]:
    """All watches of one user. Each user only ever sees their own."""
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT * FROM watches WHERE user_id = ? ORDER BY id", (user_id,)
        ).fetchall()
        return [dict(row) for row in rows]


def price_history(watch_id: int, start: str | None = None, end: str | None = None) -> list[dict]:
    """Price readings of a watch, oldest first. Optional dates: 'YYYY-MM-DD'."""
    query = "SELECT price, currency, in_stock, checked_at FROM prices WHERE watch_id = ?"
    params: list = [watch_id]
    if start:
        query += " AND date(checked_at) >= ?"
        params.append(start)
    if end:
        query += " AND date(checked_at) <= ?"
        params.append(end)
    query += " ORDER BY checked_at"
    with closing(_connect()) as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def summarize_period(watch_id: int, start: str, end: str) -> dict | None:
    """Count, min, max and average price in a date range (None if no data)."""
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS readings, MIN(price) AS lowest, MAX(price) AS highest, "
            "AVG(price) AS average FROM prices "
            "WHERE watch_id = ? AND date(checked_at) BETWEEN ? AND ?",
            (watch_id, start, end),
        ).fetchone()
        if row["readings"] == 0:
            return None
        return dict(row)

def latest_price(watch_id: int) -> dict | None:
    """The most recent price reading of a watch (None if there is none)."""
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT price, currency, in_stock, checked_at FROM prices "
            "WHERE watch_id = ? ORDER BY checked_at DESC LIMIT 1",
            (watch_id,),
        ).fetchone()
        return dict(row) if row else None

def all_watches() -> list[dict]:
    """Every watch of every user (used by the daily price check)."""
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT * FROM watches ORDER BY id").fetchall()
        return [dict(row) for row in rows]


def delete_watch(user_id: int, watch_id: int) -> bool:
    """Deletes a watch and, by cascade, all its saved prices.

    The user_id check makes sure nobody can delete another user's watch.
    Returns True if something was deleted.
    """
    with closing(_connect()) as conn, conn:
        cursor = conn.execute(
            "DELETE FROM watches WHERE id = ? AND user_id = ?", (watch_id, user_id)
        )
        return cursor.rowcount > 0

def get_state(key: str) -> str | None:
    """Reads a small persistent value (e.g. when the last price check ran)."""
    with closing(_connect()) as conn:
        row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None


def set_state(key: str, value: str) -> None:
    """Saves (or updates) a small persistent value."""
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

def reference_price(watch_id: int, days: int = 30) -> float | None:
    """Highest price recorded in the last `days` days (None if there are none)."""
    # Same local-time ISO format that record_price writes, so strings compare right.
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT MAX(price) AS reference FROM prices WHERE watch_id = ? AND checked_at >= ?",
            (watch_id, cutoff),
        ).fetchone()
        return row["reference"]


def update_watch_title(watch_id: int, title: str) -> None:
    """Replaces the stored title of a watch (stores sometimes fix or change it)."""
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE watches SET title = ? WHERE id = ?", (title, watch_id))


def delete_state(key: str) -> None:
    """Removes a persistent value (does nothing if it does not exist)."""
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM state WHERE key = ?", (key,))