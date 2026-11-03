"""
The calendar the assistant uses. `get_calendar()` returns the backend chosen in .env:

  CALENDAR_BACKEND=appsscript   (default) a Google Apps Script web app, no billing needed
  CALENDAR_BACKEND=google       the official Calendar API (not implemented yet, see google_api.py)
"""

import time
from datetime import datetime, tzinfo
from zoneinfo import ZoneInfo

from core import config
from integrations.calendar.appsscript import AppsScriptCalendar
from integrations.calendar.base import (
    Calendar,
    CalendarError,
    CalendarEvent,
    CalendarNotConfigured,
    CreatedEvent,
)
from integrations.calendar.google_api import GoogleApiCalendar

__all__ = [
    "Calendar", "CalendarError", "CalendarEvent", "CalendarNotConfigured", "CreatedEvent",
    "get_calendar", "use_calendar", "current_timezone", "timezone_name",
]

_calendar: Calendar | None = None
_zone_cache: tuple[float, tzinfo] | None = None  # (when it was read, the zone)
_zone_failed_at = 0.0
ZONE_TTL_SECONDS = 6 * 3600  # Re-read the calendar's time zone a few times a day.
ZONE_RETRY_SECONDS = 300  # After a failure, do not ask again for a while.


def get_calendar() -> Calendar:
    """The configured calendar. Raises CalendarNotConfigured if .env does not set one up."""
    global _calendar
    if _calendar is not None:
        return _calendar
    backend = config.CALENDAR_BACKEND
    if backend == "appsscript":
        if not (config.APPS_SCRIPT_URL and config.APPS_SCRIPT_SECRET):
            raise CalendarNotConfigured(
                "the calendar is not configured (set APPS_SCRIPT_URL and APPS_SCRIPT_SECRET in .env)"
            )
        _calendar = AppsScriptCalendar(config.APPS_SCRIPT_URL, config.APPS_SCRIPT_SECRET)
    elif backend == "google":
        _calendar = GoogleApiCalendar()
    else:
        raise CalendarNotConfigured(f"unknown CALENDAR_BACKEND {backend!r} (use 'appsscript' or 'google')")
    return _calendar


def use_calendar(calendar: Calendar | None) -> None:
    """Replaces the calendar (tests use it with a fake one). None goes back to the .env setting."""
    global _calendar, _zone_cache, _zone_failed_at
    _calendar = calendar
    _zone_cache, _zone_failed_at = None, 0.0


def current_timezone() -> tzinfo:
    """The calendar's time zone, or this computer's if there is no calendar. Never raises.

    The calendar is asked at most every few hours, and not again for a few
    minutes after a failure, so a slow or unreachable calendar never slows down answers.
    """
    global _zone_cache, _zone_failed_at
    now = time.monotonic()
    if _zone_cache and now - _zone_cache[0] < ZONE_TTL_SECONDS:
        return _zone_cache[1]
    if now - _zone_failed_at >= ZONE_RETRY_SECONDS or _zone_failed_at == 0.0:
        try:
            zone = ZoneInfo(get_calendar().timezone())
            _zone_cache = (now, zone)
            return zone
        except CalendarNotConfigured:
            pass  # No calendar: not a failure, just use the computer's zone.
        except Exception:
            _zone_failed_at = now
    if _zone_cache:  # Keep using the last known zone if the calendar cannot be reached.
        return _zone_cache[1]
    return datetime.now().astimezone().tzinfo


def timezone_name(zone: tzinfo, moment: datetime) -> str:
    """A readable name for a zone: "America/Mexico_City", or "UTC-06:00" for a fixed offset."""
    key = getattr(zone, "key", None)
    if key:
        return key
    offset = moment.astimezone(zone).strftime("%z")
    return f"UTC{offset[:3]}:{offset[3:]}" if offset else "UTC"
