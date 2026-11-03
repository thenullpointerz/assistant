"""
gym.py - The workout log: what you lifted, when, and how to find it again.

The data lives in the gym_entries table (see memory.py). This module cleans what the user said
(exercise names, units, dates), saves it, and builds the texts. The model only calls the tools in
tools/gym.py; every number it reports comes from these texts, written by code.
"""

import difflib
import re
import unicodedata
from datetime import date, datetime, timedelta

import memory
from integrations.calendar import current_timezone

MAX_SETS = 50
MAX_REPS = 500
MAX_WEIGHT = 2000
MAX_NAME_CHARS = 60
MAX_NOTES_CHARS = 200
HISTORY_LIMIT = 10
PROGRESS_DAYS = 30  # The period "progress" compares: the last 30 days against the 30 before.
STALE_DAYS = 21  # An exercise not done for this long is flagged in the overview.
DUPLICATE_SECONDS = 60  # The same entry twice within this time is one entry (a model retry).
FUZZY_CUTOFF = 0.86

# Words that do not tell exercises apart ("press de banca" = "press banca").
STOPWORDS = {"de", "del", "la", "el", "los", "las", "con", "en", "the", "a", "an", "of", "on", "para"}

UNITS = {
    "lb": "lb", "lbs": "lb", "libra": "lb", "libras": "lb", "pound": "lb", "pounds": "lb",
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogramo": "kg", "kilogramos": "kg",
    "kilogram": "kg", "kilograms": "kg",
}


class GymError(ValueError):
    """A problem with what the user asked. The message is safe to show them."""


# ---------- Cleaning what was said ----------

def exercise_key(name: str) -> str:
    """A form of an exercise name that ignores case, accents, order, plurals and small words."""
    plain = unicodedata.normalize("NFKD", name)
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch)).lower()
    words = [w for w in re.sub(r"[^a-z0-9]+", " ", plain).split() if w not in STOPWORDS]
    words = [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]
    return " ".join(sorted(words))


def match_exercise(name: str) -> tuple[str, str | None]:
    """(key to use, the name it is already stored under or None if it is a new exercise)."""
    key = exercise_key(name)
    known = {entry["exercise_key"]: entry["exercise"] for entry in memory.gym_exercises()}
    if key in known:
        return key, known[key]
    close = difflib.get_close_matches(key, list(known), n=1, cutoff=FUZZY_CUTOFF)
    if close:
        return close[0], known[close[0]]
    return key, None


def clean_name(name: str) -> str:
    name = " ".join(str(name).split())
    if not exercise_key(name):
        raise GymError("Tell me the name of the exercise.")
    if len(name) > MAX_NAME_CHARS:
        raise GymError("That exercise name is too long.")
    return name[:1].upper() + name[1:]


def clean_unit(unit: str) -> str | None:
    unit = (unit or "").strip().lower().rstrip(".")
    if not unit:
        return None
    if unit not in UNITS:
        raise GymError(f"I only know the units lb and kg, not {unit!r}.")
    return UNITS[unit]


def today() -> date:
    return datetime.now(current_timezone()).date()


def clean_date(text: str) -> date:
    """The day of the workout: empty means today. Future days are refused."""
    text = (text or "").strip()
    if not text:
        return today()
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise GymError("Invalid date: use YYYY-MM-DD.") from None
    if day > today():
        raise GymError("That date is in the future: I only log workouts that already happened.")
    if day < today() - timedelta(days=5 * 365):
        raise GymError("That date is too far in the past.")
    return day


def _positive_int(value, label: str, maximum: int) -> int | None:
    if not value:  # 0 or empty = not given
        return None
    if isinstance(value, bool) or int(value) != value or not 1 <= int(value) <= maximum:
        raise GymError(f"{label} must be a whole number from 1 to {maximum}.")
    return int(value)


# ---------- Texts ----------

def _number(value: float) -> str:
    return f"{value:g}"


def describe(entry: dict) -> str:
    """"3×8 @ 40 lb", "3 sets @ 40 lb", "3×8" ..."""
    work = f"{entry['sets']}×{entry['reps']}" if entry["reps"] else f"{entry['sets']} sets"
    if entry["weight"]:
        work += f" @ {_number(entry['weight'])} {entry['unit'] or ''}".rstrip()
    return work


def _day(entry: dict) -> str:
    return f"{date.fromisoformat(entry['done_on']):%a %d %b}"


def format_entry(entry: dict, with_id: bool = True) -> str:
    notes = f" · {entry['notes']}" if entry["notes"] else ""
    ident = f"#{entry['id']} " if with_id else ""
    return f"{ident}{_day(entry)} · {describe(entry)}{notes}"


def format_overview() -> str:
    """The last entry of every exercise (what /gym shows)."""
    exercises = memory.gym_exercises()
    if not exercises:
        return "No workouts logged yet. Tell me what you did, for example: today I did bench press, 3 sets of 8 with 40 lb."
    lines = ["💪 Gym"]
    lines += [f"{entry['exercise']}: {describe(entry)} ({_day(entry)}, #{entry['id']})" for entry in exercises]
    return "\n".join(lines)


def format_history(name: str, limit: int = HISTORY_LIMIT) -> str:
    """The newest entries of one exercise, plus the heaviest weight on record."""
    key, stored = match_exercise(name)
    if stored is None:
        return f"I have no workouts of {name!r}. " + _known_hint()
    entries = memory.gym_entries(key, min(max(limit, 1), HISTORY_LIMIT))
    lines = [f"💪 {stored}"] + [format_entry(entry) for entry in entries]
    heaviest = _heaviest(key, entries[0]["unit"])
    if heaviest:
        lines.append(f"Heaviest: {_number(heaviest['weight'])} {heaviest['unit']} on {_day(heaviest)}")
    return "\n".join(lines)


def _heaviest(key: str, unit: str | None) -> dict | None:
    entries = [e for e in memory.gym_entries(key, 1000) if e["weight"] and e["unit"] == unit]
    return max(entries, key=lambda e: e["weight"], default=None)


def _known_hint() -> str:
    names = [entry["exercise"] for entry in memory.gym_exercises()]
    return "Logged exercises: " + ", ".join(names) + "." if names else "Nothing is logged yet."


# ---------- Progress ----------

def _volume(entry: dict) -> float:
    """Sets × reps × weight, or 0 when reps or weight are missing."""
    return entry["sets"] * entry["reps"] * entry["weight"] if entry["reps"] and entry["weight"] else 0


def _reps_total(entry: dict) -> int:
    return entry["sets"] * entry["reps"] if entry["reps"] else 0


def _change(old: float, new: float, unit: str = "") -> str:
    """"40 → 45 lb (+12.5%)", or "unchanged at 40 lb"."""
    tail = f" {unit}" if unit else ""
    if old == new:
        return f"unchanged at {_number(new)}{tail}"
    return f"{_number(old)} → {_number(new)}{tail} ({(new - old) / old * 100:+.1f}%)"


def _arrow(old: float, new: float) -> str:
    return "▲" if new > old else "▼" if new < old else "="


def format_progress(name: str, on: date | None = None) -> str:
    """How one exercise has evolved: weight, best mark, volume and how long since the last time."""
    on = on or today()
    key, stored = match_exercise(name)
    if stored is None:
        return f"I have no workouts of {name!r}. " + _known_hint()
    entries = memory.gym_entries(key, 100000)  # Newest first.
    latest, first = entries[0], entries[-1]
    unit = latest["unit"]
    lines = [f"📈 {stored}", f"{len(entries)} entries, from {_day(first)} to {_day(latest)}"]

    weighted = [e for e in reversed(entries) if e["weight"] and e["unit"] == unit]
    if len(weighted) >= 2:
        lines.append(f"Weight: {_change(weighted[0]['weight'], weighted[-1]['weight'], unit)} since {_day(weighted[0])}")
    elif weighted:
        lines.append(f"Weight so far: {_number(weighted[0]['weight'])} {unit}")
    if weighted:
        best = max(weighted, key=lambda e: e["weight"])
        lines.append(f"Heaviest: {_number(best['weight'])} {unit} on {_day(best)}")
        other = len(entries) - len(weighted)
        if other:
            lines.append(f"({other} entries without weight or in another unit are not counted in the weights)")
    else:
        worked = [e for e in reversed(entries) if e["reps"]]
        if len(worked) >= 2:
            lines.append(f"Reps per session: {_change(_reps_total(worked[0]), _reps_total(worked[-1]))} since {_day(worked[0])}")

    recent_from = on - timedelta(days=PROGRESS_DAYS)
    earlier_from = on - timedelta(days=2 * PROGRESS_DAYS)
    recent = sum(_volume(e) for e in weighted if date.fromisoformat(e["done_on"]) > recent_from)
    earlier = sum(_volume(e) for e in weighted if earlier_from < date.fromisoformat(e["done_on"]) <= recent_from)
    if recent and earlier:
        lines.append(f"Volume (sets × reps × weight), last {PROGRESS_DAYS} days vs the {PROGRESS_DAYS} before: "
                     f"{_change(earlier, recent, unit)}")
    elif recent:
        lines.append(f"Volume in the last {PROGRESS_DAYS} days: {_number(recent)} {unit} (nothing before to compare)")

    ago = (on - date.fromisoformat(latest["done_on"])).days
    lines.append("Last done: today" if ago <= 0 else f"Last done: {ago} day{'s' if ago != 1 else ''} ago ({_day(latest)})")
    return "\n".join(lines)


def _overview_line(entries: list[dict], on: date) -> str:
    """One exercise for the overview: its newest entry against about PROGRESS_DAYS ago."""
    latest = entries[0]
    cutoff = (on - timedelta(days=PROGRESS_DAYS)).isoformat()
    older = entries[1:]
    baseline = next((e for e in older if e["done_on"] <= cutoff), None) or (older[-1] if older else None)
    ago = (on - date.fromisoformat(latest["done_on"])).days
    last = f"last {_day(latest)}" + (f" · 💤 {ago} days ago" if ago > STALE_DAYS else "")
    if baseline is None:
        return f"• {latest['exercise']}: first entry so far, {describe(latest)} ({last})"
    since = f"since {_day(baseline)}"
    if latest["weight"] and baseline["weight"] and latest["unit"] == baseline["unit"]:
        old, new, unit = baseline["weight"], latest["weight"], latest["unit"]
        return f"{_arrow(old, new)} {latest['exercise']}: {_change(old, new, unit)} {since} ({last})"
    if _reps_total(latest) and _reps_total(baseline) and not latest["weight"] and not baseline["weight"]:
        old, new = _reps_total(baseline), _reps_total(latest)
        return f"{_arrow(old, new)} {latest['exercise']}: {_change(old, new)} reps per session {since} ({last})"
    return f"• {latest['exercise']}: {describe(latest)} (not comparable with {describe(baseline)}; {last})"


def format_progress_overview(on: date | None = None) -> str:
    """Every exercise: did it go up, down or stay, and which ones you stopped doing."""
    on = on or today()
    exercises = memory.gym_exercises()
    if not exercises:
        return format_overview()
    lines = [f"📈 Progress (newest entry of each exercise against about {PROGRESS_DAYS} days ago, or the first one)"]
    for entry in exercises:
        lines.append(_overview_line(memory.gym_entries(entry["exercise_key"], 100000), on))
    return "\n".join(lines)


# ---------- Actions ----------

def log_workout(exercise: str, sets: int, reps: int = 0, weight: float = 0, unit: str = "",
                day: str = "", notes: str = "") -> str:
    """Saves one entry and returns the confirmation text. Raises GymError."""
    name = clean_name(exercise)
    sets_n = _positive_int(sets, "Sets", MAX_SETS)
    if sets_n is None:
        raise GymError("How many sets? Ask the user.")
    reps_n = _positive_int(reps, "Reps", MAX_REPS)
    if weight and (isinstance(weight, bool) or not 0 < float(weight) <= MAX_WEIGHT):
        raise GymError(f"The weight must be between 0 and {MAX_WEIGHT}.")
    weight_n = float(weight) if weight else None
    unit_n = clean_unit(unit)
    done_on = clean_date(day)
    notes = " ".join(str(notes or "").split())[:MAX_NOTES_CHARS]

    key, stored = match_exercise(name)
    if stored:
        name = stored  # Keep the name it already has.
    if weight_n and not unit_n:
        previous = memory.gym_entries(key, 1) if stored else memory.gym_entries(None, 1)
        unit_n = previous[0]["unit"] if previous and previous[0]["unit"] else None
        if not unit_n:
            raise GymError("Pounds (lb) or kilograms (kg)? Ask the user.")
    if not weight_n:
        unit_n = None

    before = memory.gym_entries(key, 1) if stored else []
    candidate = (key, done_on.isoformat(), sets_n, reps_n, weight_n, unit_n)
    if before and _duplicate(before[0], candidate):
        return f"Already logged: {format_entry(before[0])}"

    entry_id = memory.add_gym_entry(name, key, done_on.isoformat(), sets_n, reps_n, weight_n, unit_n, notes)
    saved = memory.gym_entries(key, 1000)  # Newest first.
    new = next(e for e in saved if e["id"] == entry_id)
    text = f"Logged {name}: {format_entry(new)}"
    # "Last time" is the entry just before this one in time (a backdated entry has later ones).
    last = next((e for e in saved if (e["done_on"], e["id"]) < (new["done_on"], new["id"])), None)
    if last:
        text += f"\nLast time: {format_entry(last)}"
    elif not stored:
        others = [e["exercise"] for e in memory.gym_exercises() if e["exercise_key"] != key]
        text += "\nThis is a new exercise."
        if others:
            text += (f" Already logged: {', '.join(others)}. If it is the same as one of them under "
                     "another name, call rename_gym_exercise.")
    text += f"\nTo undo: /gymdel {entry_id}"
    return text


def _duplicate(latest: dict, candidate: tuple) -> bool:
    """True if `latest` is the very same entry, saved moments ago (the model repeated its call)."""
    same = (latest["exercise_key"], latest["done_on"], latest["sets"], latest["reps"], latest["weight"], latest["unit"]) == candidate
    if not same:
        return False
    age = memory.gym_entry_age(latest["id"])
    return age is not None and age <= DUPLICATE_SECONDS


def delete_entry(entry_id: int) -> str:
    entry = memory.delete_gym_entry(entry_id)
    if entry is None:
        return f"No gym entry with id {entry_id}. See the ids with /gym."
    return f"Deleted #{entry_id}: {entry['exercise']} · {_day(entry)} · {describe(entry)}"


def rename_exercise(old_name: str, new_name: str) -> str:
    old_key, stored = match_exercise(old_name)
    if stored is None:
        raise GymError(f"I have no exercise called {old_name!r}. " + _known_hint())
    name = clean_name(new_name)
    new_key, existing = match_exercise(name)
    final = existing or name
    moved = memory.rename_gym_exercise(old_key, final, new_key)
    return f"Renamed {stored} to {final} ({moved} entries)."
