"""
check.py - Reads the current price of every watched product, saves it and
detects price drops. It does not need Telegram or Gemini.
"""

import time
from datetime import datetime, timedelta, timezone

from pricewatch import storage
from pricewatch.extract import PriceNotFound, extract_price
from pricewatch.fetch import FetchError

PAUSE_SECONDS = 2  # Small pause between stores so we do not hammer them.
MIN_DROP_PERCENT = 5.0  # A price must be at least this % below the reference to alert.
REFERENCE_DAYS = 30  # The reference price is the highest price of the last N days.
LAST_CHECK_KEY = "last_full_check"


def is_check_due(interval_hours: float) -> bool:
    """True if no full check has run yet, or the last one is older than the interval."""
    last = storage.get_state(LAST_CHECK_KEY)
    if last is None:
        return True
    elapsed = datetime.now(timezone.utc) - datetime.fromisoformat(last)
    return elapsed >= timedelta(hours=interval_hours)


def mark_checked() -> None:
    """Remembers that a full check just happened (UTC, so time zones never matter)."""
    storage.set_state(LAST_CHECK_KEY, datetime.now(timezone.utc).isoformat(timespec="seconds"))


def _should_alert(watch_id: int, price: float, reference: float | None) -> bool:
    """Decides whether this price deserves a drop alert. It also updates the alert state.

    Rule: alert when the price is at least MIN_DROP_PERCENT below the reference
    (highest price of the last REFERENCE_DAYS days), but only once per drop:
    no new alert unless the price falls another MIN_DROP_PERCENT below the price
    of the last alert, or it recovers above the threshold and drops again.
    """
    key = f"last_alert:{watch_id}"
    factor = 1 - MIN_DROP_PERCENT / 100

    if reference is None or price > reference * factor:
        storage.delete_state(key)  # Not low enough (or no history): reset the state.
        return False

    last_alert = storage.get_state(key)
    if last_alert is not None and price > float(last_alert) * factor:
        return False  # We already alerted about this drop.

    storage.set_state(key, str(price))
    return True


def check_all(only_id: int | None = None) -> list[dict]:
    """Checks every watch, or only the one with id `only_id` if given."""
    results = []
    for watch in storage.all_watches():
        if only_id is not None and watch["id"] != only_id:
            continue  # Skip the products we were not asked to check.
        result = {
            "watch_id": watch["id"],
            "user_id": watch["user_id"],  # Telegram id: who to alert.
            "title": watch["title"],
            "url": watch["url"],
        }
        try:
            info = extract_price(watch["url"])
        except (PriceNotFound, FetchError) as error:
            # One broken page must not stop the others.
            result["error"] = str(error)
            results.append(result)
            continue

        # Read BEFORE saving the new price, so they describe the past.
        previous = storage.latest_price(watch["id"])
        reference = storage.reference_price(watch["id"], REFERENCE_DAYS)
        storage.record_price(watch["id"], info.price, info.currency, info.in_stock)

        result["price"] = info.price
        result["currency"] = info.currency
        result["previous"] = previous["price"] if previous else None
        result["reference"] = reference
        result["dropped"] = _should_alert(watch["id"], info.price, reference)
        results.append(result)
        time.sleep(PAUSE_SECONDS)
    return results