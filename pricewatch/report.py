"""
report.py - Plain-text summaries of what a user tracks.

One formatter shared by the assistant's tool and the /tracked command, so both
always show exactly the same ids, titles and prices.
"""

from pricewatch import storage


def format_watch_list(user_id: int) -> str:
    """One entry per tracked product: "#id title - latest price", then its link."""
    watches = storage.list_watches(user_id)
    if not watches:
        return "You are not tracking any product yet."
    lines = []
    for watch in watches:
        last = storage.latest_price(watch["id"])
        price = (
            f"{last['price']:,.2f} {last['currency']} on {last['checked_at'][:10]}"
            if last else "no price yet"
        )
        lines.append(f"#{watch['id']} {watch['title']} - {price}\n   {watch['url']}")
    return "\n".join(lines)
