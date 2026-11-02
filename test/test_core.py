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
]
check("all 12 tools are offered to Gemini", tool_names == expected_tools)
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

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All core checks passed.")
