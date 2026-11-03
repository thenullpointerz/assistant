"""
localize.py - Puts the texts that code builds into the language the user speaks.

The agenda, the morning summary and the status are assembled by code in English. Before they are
sent, Gemini rewrites them in the language of the user's latest message (or in the language that
message asks for). Nothing to configure: speak German tomorrow and they come in
German. If the model fails or changes anything but the words, the original English text is sent.
"""

import asyncio
import re

from google.genai import types

import memory

LAST_TEXT_KEY = "last_user_text"
MAX_SAMPLE_CHARS = 300

INSTRUCTIONS = (
    "You translate short status messages. Rewrite the WHOLE message, every line, in the language of "
    "the user's latest message. Only if that message itself asks for a language (for example 'in "
    "German'), use that language. If the message is already in that language, return it unchanged. Translate only the words (labels, sentences, day and month names). Keep EXACTLY the "
    "same: every number, time and date value, emoji, symbol, #id, product name, event title, exercise name, place "
    "name, URL, the line breaks and the order of the lines. Lines full of numbers (weather, prices) "
    "must be translated too: translate their words, for example 'feels like', 'today', 'rain', "
    "'tracked', 'no changes since yesterday'. Do not add or remove anything. "
    "Answer with the rewritten message only."
)


def remember_user_text(text: str) -> None:
    """Keeps the user's latest message (short), so the language is known even after a restart."""
    text = (text or "").strip()
    if text:
        memory.set_setting(LAST_TEXT_KEY, text[:MAX_SAMPLE_CHARS])


def _numbers(text: str) -> list[str]:
    return sorted(re.findall(r"\d+", text))


def _faithful(original: str, rewritten: str) -> bool:
    """True if the rewrite kept every number and the line structure (the data must not change)."""
    return (
        bool(rewritten.strip())
        and _numbers(original) == _numbers(rewritten)
        and original.count("\n") == rewritten.count("\n")
        and len(rewritten) <= 3 * len(original) + 200
    )


async def localize(text: str, generate, recent_texts: list[str] | None = None) -> str:
    """The text in the user's language. Never raises: on any problem the original text is returned.

    Each paragraph is rewritten on its own (in parallel): a small model is far more reliable with a
    few lines than with a whole message, and a paragraph that goes wrong falls back to English alone.
    """
    sample = (recent_texts or [None])[0] or memory.get_setting(LAST_TEXT_KEY)
    if not sample:
        return text  # Nothing says which language: keep it as it is.
    paragraphs = text.split("\n\n")
    done = await asyncio.gather(*(_rewrite(part, generate, sample) for part in paragraphs))
    return "\n\n".join(done)


async def _rewrite(text: str, generate, sample: str) -> str:
    """One paragraph in the user's language, or unchanged if anything goes wrong."""
    if not re.search(r"[^\W\d_]{3}", text):
        return text  # No words at all (only numbers and symbols): nothing to translate.
    request = (
        f"{INSTRUCTIONS}\n\n"
        f"The user's latest message: {sample}\n\n"
        f"Message to rewrite:\n{text}"
    )
    try:
        response = await generate(
            [types.Content(role="user", parts=[types.Part(text=request)])],
            types.GenerateContentConfig(temperature=0),
        )
        rewritten = (response.text or "").strip()
    except Exception as error:
        print(f"Localizing failed, sending the original: {error!r}"[:300])
        return text
    if not _faithful(text, rewritten):
        print("Localizing changed the data, sending the original")
        return text
    return rewritten
