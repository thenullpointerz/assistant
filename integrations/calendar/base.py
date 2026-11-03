"""
base.py - The calendar interface the assistant relies on.

Anything that can tell the time zone, list, create and delete events can be
plugged in behind it. Today that is a Google Apps Script web app
(appsscript.py); later it can be the Google Calendar API (google_api.py). The
tools and the rest of the code never know which one is in use.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime


class CalendarError(Exception):
    """A calendar problem. The message is safe to show to the user (it never includes secrets)."""


class CalendarNotConfigured(CalendarError):
    """The calendar is not set up in .env."""


@dataclass
class CalendarEvent:
    id: str
    title: str
    start: datetime  # Timezone-aware, in the calendar's time zone.
    end: datetime
    all_day: bool = False
    location: str = ""
    description: str = ""
    reminders_minutes: list[int] = field(default_factory=list)  # Popup reminders, minutes before the start.
    created_by_assistant: bool = False


@dataclass
class CreatedEvent:
    event: CalendarEvent  # The event as the calendar really stored it.
    conflicts: list[CalendarEvent] = field(default_factory=list)  # Events that overlap it.


class Calendar(ABC):
    @abstractmethod
    def timezone(self) -> str:
        """IANA name of the calendar's time zone, e.g. "America/Mexico_City"."""

    @abstractmethod
    def list_events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        """Events that overlap the range [start, end)."""

    @abstractmethod
    def create_event(
        self,
        title: str,
        start: datetime,
        end: datetime,
        description: str = "",
        location: str = "",
        reminders_minutes: list[int] | None = None,
    ) -> CreatedEvent:
        """Creates an event. `reminders_minutes` None keeps the calendar's default reminders."""

    @abstractmethod
    def delete_event(self, event_id: str) -> None:
        """Deletes an event. Implementations must only delete events the assistant created."""
