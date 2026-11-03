"""test_location.py - Tests the saved city: the core helpers, the model's tool and the prompt line (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import sys
from pathlib import Path

from core import location, prompts
from pricewatch import storage
from tools import location as tool

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway price database (the saved city lives in its small state table).
storage.DB_PATH = Path("memory") / "test_location.db"
storage.DB_PATH.unlink(missing_ok=True)
storage.init_db()

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


GUADALAJARA = {"name": "Guadalajara", "country": "Mexico", "admin1": "Jalisco",
               "latitude": 20.67, "longitude": -103.34, "timezone": "America/Mexico_City"}
MADRID = {"name": "Madrid", "country": "Spain", "admin1": "Madrid",
          "latitude": 40.41, "longitude": -3.7, "timezone": "Europe/Madrid"}
PLACES = {"guadalajara": GUADALAJARA, "madrid": MADRID}
asked = []


def fake_lookup(city):
    asked.append(city)
    key = city.split(",")[0].strip().lower()
    if key not in PLACES:
        raise LookupError(city)
    return PLACES[key]


location.lookup_place = fake_lookup

expect("nothing is saved at first", location.saved_place() is None)
expect("labels do not repeat parts", location.place_label(MADRID) == "Madrid, Spain" and location.place_label(GUADALAJARA) == "Guadalajara, Jalisco, Mexico")

place = location.set_place("  Guadalajara  ")
expect("setting a city saves the place that was found", place == GUADALAJARA and location.saved_place() == GUADALAJARA)
expect("extra spaces are cleaned before the lookup", asked[-1] == "Guadalajara")
location.set_place("Madrid")
expect("a new city replaces the old one", location.saved_place() == MADRID)

for bad, why in (("", "an empty name"), ("   ", "a blank name"), ("x" * 81, "a very long name")):
    try:
        location.set_place(bad)
        raised = False
    except ValueError:
        raised = True
    expect(f"{why} is refused", raised and location.saved_place() == MADRID)
try:
    location.set_place("Atlantis")
    raised = False
except LookupError:
    raised = True
expect("an unknown city is refused and the saved one is kept", raised and location.saved_place() == MADRID)

storage.set_state(location.STATE_KEY, "not json")
expect("a damaged saved value counts as nothing", location.saved_place() is None)
storage.set_state(location.STATE_KEY, '{"name": "X"}')
expect("a value without coordinates counts as nothing", location.saved_place() is None)

location.set_place("Guadalajara")
expect("clearing says there was one", location.clear_place() is True and location.saved_place() is None)
expect("clearing again says there was none", location.clear_place() is False)

# ---------- The model's tool ----------

answer = tool.set_my_city("Madrid")
expect("the tool saves and names the place, asking the model to say it", location.saved_place() == MADRID
       and "Madrid, Spain" in answer and "Europe/Madrid" in answer and "wrong one" in answer)
expect("the tool explains an unknown city", "could not find" in tool.set_my_city("Atlantis") and location.saved_place() == MADRID)
expect("the tool explains an empty city", "Tell me the city" in tool.set_my_city(""))

# ---------- The prompt ----------

expect("the prompt tells the model where the user is", "currently in Madrid, Spain" in prompts.build_system_prompt())
location.clear_place()
expect("with no saved city the prompt says nothing about it", "currently in" not in prompts.build_system_prompt())

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All location checks passed.")
