"""
price_checks.py - Periodic price checks and the text of their alerts.

The checks are independent of any interface. Sending the alert to the user
(by Telegram or any other channel) is the interface's job.
"""

import asyncio

from core import config
from pricewatch.check import (
    REFERENCE_DAYS,
    check_all,
    is_check_due,
    mark_checked,
    parse_check_times,
)

# The daily check times, validated at startup so a typo in .env fails right away.
try:
    CHECK_TIMES = parse_check_times(config.PRICE_CHECK_TIMES)
except ValueError as error:
    raise SystemExit(f"Invalid PRICE_CHECK_TIMES in .env: {error}") from None


def schedule_text() -> str:
    """The check times as text, e.g. "00:15, 09:00, 12:30"."""
    return ", ".join(t.strftime("%H:%M") for t in CHECK_TIMES)


async def run_price_check(only_id: int | None = None) -> list[dict]:
    """Checks tracked products (all, or just `only_id`). Returns one result per product."""
    # check_all makes blocking network calls: run it in a worker thread so the
    # assistant keeps answering messages while it works.
    results = await asyncio.to_thread(check_all, only_id)

    # Remember when the last FULL check happened. If every product failed (for
    # example no internet), do not mark it, so the next tick retries.
    if only_id is None and (not results or any("error" not in r for r in results)):
        mark_checked()
    return results


async def run_due_price_check() -> list[dict] | None:
    """Runs a full check only if a scheduled time has passed since the last one.

    Returns None when no check was due.
    """
    if not is_check_due(CHECK_TIMES):
        return None  # Not yet: nothing to do.
    print("[price check] due, running scheduled check")
    return await run_price_check()


def format_drop_alert(result: dict) -> str:
    """Text of the alert for a result whose price dropped."""
    reference = result["reference"]
    drop = (reference - result["price"]) / reference * 100
    return (
        f"Price drop: {result['title']}\n"
        f"Highest price of the last {REFERENCE_DAYS} days: {reference:,.2f}\n"
        f"Now: {result['price']:,.2f} {result['currency']} (-{drop:.1f}%)\n"
        f"{result['url']}"
    )


def format_check_summary(results: list[dict]) -> str:
    """One line per checked product, for the "check now" command."""
    lines = []
    for r in results:
        if "error" in r:
            lines.append(f"#{r['watch_id']} {r['title']}: could not read ({r['error']})")
            continue
        was = ""
        if r["previous"] is not None and r["previous"] != r["price"]:
            was = f" (was {r['previous']:,.2f})"
        lines.append(f"#{r['watch_id']} {r['title']}: {r['price']:,.2f} {r['currency']}{was}")
    return "\n".join(lines)
