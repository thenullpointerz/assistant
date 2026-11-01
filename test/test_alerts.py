"""test_alerts.py - Replays a price history day by day and shows when alerts fire."""

import _setup  # noqa: F401  (adds the project root to sys.path)

from datetime import datetime, timedelta
from pathlib import Path

from pricewatch import check, storage

# Throwaway database so real data is never touched.
storage.DB_PATH = Path("memory") / "test_alerts.db"
storage.DB_PATH.unlink(missing_ok=True)
storage.init_db()

check.MIN_DROP_PERCENT = 10.0  # Use 10% for this demo.

watch_id = storage.add_watch(user_id=1, url="https://example.com/p", title="Fake product")

prices = [1420, 1350, 1290, 1230, 1230, 1100, 1450, 1250]
today = datetime.now()

print("day | price | reference | alert?")
for index, price in enumerate(prices):
    when = (today - timedelta(days=len(prices) - index)).isoformat(timespec="seconds")
    reference = storage.reference_price(watch_id)
    alert = check._should_alert(watch_id, price, reference)  # Same call check_all makes.
    storage.record_price(watch_id, price, "MXN", True, checked_at=when)
    shown = f"{reference:,.0f}" if reference else "-"
    print(f"{index + 1:>3} | {price:>5} | {shown:>9} | {'ALERT' if alert else ''}")