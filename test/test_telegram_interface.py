"""test_telegram_interface.py - Tests the Telegram handlers with fake updates (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import memory

sys.stdout.reconfigure(encoding="utf-8")  # The Windows console cannot print emoji by default.

# Throwaway database so real data is never touched.
memory.DB_PATH = Path("memory") / "test_telegram.db"
memory.DB_PATH.unlink(missing_ok=True)
memory.init_db()

from core.assistant import (  # noqa: E402
    RATE_NEEDS_CORRECTION,
    RATE_RECORDED,
    RATE_UNKNOWN,
    AssistantBusy,
    Reply,
)
from interfaces import telegram_bot as tb  # noqa: E402

failures = []


def check(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


run = asyncio.run
ME = tb.config.ALLOWED_USER_ID  # The authorized user.
STRANGER = ME + 1


# ---------- Fakes ----------

def make_update(user_id, text="", caption=None, photo=None):
    sent = SimpleNamespace(message_id=500)
    message = SimpleNamespace(
        text=text, caption=caption, photo=photo or [],
        reply_text=AsyncMock(return_value=sent),
    )
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id), message=message, callback_query=None)


def make_context(args=None):
    return SimpleNamespace(
        args=args or [], bot_data={}, user_data={},
        bot=SimpleNamespace(send_message=AsyncMock()),
    )


def make_photo(data: bytes):
    file = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=bytearray(data)))
    return SimpleNamespace(get_file=AsyncMock(return_value=file))


def make_button_update(user_id, data, message_id=500):
    query = SimpleNamespace(
        data=data,
        message=SimpleNamespace(message_id=message_id, reply_text=AsyncMock()),
        answer=AsyncMock(),
        edit_message_reply_markup=AsyncMock(),
    )
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id), callback_query=query), query


class FakeAssistant:
    def __init__(self):
        self.messages, self.rates = [], []
        self.busy = False
        self.answer = "answer"
        self.rate_outcome = RATE_RECORDED

    async def handle_message(self, user_id, text="", image=None, image_mime="image/jpeg"):
        self.messages.append((user_id, text, image))
        if self.busy:
            raise AssistantBusy()
        return Reply(text=self.answer, answer_id=7)

    def rate(self, user_id, answer_id, rating):
        self.rates.append((user_id, answer_id, rating))
        return self.rate_outcome


fake = FakeAssistant()
tb.assistant = fake


def last_text(update) -> str:
    return update.message.reply_text.await_args.args[0]


# ---------- Messages ----------

u, c = make_update(STRANGER, "hi"), make_context()
run(tb.reply(u, c))
check("a stranger gets no reply", not u.message.reply_text.await_count)
check("a stranger never reaches the assistant", fake.messages == [])

u, c = make_update(ME, "hola"), make_context()
run(tb.reply(u, c))
check("the authorized user's text reaches the assistant", fake.messages == [(ME, "hola", None)])
check("the answer is sent with the 👍/👎 buttons",
      u.message.reply_text.await_args.args == ("answer",)
      and u.message.reply_text.await_args.kwargs["reply_markup"] is tb.FEEDBACK_KEYBOARD)
check("the Telegram message is linked to the assistant's answer id", c.bot_data["answers"] == {500: 7})

fake.answer = "x" * 5000
u, c = make_update(ME, "long"), make_context()
run(tb.reply(u, c))
check("answers are cut to Telegram's 4096-character limit", len(last_text(u)) == 4096)
fake.answer = "answer"

fake.busy = True
u, c = make_update(ME, "busy"), make_context()
run(tb.reply(u, c))
check("when Gemini is down the user gets a friendly message", "overloaded" in last_text(u))
check("nothing is linked for a failed answer", c.bot_data.get("answers") is None)
fake.busy = False

small, big = make_photo(b"small"), make_photo(b"BIG-IMAGE")
fake.messages.clear()
u, c = make_update(ME, text=None, caption="price?", photo=[small, big]), make_context()
run(tb.reply(u, c))
check("a photo caption is used as the text", fake.messages[0][1] == "price?")
check("the largest photo size is downloaded", fake.messages[0][2] == b"BIG-IMAGE")
check("the smaller sizes are not downloaded", small.get_file.await_count == 0)

fake.messages.clear()
u, c = make_update(ME, text=None, caption=None, photo=[big]), make_context()
run(tb.reply(u, c))
check("a photo without caption sends empty text", fake.messages[0][1] == "")

c = make_context()
for i in range(tb.MAX_TRACKED_ANSWERS + 5):
    u = make_update(ME, f"m{i}")
    u.message.reply_text = AsyncMock(return_value=SimpleNamespace(message_id=i))
    run(tb.reply(u, c))
check("only the last answers keep working buttons", len(c.bot_data["answers"]) == tb.MAX_TRACKED_ANSWERS)

# ---------- Buttons ----------

fake.rates.clear()
u, q = make_button_update(ME, "fb:up")
c = make_context()
c.bot_data["answers"] = {500: 7}
run(tb.feedback_button(u, c))
check("👍 is forwarded to the assistant", fake.rates == [(ME, 7, 1)])
check("the buttons are removed after pressing", q.edit_message_reply_markup.await_args.kwargs == {"reply_markup": None})
check("👍 does not ask for a correction", q.message.reply_text.await_count == 0)

fake.rates.clear()
fake.rate_outcome = RATE_NEEDS_CORRECTION
u, q = make_button_update(ME, "fb:down")
c = make_context()
c.bot_data["answers"] = {500: 7}
run(tb.feedback_button(u, c))
check("👎 is forwarded to the assistant", fake.rates == [(ME, 7, -1)])
check("👎 asks what should have been done differently",
      "What should I have done differently?" in q.message.reply_text.await_args.args[0])

fake.rates.clear()
u, q = make_button_update(ME, "fb:up", message_id=999)
run(tb.feedback_button(u, make_context()))
check("a button on an unknown message says the answer is gone",
      "no longer have that answer" in q.message.reply_text.await_args.args[0] and fake.rates == [])

fake.rate_outcome = RATE_UNKNOWN
u, q = make_button_update(ME, "fb:up")
c = make_context()
c.bot_data["answers"] = {500: 7}
run(tb.feedback_button(u, c))
check("if the assistant forgot the answer the user is told",
      "no longer have that answer" in q.message.reply_text.await_args.args[0])

fake.rates.clear()
u, q = make_button_update(STRANGER, "fb:up")
run(tb.feedback_button(u, make_context()))
check("a stranger's button press is ignored", q.answer.await_count == 0 and fake.rates == [])

# ---------- Commands (facts, recipes, lessons) ----------

def command(fn, user_id=ME, args=None):
    u, c = make_update(user_id), make_context(args)
    run(fn(u, c))
    return u, c


u, _ = command(tb.facts_command)
check("/facts when empty", last_text(u) == "I don't remember anything yet.")
memory.save_fact("Likes pizza")
u, _ = command(tb.facts_command)
check("/facts lists the saved fact with its id", last_text(u) == "1: Likes pizza")
u, _ = command(tb.facts_command, STRANGER)
check("/facts ignores strangers", u.message.reply_text.await_count == 0)

u, _ = command(tb.forget_command)
check("/forget without id shows the usage", last_text(u).startswith("Usage: /forget"))
u, _ = command(tb.forget_command, args=["abc"])
check("/forget with a non-number shows the usage", last_text(u).startswith("Usage: /forget"))
u, _ = command(tb.forget_command, args=["99"])
check("/forget with an unknown id", last_text(u) == "No fact with that id.")
u, _ = command(tb.forget_command, args=["1"])
check("/forget deletes the fact", last_text(u) == "Forgotten." and memory.list_facts() == [])

u, _ = command(tb.recipes_command)
check("/recipes when empty", last_text(u) == "I have no recipes yet.")
memory.save_recipe("daily summary", "daily request", "1. weather")
u, _ = command(tb.recipes_command)
check("/recipes lists the recipe", "1: daily summary" in last_text(u) and "when: daily request" in last_text(u))
u, _ = command(tb.delrecipe_command, args=["1"])
check("/delrecipe deletes it", last_text(u) == "Deleted." and memory.list_recipes() == [])
u, _ = command(tb.delrecipe_command)
check("/delrecipe without id shows the usage", last_text(u).startswith("Usage: /delrecipe"))

u, _ = command(tb.lessons_command)
check("/lessons when empty", last_text(u) == "I have no lessons yet.")
memory.save_lesson("Be brief")
u, _ = command(tb.lessons_command)
check("/lessons lists the lesson", last_text(u) == "1: Be brief")
u, _ = command(tb.dellesson_command, args=["1"])
check("/dellesson deletes it", last_text(u) == "Deleted." and memory.list_lessons() == [])
u, _ = command(tb.dellesson_command, args=["1"])
check("/dellesson with an unknown id", last_text(u) == "No lesson with that id.")

u, _ = command(tb.help_command)
text = last_text(u)
check("/help lists every command", all(f"/{name}" in text for name, _, _ in tb.COMMANDS))
check("/help lists every natural-language example", all(example in text for example in tb.NATURAL_EXAMPLES))

# ---------- Price checks ----------

drop = {
    "watch_id": 1, "user_id": ME, "title": "Product A", "url": "https://shop/a",
    "price": 900.0, "currency": "MXN", "previous": 1000.0, "reference": 1000.0, "dropped": True,
}
broken = {"watch_id": 2, "user_id": ME, "title": "Product B", "url": "https://shop/b", "error": "blocked"}

tb.run_price_check = AsyncMock(return_value=[drop, broken])
u, c = make_update(ME), make_context(["1"])
run(tb.checkprices_command(u, c))
check("/checkprices 1 checks only that product", tb.run_price_check.await_args.args == (1,))
check("the drop alert is sent to the owner",
      c.bot.send_message.await_args.kwargs["chat_id"] == ME
      and c.bot.send_message.await_args.kwargs["text"].startswith("Price drop: Product A"))
replies = [call.args[0] for call in u.message.reply_text.await_args_list]
check("/checkprices says it is working", replies[0] == "Checking prices...")
check("/checkprices shows a summary with errors too", "#1 Product A: 900.00 MXN (was 1,000.00)" in replies[1] and "#2 Product B: could not read" in replies[1])

u, c = make_update(ME), make_context()
run(tb.checkprices_command(u, c))
check("/checkprices without id checks everything", tb.run_price_check.await_args.args == (None,))

tb.run_price_check = AsyncMock(return_value=[])
u, c = make_update(ME), make_context(["6"])
run(tb.checkprices_command(u, c))
check("/checkprices with an unknown id", last_text(u) == "No tracked product with that id.")
u, c = make_update(ME), make_context()
run(tb.checkprices_command(u, c))
check("/checkprices with nothing tracked", last_text(u) == "You are not tracking any product yet.")

tb.run_due_price_check = AsyncMock(return_value=None)
c = make_context()
run(tb.price_check_job(c))
check("the scheduled job does nothing when no check is due", c.bot.send_message.await_count == 0)

tb.run_due_price_check = AsyncMock(return_value=[drop])
c = make_context()
run(tb.price_check_job(c))
check("the scheduled job sends the alert when a price dropped", c.bot.send_message.await_count == 1)

tb.run_due_price_check = AsyncMock(side_effect=RuntimeError("network down"))
c = make_context()
try:
    run(tb.price_check_job(c))
    survived = True
except Exception:
    survived = False
check("a failing scheduled check never crashes the bot", survived)

# ---------- Startup ----------

app = SimpleNamespace(bot=SimpleNamespace(set_my_commands=AsyncMock()))
run(tb.post_init(app))
published = [command.command for command in app.bot.set_my_commands.await_args.args[0]]
check("the command menu is published to Telegram", published == [name for name, _, _ in tb.COMMANDS])

original_token = tb.config.TELEGRAM_TOKEN
tb.config.TELEGRAM_TOKEN = ""
try:
    tb.build_application()
    exited = False
except SystemExit:
    exited = True
check("a missing TELEGRAM_TOKEN stops the bot with a clear message", exited)

tb.config.TELEGRAM_TOKEN = "123456:TEST-TOKEN"
application = tb.build_application()
tb.config.TELEGRAM_TOKEN = original_token
handlers = application.handlers[0]
commands = {cmd for h in handlers if type(h).__name__ == "CommandHandler" for cmd in h.commands}
check("every command is registered",
      commands == {"help", "start", "facts", "forget", "recipes", "delrecipe", "lessons", "dellesson", "checkprices"})
check("buttons and messages are registered",
      {type(h).__name__ for h in handlers} >= {"CallbackQueryHandler", "MessageHandler"})
check("the price check job is scheduled", [j.name for j in application.job_queue.jobs()] == ["price_check_job"])

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All Telegram interface checks passed.")
