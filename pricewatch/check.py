"""
check.py - Reads the current price of every watched product, saves it and
detects price drops. It does not need Telegram or Gemini.
"""

import time

from pricewatch import storage
from pricewatch.extract import PriceNotFound, extract_price
from pricewatch.fetch import FetchError

PAUSE_SECONDS = 2  # Small pause between stores so we do not hammer them.
MIN_DROP_PERCENT = 1.0  # Drops smaller than this are ignored (avoids noise).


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

        previous = storage.latest_price(watch["id"])  # Read BEFORE saving the new one.
        storage.record_price(watch["id"], info.price, info.currency, info.in_stock)

        previous_price = previous["price"] if previous else None
        result["price"] = info.price
        result["currency"] = info.currency
        result["previous"] = previous_price
        # A drop = the new price is lower than the last one by at least MIN_DROP_PERCENT.
        result["dropped"] = (
            previous_price is not None
            and info.price <= previous_price * (1 - MIN_DROP_PERCENT / 100)
        )
        results.append(result)
        time.sleep(PAUSE_SECONDS)
    return results