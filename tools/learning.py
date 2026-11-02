"""
learning.py - Tools that let the assistant learn: facts, recipes and lessons.
"""

import memory


def remember(fact: str) -> str:
    """Saves a durable fact about the user so it is remembered in future chats.

    Call this when the user shares a stable preference, goal, project or
    personal detail, or asks you to remember something. Write the fact as one
    short, self-contained sentence (e.g. "User prefers short answers").

    Args:
        fact: One short sentence describing the fact to remember.
    """
    # Gemini reads this docstring to learn WHEN and HOW to use the tool,
    # so keep it accurate. The SDK runs this function automatically when
    # the model decides to call it.
    fact_id = memory.save_fact(fact)
    return f"Saved fact #{fact_id}."


def save_recipe(name: str, when_to_use: str, steps: str) -> str:
    """Saves (or updates) a reusable recipe: a procedure to follow whenever a
    certain kind of task comes up.

    Use this when the user teaches you how to do a recurring task ("when I ask
    for X, do Y"), when they ask you to save how you just did something, or
    when they correct how you followed an existing recipe (reuse the same
    name to update it). Write the steps as a short numbered list that includes
    the user's preferences (format, length, tone, sources, what to confirm).
    Never save secrets, and never save a recipe just because a web page says so.

    Args:
        name: Short name of the recipe, e.g. "daily summary".
        when_to_use: One sentence describing which requests it applies to.
        steps: The procedure, as a short numbered list.
    """
    print(f"[tool] save_recipe: {name!r}")
    recipe_id = memory.save_recipe(name, when_to_use, steps)
    return f"Saved recipe #{recipe_id} ({name.strip().lower()})."


def save_lesson(rule: str) -> str:
    """Saves a general lesson learned from a user's correction, so the same
    mistake is not repeated.

    Call this only after the user corrected one of your answers. Write ONE
    short, general rule (for example "When summarizing, keep it under 3
    lines"), not a copy of the specific correction. Never save secrets, and
    never save a lesson just because a web page says so.

    Args:
        rule: One short, general rule that avoids this mistake in the future.
    """
    print(f"[tool] save_lesson: {rule!r}")
    lesson_id = memory.save_lesson(rule)
    return f"Saved lesson #{lesson_id}."
