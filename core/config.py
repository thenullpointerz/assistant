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

# ---------- Price tracking ----------

# How often the tracked prices are checked (hours).
PRICE_CHECK_HOURS = float(os.environ.get("PRICE_CHECK_HOURS", "24"))

# ---------- Telegram interface ----------
# Read here so all settings live in one place, but only the Telegram interface
# uses them. They are optional so the core can run without Telegram.

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")

# The only Telegram user allowed to talk to the bot. 0 matches nobody.
ALLOWED_USER_ID = int(os.environ.get("TELEGRAM_USER_ID", "0"))

# How often the Telegram bot asks "is a price check due?" (minutes). The question
# is cheap (one database read); the real check only runs when PRICE_CHECK_HOURS passed.
DUE_CHECK_MINUTES = float(os.environ.get("DUE_CHECK_MINUTES", "15"))
