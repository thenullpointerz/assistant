"""
gym.py - Tools for the workout log. The texts they return are built by code: quote them exactly.
"""

from core import gym


def log_workout(exercise: str, sets: int, reps: int = 0, weight: float = 0, unit: str = "",
                date: str = "", notes: str = "") -> str:
    """Saves a gym exercise the user did: what, how many sets and reps, and the weight.

    Use it when the user says what they did at the gym ("hoy hice press de banca, 3 series de 8
    con 40 libras"). Reuse the exercise name the user used before (see list_gym_exercises) so the
    history stays together. Leave reps, weight and unit empty (0 or "") when the user did not say
    them. The unit is "lb" or "kg" as the user said it: never convert it. If a weight comes without
    a unit and you cannot tell, ask the user. Different weights in one session are separate calls.
    Do not call it twice for the same thing.

    Args:
        exercise: Name of the exercise, e.g. "Press de banca".
        sets: Number of sets (series).
        reps: Repetitions per set, or 0 if not said.
        weight: Weight used, or 0 for bodyweight or if not said.
        unit: "lb" or "kg" (pounds, libras, kilos...), or "" if no weight.
        date: Day of the workout as YYYY-MM-DD, empty for today.
        notes: A short note the user added, or "".
    """
    print(f"[tool] log_workout: {exercise!r} {sets}x{reps} {weight} {unit!r} {date!r}")
    try:
        return gym.log_workout(exercise, sets, reps, weight, unit, date, notes)
    except gym.GymError as error:
        return str(error)


def get_gym_history(exercise: str, limit: int = 5) -> str:
    """Looks up what the user did in an exercise: the latest entries and the heaviest weight.

    Use it for "what weight did I use in bench press last time?" or "how many sets did I do?".
    Answer from the result and quote its numbers exactly; the first entry is the latest.

    Args:
        exercise: Name of the exercise (any spelling the user uses is matched).
        limit: How many entries to show, newest first (1 to 10).
    """
    print(f"[tool] get_gym_history: {exercise!r}")
    return gym.format_history(exercise, limit)


def get_gym_progress(exercise: str = "") -> str:
    """Shows the user's progress: how an exercise evolved, or all of them at once.

    Use it for "how am I doing in bench press?", "my progress", "am I getting stronger?".
    With an exercise: first and latest weight, the change in %, heaviest, volume this month vs the
    month before, and days since the last time. With no exercise: every exercise marked as up,
    down or equal, and the ones not done for weeks. The numbers are computed by code: quote them
    exactly and do not do your own arithmetic.

    Args:
        exercise: Name of the exercise, or "" for all of them.
    """
    print(f"[tool] get_gym_progress: {exercise!r}")
    return gym.format_progress(exercise) if exercise.strip() else gym.format_progress_overview()


def list_gym_exercises() -> str:
    """Lists every exercise the user has logged, with its latest entry.

    Use it to see the names already in use before logging, or for "what have I logged?".
    """
    print("[tool] list_gym_exercises")
    return gym.format_overview()


def rename_gym_exercise(old_name: str, new_name: str) -> str:
    """Renames an exercise (or merges it into another one) when two names mean the same exercise.

    Args:
        old_name: The name it is logged under now.
        new_name: The name to use from now on.
    """
    print(f"[tool] rename_gym_exercise: {old_name!r} -> {new_name!r}")
    try:
        return gym.rename_exercise(old_name, new_name)
    except gym.GymError as error:
        return str(error)
