"""
weather.py - Tool that gets the current weather using the Open-Meteo API.

Open-Meteo is free and needs no account or API key.
"""

import httpx  # HTTP client (already installed as a dependency of other libraries).

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


def get_weather(city: str) -> str:
    """Gets the current weather and today's forecast for a city.

    Use this whenever the user asks about the weather, temperature, rain or
    wind in a specific place. Prefer it over `search_web` for weather.

    Args:
        city: City name, e.g. "Mexico City" or "Madrid".
    """
    try:
        # Step 1: turn the city name into coordinates (geocoding).
        geo = httpx.get(
            GEOCODING_URL,
            params={"name": city, "count": 1, "language": "en"},
            timeout=10,
        ).json()
        places = geo.get("results")
        if not places:
            return f"City not found: {city}"
        place = places[0]

        # Step 2: ask for the current weather and today's forecast.
        data = httpx.get(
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