"""
check.py - Reads the current price of every watched product and saves it.

Meant to run once a day from a scheduler. It does not need Telegram or Gemini.
"""

import time

from pricewatch import storage
from pricewatch.extract import PriceNotFound, extract_price
from pricewatch.fetch import FetchError

PAUSE_SECONDS = 2  # Small pause between stores so we do not hammer them.


def check_all() -> list[dict]:
    """Checks every watch. Returns one result dict per watch."""
    results = []
    for watch in storage.all_watches():
        result = {"watch_id": watch["id"], "title": watch["title"]}
        try:
            info = extract_price(watch["url"])
        except (PriceNotFound, FetchError) as error:
            # One broken page must not stop the others.
            result["error"] = str(error)
            results.append(result)
            continue

        previous = storage.latest_price(watch["id"])  # Read BEFORE saving the new one.
        storage.record_price(watch["id"], info.price, info.currency, info.in_stock)
        result["price"] = info.price
        result["currency"] = info.currency
        result["previous"] = previous["price"] if previous else None
        results.append(result)
        time.sleep(PAUSE_SECONDS)
    return results

def delete_watch(user_id: int, watch_id: int) -> bool:
    """Deletes a watch and, by cascade, all its saved prices.

    The user_id check makes sure nobody can delete another user's watch.
    Returns True if something was deleted.
    """
    with closing(_connect()) as conn, conn:
        cursor = conn.execute(
            "DELETE FROM watches WHERE id = ? AND user_id = ?", (watch_id, user_id)
        )
        return cursor.rowcount > 0