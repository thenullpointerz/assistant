"""test_telegram_interface.py - Tests the Telegram handlers with fake updates (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import asyncio
import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import memory

sys.stdout.reconfigure(encoding="utf-8")  # The Windows console cannot print emoji by default.

# Throwaway database so real data is never touched.
memory.DB_PATH = Path("memory") / "test_telegram.db"
memory.DB_PATH.unlink(missing_ok=True)
memory.init_db()

from pricewatch import storage as pw_storage  # noqa: E402

pw_storage.DB_PATH = Path("memory") / "test_telegram_pricewatch.db"  # Same for the price database.
pw_storage.DB_PATH.unlink(missing_ok=True)
pw_storage.init_db()

from core.assistant import (  # noqa: E402
    RATE_NEEDS_CORRECTION,
    RATE_RECORDED,
    RATE_UNKNOWN,
    AssistantBusy,
    Reply,
)
from core.transcribe import TranscriptionError  # noqa: E402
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


def make_voice(duration=5, file_size=1000, mime_type="audio/ogg", data=b"OGG-BYTES"):
    file = SimpleNamespace(download_as_bytearray=AsyncMock(return_value=bytearray(data)))
    return SimpleNamespace(
        duration=duration, file_size=file_size, mime_type=mime_type,
        get_file=AsyncMock(return_value=file),
    )


def make_voice_update(user_id, voice=None, audio=None):
    sent = SimpleNamespace(message_id=500)
    message = SimpleNamespace(
        text=None, caption=None, photo=[], voice=voice, audio=audio,
        reply_text=AsyncMock(return_value=sent),
    )
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id), message=message, callback_query=None)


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
        self.messages, self.rates, self.localized = [], [], []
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

    async def localize(self, user_id, text):
        self.localized.append((user_id, text))
        return "[" + text + "]"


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

# ---------- Voice notes ----------

tb.transcribe = AsyncMock(return_value="hola mundo")


def voice_texts(update) -> list[str]:
    return [call.args[0] for call in update.message.reply_text.await_args_list]


fake.messages.clear()
voice = make_voice()
u, c = make_voice_update(STRANGER, voice=voice), make_context()
run(tb.voice_reply(u, c))
check("a stranger's voice note is ignored", u.message.reply_text.await_count == 0
      and tb.transcribe.await_count == 0 and voice.get_file.await_count == 0)

u, c = make_voice_update(ME, voice=voice), make_context()
run(tb.voice_reply(u, c))
check("a voice note is downloaded and transcribed as OGG",
      tb.transcribe.await_args.args == (b"OGG-BYTES", "voice.ogg", "audio/ogg"))
check("the transcription is shown to the user first", voice_texts(u)[0] == "🎤 hola mundo")
check("the transcribed text reaches the assistant like a typed message", fake.messages == [(ME, "hola mundo", None)])
check("the answer comes with the 👍/👎 buttons and is linked for feedback",
      voice_texts(u)[1] == "answer"
      and u.message.reply_text.await_args.kwargs["reply_markup"] is tb.FEEDBACK_KEYBOARD
      and c.bot_data["answers"] == {500: 7})

u, c = make_voice_update(ME, audio=make_voice(mime_type="audio/mpeg", data=b"MP3")), make_context()
run(tb.voice_reply(u, c))
check("an uploaded mp3 keeps its format", tb.transcribe.await_args.args == (b"MP3", "voice.mp3", "audio/mpeg"))

u, c = make_voice_update(ME, voice=make_voice(mime_type=None)), make_context()
run(tb.voice_reply(u, c))
check("a missing mime type defaults to OGG (Telegram voice notes)", tb.transcribe.await_args.args[1:] == ("voice.ogg", "audio/ogg"))

u, c = make_voice_update(ME, voice=make_voice(duration=timedelta(seconds=7))), make_context()
run(tb.voice_reply(u, c))
check("a duration given as timedelta also works", voice_texts(u)[0] == "🎤 hola mundo")

transcribe_calls = tb.transcribe.await_count
u, c = make_voice_update(ME, voice=make_voice(duration=tb.MAX_VOICE_SECONDS + 1)), make_context()
run(tb.voice_reply(u, c))
check("audio just over the limit is refused", "too long" in last_text(u) and tb.transcribe.await_count == transcribe_calls)

u, c = make_voice_update(ME, voice=make_voice(duration=timedelta(seconds=tb.MAX_VOICE_SECONDS + 60))), make_context()
run(tb.voice_reply(u, c))
check("a too-long timedelta duration is refused too", "too long" in last_text(u) and tb.transcribe.await_count == transcribe_calls)

u, c = make_voice_update(ME, voice=make_voice(duration=tb.MAX_VOICE_SECONDS)), make_context()
run(tb.voice_reply(u, c))
check("audio exactly at the limit is accepted", tb.transcribe.await_count == transcribe_calls + 1)

transcribe_calls = tb.transcribe.await_count
u, c = make_voice_update(ME, voice=make_voice(file_size=tb.MAX_VOICE_BYTES + 1)), make_context()
run(tb.voice_reply(u, c))
check("a file too big to download is refused", "too big" in last_text(u) and tb.transcribe.await_count == transcribe_calls)

fake.messages.clear()
tb.transcribe = AsyncMock(side_effect=TranscriptionError("the transcription service is busy"))
u, c = make_voice_update(ME, voice=make_voice()), make_context()
run(tb.voice_reply(u, c))
check("a transcription failure is explained to the user",
      last_text(u) == "I could not understand the audio: the transcription service is busy.")
check("and the assistant is not called", fake.messages == [])

tb.transcribe = AsyncMock(return_value="")
u, c = make_voice_update(ME, voice=make_voice()), make_context()
run(tb.voice_reply(u, c))
check("silence gives a clear message", last_text(u) == "I could not hear any words in that audio." and fake.messages == [])

tb.transcribe = AsyncMock(return_value="hola mundo")
fake.busy = True
u, c = make_voice_update(ME, voice=make_voice()), make_context()
run(tb.voice_reply(u, c))
check("if Gemini is down the user still sees what was understood",
      voice_texts(u) == ["🎤 hola mundo", "Gemini is overloaded right now. Try again in a minute."])
fake.busy = False

# ---------- Buttons ----------

fake.rates.clear()
u, q = make_button_update(ME, "fb:up")
c = make_context()
c.bot_data["answers"] = {500: 7}
run(tb.feedback_button(u, c))
check("👍 is forwarded to the assistant", fake.rates == [(ME, 7, 1)])
check("the buttons are removed after pressing", q.edit_message_reply_markup.await_args.kwargs == {"reply_markup": None})
check("👍 does not ask for a correction", q.message.reply_text.await_count == 0)
check("👍 shows a visible popup", q.answer.await_args.args == ("👍 Thanks, noted!",))

fake.rates.clear()
fake.rate_outcome = RATE_NEEDS_CORRECTION
u, q = make_button_update(ME, "fb:down")
c = make_context()
c.bot_data["answers"] = {500: 7}
run(tb.feedback_button(u, c))
check("👎 is forwarded to the assistant", fake.rates == [(ME, 7, -1)])
check("👎 shows a popup too", q.answer.await_args.args == ("👎 Noted",))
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

# ---------- Calendar cards and the Undo button ----------

from datetime import datetime, timezone  # noqa: E402

from core.cards import CalendarCard, format_calendar_card  # noqa: E402
from integrations.calendar import CalendarError, use_calendar  # noqa: E402
from integrations.calendar.base import Calendar, CalendarEvent  # noqa: E402


class DeletingCalendar(Calendar):
    """Only delete_event matters here: it records what it was asked to remove."""

    def __init__(self):
        self.deleted, self.fail_with = [], None

    def timezone(self): return "UTC"
    def list_events(self, start, end): return []
    def create_event(self, *args, **kwargs): raise NotImplementedError

    def delete_event(self, event_id):
        if self.fail_with:
            raise CalendarError(self.fail_with)
        self.deleted.append(event_id)


deleting = DeletingCalendar()
use_calendar(deleting)
event = CalendarEvent("evt-42@google.com", "Dentist", datetime(2026, 11, 27, 13, tzinfo=timezone.utc),
                      datetime(2026, 11, 27, 15, tzinfo=timezone.utc), reminders_minutes=[4320])
card = CalendarCard(event)


class CardAssistant(FakeAssistant):
    """Answers like the fake one, and also hands back a created-event card."""

    async def handle_message(self, user_id, text="", image=None, image_mime="image/jpeg"):
        result = await super().handle_message(user_id, text, image)
        if self.busy:
            return result
        return Reply(text=result.text, answer_id=result.answer_id, cards=[card])


real_fake = tb.assistant
card_fake = CardAssistant()
tb.assistant = card_fake

u, c = make_update(ME, "add the dentist"), make_context()
run(tb.reply(u, c))
texts = voice_texts(u)
check("the answer comes first and the event card second", texts == ["answer", format_calendar_card(card)])
card_markup = u.message.reply_text.await_args.kwargs["reply_markup"]
button = card_markup.inline_keyboard[0][0]
check("the card has an Undo button with a short callback", button.text == "↩" and button.callback_data.startswith("cal:undo:")
      and len(button.callback_data.encode()) <= 64)
token = button.callback_data.removeprefix("cal:undo:")
check("the button token is linked to the created event", c.bot_data["undo"][token] == {"event_id": "evt-42@google.com", "title": "Dentist"})
check("the answer keeps its own 👍/👎 buttons", u.message.reply_text.await_args_list[0].kwargs["reply_markup"] is tb.FEEDBACK_KEYBOARD)


def undo_update(user_id, data):
    query = SimpleNamespace(
        data=data, message=SimpleNamespace(message_id=600, reply_text=AsyncMock()),
        answer=AsyncMock(), edit_message_reply_markup=AsyncMock(), edit_message_text=AsyncMock(),
    )
    return SimpleNamespace(effective_user=SimpleNamespace(id=user_id), callback_query=query), query


uu, query = undo_update(ME, f"cal:undo:{token}")
run(tb.undo_button(uu, c))
check("pressing ↩ deletes that event from the calendar", deleting.deleted == ["evt-42@google.com"])
check("and the card becomes a 'Deleted' note without the button", query.edit_message_text.await_args.args == ("↩ Deleted: Dentist",))
check("the used token is forgotten", token not in c.bot_data["undo"])

uu, query = undo_update(ME, f"cal:undo:{token}")
run(tb.undo_button(uu, c))
check("pressing it again does not delete anything twice", deleting.deleted == ["evt-42@google.com"]
      and "no longer have that event" in query.message.reply_text.await_args.args[0])

u, c = make_update(ME, "add the dentist"), make_context()
run(tb.reply(u, c))
token = u.message.reply_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data.removeprefix("cal:undo:")
deleting.fail_with = "refused: that event was not created by the assistant"
uu, query = undo_update(ME, f"cal:undo:{token}")
run(tb.undo_button(uu, c))
check("a calendar failure is explained and the button stays usable",
      "I could not delete it: refused" in query.message.reply_text.await_args.args[0]
      and token in c.bot_data["undo"] and query.edit_message_text.await_count == 0)
deleting.fail_with = None

uu, query = undo_update(STRANGER, f"cal:undo:{token}")
before = list(deleting.deleted)
run(tb.undo_button(uu, c))
check("a stranger cannot undo anything", deleting.deleted == before and query.answer.await_count == 0)

c = make_context()
for number in range(tb.MAX_UNDO_BUTTONS + 5):
    run(tb.send_cards(make_update(ME).message, c, [card]))
check("only the most recent cards keep a working Undo button", len(c.bot_data["undo"]) == tb.MAX_UNDO_BUTTONS)

card_fake.busy = True
u, c = make_update(ME, "add the dentist"), make_context()
card_fake.cards_on_busy = [card]


async def busy_with_cards(user_id, text="", image=None, image_mime="image/jpeg"):
    raise AssistantBusy("down", [card])


card_fake.handle_message = busy_with_cards
run(tb.reply(u, c))
check("if Gemini fails after an event was created, the user still sees the card",
      voice_texts(u) == ["Gemini is overloaded right now. Try again in a minute.", format_calendar_card(card)])
card_fake.busy = False

tb.assistant = CardAssistant()
tb.transcribe = AsyncMock(return_value="add the dentist")
u, c = make_voice_update(ME, voice=make_voice()), make_context()
run(tb.voice_reply(u, c))
check("a voice note shows the event card too", voice_texts(u) == ["🎤 add the dentist", "answer", format_calendar_card(card)])

tb.assistant = real_fake
use_calendar(None)

# ---------- /tracked (straight from the database, no AI) ----------

u, _ = command(tb.tracked_command)
check("/tracked when nothing is tracked", last_text(u) == "You are not tracking any product yet.")

first = pw_storage.add_watch(ME, "https://shop/a", "Product A")
second = pw_storage.add_watch(ME, "https://shop/b", "Product B 10.9 kg")
pw_storage.delete_watch(ME, first)  # Ids are never reused: the survivor is not "#1".
pw_storage.record_price(second, 3345.0, "MXN")
pw_storage.add_watch(STRANGER, "https://shop/other", "Somebody else's product")

u, _ = command(tb.tracked_command)
shown = last_text(u)
check("/tracked shows the real id, not a 1..n position",
      second != 1 and shown.startswith(f"#{second} Product B 10.9 kg - 3,345.00 MXN"))
check("/tracked shows the product link", "https://shop/b" in shown)
check("/tracked never shows other users' products", "Somebody else" not in shown)
u, _ = command(tb.tracked_command, STRANGER)
check("/tracked ignores strangers", u.message.reply_text.await_count == 0)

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

# ---------- /weblink (one-time sign-in link for the web app) ----------

tb.web_auth.DB_PATH = Path("memory") / "test_telegram_web.db"
tb.web_auth.DB_PATH.unlink(missing_ok=True)

u, c = make_update(ME), make_context()
run(tb.weblink_command(u, c))
link_text = last_text(u)
code = link_text.split("code=")[-1].replace("</code>", "").strip()
check("/weblink sends the sign-in link", f"{tb.config.WEB_PUBLIC_URL}/login?code=" in link_text and len(code) >= 20)
check("/weblink puts the link in monospace so it can be tapped to copy",
      u.message.reply_text.await_args.kwargs.get("parse_mode") == "HTML" and "<code>http" in link_text)
check("/weblink turns the link preview off (a preview would visit it)",
      u.message.reply_text.await_args.kwargs.get("disable_web_page_preview") is True)
check("the code in the link really signs in, once",
      tb.web_auth.exchange_code(code) is not None and tb.web_auth.exchange_code(code) is None)
u, _ = command(tb.weblink_command, STRANGER)
check("/weblink ignores strangers", u.message.reply_text.await_count == 0)

# ---------- /untrack, /agenda, /summary, /status and the morning job ----------

from unittest.mock import patch  # noqa: E402

u, _ = command(tb.untrack_command)
check("/untrack without an id explains how to use it", "Usage: /untrack" in last_text(u))
with patch.object(tb.briefing, "untrack", return_value="Stopped tracking #3 X.") as fake_untrack:
    u, _ = command(tb.untrack_command, ME, ["3"])
    check("/untrack passes your user and the id", fake_untrack.call_args.args == (ME, 3) and last_text(u) == "[Stopped tracking #3 X.]")
    u, _ = command(tb.untrack_command, STRANGER, ["3"])
    check("/untrack ignores strangers", u.message.reply_text.await_count == 0 and fake_untrack.call_count == 1)

with patch.object(tb.briefing, "format_agenda", return_value="AGENDA") as fake_agenda:
    u, _ = command(tb.agenda_command)
    check("/agenda shows today and tomorrow by default", last_text(u) == "[AGENDA]" and fake_agenda.call_args.args == (tb.briefing.DEFAULT_AGENDA_DAYS,))
    u, _ = command(tb.agenda_command, ME, ["7"])
    check("/agenda 7 asks for seven days", fake_agenda.call_args.args == (7,))
    u, _ = command(tb.agenda_command, STRANGER)
    check("/agenda ignores strangers", u.message.reply_text.await_count == 0)
with patch.object(tb.briefing, "format_agenda", side_effect=tb.CalendarError("not configured")):
    u, _ = command(tb.agenda_command)
    check("/agenda explains a calendar problem", last_text(u) == "[Calendar problem: not configured]")

PLACE = {"name": "Guadalajara", "country": "Mexico", "admin1": "Jalisco", "latitude": 20.6, "longitude": -103.3, "timezone": "America/Mexico_City"}
with patch.object(tb.location, "set_place", return_value=PLACE) as fake_set:
    u, _ = command(tb.city_command, ME, ["Guadalajara"])
    check("/city saves the city and says which place it found", fake_set.call_args.args == ("Guadalajara",)
          and last_text(u) == "Saved: you are in Guadalajara, Jalisco, Mexico (time zone America/Mexico_City).")
    u, _ = command(tb.city_command, ME, ["Guadalajara,", "Spain"])
    check("/city accepts several words", fake_set.call_args.args == ("Guadalajara, Spain",))
    u, _ = command(tb.city_command, STRANGER, ["Madrid"])
    check("/city ignores strangers", u.message.reply_text.await_count == 0 and fake_set.call_count == 2)
with patch.object(tb.location, "set_place", side_effect=LookupError("x")):
    u, _ = command(tb.city_command, ME, ["Atlantis"])
    check("/city explains an unknown city", "could not find a city called 'Atlantis'" in last_text(u))
with patch.object(tb.location, "set_place", side_effect=ValueError("That is too long to be a city name.")):
    u, _ = command(tb.city_command, ME, ["x"])
    check("/city passes on a readable refusal", last_text(u) == "That is too long to be a city name.")
with patch.object(tb.location, "set_place", side_effect=RuntimeError("secret detail")):
    u, _ = command(tb.city_command, ME, ["Madrid"])
    check("/city hides unexpected errors", "secret" not in last_text(u) and "try again" in last_text(u).lower())
with patch.object(tb.briefing, "home_city", return_value=(PLACE, "the city you told me")):
    u, _ = command(tb.city_command)
    check("/city alone shows the city in use and where it comes from", "Guadalajara, Jalisco, Mexico (from the city you told me)" in last_text(u))
with patch.object(tb.briefing, "home_city", return_value=(None, "")):
    u, _ = command(tb.city_command)
    check("/city alone says when it does not know", "do not know your city" in last_text(u))
with patch.object(tb.location, "clear_place", return_value=True):
    u, _ = command(tb.city_command, ME, ["reset"])
    check("/city reset forgets it", last_text(u).startswith("Forgotten"))

memory.add_gym_entry("Press de banca", "banca pres", "2026-11-03", 3, 8, 40.0, "lb", "")
u, _ = command(tb.gym_command)
check("/gym lists the last entry of each exercise, in your language", last_text(u).startswith("[💪 Gym\nPress de banca: 3×8 @ 40 lb"))
u, _ = command(tb.gym_command, ME, ["press", "banca"])
check("/gym <exercise> shows its history", last_text(u).startswith("[💪 Press de banca\n#1 ") and "Heaviest: 40 lb" in last_text(u))
u, _ = command(tb.gym_command, STRANGER)
check("/gym ignores strangers", u.message.reply_text.await_count == 0)
memory.add_gym_entry("Press de banca", "banca pres", "2026-10-01", 3, 8, 35.0, "lb", "")
u, _ = command(tb.progress_command)
check("/progress shows all exercises, in your language", last_text(u).startswith("[📈 Progress"))
u, _ = command(tb.progress_command, ME, ["press", "banca"])
check("/progress <exercise> shows that exercise", last_text(u).startswith("[📈 Press de banca") and "Weight: 35 → 40 lb" in last_text(u))
u, _ = command(tb.progress_command, STRANGER)
check("/progress ignores strangers", u.message.reply_text.await_count == 0)
u, _ = command(tb.gymdel_command)
check("/gymdel without an id explains how to use it", "Usage: /gymdel" in last_text(u))
u, _ = command(tb.gymdel_command, STRANGER, ["1"])
check("/gymdel ignores strangers and deletes nothing", u.message.reply_text.await_count == 0 and len(memory.gym_entries()) == 2)
u, _ = command(tb.gymdel_command, ME, ["1"])
check("/gymdel deletes the entry and says which", "Deleted #1: Press de banca" in last_text(u) and len(memory.gym_entries()) == 1)
u, _ = command(tb.gymdel_command, ME, ["99"])
check("/gymdel with an unknown id says so", "No gym entry with id 99" in last_text(u))

with patch.object(tb.briefing, "build_morning_summary", return_value="SUMMARY"):
    u, _ = command(tb.summary_command)
    check("/summary sends the summary now, in your language", last_text(u) == "[SUMMARY]")
with patch.object(tb.briefing, "format_status", return_value="STATUS"):
    u, _ = command(tb.status_command)
    check("/status sends the status, in your language", last_text(u) == "[STATUS]")
    u, _ = command(tb.status_command, STRANGER)
    check("/status ignores strangers", u.message.reply_text.await_count == 0)

with patch.object(tb.briefing, "summary_is_due", return_value=False),         patch.object(tb.briefing, "build_morning_summary") as build:
    c = make_context()
    run(tb.morning_summary_job(c))
    check("the morning job does nothing when it is not due", build.call_count == 0 and c.bot.send_message.await_count == 0)

with patch.object(tb.briefing, "summary_is_due", return_value=True),         patch.object(tb.briefing, "build_morning_summary", return_value="GOOD MORNING"),         patch.object(tb.briefing, "mark_summary_sent") as mark:
    c = make_context()
    run(tb.morning_summary_job(c))
    check("the morning job sends the summary to you and marks it sent",
          c.bot.send_message.await_args.kwargs == {"chat_id": ME, "text": "[GOOD MORNING]"} and mark.call_count == 1)
    c = make_context()
    c.bot.send_message = AsyncMock(side_effect=RuntimeError("network down"))
    mark.reset_mock()
    run(tb.morning_summary_job(c))
    check("a failed send is not marked as sent, so it is retried", mark.call_count == 0)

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
      commands == {"help", "start", "facts", "forget", "recipes", "delrecipe", "lessons", "dellesson", "tracked", "checkprices", "weblink", "untrack", "agenda", "summary", "status", "city", "gym", "progress", "gymdel"})
check("buttons and messages are registered",
      {type(h).__name__ for h in handlers} >= {"CallbackQueryHandler", "MessageHandler"})
check("feedback and Undo buttons each have their handler",
      sum(type(h).__name__ == "CallbackQueryHandler" for h in handlers) == 2)
check("text/photo and voice/audio each have their message handler",
      sum(type(h).__name__ == "MessageHandler" for h in handlers) == 2)
check("the price check and morning summary jobs are scheduled", sorted(j.name for j in application.job_queue.jobs()) == ["morning_summary_job", "price_check_job"])

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All Telegram interface checks passed.")
