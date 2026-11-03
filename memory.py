"""
memory.py - Persistent memory stored in a local SQLite database.

Stores two kinds of long-term memory:
  facts:   short facts about the user (preferences, projects, personal data).
  recipes: reusable procedures the user taught the assistant.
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
    """Creates the tables the first time the bot runs."""
    with closing(_connect()) as conn, conn:  # `with conn` commits on success.
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS facts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS recipes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,   -- One recipe per name.
                when_to_use TEXT NOT NULL,   -- When the assistant should apply it.
                steps TEXT NOT NULL,         -- The procedure itself.
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS lessons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rating INTEGER NOT NULL,   -- 1 = thumbs up, -1 = thumbs down
                question TEXT,
                answer TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            """
        )


# ---------- facts ----------

def get_setting(key: str) -> str | None:
    """A small stored value (for example the user's latest message), or None."""
    try:
        with closing(_connect()) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row[0] if row else None
    except sqlite3.Error:
        return None  # The table does not exist yet (an old database): nothing stored.


def set_setting(key: str, value: str) -> None:
    """Stores (or replaces) a small value. Never raises: losing it only costs a language guess."""
    try:
        with closing(_connect()) as conn, conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
    except sqlite3.Error:
        pass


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


# ---------- recipes ----------

def save_recipe(name: str, when_to_use: str, steps: str) -> int:
    """Creates a recipe, or updates it if the name already exists. Returns its id."""
    name = name.strip().lower()
    with closing(_connect()) as conn, conn:
        # UPSERT: insert, or update the existing row when the name is taken.
        conn.execute(
            """
            INSERT INTO recipes (name, when_to_use, steps) VALUES (?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                when_to_use = excluded.when_to_use,
                steps = excluded.steps,
                updated_at = CURRENT_TIMESTAMP
            """,
            (name, when_to_use, steps),
        )
        row = conn.execute("SELECT id FROM recipes WHERE name = ?", (name,)).fetchone()
        return row[0]


def list_recipes() -> list[tuple[int, str, str, str]]:
    """Returns every recipe as (id, name, when_to_use, steps)."""
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT id, name, when_to_use, steps FROM recipes ORDER BY id"
        ).fetchall()


def delete_recipe(recipe_id: int) -> bool:
    """Deletes a recipe by id. Returns True if something was deleted."""
    with closing(_connect()) as conn, conn:
        cursor = conn.execute("DELETE FROM recipes WHERE id = ?", (recipe_id,))
        return cursor.rowcount > 0


# ---------- lessons and feedback ----------

def save_lesson(rule: str) -> int:
    """Stores a general lesson learned from a correction. Returns its id."""
    with closing(_connect()) as conn, conn:
        cursor = conn.execute("INSERT INTO lessons (rule) VALUES (?)", (rule,))
        return cursor.lastrowid


def list_lessons(limit: int = 30) -> list[tuple[int, str]]:
    """The most recent `limit` lessons as (id, rule), oldest first."""
    with closing(_connect()) as conn:
        return conn.execute(
            "SELECT id, rule FROM (SELECT id, rule FROM lessons ORDER BY id DESC LIMIT ?) "
            "ORDER BY id",
            (limit,),
        ).fetchall()


def delete_lesson(lesson_id: int) -> bool:
    """Deletes a lesson by id. Returns True if something was deleted."""
    with closing(_connect()) as conn, conn:
        cursor = conn.execute("DELETE FROM lessons WHERE id = ?", (lesson_id,))
        return cursor.rowcount > 0


def save_feedback(rating: int, question: str, answer: str) -> None:
    """Stores a 👍 (1) or 👎 (-1) together with the question and answer."""
    with closing(_connect()) as conn, conn:
        conn.execute(
            "INSERT INTO feedback (rating, question, answer) VALUES (?, ?, ?)",
            (rating, question, answer),
        )