"""test_web_auth.py - Tests the web sign-in: one-time codes and sessions (offline, fake clock)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import sqlite3
import sys
from pathlib import Path

from web import auth

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway database so real sessions are never touched.
auth.DB_PATH = Path("memory") / "test_web_auth.db"
auth.DB_PATH.unlink(missing_ok=True)

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


NOW = 1_800_000_000.0  # A fixed "current time" so nothing depends on the real clock.

# ---------- One-time codes ----------

code = auth.create_login_code(now=NOW)
expect("a code is long and random", len(code) >= 40 and code != auth.create_login_code(now=NOW))

session = auth.exchange_code(code, now=NOW + 10)
expect("a fresh code is exchanged for a session", session is not None and len(session) >= 40)
expect("the session is valid", auth.check_session(session, now=NOW + 20))
expect("a code can be used only ONCE", auth.exchange_code(code, now=NOW + 11) is None)

expired = auth.create_login_code(ttl=300, now=NOW)
expect("a code is refused after its 5 minutes", auth.exchange_code(expired, now=NOW + 301) is None)
on_time = auth.create_login_code(ttl=300, now=NOW)
expect("...and accepted right up to the last second", auth.exchange_code(on_time, now=NOW + 299) is not None)

for bad in ("", "nonsense", "x" * 500, None):
    expect(f"a wrong code {str(bad)[:12]!r} is refused", auth.exchange_code(bad, now=NOW) is None)

# ---------- Sessions ----------

expect("an unknown session is refused", not auth.check_session("not-a-session", now=NOW))
expect("an empty or oversized session is refused", not auth.check_session("", now=NOW) and not auth.check_session("x" * 500, now=NOW)
       and not auth.check_session(None, now=NOW))

short = auth.exchange_code(auth.create_login_code(now=NOW), days=1, now=NOW)
expect("a session is valid within its days", auth.check_session(short, now=NOW + 86400 - 1))
expect("and expires after them", not auth.check_session(short, now=NOW + 86400 + 1))

a = auth.exchange_code(auth.create_login_code(now=NOW), now=NOW)
b = auth.exchange_code(auth.create_login_code(now=NOW), now=NOW)
auth.end_session(a)
expect("signing out ends that session only", not auth.check_session(a, now=NOW) and auth.check_session(b, now=NOW))
auth.end_session("not-a-session")
auth.end_session(None)
expect("ending an unknown session is harmless", auth.check_session(b, now=NOW))

pending = auth.create_login_code(now=NOW)
ended = auth.end_all_sessions()
expect("'revoke all' signs everyone out and reports how many", ended >= 1 and not auth.check_session(b, now=NOW))
expect("and cancels pending codes too", auth.exchange_code(pending, now=NOW) is None)

# ---------- What is stored ----------

secret_code = auth.create_login_code(now=NOW)
secret_session = auth.exchange_code(secret_code, now=NOW)
rows = sqlite3.connect(auth.DB_PATH).execute(
    "SELECT hash FROM login_codes UNION ALL SELECT hash FROM sessions").fetchall()
stored = " ".join(row[0] for row in rows)
expect("the database never contains a raw code or session, only hashes",
       secret_code not in stored and secret_session not in stored and all(len(row[0]) == 64 for row in rows))

# ---------- Housekeeping ----------

auth.create_login_code(ttl=10, now=NOW)
auth.create_login_code(now=NOW + 1000)  # Creating a code sweeps the expired ones.
remaining = sqlite3.connect(auth.DB_PATH).execute("SELECT COUNT(*) FROM login_codes WHERE expires_at < ?", (NOW + 1000,)).fetchone()[0]
expect("expired codes are swept away", remaining == 0)

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All web sign-in checks passed.")
