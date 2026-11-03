"""
telegram_bot.py - Telegram interface for the assistant.

It only translates between Telegram and the core: it receives updates, calls
the Assistant and shows the result (with 👍/👎 buttons). The assistant's own
logic lives in core/.
"""

import asyncio
import secrets

from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,  # Listener for button presses.
    CommandHandler,  # Listener for /commands.
    ContextTypes,
    MessageHandler,
    filters,
)

import memory  # Long-term memory (SQLite): used by the /facts, /recipes... commands.
from core import config  # Loads .env on import.
from core.assistant import (
    MAX_TRACKED_ANSWERS,
    RATE_NEEDS_CORRECTION,
    RATE_RECORDED,
    RATE_UNKNOWN,
    Assistant,
    AssistantBusy,
)
from core import briefing, gym, location
from core.cards import format_calendar_card
from core.price_checks import (
    format_check_summary,
    format_drop_alert,
    run_due_price_check,
    run_price_check,
    schedule_text,
)
from core.transcribe import TranscriptionError, extension_for, transcribe
from integrations.calendar import CalendarError, get_calendar
from pricewatch import storage as pricewatch_storage
from pricewatch.report import format_watch_list
from web import auth as web_auth

# The assistant this interface talks to (tests can replace it).
assistant = Assistant()

MAX_UNDO_BUTTONS = 50  # How many recent event cards keep a working Undo button.

# Voice notes: limits.
MAX_VOICE_SECONDS = 180  # Longer audio is refused (keeps requests small and quick).
MAX_VOICE_BYTES = 20 * 1024 * 1024  # Telegram bots cannot download files above 20 MB.

# The two buttons shown under every answer. callback_data comes back to us on press.
FEEDBACK_KEYBOARD = InlineKeyboardMarkup(
    [[
        InlineKeyboardButton("👍", callback_data="fb:up"),
        InlineKeyboardButton("👎", callback_data="fb:down"),
    ]]
)

# Single source of truth for the commands: (name, description, example).
# It feeds both the "/" autocomplete menu in Telegram and the /help message.
COMMANDS = [
    ("help", "Show all commands", "/help"),
    ("facts", "List what I remember about you", "/facts"),
    ("forget", "Forget one fact by its id", "/forget 3"),
    ("recipes", "List the recipes I have learned", "/recipes"),
    ("delrecipe", "Delete one recipe by its id", "/delrecipe 2"),
    ("lessons", "List the lessons learned from your corrections", "/lessons"),
    ("dellesson", "Delete one lesson by its id", "/dellesson 4"),
    ("tracked", "List the products you track, with their ids", "/tracked"),
    ("checkprices", "Check tracked prices now (optionally only one id)", "/checkprices 6"),
    ("untrack", "Stop tracking a product by its id", "/untrack 5"),
    ("agenda", "Your calendar for today and tomorrow (or the next N days)", "/agenda 7"),
    ("gym", "Your workout log: the last entry of every exercise, or one exercise's history", "/gym press banca"),
    ("progress", "How your workouts are evolving (all exercises, or one)", "/progress press banca"),
    ("gymdel", "Delete one workout entry by its id", "/gymdel 12"),
    ("city", "Tell me which city you are in (or see it, or reset it)", "/city Guadalajara"),
    ("summary", "The morning summary, right now", "/summary"),
    ("status", "What is configured and working", "/status"),
    ("weblink", "Get a one-time link to sign in to the web app", "/weblink"),
]

# Things that are not commands: the user just writes them naturally.
NATURAL_EXAMPLES = [
    # Memory and learning
    'Remember a fact: "Recuerda que prefiero respuestas cortas"',
    'Teach a recipe: "Cuando te pida el resumen del día, haz X, Y y Z. Guárdalo como receta"',
    'Use a recipe: just say its name, e.g. "resumen del día"',
    "Correct an answer: press the 👎 button and explain what was wrong",
    # Voice
    "Voice notes: send a voice note instead of typing (I show you what I understood first)",
    # Information
    'Weather: "¿Qué clima hace hoy en Madrid?"',
    'Web search: "Busca cuál es la última versión estable de Python"',
    'Read a page: "Lee esta página y resúmela: https://..."',
    # Prices
    'Compare prices once: "Compara el precio de la Nintendo Switch OLED en Walmart y Sam\'s Club"',
    'Prices from a photo: send a photo of a product with "Dame el precio en Walmart y Sam\'s"',
    'Track a price: "Vigila el precio de la Xbox Series S en Sam\'s Club"',
    'See what you track: "¿Qué productos estoy vigilando?" (or the exact list with /tracked)',
    'Stop tracking: "Deja de vigilar la Nintendo Switch"',
    'Log a workout: "Hoy hice press de banca, 3 series de 8 con 40 libras"',
    'Ask your log: "¿Qué peso usé la última vez en press de banca?" (or the exact list with /gym)',
    'See your progress: "¿Cómo voy en press de banca?" or "mi progreso" (or with /progress)',
    "Price alerts are automatic: I check tracked prices periodically and message you when one drops",
]


def is_allowed(update: Update) -> bool:
    """True only for the single authorized Telegram user."""
    return update.effective_user is not None and update.effective_user.id == config.ALLOWED_USER_ID


# ---------- Messages ----------

async def reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler: runs for every text message and every photo."""
    if not is_allowed(update):
        # Stay silent: strangers get no reply, but we log the attempt.
        user = update.effective_user
        print(f"Ignored message from unauthorized user {user.id if user else 'unknown'}")
        return

    message = update.message
    # Text messages carry .text; photos carry an optional .caption.
    text = message.text or message.caption or ""

    image = None
    if message.photo:
        # Telegram sends several sizes of the same photo; the last is the largest.
        photo_file = await message.photo[-1].get_file()
        image = bytes(await photo_file.download_as_bytearray())

    await respond(update, context, text, image)


async def respond(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str, image: bytes | None = None) -> None:
    """Sends a message (typed, spoken or with a photo) to the assistant and shows its answer."""
    message = update.message
    try:
        result = await assistant.handle_message(update.effective_user.id, text, image)
    except AssistantBusy as busy:
        await message.reply_text("Gemini is overloaded right now. Try again in a minute.")
        await send_cards(message, context, busy.cards)  # Whatever was done before the failure is still shown.
        return

    # Send the answer with the 👍/👎 buttons (Telegram limit: 4096 characters).
    sent = await message.reply_text(result.text[:4096], reply_markup=FEEDBACK_KEYBOARD)

    # Remember which assistant answer this Telegram message holds, so the buttons can find it.
    answers = context.bot_data.setdefault("answers", {})
    answers[sent.message_id] = result.answer_id
    while len(answers) > MAX_TRACKED_ANSWERS:
        answers.pop(next(iter(answers)))  # Dicts keep insertion order: drop the oldest.

    await send_cards(message, context, result.cards)


async def send_cards(message, context: ContextTypes.DEFAULT_TYPE, cards: list) -> None:
    """Shows what the tools did besides answering: each created event, with an Undo button.

    The card text comes from the data the calendar stored, not from the model.
    """
    for card in cards:
        undo = context.bot_data.setdefault("undo", {})
        token = secrets.token_hex(4)  # callback_data is limited to 64 bytes, so it carries this short token.
        undo[token] = {"event_id": card.event.id, "title": card.event.title}
        while len(undo) > MAX_UNDO_BUTTONS:
            undo.pop(next(iter(undo)))  # Drop the oldest.
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("↩", callback_data=f"cal:undo:{token}")]])
        await message.reply_text(format_calendar_card(card)[:4096], reply_markup=keyboard)


async def undo_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Runs when the user presses ↩ under an event card: deletes that event."""
    if not is_allowed(update):
        return
    query = update.callback_query
    await query.answer()
    token = query.data.removeprefix("cal:undo:")
    item = context.bot_data.get("undo", {}).get(token)
    if item is None:
        # The bot restarted since that card was sent.
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text("I no longer have that event in memory: delete it from your calendar app.")
        return
    try:
        # The calendar call is blocking: run it in a worker thread so the bot stays responsive.
        await asyncio.to_thread(get_calendar().delete_event, item["event_id"])
    except CalendarError as error:
        await query.message.reply_text(f"I could not delete it: {error}")  # The button stays, so it can be retried.
        return
    context.bot_data["undo"].pop(token, None)
    await query.edit_message_text(f"↩ Deleted: {item['title']}")  # Editing the text also removes the button.


def _seconds(duration) -> float:
    """Audio duration in seconds (python-telegram-bot may give an int or a timedelta)."""
    return duration.total_seconds() if hasattr(duration, "total_seconds") else float(duration or 0)


async def voice_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler: runs for every voice note and audio file."""
    if not is_allowed(update):
        user = update.effective_user
        print(f"Ignored voice message from unauthorized user {user.id if user else 'unknown'}")
        return

    message = update.message
    audio = message.voice or message.audio  # A recorded voice note, or an uploaded audio file.

    if _seconds(audio.duration) > MAX_VOICE_SECONDS:
        await message.reply_text(f"That audio is too long (limit: {MAX_VOICE_SECONDS // 60} minutes).")
        return
    if audio.file_size and audio.file_size > MAX_VOICE_BYTES:
        await message.reply_text("That audio file is too big to download.")
        return

    mime_type = audio.mime_type or "audio/ogg"  # Telegram voice notes are OGG/Opus.
    filename = "voice." + extension_for(mime_type)
    try:
        telegram_file = await audio.get_file()
        data = bytes(await telegram_file.download_as_bytearray())
        text = await transcribe(data, filename, mime_type)
    except TranscriptionError as error:
        await message.reply_text(f"I could not understand the audio: {error}.")
        return

    if not text:
        await message.reply_text("I could not hear any words in that audio.")
        return

    # Show what was understood, so transcription mistakes are easy to spot.
    await message.reply_text(f"🎤 {text}")
    await respond(update, context, text)  # From here on it is a normal message.


async def feedback_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Runs when the user presses 👍 or 👎 under an answer."""
    if not is_allowed(update):
        return
    query = update.callback_query
    answer_id = context.bot_data.get("answers", {}).get(query.message.message_id)
    rating = 1 if query.data == "fb:up" else -1
    outcome = RATE_UNKNOWN if answer_id is None else assistant.rate(update.effective_user.id, answer_id, rating)

    # The popup is the visible reaction to the press (it also stops the button's spinner).
    popups = {RATE_RECORDED: "👍 Thanks, noted!", RATE_NEEDS_CORRECTION: "👎 Noted"}
    await query.answer(popups.get(outcome, ""))
    await query.edit_message_reply_markup(reply_markup=None)  # Remove the buttons.

    if outcome == RATE_UNKNOWN:
        # The bot restarted since that answer: its context is gone.
        await query.message.reply_text("I no longer have that answer, so I cannot learn from it.")
    elif outcome == RATE_NEEDS_CORRECTION:
        # The next text message from the user will be treated as the correction.
        await query.message.reply_text(
            "What should I have done differently? Write it and I will learn from it."
        )


# ---------- Commands ----------

async def facts_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/facts - shows everything the assistant remembers about you."""
    if not is_allowed(update):
        return
    facts = memory.list_facts()
    if not facts:
        await update.message.reply_text("I don't remember anything yet.")
        return
    await update.message.reply_text("\n".join(f"{fid}: {text}" for fid, text in facts))


async def forget_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/forget <id> - deletes one remembered fact."""
    if not is_allowed(update):
        return
    # context.args holds the words after the command, e.g. ["3"] for "/forget 3".
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /forget <id>   (see ids with /facts)")
        return
    deleted = memory.delete_fact(int(context.args[0]))
    await update.message.reply_text("Forgotten." if deleted else "No fact with that id.")


async def recipes_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/recipes - lists the recipes the assistant has learned."""
    if not is_allowed(update):
        return
    recipes = memory.list_recipes()
    if not recipes:
        await update.message.reply_text("I have no recipes yet.")
        return
    text = "\n\n".join(
        f"{rid}: {name}\nwhen: {when}\n{steps}" for rid, name, when, steps in recipes
    )
    await update.message.reply_text(text[:4000])  # Telegram limit: 4096 chars.


async def delrecipe_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/delrecipe <id> - deletes one recipe."""
    if not is_allowed(update):
        return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /delrecipe <id>   (see ids with /recipes)")
        return
    deleted = memory.delete_recipe(int(context.args[0]))
    await update.message.reply_text("Deleted." if deleted else "No recipe with that id.")


async def lessons_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/lessons - lists the lessons learned from corrections."""
    if not is_allowed(update):
        return
    lessons = memory.list_lessons(limit=100)
    if not lessons:
        await update.message.reply_text("I have no lessons yet.")
        return
    await update.message.reply_text("\n".join(f"{lid}: {rule}" for lid, rule in lessons)[:4000])


async def dellesson_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/dellesson <id> - deletes one lesson."""
    if not is_allowed(update):
        return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /dellesson <id>   (see ids with /lessons)")
        return
    deleted = memory.delete_lesson(int(context.args[0]))
    await update.message.reply_text("Deleted." if deleted else "No lesson with that id.")


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/help - lists every command with a description and an example."""
    if not is_allowed(update):
        return
    lines = [
        f"/{name} - {description}\n   Example: {example}"
        for name, description, example in COMMANDS
    ]
    natural = "\n".join(f"- {example}" for example in NATURAL_EXAMPLES)
    text = "Commands:\n\n" + "\n\n".join(lines) + "\n\nYou can also just write:\n" + natural
    await update.message.reply_text(text[:4096])


# ---------- Price checks ----------

async def send_drop_alerts(bot, results: list[dict]) -> None:
    """Sends a Telegram message for every result whose price dropped."""
    for result in results:
        if result.get("dropped"):
            await bot.send_message(
                chat_id=result["user_id"],  # In a private chat, chat id = user id.
                text=format_drop_alert(result),
            )


async def price_check_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs every few minutes; only does the real check when it is due."""
    try:
        results = await run_due_price_check()
        if results:
            await send_drop_alerts(context.bot, results)
    except Exception as error:
        # A failed check must never stop the scheduler or the bot.
        print(f"Price check failed: {error!r}")


async def tracked_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/tracked - lists your tracked products straight from the database (no AI involved)."""
    if not is_allowed(update):
        return
    await update.message.reply_text(format_watch_list(update.effective_user.id)[:4000])


async def checkprices_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/checkprices [id] - checks tracked prices now (all, or only product #id)."""
    if not is_allowed(update):
        return
    # Optional argument: "/checkprices 6" checks only product #6.
    only_id = int(context.args[0]) if context.args and context.args[0].isdigit() else None

    await update.message.reply_text("Checking prices...")
    results = await run_price_check(only_id)
    await send_drop_alerts(context.bot, results)

    mine = [r for r in results if r["user_id"] == update.effective_user.id]
    if not mine:
        await update.message.reply_text(
            "No tracked product with that id." if only_id else "You are not tracking any product yet."
        )
        return
    await update.message.reply_text(format_check_summary(mine)[:4000])


# ---------- Agenda, summary, status (built by code, no AI involved) ----------

async def untrack_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/untrack <id> - stops tracking one product."""
    if not is_allowed(update):
        return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /untrack <id>  (see the ids with /tracked)")
        return
    text = briefing.untrack(update.effective_user.id, int(context.args[0]))
    await update.message.reply_text(await assistant.localize(update.effective_user.id, text))


async def agenda_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/agenda [days] - the calendar for today and tomorrow, or for the next N days."""
    if not is_allowed(update):
        return
    days = int(context.args[0]) if context.args and context.args[0].isdigit() else briefing.DEFAULT_AGENDA_DAYS
    try:
        text = await asyncio.to_thread(briefing.format_agenda, days)
    except CalendarError as error:
        text = f"Calendar problem: {error}"
    await update.message.reply_text(await assistant.localize(update.effective_user.id, text))


async def gym_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/gym [exercise] - the last entry of every exercise, or the history of one (no AI for the data)."""
    if not is_allowed(update):
        return
    name = " ".join(context.args or [])
    text = gym.format_history(name) if name else gym.format_overview()
    await update.message.reply_text(await assistant.localize(update.effective_user.id, text))


async def progress_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/progress [exercise] - your evolution in one exercise or in all of them (computed by code)."""
    if not is_allowed(update):
        return
    name = " ".join(context.args or [])
    text = gym.format_progress(name) if name else gym.format_progress_overview()
    await update.message.reply_text(await assistant.localize(update.effective_user.id, text))


async def gymdel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/gymdel <id> - deletes one workout entry (the model has no tool to delete)."""
    if not is_allowed(update):
        return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /gymdel <id>  (see the ids with /gym <exercise>)")
        return
    text = gym.delete_entry(int(context.args[0]))
    await update.message.reply_text(await assistant.localize(update.effective_user.id, text))


async def city_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/city [name | reset] - shows, sets or forgets the city you are in (used for the weather)."""
    if not is_allowed(update):
        return
    name = " ".join(context.args or [])
    if not name:
        where, source = briefing.home_city()
        text = (f"I use {briefing._city_name(where)} (from {source}). Change it with /city <name>."
                if where else "I do not know your city. Tell me with /city <name>.")
    elif name.lower() in ("reset", "clear", "borrar"):
        text = ("Forgotten. I will use HOME_CITY or this computer's city again." if location.clear_place()
                else "There was no saved city.")
    else:
        try:
            place = await asyncio.to_thread(location.set_place, name)
            text = f"Saved: you are in {location.place_label(place)} (time zone {place.get('timezone')})."
        except ValueError as error:
            text = str(error)
        except LookupError:
            text = f"I could not find a city called {name!r}. Check the spelling, or add the country: /city Guadalajara, Spain"
        except Exception as error:
            print(f"/city failed: {error!r}")
            text = "I could not look that city up right now. Try again in a moment."
    await update.message.reply_text(text)


async def summary_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/summary - the morning summary on demand."""
    if not is_allowed(update):
        return
    text = await asyncio.to_thread(briefing.build_morning_summary, update.effective_user.id)
    await update.message.reply_text(await assistant.localize(update.effective_user.id, text))


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/status - what is configured and working."""
    if not is_allowed(update):
        return
    text = await asyncio.to_thread(briefing.format_status, update.effective_user.id)
    await update.message.reply_text(await assistant.localize(update.effective_user.id, text))


async def morning_summary_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs every few minutes; sends the summary once a day after its configured time."""
    try:
        if not config.ALLOWED_USER_ID or not briefing.summary_is_due():
            return
        text = await asyncio.to_thread(briefing.build_morning_summary, config.ALLOWED_USER_ID)
        text = await assistant.localize(config.ALLOWED_USER_ID, text)
        await context.bot.send_message(chat_id=config.ALLOWED_USER_ID, text=text)
        briefing.mark_summary_sent()  # Only after it was really sent, so a failure retries.
    except Exception as error:
        print(f"Morning summary failed: {error!r}")


# ---------- Web app ----------

async def weblink_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/weblink - sends a one-time sign-in link (valid 5 minutes) for the web app."""
    if not is_allowed(update):
        return
    code = web_auth.create_login_code()
    # Telegram only turns addresses with a real domain into links, so a localhost address would be
    # plain text. Monospace makes it tap-to-copy either way, and a real https address is also clickable.
    await update.message.reply_text(
        "Open this link to sign in to the web app. It works once and expires in 5 minutes "
        "(tap it to copy, then paste it in your browser):\n\n"
        f"<code>{config.WEB_PUBLIC_URL}/login?code={code}</code>",
        parse_mode="HTML",
        disable_web_page_preview=True,  # A preview would fetch the link; it must stay unvisited.
    )


# ---------- Startup ----------

async def post_init(app) -> None:
    """Runs once at startup: publishes the command menu (autocomplete) in Telegram."""
    await app.bot.set_my_commands([BotCommand(name, desc) for name, desc, _ in COMMANDS])


def build_application():
    """Creates the Telegram application with all its handlers and its scheduled job."""
    if not config.TELEGRAM_TOKEN:
        raise SystemExit("TELEGRAM_TOKEN is missing in .env")

    memory.init_db()  # Make sure the database and tables exist.
    pricewatch_storage.init_db()  # Create the price tables if missing.

    app = ApplicationBuilder().token(config.TELEGRAM_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("start", help_command))  # Telegram sends /start on first open.
    app.add_handler(CommandHandler("facts", facts_command))
    app.add_handler(CommandHandler("forget", forget_command))
    app.add_handler(CommandHandler("recipes", recipes_command))
    app.add_handler(CommandHandler("delrecipe", delrecipe_command))
    app.add_handler(CommandHandler("lessons", lessons_command))
    app.add_handler(CommandHandler("dellesson", dellesson_command))
    app.add_handler(CallbackQueryHandler(feedback_button, pattern="^fb:"))
    app.add_handler(CallbackQueryHandler(undo_button, pattern="^cal:undo:"))
    app.add_handler(MessageHandler((filters.TEXT | filters.PHOTO) & ~filters.COMMAND, reply))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, voice_reply))
    app.add_handler(CommandHandler("tracked", tracked_command))
    app.add_handler(CommandHandler("checkprices", checkprices_command))
    app.add_handler(CommandHandler("weblink", weblink_command))
    app.add_handler(CommandHandler("untrack", untrack_command))
    app.add_handler(CommandHandler("agenda", agenda_command))
    app.add_handler(CommandHandler("city", city_command))
    app.add_handler(CommandHandler("gym", gym_command))
    app.add_handler(CommandHandler("progress", progress_command))
    app.add_handler(CommandHandler("gymdel", gymdel_command))
    app.add_handler(CommandHandler("summary", summary_command))
    app.add_handler(CommandHandler("status", status_command))
    # Check prices periodically. first=60: first run one minute after startup.
    app.job_queue.run_repeating(price_check_job, interval=config.DUE_CHECK_MINUTES * 60, first=60)
    app.job_queue.run_repeating(morning_summary_job, interval=config.DUE_CHECK_MINUTES * 60, first=75)
    print(f"Price checks at (local time): {schedule_text()}")  # So the schedule is visible at startup.
    return app


def main() -> None:
    build_application().run_polling()
