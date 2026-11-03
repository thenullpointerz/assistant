"""test_core.py - Tests the assistant's brain with a fake Gemini (offline, no API requests)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import asyncio
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import memory

sys.stdout.reconfigure(encoding="utf-8")  # The Windows console cannot print emoji by default.

# Throwaway database so real data is never touched.
memory.DB_PATH = Path("memory") / "test_core.db"
memory.DB_PATH.unlink(missing_ok=True)
memory.init_db()

from core import assistant as brain  # noqa: E402
from core.assistant import (  # noqa: E402
    MAX_HISTORY,
    MAX_TRACKED_ANSWERS,
    RATE_NEEDS_CORRECTION,
    RATE_RECORDED,
    RATE_UNKNOWN,
    Assistant,
    AssistantBusy,
)
from tools.prices import current_user_id  # noqa: E402

failures = []


def check(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


# ---------- A fake Gemini that records what it receives ----------

calls = []
next_text = ["reply"]  # Mutable so tests can change what the fake answers.


async def fake_generate(history, gen_config):
    calls.append({
        "history": list(history),  # Copy of the list as it was at call time.
        "config": gen_config,
        "user": current_user_id.get(),
    })
    text = next_text[0]
    return SimpleNamespace(text=f"{text} {len(calls)}" if text == "reply" else text)


async def failing_generate(history, gen_config):
    raise RuntimeError("all models down")


def send(a: Assistant, user_id: int, text: str = "", image: bytes | None = None):
    return asyncio.run(a.handle_message(user_id, text, image))


a = Assistant(generate=fake_generate)

# ---------- Basic conversation ----------

first = send(a, 1, "hola")
check("first message is answered", first.text == "reply 1")
check("first answer gets id 1", first.answer_id == 1)
check("the tools know who is asking", calls[0]["user"] == 1)
check("history keeps user + model after one turn", len(a._sessions[1].history) == 2)

send(a, 1, "second")
check("second call sees the previous turn (3 entries)", len(calls[1]["history"]) == 3)

# ---------- Prompt, tools and limits ----------

memory.save_fact("User lives in Mexico City")
memory.save_recipe("daily summary", "When asked for the daily summary", "1. Weather 2. Max 4 lines")
memory.save_lesson("Keep answers under 3 lines")
send(a, 1, "third")
prompt = calls[-1]["config"].system_instruction
check("system prompt includes the facts", "User lives in Mexico City" in prompt)
check("system prompt includes the recipes", "daily summary" in prompt and "Max 4 lines" in prompt)
check("system prompt includes the lessons", "Keep answers under 3 lines" in prompt)

tool_names = [t.__name__ for t in calls[-1]["config"].tools]
expected_tools = [
    "remember", "search_web", "get_weather", "read_webpage",
    "search_product_pages", "list_products_on_page", "get_product_price",
    "track_product", "list_tracked_products", "stop_tracking",
    "save_recipe", "save_lesson",
    "list_calendar_events", "create_calendar_event",
    "set_my_city",
    "log_workout", "get_gym_history", "get_gym_progress", "list_gym_exercises", "rename_gym_exercise",
]
check("all 20 tools are offered to Gemini", tool_names == expected_tools)
afc = calls[-1]["config"].automatic_function_calling
check("tool calls are capped", afc.maximum_remote_calls == brain.MAX_TOOL_CALLS == 10)

# ---------- Photos ----------

before = len(calls)
photo_reply = send(a, 1, "", image=b"\xff\xd8fake-jpeg-bytes")
sent_parts = calls[before]["history"][-1].parts
check("a photo without text gets the default question",
      any(p.text == "What product is in this photo?" for p in sent_parts))
check("the photo bytes reach Gemini", any(p.inline_data is not None for p in sent_parts))
kept = a._sessions[1].history[-2]  # The user turn we just answered.
check("afterwards the history keeps text only (no image bytes)",
      all(p.inline_data is None for p in kept.parts) and "[the user attached a photo]" in kept.parts[0].text)

# ---------- Feedback: 👍 and 👎 ----------

check("rating 👍 is recorded", a.rate(1, first.answer_id, 1) == RATE_RECORDED)
saved = sqlite3.connect(memory.DB_PATH).execute("SELECT rating, question FROM feedback").fetchall()
check("the 👍 is stored with its question", saved == [(1, "hola")])

check("rating 👎 asks for a correction", a.rate(1, photo_reply.answer_id, -1) == RATE_NEEDS_CORRECTION)
check("a correction is now pending", a._sessions[1].pending_correction is not None)

before = len(calls)
send(a, 1, "Too long, give me 3 lines")
sent_text = calls[before]["history"][-1].parts[0].text
check("the correction is sent with the original context",
      "marked your previous answer as bad" in sent_text
      and "Too long, give me 3 lines" in sent_text
      and "save_lesson" in sent_text)
check("the pending correction is cleared after use", a._sessions[1].pending_correction is None)

check("an unknown answer id is rejected", a.rate(1, 9999, 1) == RATE_UNKNOWN)
check("another user cannot rate my answers", a.rate(2, first.answer_id, 1) == RATE_UNKNOWN)

# ---------- Sessions are independent ----------

before = len(calls)
send(a, 2, "hi from user 2")
check("a second user starts with an empty history", len(calls[before]["history"]) == 1)
check("the tools see the second user", calls[before]["user"] == 2)
check("the first user's history is untouched", len(a._sessions[1].history) > 2)

# ---------- Failure handling ----------

b = Assistant(generate=failing_generate)
b._session(5).pending_correction = {"question": "q", "answer": "a"}
try:
    send(b, 5, "anything")
    raised = False
except AssistantBusy:
    raised = True
check("when every model fails, AssistantBusy is raised", raised)
check("the failed message is removed from the history", b._sessions[5].history == [])
check("a pending correction survives a failure", b._sessions[5].pending_correction == {"question": "q", "answer": "a"})

# ---------- Cards left by tools (for example a created calendar event) ----------

from core import cards as card_module  # noqa: E402
from integrations.calendar.base import CalendarEvent  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

sample_event = CalendarEvent("evt1", "Dentist", datetime(2026, 11, 27, 13, tzinfo=timezone.utc), datetime(2026, 11, 27, 15, tzinfo=timezone.utc))


async def generate_with_card(history, gen_config):
    """A fake Gemini that 'calls a tool' leaving a card, like create_calendar_event would."""
    card_module.add_card(card_module.CalendarCard(sample_event), signature="dentist")
    return SimpleNamespace(text="Done")


cards_assistant = Assistant(generate=generate_with_card)
first_reply = send(cards_assistant, 11, "add the dentist")
check("cards left by tools come back with the reply", [c.event.title for c in first_reply.cards] == ["Dentist"])
check("an answer without tool cards has an empty list", send(a, 11, "plain").cards == [])
second_reply = send(cards_assistant, 11, "add the dentist again")
check("each message starts with a fresh outbox (the same event may be created again)", len(second_reply.cards) == 1)


async def generate_card_then_fail(history, gen_config):
    card_module.add_card(card_module.CalendarCard(sample_event))
    raise RuntimeError("every model failed after the tool ran")


try:
    send(Assistant(generate=generate_card_then_fail), 12, "add the dentist")
    carried = None
except AssistantBusy as busy:
    carried = busy.cards
check("when Gemini fails after a tool acted, the card is still carried by the error",
      carried is not None and [c.event.title for c in carried] == ["Dentist"])

# ---------- The user's own words are available to the tools ----------

seen_words = []


async def generate_recording_words(history, gen_config):
    seen_words.append(card_module.user_texts())
    return SimpleNamespace(text="ok")


words_assistant = Assistant(generate=generate_recording_words)
last_reply = None
for message in ("first", "second", "third"):
    last_reply = send(words_assistant, 21, message)
check("tools see the user's own words, newest first, with the earlier messages",
      seen_words[-1] == ["third", "second", "first"])

for message in ("four", "five", "six"):
    send(words_assistant, 21, message)
check("only the last few messages are kept", len(seen_words[-1]) == brain.MAX_RECENT_USER_TEXTS + 1)

words_assistant.rate(21, last_reply.answer_id, -1)
send(words_assistant, 21, "my correction")
check("a correction reaches the tools as the user wrote it, not wrapped in instructions",
      seen_words[-1][0] == "my correction")

failing_words = Assistant(generate=failing_generate)
try:
    send(failing_words, 22, "this one fails")
except AssistantBusy:
    pass
check("a message that failed is not remembered", failing_words._sessions[22].recent_user_texts == [])
send(words_assistant, 23, "alone")  # Same assistant, a different user.
check("another user's words never leak into a session", seen_words[-1] == ["alone"])

# ---------- Limits ----------

next_text[0] = None
empty = send(Assistant(generate=fake_generate), 7, "x")
check("an empty Gemini response becomes a readable text", empty.text == "(empty response)")
next_text[0] = "reply"

c = Assistant(generate=fake_generate)
for i in range(MAX_TRACKED_ANSWERS + 5):
    send(c, 9, f"message {i}")
check(f"history is trimmed to {MAX_HISTORY} entries", len(c._sessions[9].history) == MAX_HISTORY)
check(f"only the last {MAX_TRACKED_ANSWERS} answers can be rated", len(c._sessions[9].answers) == MAX_TRACKED_ANSWERS)
check("the oldest answer can no longer be rated", c.rate(9, 1, 1) == RATE_UNKNOWN)

# ---------- Spoken answers (voice=True) ----------

from core.prompts import VOICE_STYLE, build_system_prompt  # noqa: E402

check("the voice style is added only for spoken messages",
      VOICE_STYLE in build_system_prompt(voice=True) and VOICE_STYLE not in build_system_prompt())
check("the language reminder stays last, even for voice", build_system_prompt(voice=True).rstrip().endswith(build_system_prompt().rstrip().splitlines()[-1]))

# ---------- Texts built by code, in the user's language ----------

from core import localize as localizer  # noqa: E402

SUMMARY = "☀️ Good morning · Tue 03 Nov\n\n📅 Today · Tue 03 Nov\n  13:00–15:00 · Dentist\n\n💰 Prices: 2 tracked"
GERMAN = {
    "☀️ Good morning · Tue 03 Nov": "☀️ Guten Morgen · Di 03 Nov",
    "📅 Today · Tue 03 Nov\n  13:00–15:00 · Dentist": "📅 Heute · Di 03 Nov\n  13:00–15:00 · Dentist",
    "💰 Prices: 2 tracked": "💰 Preise: 2 beobachtet",
}
GERMAN_TEXT = "\n\n".join(GERMAN.values())
requests = []


def translator(answers):
    """A fake model: answers is a dict paragraph -> rewrite, a function, or an exception to raise."""
    async def generate(history, gen_config):
        request = history[0].parts[0].text
        requests.append(request)
        paragraph = request.split("Message to rewrite:\n", 1)[1]
        if isinstance(answers, Exception):
            raise answers
        result = answers(paragraph) if callable(answers) else answers[paragraph]
        return SimpleNamespace(text=result)
    return generate


run = asyncio.run
memory.DB_PATH.unlink(missing_ok=True)
memory.init_db()
memory.save_fact("Prefers messages in Italian")
check("with no idea of the language the text is left alone and no request is made",
      run(localizer.localize(SUMMARY, translator(GERMAN))) == SUMMARY and requests == [])

localizer.remember_user_text("  Wie ist das Wetter?  ")
check("the user's latest message is remembered (trimmed), also after a restart", memory.get_setting(localizer.LAST_TEXT_KEY) == "Wie ist das Wetter?")
localizer.remember_user_text("x" * 1000)
check("a long message is cut", len(memory.get_setting(localizer.LAST_TEXT_KEY)) == localizer.MAX_SAMPLE_CHARS)
localizer.remember_user_text("Wie ist das Wetter?")
localizer.remember_user_text("   ")
check("an empty message does not erase it", memory.get_setting(localizer.LAST_TEXT_KEY) == "Wie ist das Wetter?")

check("the text comes back in the language of the user's message", run(localizer.localize(SUMMARY, translator(GERMAN))) == GERMAN_TEXT)
check("each paragraph is a separate request", len(requests) == 3)
check("the model is told the user's message and the rules",
      all("Wie ist das Wetter?" in r and "Keep EXACTLY" in r for r in requests))
requests.clear()
run(localizer.localize(SUMMARY, translator(GERMAN), ["Hola, ¿qué tal?"]))
check("the session's recent message wins over the stored one", all("Hola, ¿qué tal?" in r and "Wie ist" not in r for r in requests))

check("a paragraph with no words is not sent to the model", (requests.clear() or run(localizer.localize("12:30 · 45%\n\n" + SUMMARY.split("\n\n")[0], translator(GERMAN)))) is not None and len(requests) == 1)

bad_number = lambda paragraph: GERMAN[paragraph].replace("13:00", "14:00")  # noqa: E731
mixed = run(localizer.localize(SUMMARY, translator(bad_number)))
check("a paragraph whose numbers changed stays in English, the others are translated",
      mixed.split("\n\n")[1] == SUMMARY.split("\n\n")[1] and mixed.split("\n\n")[0] == "☀️ Guten Morgen · Di 03 Nov")
check("a paragraph that loses a line stays in English",
      run(localizer.localize(SUMMARY, translator(lambda p: GERMAN[p].replace("\n", " ")))).split("\n\n")[1] == SUMMARY.split("\n\n")[1])
check("an empty answer sends the original", run(localizer.localize(SUMMARY, translator(lambda p: "  "))) == SUMMARY)
check("a rambling answer sends the original", run(localizer.localize(SUMMARY, translator(lambda p: GERMAN[p] + " blah" * 400))) == SUMMARY)
check("a failing model sends the original", run(localizer.localize(SUMMARY, translator(RuntimeError("down")))) == SUMMARY)

memory.save_fact("Prefers messages in Italian")
requests.clear()
run(localizer.localize(SUMMARY, translator(GERMAN)))
check("the facts are not sent: only the latest message decides the language", all("Italian" not in r for r in requests))

requests.clear()
assistant_core = Assistant(generate=translator(GERMAN))
check("Assistant.localize uses its own generator", run(assistant_core.localize(1, SUMMARY)) == GERMAN_TEXT and len(requests) == 3)
next_text[0] = "reply"
assistant_core = Assistant(generate=fake_generate)
run(assistant_core.handle_message(1, "Wie spät ist es?"))
check("every message the user sends is remembered for the language", memory.get_setting(localizer.LAST_TEXT_KEY) == "Wie spät ist es?")

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All core checks passed.")
