"""
bot.py - Entry point: starts the Telegram interface.

Usage: python bot.py

The code lives in core/ (the assistant's brain) and interfaces/ (Telegram).
"""

from interfaces.telegram_bot import main

if __name__ == "__main__":
    main()
