"""
auth.py - Sign-in for the web app: one-time codes and sessions.

How a person gets in:
  1. The Telegram bot (/weblink) or `python -m web.login` creates a ONE-TIME code
     that is valid for a few minutes.
  2. Opening the link and pressing "Sign in" exchanges the code for a session
     (the browser keeps it in a cookie).
  3. The session lasts a number of days and can be ended at any moment.

There is no password to guess or reuse. Only SHA-256 hashes of codes and sessions
are stored, so a copy of the database cannot be used to sign in.

This module does not import the web framework, so the Telegram process can use it
without the web dependencies installed.
"""

import hashlib
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

DB_PATH = Path("memory") / "web.db"  # Separate file; tests point it elsewhere.
CODE_TTL_SECONDS = 300  # A one-time code is valid for 5 minutes.
DEFAULT_SESSION_DAYS = 30
TOUCH_INTERVAL_SECONDS = 3600  # "Last seen" is refreshed at most once an hour.
MAX_TOKEN_LENGTH = 200  # Anything longer cannot be one of ours: do not even hash it.


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS login_codes (
            hash TEXT PRIMARY KEY,
            expires_at REAL NOT NULL,
            used INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS sessions (
            hash TEXT PRIMARY KEY,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            last_seen REAL NOT NULL
        );
        """
    )
    return conn


def create_login_code(ttl: float = CODE_TTL_SECONDS, now: float | None = None) -> str:
    """Creates a one-time code. Show it to the user once; only its hash is kept."""
    now = time.time() if now is None else now
    code = secrets.token_urlsafe(32)
    with closing(_connect()) as conn, conn:  # `with conn` commits on success.
        conn.execute("DELETE FROM login_codes WHERE expires_at < ?", (now,))  # Tidy up old codes.
        conn.execute("INSERT INTO login_codes (hash, expires_at) VALUES (?, ?)", (_hash(code), now + ttl))
    return code


def exchange_code(code: str, days: int = DEFAULT_SESSION_DAYS, now: float | None = None) -> str | None:
    """Trades a valid one-time code for a session token (None if the code is wrong, used or expired).

    The code is consumed by a single atomic UPDATE, so even two simultaneous
    requests with the same code cannot both succeed.
    """
    if not code or len(code) > MAX_TOKEN_LENGTH:
        return None
    now = time.time() if now is None else now
    with closing(_connect()) as conn, conn:
        used = conn.execute(
            "UPDATE login_codes SET used = 1 WHERE hash = ? AND used = 0 AND expires_at >= ?",
            (_hash(code), now),
        )
        if used.rowcount != 1:
            return None
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (hash, created_at, expires_at, last_seen) VALUES (?, ?, ?, ?)",
            (_hash(token), now, now + days * 86400, now),
        )
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    return token


def check_session(token: str | None, now: float | None = None) -> bool:
    """True if the token is a live session."""
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return False
    now = time.time() if now is None else now
    with closing(_connect()) as conn, conn:
        row = conn.execute(
            "SELECT expires_at, last_seen FROM sessions WHERE hash = ?", (_hash(token),)
        ).fetchone()
        if row is None or row[0] < now:
            return False
        if now - row[1] > TOUCH_INTERVAL_SECONDS:
            conn.execute("UPDATE sessions SET last_seen = ? WHERE hash = ?", (now, _hash(token)))
    return True


def end_session(token: str | None) -> None:
    """Signs one session out."""
    if not token or len(token) > MAX_TOKEN_LENGTH:
        return
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM sessions WHERE hash = ?", (_hash(token),))


def end_all_sessions() -> int:
    """Signs everybody out and cancels every pending code. Returns how many sessions were ended."""
    with closing(_connect()) as conn, conn:
        count = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM login_codes")
    return count
