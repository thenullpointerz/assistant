"""
test_calendar_live.py - Checks YOUR real calendar end to end through the Apps Script bridge.

Run it once after setting up the script (see the README, "Calendar"). It creates ONE test
event tomorrow at 23:00 and deletes it right away. It also checks that an event you
made by hand cannot be deleted by the assistant.

Usage: python test/test_calendar_live.py
"""

import _setup  # noqa: F401  (adds the project root to sys.path)

import sys
from datetime import datetime, timedelta

sys.stdout.reconfigure(encoding="utf-8")

from integrations.calendar import CalendarError, CalendarNotConfigured, get_calendar  # noqa: E402

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


try:
    calendar = get_calendar()
    zone_name = calendar.timezone()
except CalendarNotConfigured as error:
    sys.exit(f"Not configured: {error}")
except CalendarError as error:
    sys.exit(f"Could not reach the calendar: {error}")

from zoneinfo import ZoneInfo  # noqa: E402

zone = ZoneInfo(zone_name)
print(f"Calendar time zone: {zone_name}")

now = datetime.now(zone)
upcoming = calendar.list_events(now, now + timedelta(days=7))
print(f"Events in the next 7 days: {len(upcoming)}")
for event in upcoming[:5]:
    print(f"   {event.start:%a %d %b %H:%M} {event.title}")
expect("the calendar can be read", True)

tomorrow = (now + timedelta(days=1)).replace(hour=23, minute=0, second=0, microsecond=0)
created = calendar.create_event(
    "🧪 Assistant test (safe to delete)", tomorrow, tomorrow + timedelta(minutes=30),
    description="Created by test_calendar_live.py. It is deleted a moment later.",
    location="Nowhere", reminders_minutes=[1440, 60],
)
event = created.event
print(f"\nCreated: {event.title} | {event.start:%a %d %b %Y %H:%M}-{event.end:%H:%M} | reminders stored by Google: {event.reminders_minutes}")
expect("the event was created in the right place and time", event.start == tomorrow and event.location == "Nowhere")
expect("the notes were stored", "test_calendar_live.py" in event.description)
expect("the reminders Google stored are the ones asked for (minutes before the start)", sorted(event.reminders_minutes) == [60, 1440])
expect("it is marked as created by the assistant", event.created_by_assistant is True)

listed = [e.id for e in calendar.list_events(tomorrow - timedelta(hours=1), tomorrow + timedelta(hours=2))]
expect("the new event shows up when listing", event.id in listed)

calendar.delete_event(event.id)
listed = [e.id for e in calendar.list_events(tomorrow - timedelta(hours=1), tomorrow + timedelta(hours=2))]
expect("Undo deletes it", event.id not in listed)

by_hand = next((e for e in calendar.list_events(now, now + timedelta(days=60)) if not e.created_by_assistant), None)
if by_hand is None:
    print("SKIP  no event made by hand in the next 60 days to test the delete protection with")
else:
    try:
        calendar.delete_event(by_hand.id)
        refused = False
    except CalendarError as error:
        refused = "refused" in str(error)
    still_there = by_hand.id in [e.id for e in calendar.list_events(by_hand.start, by_hand.end)]
    expect(f"an event you made by hand ({by_hand.title!r}) CANNOT be deleted by the assistant", refused and still_there)

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("Your calendar works end to end.")
