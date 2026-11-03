"""
weather.py - Tool that gets the current weather using the Open-Meteo API.

Open-Meteo is free and needs no account or API key.
"""

import httpx  # HTTP client (already installed as a dependency of other libraries).

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def lookup_place(city: str) -> dict:
    """Finds a place by name: {name, country, admin1, latitude, longitude, timezone}.

    "Guadalajara, Mexico" works too: what follows the comma picks the country or state.
    Raises LookupError if nothing matches.
    """
    name, _, hint = city.partition(",")
    geo = httpx.get(
        GEOCODING_URL,
        params={"name": name.strip(), "count": 10 if hint else 1, "language": "en"},
        timeout=10,
    ).json()
    places = geo.get("results") or []
    if hint.strip():
        wanted = hint.strip().lower()
        places = [p for p in places if wanted in (p.get("country", "") + " " + p.get("admin1", "")).lower()] or places
    if not places:
        raise LookupError(f"City not found: {city}")
    keep = ("name", "country", "admin1", "latitude", "longitude", "timezone")
    return {key: places[0].get(key) for key in keep}


def _forecast(place: dict) -> dict:
    """Current weather and today's forecast for a place found with lookup_place."""
    return httpx.get(
        FORECAST_URL,
        params={
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                       "precipitation,wind_speed_10m,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 1,
            "timezone": "auto",  # Use the city's own time zone.
        },
        timeout=10,
    ).json()


def _fetch(city: str):
    """Looks the city up and returns (place, forecast data). Raises LookupError if it is not found."""
    place = lookup_place(city)
    return place, _forecast(place)


def get_weather(city: str) -> str:
    """Gets the current weather and today's forecast for a city.

    Use this whenever the user asks about the weather, temperature, rain or
    wind in a specific place. Prefer it over `search_web` for weather.

    Args:
        city: City name, e.g. "Mexico City" or "Madrid".
    """
    try:
        place, data = _fetch(city)
    except LookupError as error:
        return str(error)
    except Exception as error:
        # Return the error as text so the model can explain it to the user.
        return f"Weather lookup failed: {error}"

    now = data["current"]
    units = data["current_units"]
    today = data["daily"]

    return (
        f"Weather in {place['name']}, {place.get('country', '')} "
        f"(local time {now['time']}):\n"
        f"- Temperature: {now['temperature_2m']}{units['temperature_2m']} "
        f"(feels like {now['apparent_temperature']}{units['apparent_temperature']})\n"
        f"- Humidity: {now['relative_humidity_2m']}{units['relative_humidity_2m']}\n"
        f"- Wind: {now['wind_speed_10m']} {units['wind_speed_10m']}\n"
        f"- Precipitation now: {now['precipitation']} {units['precipitation']}\n"
        f"- WMO weather code: {now['weather_code']} (describe it in words)\n"
        f"- Today: min {today['temperature_2m_min'][0]}, "
        f"max {today['temperature_2m_max'][0]}, "
        f"rain probability {today['precipitation_probability_max'][0]}%"
    )


def weather_icon(code: int) -> str:
    """An emoji for a WMO weather code (language-neutral, so no model is needed to describe it)."""
    if code == 0:
        return "☀️"
    if code in (1, 2):
        return "🌤️"
    if code == 3:
        return "☁️"
    if code in (45, 48):
        return "🌫️"
    if 51 <= code <= 67 or 80 <= code <= 82:
        return "🌧️"
    if 71 <= code <= 77 or code in (85, 86):
        return "❄️"
    if code >= 95:
        return "⛈️"
    return "🌡️"


def weather_line(where) -> str:
    """One compact line for the morning summary. `where` is a city name or a place from lookup_place.

    Raises on failure (the caller decides what to show).
    """
    place = where if isinstance(where, dict) else lookup_place(where)
    data = _forecast(place)
    now, today = data["current"], data["daily"]
    return (
        f"{weather_icon(now['weather_code'])} {place['name']}: {now['temperature_2m']:.0f}°C "
        f"(feels {now['apparent_temperature']:.0f}°), today {today['temperature_2m_min'][0]:.0f}–"
        f"{today['temperature_2m_max'][0]:.0f}°C, rain {today['precipitation_probability_max'][0]}%"
    )
