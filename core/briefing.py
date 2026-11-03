"""
briefing.py - The agenda, the morning summary and the status report, built by code.

Nothing here calls Gemini: the texts are assembled from the calendar, the weather and the
price database, so they are exact. They are written in English; the interface passes them through
Assistant.localize() so they reach you in the language you speak. Sending them is the interface's job.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from tzlocal import get_localzone_name

from core import config, location
from integrations.calendar import CalendarError, CalendarEvent, get_calendar
from pricewatch import storage as pricewatch_storage
from pricewatch.check import LAST_CHECK_KEY, parse_check_times
from tools.weather import weather_line

MAX_AGENDA_DAYS = 14
DEFAULT_AGENDA_DAYS = 2  # Today and tomorrow.
COMING_UP_DAYS = 7  # How far ahead the morning summary looks for events.
SUMMARY_LAST_SENT_KEY = "morning_summary_last"
SUMMARY_CATCH_UP_HOURS = 6  # A summary this late is still worth sending; later it is stale.
PRICE_CHANGE_WINDOW_HOURS = 18  # Compare the latest reading with one at least this much older.
MAX_TEXT = 3900  # Telegram messages are limited to 4096 characters.


# ---------- Agenda ----------

def _events(start_day: date, days: int, zone: ZoneInfo) -> list[CalendarEvent]:
    first = datetime.combine(start_day, datetime.min.time(), zone)
    return get_calendar().list_events(first, first + timedelta(days=days))


def _day_of(event: CalendarEvent, today: date) -> date:
    """The day an event is listed under: its start, or today if it began earlier and is still going."""
    return max(event.start.date(), today)


def _event_line(event: CalendarEvent, today: date) -> str:
    when = "all day" if event.all_day else f"{event.start:%H:%M}–{event.end:%H:%M}"
    if event.start.date() < today:
        when = f"until {event.end:%a %d %b}"
    place = f" 📍 {event.location}" if event.location else ""
    return f"  {when} · {event.title}{place}"


def _day_title(day: date, today: date) -> str:
    names = {0: "Today", 1: "Tomorrow"}
    label = names.get((day - today).days)
    return f"{label} · {day:%a %d %b}" if label else f"{day:%a %d %b}"


def format_agenda(days: int = DEFAULT_AGENDA_DAYS, now: datetime | None = None) -> str:
    """The calendar for today and the next days, grouped by day. Raises CalendarError."""
    days = max(1, min(days, MAX_AGENDA_DAYS))
    calendar = get_calendar()
    zone = ZoneInfo(calendar.timezone())
    now = now.astimezone(zone) if now else datetime.now(zone)
    today = now.date()

    by_day: dict[date, list[CalendarEvent]] = {}
    for event in _events(today, days, zone):
        by_day.setdefault(_day_of(event, today), []).append(event)

    lines = []
    for offset in range(days):
        day = today + timedelta(days=offset)
        events = by_day.get(day)
        if not events and offset > 1:
            continue  # Only today and tomorrow are shown when empty; later empty days are noise.
        lines.append(f"📅 {_day_title(day, today)}")
        if events:
            lines.extend(_event_line(event, today) for event in sorted(events, key=lambda e: e.start))
        else:
            lines.append("  Nothing scheduled")
    return "\n".join(lines)[:MAX_TEXT]


# ---------- Where you are ----------

def city_from_zone(zone_name: str | None) -> str | None:
    """"America/Mexico_City" -> "Mexico City". None for zones that name no city (UTC, Etc/GMT+6...)."""
    if not zone_name or "/" not in zone_name or zone_name.startswith("Etc/"):
        return None
    return zone_name.rsplit("/", 1)[1].replace("_", " ")


def home_city():
    """Where the weather is for: (what to look up, where it came from).

    The city the user said they are in wins (the lookup is then the saved place itself, with its
    coordinates), then HOME_CITY, then the city of this computer's time zone. (None, "") if unknown.
    """
    place = location.saved_place()
    if place:
        return place, "the city you told me"
    if config.HOME_CITY:
        return config.HOME_CITY, "HOME_CITY"
    try:
        return city_from_zone(get_localzone_name()), "this computer's time zone"
    except Exception:
        return None, ""


def _city_name(where) -> str:
    return location.place_label(where) if isinstance(where, dict) else str(where)


# ---------- Morning summary ----------

def _coming_up(now: datetime, zone: ZoneInfo) -> list[str]:
    """Events after tomorrow, within the next week, with a 🔔 once their reminder time has come."""
    today = now.date()
    first = today + timedelta(days=2)
    lines = []
    for event in sorted(_events(first, COMING_UP_DAYS - 1, zone), key=lambda e: e.start):
        away = (event.start.date() - today).days
        reminded = any(event.start - timedelta(minutes=m) <= now for m in event.reminders_minutes)
        when = "all day" if event.all_day else f"{event.start:%H:%M}"
        bell = " 🔔" if reminded else ""
        lines.append(f"  {event.start:%a %d %b} (in {away}d) · {when} · {event.title}{bell}")
    return lines


def _price_changes(user_id: int) -> str:
    """What changed in the tracked prices since about yesterday (one line per product that moved)."""
    watches = pricewatch_storage.list_watches(user_id)
    if not watches:
        return "💰 Prices: you are not tracking any product"
    moved = []
    for watch in watches:
        history = pricewatch_storage.price_history(watch["id"])
        if len(history) < 2:
            continue
        latest = history[-1]
        latest_at = datetime.fromisoformat(latest["checked_at"])
        cutoff = latest_at - timedelta(hours=PRICE_CHANGE_WINDOW_HOURS)
        older = [row for row in history[:-1] if datetime.fromisoformat(row["checked_at"]) <= cutoff]
        if not older or older[-1]["price"] == latest["price"]:
            continue
        before = older[-1]["price"]
        change = (latest["price"] - before) / before * 100
        arrow = "▼" if change < 0 else "▲"
        moved.append(
            f"  {arrow} #{watch['id']} {watch['title']}: {latest['price']:,.2f} {latest['currency']} "
            f"({change:+.1f}%, was {before:,.2f})"
        )
    if not moved:
        return f"💰 Prices: {len(watches)} tracked, no changes since yesterday"
    return "💰 Prices\n" + "\n".join(moved)


def build_morning_summary(user_id: int, now: datetime | None = None) -> str:
    """Agenda for today and tomorrow, what is coming up, the weather and the price changes.

    Each part fails on its own: a calendar or weather outage never stops the rest.
    """
    sections = []
    try:
        calendar = get_calendar()
        zone = ZoneInfo(calendar.timezone())
        now = now.astimezone(zone) if now else datetime.now(zone)
        sections.append(f"☀️ Good morning · {now:%a %d %b}")
        sections.append(format_agenda(2, now))
        coming = _coming_up(now, zone)
        if coming:
            sections.append("⏰ Coming up\n" + "\n".join(coming))
    except CalendarError as error:
        now = now or datetime.now().astimezone()
        sections.insert(0, f"☀️ Good morning · {now:%a %d %b}")
        sections.append(f"📅 Calendar unavailable: {error}")

    where, _ = home_city()
    if where:
        try:
            sections.append(weather_line(where))
        except Exception:
            sections.append(f"🌡️ Weather for {_city_name(where)} unavailable right now")

    sections.append(_price_changes(user_id))
    return "\n\n".join(sections)[:MAX_TEXT]


def _summary_time():
    """The configured send time as a clock time, or None when the summary is off."""
    text = config.MORNING_SUMMARY_TIME.strip()
    return parse_check_times(text)[0] if text else None


def summary_is_due(now: datetime | None = None) -> bool:
    """True once per day: after the send time, before it goes stale, and not already sent today."""
    send_at = _summary_time()
    if send_at is None:
        return False
    now = now or datetime.now()
    scheduled = datetime.combine(now.date(), send_at)
    if not scheduled <= now < scheduled + timedelta(hours=SUMMARY_CATCH_UP_HOURS):
        return False
    return pricewatch_storage.get_state(SUMMARY_LAST_SENT_KEY) != now.date().isoformat()


def mark_summary_sent(now: datetime | None = None) -> None:
    pricewatch_storage.set_state(SUMMARY_LAST_SENT_KEY, (now or datetime.now()).date().isoformat())


# ---------- Status ----------

def _local(stamp: str | None) -> str:
    """A stored UTC time as local 'YYYY-MM-DD HH:MM', or 'never'."""
    if not stamp:
        return "never"
    return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M")


def format_status(user_id: int) -> str:
    """What is configured and working, without revealing any key."""
    try:
        zone = get_calendar().timezone()
        calendar = f"connected ({zone})"
    except CalendarError as error:
        calendar = f"not working: {error}"

    watches = pricewatch_storage.list_watches(user_id)
    last_check = _local(pricewatch_storage.get_state(LAST_CHECK_KEY))
    times = ", ".join(t.strftime("%H:%M") for t in parse_check_times(config.PRICE_CHECK_TIMES))
    summary_time = _summary_time()
    last_summary = pricewatch_storage.get_state(SUMMARY_LAST_SENT_KEY) or "never"
    where, source = home_city()
    summary = f"daily at {summary_time:%H:%M} (last sent: {last_summary})" if summary_time else "off"
    return "\n".join([
        "🤖 Status",
        f"Gemini: {config.MODELS[0]} (+{len(config.MODELS) - 1} fallbacks)",
        f"Calendar: {calendar}",
        f"Voice (Groq): {'configured' if config.GROQ_API_KEY else 'not configured'}",
        f"Prices: {len(watches)} tracked, checked at {times} (last full check: {last_check})",
        f"Morning summary: {summary}",
        f"Weather city: {f'{_city_name(where)} (from {source})' if where else 'unknown (tell me with /city)'}",
        f"Web app: {config.WEB_PUBLIC_URL}",
    ])


def untrack(user_id: int, watch_id: int) -> str:
    """Stops tracking one product by its id and says which one. Used by /untrack."""
    watch = next((w for w in pricewatch_storage.list_watches(user_id) if w["id"] == watch_id), None)
    if watch is None or not pricewatch_storage.delete_watch(user_id, watch_id):
        return f"No tracked product with id {watch_id}. See your ids with /tracked."
    return f"Stopped tracking #{watch_id} {watch['title']}."

