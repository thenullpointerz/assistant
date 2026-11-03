"""test_calendar_client.py - Tests the Apps Script calendar client and the backend selector (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from core import config
from integrations import calendar as calendar_package
from integrations.calendar import CalendarError, CalendarNotConfigured, get_calendar, use_calendar
from integrations.calendar.appsscript import AppsScriptCalendar
from integrations.calendar.google_api import GoogleApiCalendar

sys.stdout.reconfigure(encoding="utf-8")

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


SECRET = "test-secret-do-not-leak-0123456789"
URL = "https://script.google.com/macros/s/FAKE-ID/exec"
ECHO = "https://script.googleusercontent.com/macros/echo?user_content_key=abc"
MEXICO = ZoneInfo("America/Mexico_City")

# ---------- A fake Apps Script server (it answers like the real one: POST -> redirect -> JSON) ----------

seen: list[dict] = []  # Every request body the "script" received.
answers: dict = {}  # action -> dict (or a function of the body) to answer with.
mode = {"kind": "normal"}  # Switches that simulate failures.


def last_body(action: str) -> dict:
    """The most recent request of a given kind (parsing an event may add an 'info' request after it)."""
    return [body for body in seen if body["action"] == action][-1]


def raw_event(**overrides) -> dict:
    event = {
        "id": "evt1@google.com", "title": "Dentist", "start": "2026-11-27T19:00:00.000Z",
        "end": "2026-11-27T21:00:00.000Z", "all_day": False, "location": "Clinic",
        "description": "Bring the card", "reminders_minutes": [4320, 60], "created_by_assistant": True,
    }
    event.update(overrides)
    return event


def handler(request: httpx.Request) -> httpx.Response:
    if mode["kind"] == "network":
        raise httpx.ConnectError("no route", request=request)
    if request.method == "POST":
        body = json.loads(request.content)
        seen.append(body)
        if mode["kind"] == "http500":
            return httpx.Response(500, text="boom")
        if mode["kind"] == "html":
            return httpx.Response(200, text="<html>Sign in to Google</html>")
        reply = answers.get(body["action"], {"ok": False, "error": "unknown action"})
        mode["pending"] = reply(body) if callable(reply) else reply
        return httpx.Response(302, headers={"location": ECHO})  # Apps Script redirects the result.
    return httpx.Response(200, json=mode["pending"])  # The redirected GET returns the actual answer.


def client() -> AppsScriptCalendar:
    mode["kind"] = "normal"
    return AppsScriptCalendar(URL, SECRET, client=httpx.Client(transport=httpx.MockTransport(handler)))


def message_of(call) -> str:
    try:
        call()
    except CalendarError as error:
        return str(error)
    return ""


# ---------- Construction ----------

expect("a non-https URL is refused", "https" in message_of(lambda: AppsScriptCalendar("http://x/exec", SECRET)))

# ---------- Time zone ----------

answers["info"] = {"ok": True, "timezone": "America/Mexico_City", "calendar": "Me"}
cal = client()
seen.clear()
expect("the time zone comes from the calendar", cal.timezone() == "America/Mexico_City")
cal.timezone()
expect("it is asked only once", [b["action"] for b in seen] == ["info"])
expect("every request carries the secret and the action", seen[0]["secret"] == SECRET and seen[0]["action"] == "info")

# ---------- Listing ----------

answers["list"] = {"ok": True, "events": [raw_event(), raw_event(id="evt2@google.com", title="All day", all_day=True,
                                                                      reminders_minutes=[], created_by_assistant=False)]}
cal = client()
start, end = datetime(2026, 11, 27, tzinfo=MEXICO), datetime(2026, 11, 28, tzinfo=MEXICO)
events = cal.list_events(start, end)
expect("the range is sent as ISO times with their offset", last_body("list")["start"] == "2026-11-27T00:00:00-06:00")
expect("two events are parsed", len(events) == 2)
expect("UTC times are converted to the calendar's zone (19:00Z is 13:00 in Mexico City)",
       events[0].start == datetime(2026, 11, 27, 13, 0, tzinfo=MEXICO) and events[0].start.utcoffset().total_seconds() == -6 * 3600)
expect("fields are mapped", events[0].location == "Clinic" and events[0].description == "Bring the card"
       and events[0].reminders_minutes == [4320, 60] and events[0].created_by_assistant is True)
expect("all-day and hand-made flags are mapped", events[1].all_day is True and events[1].created_by_assistant is False)

# ---------- Creating ----------

answers["create"] = {"ok": True, "event": raw_event(), "conflicts": [raw_event(id="evt9@google.com", title="Overlaps")]}
cal = client()
created = cal.create_event(
    "Dentist", datetime(2026, 11, 27, 13, tzinfo=MEXICO), datetime(2026, 11, 27, 15, tzinfo=MEXICO),
    description="Bring the card", location="Clinic", reminders_minutes=[4320, 60],
)
sent = last_body("create")
expect("the event is sent with ISO times, notes and place",
       sent["title"] == "Dentist" and sent["start"] == "2026-11-27T13:00:00-06:00" and sent["end"] == "2026-11-27T15:00:00-06:00"
       and sent["description"] == "Bring the card" and sent["location"] == "Clinic")
expect("reminders are sent when given", sent["reminders_minutes"] == [4320, 60])
expect("the created event and its conflicts are returned",
       created.event.title == "Dentist" and [c.title for c in created.conflicts] == ["Overlaps"])

cal.create_event("No reminders given", datetime(2026, 11, 27, 13, tzinfo=MEXICO), datetime(2026, 11, 27, 14, tzinfo=MEXICO))
expect("without reminders the key is left out (the calendar keeps its defaults)", "reminders_minutes" not in last_body("create"))
cal.create_event("None at all", datetime(2026, 11, 27, 13, tzinfo=MEXICO), datetime(2026, 11, 27, 14, tzinfo=MEXICO), reminders_minutes=[])
expect("an empty list is sent as an empty list (no reminders)", last_body("create")["reminders_minutes"] == [])

# ---------- Deleting ----------

answers["delete"] = {"ok": True}
cal = client()
cal.delete_event("evt1@google.com")
expect("delete sends the event id", last_body("delete")["id"] == "evt1@google.com")

# ---------- Errors (and the secret never leaks) ----------

messages = []

answers["info"] = {"ok": False, "error": "unauthorized"}
cal = client()
text = message_of(cal.timezone)
messages.append(text)
expect("a rejected secret is explained", "BOT_SECRET" in text and "APPS_SCRIPT_SECRET" in text)

answers["info"] = {"ok": False, "error": "something broke inside the script"}
text = message_of(client().timezone)
messages.append(text)
expect("an error reported by the script is passed on", "something broke inside the script" in text)

for kind, fragment in (("http500", "HTTP 500"), ("html", "Anyone"), ("network", "could not reach")):
    answers["info"] = {"ok": True, "timezone": "America/Mexico_City"}
    cal = client()
    mode["kind"] = kind
    text = message_of(cal.timezone)
    messages.append(text)
    expect(f"failure mode {kind!r} gives a helpful message", fragment in text)

expect("no error message ever contains the secret", all(SECRET not in m for m in messages) and all(messages))

# ---------- The backend selector ----------

saved = (config.CALENDAR_BACKEND, config.APPS_SCRIPT_URL, config.APPS_SCRIPT_SECRET)
try:
    use_calendar(None)
    config.CALENDAR_BACKEND, config.APPS_SCRIPT_URL, config.APPS_SCRIPT_SECRET = "appsscript", "", ""
    try:
        get_calendar()
        raised = False
    except CalendarNotConfigured as error:
        raised = "APPS_SCRIPT_URL" in str(error)
    expect("without URL and secret the calendar is reported as not configured", raised)

    config.APPS_SCRIPT_URL, config.APPS_SCRIPT_SECRET = URL, SECRET
    use_calendar(None)
    expect("with URL and secret the Apps Script backend is used", isinstance(get_calendar(), AppsScriptCalendar))

    config.CALENDAR_BACKEND = "google"
    use_calendar(None)
    reserved = get_calendar()
    expect("CALENDAR_BACKEND=google selects the reserved Google Cloud backend", isinstance(reserved, GoogleApiCalendar))
    text = message_of(reserved.timezone)
    expect("which says clearly that it is not implemented yet", "not implemented" in text and "appsscript" in text)
    expect("and refuses every operation",
           all(message_of(call) for call in (
               lambda: reserved.list_events(start, end),
               lambda: reserved.create_event("x", start, end),
               lambda: reserved.delete_event("x"),
           )))

    config.CALENDAR_BACKEND = "outlook"
    use_calendar(None)
    expect("an unknown backend name is rejected", "unknown CALENDAR_BACKEND" in message_of(get_calendar))
finally:
    config.CALENDAR_BACKEND, config.APPS_SCRIPT_URL, config.APPS_SCRIPT_SECRET = saved
    use_calendar(None)

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All calendar client checks passed.")
