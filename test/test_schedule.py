"""test_schedule.py - Tests the fixed daily check times and the catch-up logic (offline, fake clock)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import asyncio
import os
import subprocess
import sys
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

from pricewatch import check as pw_check
from pricewatch import storage

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway database so real data is never touched.
storage.DB_PATH = Path("memory") / "test_schedule.db"
storage.DB_PATH.unlink(missing_ok=True)
storage.init_db()

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


# ---------- Parsing the times ----------

expect("times are parsed, sorted and de-duplicated",
       pw_check.parse_check_times("12:30, 00:15,09:00,09:00") == [time(0, 15), time(9, 0), time(12, 30)])
expect("a single time works", pw_check.parse_check_times("06:00") == [time(6, 0)])
expect("a trailing comma is harmless", pw_check.parse_check_times("06:00,") == [time(6, 0)])

for bad in ("25:00", "9", "abc", "09:00:30", "12:60", "-1:00", "", " , "):
    try:
        pw_check.parse_check_times(bad)
        raised = False
    except ValueError as error:
        raised = bool(str(error))  # The message must explain the problem.
    expect(f"invalid value {bad!r} is rejected with a message", raised)

# ---------- The most recent scheduled moment ----------

TIMES = [time(0, 15), time(9, 0), time(12, 30)]


def last(year, month, day, hour, minute, second=0) -> datetime:
    return pw_check.last_scheduled_time(TIMES, datetime(year, month, day, hour, minute, second))


expect("08:59 -> this morning's 00:15", last(2026, 11, 2, 8, 59) == datetime(2026, 11, 2, 0, 15))
expect("exactly 09:00 -> 09:00 (the time itself counts)", last(2026, 11, 2, 9, 0) == datetime(2026, 11, 2, 9, 0))
expect("12:29:59 -> 09:00", last(2026, 11, 2, 12, 29, 59) == datetime(2026, 11, 2, 9, 0))
expect("12:30 -> 12:30", last(2026, 11, 2, 12, 30) == datetime(2026, 11, 2, 12, 30))
expect("23:59 -> 12:30 of the same day", last(2026, 11, 2, 23, 59) == datetime(2026, 11, 2, 12, 30))
expect("just before 00:15 -> yesterday's 12:30", last(2026, 11, 2, 0, 10) == datetime(2026, 11, 1, 12, 30))
expect("exactly 00:15 -> 00:15", last(2026, 11, 2, 0, 15) == datetime(2026, 11, 2, 0, 15))
expect("it works across a month change", last(2026, 12, 1, 0, 10) == datetime(2026, 11, 30, 12, 30))

# ---------- Is a check due? ----------

D = datetime(2026, 11, 2)


def at(day_offset: int, hour: int, minute: int, second: int = 0) -> datetime:
    return (D + timedelta(days=day_offset)).replace(hour=hour, minute=minute, second=second)


def set_last_check(moment: datetime) -> None:
    """Stores a last-check time the way mark_checked() does (UTC with an offset)."""
    storage.set_state(pw_check.LAST_CHECK_KEY, moment.astimezone(timezone.utc).isoformat(timespec="seconds"))


def due(now: datetime) -> bool:
    return pw_check.is_check_due(TIMES, now)


storage.delete_state(pw_check.LAST_CHECK_KEY)
expect("with no previous check, one is due", due(at(0, 8, 0)))

set_last_check(at(0, 0, 20))
expect("00:20 check, now 08:59 -> not due", not due(at(0, 8, 59)))
expect("00:20 check, now 09:01 -> due (09:00 passed)", due(at(0, 9, 1)))

set_last_check(at(0, 9, 5))
expect("09:05 check, now 12:29 -> not due", not due(at(0, 12, 29)))
expect("09:05 check, now 12:31 -> due (12:30 passed)", due(at(0, 12, 31)))

set_last_check(at(0, 12, 35))
expect("12:35 check, now 23:59 -> not due", not due(at(0, 23, 59)))
expect("12:35 check, now 00:14 next day -> not due", not due(at(1, 0, 14)))
expect("12:35 check, now 00:16 next day -> due (00:15 passed)", due(at(1, 0, 16)))

set_last_check(at(0, 8, 50))
expect("a manual check at 08:50 does not cancel the 09:00 one", due(at(0, 9, 0, 30)))

set_last_check(at(0, 12, 35))
expect("after 3 days off, a check is due", due(at(3, 10, 0)))
set_last_check(at(3, 10, 0, 5))  # The catch-up check ran.
expect("and only one catch-up: right after it nothing is due", not due(at(3, 10, 5)))
expect("the next real time (12:30) makes it due again", due(at(3, 12, 31)))

# ---------- core.price_checks: the scheduled run ----------

from core import config, price_checks  # noqa: E402

if os.environ.get("PRICE_CHECK_TIMES") is None:
    expect("the default schedule is 00:15, 09:00 and 12:30", price_checks.schedule_text() == "00:15, 09:00, 12:30")

now = datetime.now()
one_hour_ago = (now - timedelta(hours=1)).time().replace(second=0, microsecond=0)
price_checks.CHECK_TIMES = [one_hour_ago]  # A time that has already passed today (or last night).

price_checks.check_all = lambda only_id=None: []  # No network: nothing to check.
storage.delete_state(pw_check.LAST_CHECK_KEY)

first = asyncio.run(price_checks.run_due_price_check())
second = asyncio.run(price_checks.run_due_price_check())
expect("the first scheduled run happens (nothing checked before)", first == [])
expect("and it is remembered: the next tick does nothing", second is None)

failed = [{"watch_id": 1, "user_id": 1, "title": "A", "url": "https://x/a", "error": "blocked"}]
price_checks.check_all = lambda only_id=None: failed
storage.delete_state(pw_check.LAST_CHECK_KEY)
first = asyncio.run(price_checks.run_due_price_check())
third = asyncio.run(price_checks.run_due_price_check())
expect("a run where every product failed is not remembered...", first == failed)
expect("...so the next tick retries", third == failed)

# ---------- A typo in .env fails fast ----------

result = subprocess.run(
    [sys.executable, "-c", "import core.price_checks"],
    env={**os.environ, "PRICE_CHECK_TIMES": "9am,noon"},
    capture_output=True, text=True, cwd=_setup.ROOT,
)
expect("an invalid PRICE_CHECK_TIMES stops the bot with a clear message",
       result.returncode != 0 and "Invalid PRICE_CHECK_TIMES" in result.stderr)

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All schedule checks passed.")
