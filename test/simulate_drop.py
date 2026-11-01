"""
simulate_drop.py - Inserts a fake HIGHER latest price to test drop alerts.

Usage: python test/simulate_drop.py <watch_id>   (insert the fake reading)
       python test/simulate_drop.py --undo       (remove the fake readings)
"""

import _setup  # noqa: F401  (adds the project root to sys.path)

import sqlite3
import sys

# A far-future date makes the fake reading count as the "latest" one.
FAKE_DATE = "2999-01-01T00:00:00"

conn = sqlite3.connect("memory/pricewatch.db")
with conn:  # Commits on success.
    if sys.argv[1:] == ["--undo"]:
        cursor = conn.execute("DELETE FROM prices WHERE checked_at = ?", (FAKE_DATE,))
        conn.execute("DELETE FROM state WHERE key LIKE 'last_alert:%'")  # Reset alert memory.
        print(f"Removed {cursor.rowcount} fake reading(s) and the alert memory.")
    else:
        watch_id = int(sys.argv[1])
        cursor = conn.execute(
            "INSERT INTO prices (watch_id, price, currency, in_stock, checked_at) "
            "SELECT watch_id, price * 1.2, currency, in_stock, ? FROM prices "
            "WHERE watch_id = ? ORDER BY checked_at DESC LIMIT 1",
            (FAKE_DATE, watch_id),
        )
        print("Inserted fake reading." if cursor.rowcount else "No readings for that watch.")