"""test_briefing.py - Tests the agenda, morning summary, status and /untrack text with fakes (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from core import briefing, config
from integrations.calendar import CalendarError, use_calendar
from integrations.calendar.base import Calendar, CalendarEvent
from pricewatch import storage

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway price database so real data is never touched.
storage.DB_PATH = Path("memory") / "test_briefing.db"
storage.DB_PATH.unlink(missing_ok=True)
storage.init_db()

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


ZONE = ZoneInfo("America/Mexico_City")
NOW = datetime(2026, 11, 3, 7, 30, tzinfo=ZONE)  # A Tuesday morning.
USER = 42


def at(day_offset: int, hour: int, minute: int = 0) -> datetime:
    return (NOW + timedelta(days=day_offset)).replace(hour=hour, minute=minute)


class FakeCalendar(Calendar):
    def __init__(self):
        self.events: list[CalendarEvent] = []
        self.fail_with: str | None = None

    def timezone(self):
        if self.fail_with:
            raise CalendarError(self.fail_with)
        return "America/Mexico_City"

    def list_events(self, start, end):
        if self.fail_with:
            raise CalendarError(self.fail_with)
        return [e for e in self.events if e.start < end and e.end > start]

    def create_event(self, *args, **kwargs):
        raise NotImplementedError

    def delete_event(self, event_id):
        raise NotImplementedError


def event(title, start, hours=1, **fields):
    return CalendarEvent(id=title, title=title, start=start, end=start + timedelta(hours=hours), **fields)


calendar = FakeCalendar()
use_calendar(calendar)
config.HOME_CITY = ""
briefing.get_localzone_name = lambda: "America/Mexico_City"

# ---------- Agenda ----------

text = briefing.format_agenda(now=NOW)
expect("an empty calendar says so for today and tomorrow",
       text == "📅 Today · Tue 03 Nov\n  Nothing scheduled\n📅 Tomorrow · Wed 04 Nov\n  Nothing scheduled")

calendar.events = [
    event("Dentist", at(0, 13), hours=2, location="Clinic"),
    event("Standup", at(0, 9)),
    event("Birthday", at(1, 0), hours=24, all_day=True),
    event("Trip", at(-1, 20), hours=30),  # Began yesterday, still going today.
    event("Dinner", at(5, 21)),
]
text = briefing.format_agenda(now=NOW)
expect("today's events come in time order with their place", text.index("Standup") < text.index("Dentist") and "13:00–15:00 · Dentist 📍 Clinic" in text)
expect("an event that began earlier is listed today with its end", "until Wed 04 Nov · Trip" in text.split("Tomorrow")[0])
expect("an all-day event says so", "all day · Birthday" in text)
expect("later days are not shown by default", "Dinner" not in text)

week = briefing.format_agenda(7, NOW)
expect("with a number of days it reaches further", "Sun 08 Nov" in week and "Dinner" in week)
expect("empty days after tomorrow are skipped", "Thu 05 Nov" not in week and "Fri 06 Nov" not in week)
expect("the number of days is limited", briefing.format_agenda(500, NOW) == briefing.format_agenda(briefing.MAX_AGENDA_DAYS, NOW))
expect("zero days still shows today", briefing.format_agenda(0, NOW).startswith("📅 Today"))

calendar.fail_with = "the script did not answer"
try:
    briefing.format_agenda(now=NOW)
    raised = False
except CalendarError:
    raised = True
expect("a calendar failure is raised for the interface to explain", raised)
calendar.fail_with = None

# ---------- Price changes ----------

expect("with nothing tracked the summary says so", "you are not tracking any product" in briefing._price_changes(USER))

watch = storage.add_watch(USER, "https://shop/a", title="Hill's 3.9 kg")
steady = storage.add_watch(USER, "https://shop/b", title="Steady item")
other = storage.add_watch(USER + 1, "https://shop/c", title="Somebody else's")


def reading(watch_id, price, moment):
    storage.record_price(watch_id, price, "MXN", True)
    with storage._connect() as conn:  # Backdate the row that was just written.
        conn.execute("UPDATE prices SET checked_at = ? WHERE id = (SELECT MAX(id) FROM prices)",
                     (moment.replace(tzinfo=None).isoformat(timespec="seconds"),))


reading(watch, 1500.0, NOW - timedelta(days=1, hours=1))
reading(steady, 200.0, NOW - timedelta(days=1, hours=1))
reading(other, 10.0, NOW - timedelta(days=1, hours=1))
reading(watch, 1350.0, NOW - timedelta(minutes=30))
reading(steady, 200.0, NOW - timedelta(minutes=30))
reading(other, 5.0, NOW - timedelta(minutes=30))

changes = briefing._price_changes(USER)
expect("a price that moved is listed with its arrow, size and previous price",
       f"▼ #{watch} Hill's 3.9 kg: 1,350.00 MXN (-10.0%, was 1,500.00)" in changes)
expect("a price that did not move is not listed", "Steady" not in changes)
expect("other users' products never appear", "Somebody" not in changes)

with storage._connect() as conn, conn:
    conn.execute("DELETE FROM prices WHERE watch_id = ?", (watch,))
reading(watch, 1500.0, NOW - timedelta(hours=2))
reading(watch, 1400.0, NOW - timedelta(minutes=30))
expect("two readings within a few hours are not 'since yesterday'", "no changes since yesterday" in briefing._price_changes(USER))

# ---------- Morning summary ----------

with storage._connect() as conn, conn:
    conn.execute("DELETE FROM prices WHERE watch_id = ?", (watch,))
reading(watch, 1500.0, NOW - timedelta(days=1, hours=1))
reading(watch, 1350.0, NOW - timedelta(minutes=30))

calendar.events.append(event("Insurance", at(3, 7), reminders_minutes=[4320]))
calendar.events.append(event("Far away", at(6, 10), reminders_minutes=[60]))
summary = briefing.build_morning_summary(USER, NOW)
expect("the summary starts with the date", summary.startswith("☀️ Good morning · Tue 03 Nov"))
expect("it has the agenda, what is coming up and the prices",
       "📅 Today" in summary and "⏰ Coming up" in summary and "💰 Prices" in summary)
expect("an event whose reminder time has come is marked with a bell",
       "Fri 06 Nov (in 3d) · 07:00 · Insurance 🔔" in summary and "Far away" in summary and "Far away 🔔" not in summary)
expect("the city names come from zone names",
       briefing.city_from_zone("America/Mexico_City") == "Mexico City"
       and briefing.city_from_zone("America/Argentina/Buenos_Aires") == "Buenos Aires"
       and briefing.city_from_zone("Europe/Madrid") == "Madrid")
expect("zones that name no city give none", all(briefing.city_from_zone(z) is None for z in ("UTC", "Etc/GMT+6", "", None)))

asked = []
briefing.weather_line = lambda city: asked.append(city) or f"☀️ {city['name'] if isinstance(city, dict) else city}: 20°C"
expect("with no HOME_CITY the weather uses this computer's zone",
       "☀️ Mexico City: 20°C" in briefing.build_morning_summary(USER, NOW) and asked == ["Mexico City"])
expect("and the source is known", briefing.home_city() == ("Mexico City", "this computer's time zone"))

from core import location  # noqa: E402

GUADALAJARA = {"name": "Guadalajara", "country": "Mexico", "admin1": "Jalisco",
               "latitude": 20.67, "longitude": -103.34, "timezone": "America/Mexico_City"}
location.lookup_place = lambda city: GUADALAJARA if "guadalajara" in city.lower() else (_ for _ in ()).throw(LookupError(city))
asked.clear()
location.set_place("Guadalajara")
expect("a saved city wins over the computer's zone, and the weather uses its coordinates",
       "☀️ Guadalajara: 20°C" in briefing.build_morning_summary(USER, NOW) and asked == [GUADALAJARA])
expect("the source says you told it", briefing.home_city() == (GUADALAJARA, "the city you told me"))
expect("the status names the saved place", "Weather city: Guadalajara, Jalisco, Mexico (from the city you told me)" in briefing.format_status(USER))
location.clear_place()
expect("after resetting it falls back again", briefing.home_city() == ("Mexico City", "this computer's time zone"))
config.HOME_CITY = "Madrid"
asked.clear()
expect("HOME_CITY wins when set", "☀️ Madrid: 20°C" in briefing.build_morning_summary(USER, NOW) and briefing.home_city() == ("Madrid", "HOME_CITY"))
briefing.get_localzone_name = lambda: "UTC"
config.HOME_CITY = ""
expect("on a computer set to UTC there is no weather line", "°C" not in briefing.build_morning_summary(USER, NOW) and briefing.home_city()[0] is None)
briefing.get_localzone_name = lambda: "America/Mexico_City"
config.HOME_CITY = "Mexico City"


def broken_weather(city):
    raise RuntimeError("secret internal detail")


briefing.weather_line = broken_weather
broken = briefing.build_morning_summary(USER, NOW)
expect("a weather failure does not stop the summary or leak details",
       "Weather for Mexico City unavailable" in broken and "secret" not in broken and "💰 Prices" in broken)

calendar.fail_with = "the script did not answer"
down = briefing.build_morning_summary(USER, NOW)
expect("a calendar failure is shown, and the rest of the summary still comes",
       "Calendar unavailable: the script did not answer" in down and "💰 Prices" in down and down.startswith("☀️ Good morning"))
calendar.fail_with = None
expect("the summary fits in one Telegram message", len(summary) < 4096)

# ---------- When is the summary due? ----------

config.MORNING_SUMMARY_TIME = "08:00"
naive = lambda day, hour, minute=0: datetime(2026, 11, day, hour, minute)  # noqa: E731
storage.delete_state(briefing.SUMMARY_LAST_SENT_KEY)
expect("not due before its time", not briefing.summary_is_due(naive(3, 7, 59)))
expect("due from its time", briefing.summary_is_due(naive(3, 8, 0)))
expect("still due a few hours late (the bot was off)", briefing.summary_is_due(naive(3, 13, 59)))
expect("too late to be useful", not briefing.summary_is_due(naive(3, 14, 0)))
briefing.mark_summary_sent(naive(3, 8, 5))
expect("once sent, not due again the same day", not briefing.summary_is_due(naive(3, 9, 0)))
expect("due again the next day", briefing.summary_is_due(naive(4, 8, 0)))
config.MORNING_SUMMARY_TIME = ""
expect("an empty setting turns it off", not briefing.summary_is_due(naive(5, 8, 0)))
config.MORNING_SUMMARY_TIME = "08:00"

# ---------- Status ----------

config.GROQ_API_KEY = ""
status = briefing.format_status(USER)
expect("the status shows the calendar zone and the tracked count", "Calendar: connected (America/Mexico_City)" in status and "Prices: 2 tracked" in status)
expect("it shows where the weather city comes from", "Weather city: Mexico City (from HOME_CITY)" in status)
expect("it shows the voice state and the summary time", "Voice (Groq): not configured" in status and "daily at 08:00" in status)
calendar.fail_with = "bad secret"
expect("a calendar failure shows in the status", "Calendar: not working: bad secret" in briefing.format_status(USER))
calendar.fail_with = None
expect("no key or secret ever appears in the status",
       config.GEMINI_API_KEY not in status and (not config.APPS_SCRIPT_SECRET or config.APPS_SCRIPT_SECRET not in status))

# ---------- /untrack ----------

expect("untrack removes the product and names it", briefing.untrack(USER, steady) == f"Stopped tracking #{steady} Steady item.")
expect("it is gone from the list", all(w["id"] != steady for w in storage.list_watches(USER)))
expect("an unknown id is explained", "No tracked product with id 999" in briefing.untrack(USER, 999))
expect("another user's product cannot be removed", "No tracked product" in briefing.untrack(USER, other) and any(w["id"] == other for w in storage.list_watches(USER + 1)))

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All briefing checks passed.")
