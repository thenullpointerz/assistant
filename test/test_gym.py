"""test_gym.py - Tests the workout log: names, units, dates, history, the model's tools (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import sys
from datetime import timedelta
from pathlib import Path

import memory

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway database so real data is never touched.
memory.DB_PATH = Path("memory") / "test_gym.db"
memory.DB_PATH.unlink(missing_ok=True)
memory.init_db()

from core import gym  # noqa: E402
from tools import gym as tools  # noqa: E402

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


TODAY = gym.today()
DAY = f"{TODAY:%a %d %b}"


def days_ago(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


# ---------- Exercise names ----------

key = gym.exercise_key
expect("case, accents, small words and order do not matter",
       key("Press de banca") == key("press banca") == key("PRESS  DE  BANCA") == key("banca, press") == key("Préss del Banca"))
expect("plurals match", key("Sentadillas") == key("sentadilla") and key("Dominadas") == key("dominada"))
expect("different exercises stay different", key("press banca") != key("press militar") and key("press banca") != key("press banca inclinado"))
expect("a name made of small words only has no key", key("de la") == "")

# ---------- Units, dates, numbers ----------

expect("units are understood in both languages", gym.clean_unit("libras") == "lb" and gym.clean_unit("LBS.") == "lb"
       and gym.clean_unit("kilos") == "kg" and gym.clean_unit("") is None)
try:
    gym.clean_unit("stone")
    refused = False
except gym.GymError:
    refused = True
expect("an unknown unit is refused", refused)
expect("an empty date means today", gym.clean_date("") == TODAY)
for bad in ((TODAY + timedelta(days=1)).isoformat(), "2020-13-45", "yesterday", (TODAY - timedelta(days=3000)).isoformat()):
    try:
        gym.clean_date(bad)
        refused = False
    except gym.GymError:
        refused = True
    expect(f"the date {bad!r} is refused", refused)

# ---------- Logging ----------

first = tools.log_workout("press de banca", 3, 8, 40, "libras")
expect("the example from the user is logged", f"Logged Press de banca: #1 {DAY} · 3×8 @ 40 lb" in first)
expect("the first entry of a new exercise says so, with the undo command", "new exercise" in first and "/gymdel 1" in first)
expect("with nothing else logged there is no list of other names", "Already logged" not in first)

second = tools.log_workout("Press banca", 3, 10, 45, "")
expect("another spelling joins the same exercise and keeps its first name", "Logged Press de banca: #2" in second)
expect("the unit is taken from the last entry when it is not said", "3×10 @ 45 lb" in second)
expect("the previous entry is shown for comparison", "Last time: #1" in second and "3×8 @ 40 lb" in second)

same = tools.log_workout("press banca", 3, 10, 45, "lb")
expect("the same entry repeated at once (a model retry) is not saved twice", same.startswith("Already logged: #2") and len(memory.gym_entries()) == 2)

third = tools.log_workout("Dominadas", 4, 6)
expect("bodyweight needs no weight or unit", "Logged Dominadas: #3" in third and "4×6" in third and "@" not in third)
expect("a new exercise lists the others, in case it is a renamed one", "Already logged: Press de banca" in third and "rename_gym_exercise" in third)

kg = tools.log_workout("Sentadilla", 5, 5, 100, "kg", notes="  felt   heavy  ")
expect("kilograms are kept as kilograms", "5×5 @ 100 kg" in kg and "felt heavy" in kg)
nounit = tools.log_workout("Remo", 3, 10, 20, "")
expect("an exercise with no unit anywhere yet gets the last one used", "20 kg" in nounit or "20 lb" in nounit)

expect("sets are needed", "How many sets" in tools.log_workout("Remo", 0, 10, 20, "kg"))
expect("silly numbers are refused", "whole number" in tools.log_workout("Remo", 3, 10_000, 20, "kg")
       and "between 0 and" in tools.log_workout("Remo", 3, 10, 99999, "kg") and "whole number" in tools.log_workout("Remo", 99, 10, 20, "kg"))
expect("an empty name is refused", "name of the exercise" in tools.log_workout("  ", 3, 8))
expect("a very long name is refused", "too long" in tools.log_workout("x" * 100, 3, 8))
expect("a future date is refused", "future" in tools.log_workout("Remo", 3, 8, 10, "kg", date=(TODAY + timedelta(days=2)).isoformat()))
past = tools.log_workout("Press de banca", 3, 8, 35, "lb", date=days_ago(7))
expect("a past day can be logged", f"{TODAY - timedelta(days=7):%a %d %b}" in past)

# ---------- Asking ----------

history = tools.get_gym_history("press banca")
lines = history.split("\n")
expect("the history is newest first, with ids", lines[0] == "💪 Press de banca" and lines[1].startswith("#2 ") and lines[3].startswith("#6 "))  # The backdated entry sorts by its date, not by when it was typed.
expect("the heaviest weight is shown", "Heaviest: 45 lb" in history)
expect("the limit is respected", len(tools.get_gym_history("press banca", 1).split("\n")) == 3)
expect("another spelling finds it too", tools.get_gym_history("BANCA PRESS") == history)
expect("an unknown exercise says what exists", "no workouts of 'yoga'" in tools.get_gym_history("yoga") and "Dominadas" in tools.get_gym_history("yoga"))

overview = tools.list_gym_exercises()
expect("the overview has the last entry of each exercise once",
       overview.startswith("💪 Gym") and overview.count("Press de banca") == 1 and "Press de banca: 3×10 @ 45 lb" in overview and "Dominadas: 4×6" in overview)

# ---------- Renaming and deleting ----------

expect("two names for one exercise can be merged", "Renamed Dominadas to Pull ups (1 entries)." == tools.rename_gym_exercise("dominadas", "Pull ups"))
tools.log_workout("Pull-ups", 3, 8)
expect("after the merge the new name collects the entries", len(memory.gym_entries(gym.exercise_key("Pull ups"))) == 2)
expect("renaming an unknown exercise says so", "no exercise called" in tools.rename_gym_exercise("yoga", "Pilates"))
expect("merging into an existing exercise keeps its stored name",
       "Renamed Remo to Pull ups" in (tools.log_workout("Remo", 3, 8, 20, "kg") and tools.rename_gym_exercise("remo", "pull ups")))

deleted = gym.delete_entry(2)
expect("an entry is deleted by its id and shown", deleted.startswith("Deleted #2: Press de banca") and memory.gym_entries(gym.exercise_key("press banca"), 1)[0]["id"] != 2)
expect("a missing id is explained", "No gym entry with id 999" in gym.delete_entry(999))
memory.DB_PATH.unlink(missing_ok=True)
memory.init_db()
expect("an empty log explains how to start", gym.format_overview().startswith("No workouts logged yet"))
expect("the very first weight without a unit asks for it", "Pounds (lb) or kilograms (kg)?" in tools.log_workout("Curl", 3, 10, 20, "")
       and memory.gym_entries() == [])

# ---------- Progress ----------

from datetime import date  # noqa: E402

memory.DB_PATH.unlink(missing_ok=True)
memory.init_db()
ON = date(2026, 11, 3)


def add(exercise, days, sets, reps, weight, unit):
    memory.add_gym_entry(exercise, gym.exercise_key(exercise), (ON - timedelta(days=days)).isoformat(), sets, reps, weight, unit, "")


for days, weight in ((70, 30), (50, 35), (20, 40), (3, 45)):
    add("Press de banca", days, 3, 8, weight, "lb")
add("Dominadas", 40, 3, 6, None, None)
add("Dominadas", 2, 4, 8, None, None)
add("Sentadilla", 60, 5, 5, 100, "kg")
add("Sentadilla", 40, 5, 5, 100, "kg")
add("Remo", 1, 3, 10, 20, "kg")
add("Curl", 5, 3, 10, 15, "lb")
add("Curl", 1, 3, 10, 12, "kg")

bench = gym.format_progress("press banca", ON)
expect("the evolution of the weight, with the percentage and the starting day", "Weight: 30 → 45 lb (+50.0%) since Tue 25 Aug" in bench)
expect("the heaviest weight and the number of entries", "Heaviest: 45 lb on Sat 31 Oct" in bench and "4 entries, from Tue 25 Aug to Sat 31 Oct" in bench)
expect("the volume of the last 30 days against the 30 before (sets × reps × weight)",
       "840 → 2040 lb (+142.9%)" in bench)  # (35×24)=840 before; (40+45)×24=2040 now.
expect("how long since the last time", "Last done: 3 days ago (Sat 31 Oct)" in bench)
expect("another spelling finds it", gym.format_progress("BANCA PRESS", ON) == bench)
expect("the same day says today", gym.format_progress("remo", ON + timedelta(days=1)).endswith("Last done: 2 days ago (Mon 02 Nov)")
       and gym.format_progress("remo", ON - timedelta(days=1)).endswith("Last done: today"))

bodyweight = gym.format_progress("dominadas", ON)
expect("without weights the progress is in repetitions per session", "Reps per session: 18 → 32 (+77.8%) since Thu 24 Sep" in bodyweight and "Heaviest" not in bodyweight)
expect("an exercise done once shows its weight so far", "Weight so far: 20 kg" in gym.format_progress("remo", ON) and "1 entries" in gym.format_progress("remo", ON))
expect("entries in another unit are not mixed into the weights", "(1 entries without weight or in another unit are not counted in the weights)" in gym.format_progress("curl", ON))
expect("an unknown exercise says what exists", "no workouts of 'yoga'" in gym.format_progress("yoga", ON) and "Remo" in gym.format_progress("yoga", ON))
squat = gym.format_progress("sentadilla", ON)
expect("a weight that did not change says so", "Weight: unchanged at 100 kg" in squat)

overview = gym.format_progress_overview(ON)
expect("the overview marks what went up, with the baseline day", "▲ Press de banca: 35 → 45 lb (+28.6%) since Mon 14 Sep" in overview)
expect("it marks bodyweight work in reps", "▲ Dominadas: 18 → 32 (+77.8%) reps per session since Thu 24 Sep" in overview)
expect("an unchanged weight gets an equal sign, and an exercise left for weeks is flagged",
       "= Sentadilla: unchanged at 100 kg since Fri 04 Sep (last Thu 24 Sep · 💤 40 days ago)" in overview)
expect("one entry only is said to be the first", "• Remo: first entry so far, 3×10 @ 20 kg" in overview)
expect("entries in different units are not compared", "not comparable" in overview and "Curl" in overview)
expect("a recent exercise is not flagged as forgotten", "💤" not in overview.split("Press de banca")[1].split("\n")[0])

for value in (None,):
    memory.DB_PATH.unlink(missing_ok=True)
    memory.init_db()
    expect("with nothing logged the overview explains how to start", gym.format_progress_overview(ON).startswith("No workouts logged yet"))

add("Press de banca", 1, 3, 8, 40, "lb")
add("Press de banca", 0, 3, 8, 35, "lb")
expect("a weight that went down is marked", gym.format_progress_overview(ON).splitlines()[1].startswith("▼ Press de banca: 40 → 35 lb (-12.5%)"))
expect("the tool answers one exercise or all of them", tools.get_gym_progress("press banca").startswith("📈 Press de banca")
       and tools.get_gym_progress("").startswith("📈 Progress") and tools.get_gym_progress("   ").startswith("📈 Progress"))

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All gym checks passed.")
