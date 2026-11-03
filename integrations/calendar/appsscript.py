"""
appsscript.py - Calendar backend that talks to a Google Apps Script web app.

The script (apps_script/Code.gs) runs with your own Google account, so it needs
no Google Cloud project and no billing. The bot sends it small JSON requests
with a shared secret.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from integrations.calendar.base import Calendar, CalendarError, CalendarEvent, CreatedEvent


class AppsScriptCalendar(Calendar):
    def __init__(self, url: str, secret: str, client: httpx.Client | None = None, timeout: float = 30):
        if not url.startswith("https://"):
            raise CalendarError("APPS_SCRIPT_URL must start with https://")
        self._url = url
        self._secret = secret
        self._client = client or httpx.Client()
        self._timeout = timeout
        self._timezone: str | None = None  # Asked once, then remembered.

    # ---------- Talking to the script ----------

    def _call(self, action: str, **params) -> dict:
        body = {"secret": self._secret, "action": action, **params}
        try:
            # Apps Script answers a POST with a redirect to the real result, so redirects must be followed.
            response = self._client.post(self._url, json=body, follow_redirects=True, timeout=self._timeout)
        except httpx.HTTPError as error:
            raise CalendarError(f"could not reach the calendar script ({type(error).__name__})") from error
        if response.status_code != 200:
            raise CalendarError(f"the calendar script answered HTTP {response.status_code}")
        try:
            data = response.json()
        except ValueError:
            raise CalendarError(
                "the calendar script did not answer with JSON: check that it is deployed as a web app "
                "with access for 'Anyone' and that APPS_SCRIPT_URL ends with /exec"
            ) from None
        if not data.get("ok"):
            error = str(data.get("error", "unknown error"))
            if error == "unauthorized":
                raise CalendarError(
                    "the calendar script rejected the secret: APPS_SCRIPT_SECRET must equal "
                    "the BOT_SECRET property of the script"
                )
            raise CalendarError(f"the calendar script reported an error: {error[:200]}")
        return data

    def _parse_event(self, raw: dict) -> CalendarEvent:
        zone = ZoneInfo(self.timezone())

        def moment(text: str) -> datetime:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(zone)

        return CalendarEvent(
            id=str(raw["id"]),
            title=str(raw.get("title", "")),
            start=moment(raw["start"]),
            end=moment(raw["end"]),
            all_day=bool(raw.get("all_day")),
            location=str(raw.get("location") or ""),
            description=str(raw.get("description") or ""),
            reminders_minutes=[int(m) for m in raw.get("reminders_minutes") or []],
            created_by_assistant=bool(raw.get("created_by_assistant")),
        )

    # ---------- The Calendar interface ----------

    def timezone(self) -> str:
        if self._timezone is None:
            self._timezone = str(self._call("info")["timezone"])
        return self._timezone

    def list_events(self, start: datetime, end: datetime) -> list[CalendarEvent]:
        data = self._call("list", start=start.isoformat(), end=end.isoformat())
        return [self._parse_event(raw) for raw in data.get("events", [])]

    def create_event(
        self,
        title: str,
        start: datetime,
        end: datetime,
        description: str = "",
        location: str = "",
        reminders_minutes: list[int] | None = None,
    ) -> CreatedEvent:
        params = {
            "title": title,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "description": description,
            "location": location,
        }
        if reminders_minutes is not None:  # Left out: the calendar keeps its default reminders.
            params["reminders_minutes"] = reminders_minutes
        data = self._call("create", **params)
        return CreatedEvent(
            event=self._parse_event(data["event"]),
            conflicts=[self._parse_event(raw) for raw in data.get("conflicts", [])],
        )

    def delete_event(self, event_id: str) -> None:
        self._call("delete", id=event_id)
