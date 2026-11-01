"""
__main__.py - Command line entry point: python -m pricewatch check
"""

import sys
from datetime import datetime

from pricewatch import storage
from pricewatch.check import check_all


def main() -> None:
    # Scheduled runs write to a log file: force UTF-8 so accents never crash.
    sys.stdout.reconfigure(encoding="utf-8")

    if len(sys.argv) < 2 or sys.argv[1] != "check":
        print("Usage: python -m pricewatch check")
        return

    storage.init_db()
    print(f"[{datetime.now().isoformat(timespec='seconds')}] Checking prices...")
    for result in check_all():
        if "error" in result:
            print(f"  #{result['watch_id']} {result['title']}: ERROR - {result['error']}")
            continue
        previous = result["previous"]
        change = "" if previous is None or previous == result["price"] else f" (was {previous:,.2f})"
        print(f"  #{result['watch_id']} {result['title']}: {result['price']:,.2f} {result['currency']}{change}")


if __name__ == "__main__":
    main()