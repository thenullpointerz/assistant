"""run_web_demo.py - Runs the web app with a fake assistant, to try the interface without Gemini,
Groq or the calendar:  python test/run_web_demo.py  (then open the link it prints)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import uvicorn

from core.assistant import RATE_RECORDED, AssistantBusy, Reply
from core.cards import CalendarCard
from integrations.calendar.base import CalendarEvent
from web import auth
from web.app import create_app

sys.stdout.reconfigure(encoding="utf-8")

os.chdir(Path(__file__).resolve().parent.parent)  # Relative paths (databases) need the project root.
PORT = 8765
auth.DB_PATH = Path("memory") / "demo_web.db"  # Throwaway sign-ins, never the real ones.
auth.DB_PATH.unlink(missing_ok=True)

EVENT = CalendarEvent("demo-1@google.com", "Dentist", datetime(2026, 11, 27, 13, tzinfo=timezone.utc),
                      datetime(2026, 11, 27, 15, tzinfo=timezone.utc), reminders_minutes=[4320])


class DemoAssistant:
    """Answers from keywords: 'event' adds a card, 'busy' simulates Gemini being down."""

    def __init__(self):
        self.count = 0

    async def handle_message(self, user_id, text="", image=None, image_mime="image/jpeg", voice=False):
        self.count += 1
        await asyncio.sleep(0.8)  # Long enough to see the "thinking" dots.
        lowered = text.lower()
        if "busy" in lowered:
            raise AssistantBusy("The model is overloaded, try again in a moment.", [])
        cards = [CalendarCard(EVENT)] if "event" in lowered else []
        note = f" (with a photo, {len(image)} bytes)" if image else ""
        spoken = " [voice]" if voice else ""
        return Reply(text=f"Demo answer {self.count}{spoken}{note}: you said “{text}”.\nLink: https://example.com/product?id=5.",
                     answer_id=self.count, cards=cards)

    def rate(self, user_id, answer_id, rating):
        return RATE_RECORDED


class DemoCalendar:
    def delete_event(self, event_id):
        print(f"[demo] deleted {event_id}")


async def demo_transcribe(data, filename, mime):
    print(f"[demo] heard {len(data)} bytes ({filename}, {mime})")
    return "this is what the microphone heard"


app = create_app(DemoAssistant(), user_id=1, transcribe_fn=demo_transcribe,
                 calendar_getter=lambda: DemoCalendar(), allowed_hosts=["localhost", "127.0.0.1"])

code = auth.create_login_code(ttl=3600)
print(f"Open: http://localhost:{PORT}/login?code={code}", flush=True)
uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
