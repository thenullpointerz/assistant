"""test_core_live.py - End-to-end check of the core with the REAL Gemini (uses a few API requests)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import asyncio
import sys
from pathlib import Path

import memory

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway memory database, so the model cannot touch your real facts or recipes.
memory.DB_PATH = Path("memory") / "test_core_live.db"
memory.DB_PATH.unlink(missing_ok=True)
memory.init_db()

from core.assistant import Assistant  # noqa: E402

QUESTIONS = [
    "Say hi in five words.",  # Plain answer, no tools.
    "What is the weather in Mexico City right now?",  # Should call the get_weather tool.
]


async def main() -> None:
    assistant = Assistant()
    for text in QUESTIONS:
        reply = await assistant.handle_message(user_id=1, text=text)
        print(f"> {text}\n{reply.text}\n")


asyncio.run(main())
