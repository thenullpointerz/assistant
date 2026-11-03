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
            CREATE TABLE IF NOT EXISTS gym_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                exercise TEXT NOT NULL,      -- The name as the user first wrote it.
                exercise_key TEXT NOT NULL,  -- A normalized form, so "press banca" and "Press de banca" match.
                done_on TEXT NOT NULL,       -- YYYY-MM-DD
                sets INTEGER NOT NULL,
                reps INTEGER,                -- NULL when not given.
                weight REAL,                 -- NULL for bodyweight or when not given.
                unit TEXT,                   -- "lb" or "kg" (as the user said it; never converted).
                notes TEXT DEFAULT '',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS gym_by_exercise ON gym_entries (exercise_key, done_on, id);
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


# ---------- gym log ----------

GYM_COLUMNS = "id, exercise, exercise_key, done_on, sets, reps, weight, unit, notes"


def _gym_rows(rows) -> list[dict]:
    names = GYM_COLUMNS.split(", ")
    return [dict(zip(names, row)) for row in rows]


def add_gym_entry(exercise: str, exercise_key: str, done_on: str, sets: int, reps: int | None,
                  weight: float | None, unit: str | None, notes: str = "") -> int:
    """Stores one workout entry and returns its id."""
    with closing(_connect()) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO gym_entries (exercise, exercise_key, done_on, sets, reps, weight, unit, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (exercise, exercise_key, done_on, sets, reps, weight, unit, notes),
        )
        return cursor.lastrowid


def gym_entries(exercise_key: str | None = None, limit: int = 10) -> list[dict]:
    """The newest entries first: of one exercise, or of all of them."""
    query = f"SELECT {GYM_COLUMNS} FROM gym_entries"
    params: list = []
    if exercise_key is not None:
        query += " WHERE exercise_key = ?"
        params.append(exercise_key)
    query += " ORDER BY done_on DESC, id DESC LIMIT ?"
    params.append(limit)
    with closing(_connect()) as conn:
        return _gym_rows(conn.execute(query, params).fetchall())


def gym_exercises() -> list[dict]:
    """Every exercise with its newest entry, most recently done first."""
    with closing(_connect()) as conn:
        # The newest entry of each exercise by date (a backdated entry is not the latest).
        rows = conn.execute(
            f"SELECT {GYM_COLUMNS} FROM gym_entries g WHERE NOT EXISTS ("
            "SELECT 1 FROM gym_entries h WHERE h.exercise_key = g.exercise_key "
            "AND (h.done_on > g.done_on OR (h.done_on = g.done_on AND h.id > g.id))) "
            "ORDER BY done_on DESC, id DESC"
        ).fetchall()
        return _gym_rows(rows)


def gym_entry_age(entry_id: int) -> int | None:
    """Seconds since an entry was saved (None if there is no such entry)."""
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT strftime('%s', 'now') - strftime('%s', created_at) FROM gym_entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
        return None if row is None or row[0] is None else int(row[0])


def delete_gym_entry(entry_id: int) -> dict | None:
    """Deletes one entry. Returns it (so it can be shown) or None if there is no such id."""
    with closing(_connect()) as conn, conn:
        rows = conn.execute(f"SELECT {GYM_COLUMNS} FROM gym_entries WHERE id = ?", (entry_id,)).fetchall()
        if not rows:
            return None
        conn.execute("DELETE FROM gym_entries WHERE id = ?", (entry_id,))
        return _gym_rows(rows)[0]


def rename_gym_exercise(old_key: str, new_name: str, new_key: str) -> int:
    """Gives all the entries of an exercise another name (merging them into it if it exists)."""
    with closing(_connect()) as conn, conn:
        cursor = conn.execute(
            "UPDATE gym_entries SET exercise = ?, exercise_key = ? WHERE exercise_key = ?",
            (new_name, new_key, old_key),
        )
        conn.execute("UPDATE gym_entries SET exercise = ? WHERE exercise_key = ?", (new_name, new_key))
        return cursor.rowcount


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