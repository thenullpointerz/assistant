"""
google_api.py - Calendar backend for the official Google Calendar API. NOT IMPLEMENTED YET.

This is the reserved slot for the Google Cloud route. It needs a Google Cloud
project, which asks for a billing card at sign-up, so for now the Apps Script
backend (appsscript.py) is used. When you want to switch, implement the four
methods of `Calendar` here and set CALENDAR_BACKEND=google in .env. Nothing
else in the code has to change.

What each method needs (Calendar API v3, library google-api-python-client with
google-auth-oauthlib):

  timezone()      calendars.get("primary")["timeZone"]
  list_events()   events.list(calendarId="primary", timeMin=..., timeMax=...,
                  singleEvents=True, orderBy="startTime")
  create_event()  events.insert(...) with the body:
                    summary, description, location, start/end {dateTime, timeZone},
                    reminders {useDefault: False, overrides: [{method: "popup", minutes: N}]}
                    (or useDefault True when reminders_minutes is None),
                    extendedProperties {private: {created_by_assistant: "1"}}
                  and a conflicts check with events.list over the same range first.
  delete_event()  events.get(...), refuse unless extendedProperties.private has
                  created_by_assistant == "1", then events.delete(...)

Auth: OAuth "Desktop app" client saved as credentials.json, one-time consent in the
browser, token cached in token.json (both are git-ignored). While the OAuth consent
screen is in "Testing" mode Google expires the token every 7 days; publish the app
("In production") to avoid it.
"""

from datetime import datetime

from integrations.calendar.base import Calendar, CalendarError, CalendarEvent, CreatedEvent

NOT_READY = (
    "the Google Calendar API backend is not implemented yet "
    "(see integrations/calendar/google_api.py); use CALENDAR_BACKEND=appsscript"
)


class GoogleApiCalendar(Calendar):
    def timezone(self) -> str:
        raise CalendarError(NOT_READY)

    def list_events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        raise CalendarError(NOT_READY)

    def create_event(
        self,
        title: str,
        start: datetime,
        end: datetime,
        description: str = "",
        location: str = "",
        reminders_minutes: list[int] | None = None,
    ) -> CreatedEvent:
        raise CalendarError(NOT_READY)

    def delete_event(self, event_id: str) -> None:
        raise CalendarError(NOT_READY)
