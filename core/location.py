"""
location.py - The city the user says they are in.

The assistant cannot see where the user is, so the user tells it ("I'm in Guadalajara" or /city).
The place is saved (with its coordinates and time zone) and used for the weather in the morning
summary. Without a saved city, the summary falls back to HOME_CITY and then to the city of this
computer's time zone (see briefing.home_city).
"""

import json
import sqlite3

from pricewatch import storage
from tools.weather import lookup_place

STATE_KEY = "current_place"
MAX_CITY_CHARS = 80


def place_label(place: dict) -> str:
    """"Guadalajara, Jalisco, Mexico" (parts that are missing or repeated are left out)."""
    parts = []
    for key in ("name", "admin1", "country"):
        value = place.get(key)
        if value and value not in parts:
            parts.append(value)
    return ", ".join(parts)


def saved_place() -> dict | None:
    """The place the user last told us, or None."""
    try:
        raw = storage.get_state(STATE_KEY)
    except sqlite3.Error:
        return None  # The database is not set up yet: nothing saved.
    if not raw:
        return None
    try:
        place = json.loads(raw)
        float(place["latitude"]), float(place["longitude"]), place["name"]
        return place
    except (ValueError, KeyError, TypeError):
        return None  # A damaged value is the same as none.


def set_place(city: str) -> dict:
    """Looks the city up and saves it. Raises ValueError (readable) or LookupError if it is not found."""
    city = " ".join(str(city).split())
    if not city:
        raise ValueError("Tell me the city, for example: /city Guadalajara")
    if len(city) > MAX_CITY_CHARS:
        raise ValueError("That is too long to be a city name.")
    place = lookup_place(city)
    storage.set_state(STATE_KEY, json.dumps(place))
    return place


def clear_place() -> bool:
    """Forgets the saved city. True if there was one."""
    had = saved_place() is not None
    storage.delete_state(STATE_KEY)
    return had
