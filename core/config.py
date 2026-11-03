"""
config.py - Application settings, read once from the environment (.env).

Importing this module loads the .env file, so every module that reads its
settings from here sees them. Import it before reading anything else from
os.environ.
"""

import os

from dotenv import load_dotenv

load_dotenv()

# ---------- Gemini ----------

GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]

# Models to try in order: the main one first, then the fallbacks from .env.
MODELS = [os.environ["GEMINI_MODEL"]] + [
    name.strip()
    for name in os.environ.get("GEMINI_FALLBACK_MODELS", "").split(",")
    if name.strip()
]

# ---------- Speech to text (Whisper on Groq) ----------
# Optional: without a key, voice notes are answered with a "not configured" message.

GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")

# Model names change: list the ones your key can use with Groq's /models endpoint.
GROQ_STT_MODEL = os.environ.get("GROQ_STT_MODEL", "whisper-large-v3-turbo")

# Language hint for Whisper (ISO code such as "es" or "en"). Empty = detect it.
GROQ_STT_LANGUAGE = os.environ.get("GROQ_STT_LANGUAGE", "")

# ---------- Calendar ----------
# "appsscript" (default): a Google Apps Script web app, no Google Cloud billing needed.
# "google": the official Calendar API (reserved, not implemented yet).
# Without the URL and the secret the calendar tools just say they are not configured.

CALENDAR_BACKEND = os.environ.get("CALENDAR_BACKEND", "appsscript")
APPS_SCRIPT_URL = os.environ.get("APPS_SCRIPT_URL", "")
APPS_SCRIPT_SECRET = os.environ.get("APPS_SCRIPT_SECRET", "")

# ---------- Price tracking ----------

# Times of day when tracked prices are checked: HH:MM on a 24-hour clock, separated
# by commas, in this computer's time zone. If the bot was off at one of those times
# it catches up once on startup. Default: just after midnight (when many sales start),
# mid-morning, and just after noon.
PRICE_CHECK_TIMES = os.environ.get("PRICE_CHECK_TIMES", "00:15,09:00,12:30")

# ---------- Telegram interface ----------
# Read here so all settings live in one place, but only the Telegram interface
# uses them. They are optional so the core can run without Telegram.

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")

# The only Telegram user allowed to talk to the bot. 0 matches nobody.
ALLOWED_USER_ID = int(os.environ.get("TELEGRAM_USER_ID", "0"))

# How often the Telegram bot asks "is a price check due?" (minutes). The question
# is cheap (one database read); the real check only runs after a PRICE_CHECK_TIMES
# time has passed, so a check starts at most this many minutes after its time.
DUE_CHECK_MINUTES = float(os.environ.get("DUE_CHECK_MINUTES", "5"))
