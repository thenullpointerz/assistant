"""
memory.py - Persistent memory stored in a local SQLite database.

Stores short "facts" about the user (preferences, projects, personal data)
so the assistant keeps them across restarts.
"""

import sqlite3
from contextlib import closing  # Guarantees the connection gets closed.
from pathlib import Path

# The database lives in the memory/ folder (already listed in .gitignore).
DB_PATH = Path("memory") / "assistant.db"


def _connect() -> sqlite3.Connection:
    """Opens a connection, creating the memory/ folder if it does not exist."""
    DB_PATH.parent.mkdir(exist_ok=True)
    return sqlite3.connect(DB_PATH)


def init_db() -> None:
    """Creates the facts table the first time the bot runs."""
    with closing(_connect()) as conn, conn:  # `with conn` commits on success.
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def save_fact(text: str) -> int:
    """Stores one fact and returns its id."""
    with closing(_connect()) as conn, conn:
        # The ? placeholder lets SQLite escape the value safely
        # (never build SQL by pasting strings together).
        cursor = conn.execute("INSERT INTO facts (text) VALUES (?)", (text,))
        return cursor.lastrowid


def list_facts() -> list[tuple[int, str]]:
    """Returns every fact as (id, text), oldest first."""
    with closing(_connect()) as conn:
        return conn.execute("SELECT id, text FROM facts ORDER BY id").fetchall()


def delete_fact(fact_id: int) -> bool:
    """Deletes a fact by id. Returns True if something was deleted."""
    with closing(_connect()) as conn, conn:
        cursor = conn.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
        return cursor.rowcount > 0