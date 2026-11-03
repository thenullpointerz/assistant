"""
location.py - Tool that saves the city the user says they are in.
"""

from core import location


def set_my_city(city: str) -> str:
    """Saves the city where the user is now, so the weather and the morning summary use it.

    Use this when the user says where they are, that they moved, or that they are traveling
    ("I'm in Guadalajara", "estoy en Madrid esta semana"). Do not guess a city the user did not
    say. If several countries have a city with that name, add the country: "Guadalajara, Spain".

    Args:
        city: City name, optionally followed by a comma and the country or state.
    """
    print(f"[tool] set_my_city: {city!r}")
    try:
        place = location.set_place(city)
    except ValueError as error:
        return str(error)
    except LookupError:
        return f"I could not find a city called {city!r}. Ask the user to check the name."
    except Exception as error:
        return f"Could not save the city: {error}"
    return (
        f"Saved: the user is in {location.place_label(place)} (time zone {place.get('timezone')}). "
        "Tell the user which place you saved, so they can correct it if it is the wrong one."
    )
