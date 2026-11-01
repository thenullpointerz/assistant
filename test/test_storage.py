"""test_storage.py - Simulates a before/during-event comparison with fake data."""

import _setup  # noqa: F401  (adds the project root to sys.path)

from pathlib import Path

from pricewatch import storage

# Use a throwaway database so real data is never touched.
storage.DB_PATH = Path("memory") / "test_pricewatch.db"
storage.DB_PATH.unlink(missing_ok=True)  # Start from scratch each run.

storage.init_db()

watch_id = storage.add_watch(
    user_id=1,
    url="https://example.com/ip/switch",
    title="Fake Nintendo Switch",
    query="nintendo switch",
    store="Example Store",
)

# Fake readings: stable price before the event, a drop during it.
fake_readings = [
    ("2026-11-02T09:00:00", 6999.0),
    ("2026-11-06T09:00:00", 6999.0),
    ("2026-11-10T09:00:00", 7499.0),  # price rises before the "sale"
    ("2026-11-14T09:00:00", 5999.0),
    ("2026-11-16T09:00:00", 5799.0),
]
for date, price in fake_readings:
    storage.record_price(watch_id, price, "MXN", True, checked_at=date)

print("Watches of user 1:", storage.list_watches(1))
print()
print("Before (Nov 1-13):", storage.summarize_period(watch_id, "2026-11-01", "2026-11-13"))
print("During (Nov 14-17):", storage.summarize_period(watch_id, "2026-11-14", "2026-11-17"))
print("Empty period:", storage.summarize_period(watch_id, "2026-12-01", "2026-12-05"))
print("Another user sees:", storage.list_watches(2))