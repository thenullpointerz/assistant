"""test_price_tools.py - Tests the price tools the model calls, with a fake store (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import sys
from pathlib import Path

from core import prompts
from pricewatch import storage
from pricewatch.extract import PriceInfo, PriceNotFound
from pricewatch.report import format_watch_list
from tools import prices

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway database so real data is never touched.
storage.DB_PATH = Path("memory") / "test_price_tools.db"
storage.DB_PATH.unlink(missing_ok=True)
storage.init_db()

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


prices.current_user_id.set(1)
pages = {
    "https://shop/a": PriceInfo("Product A, 3.9 kg", 1420.0, "MXN", True, "https://shop/a"),
    "https://shop/b": PriceInfo("Product B, 10.9 kg", 3345.0, "MXN", None, "https://shop/b"),
}


def fake_extract(url: str) -> PriceInfo:
    if url not in pages:
        raise PriceNotFound("no price")
    return pages[url]


prices.extract_price = fake_extract

# ---------- Listing ----------

expect("nothing tracked yet", prices.list_tracked_products() == "You are not tracking any product yet.")

prices.track_product("https://shop/a", "product a", "Shop")
prices.track_product("https://shop/b", "product b", "Shop")
ids = {w["title"]: w["id"] for w in storage.list_watches(1)}
storage.delete_watch(1, ids["Product A, 3.9 kg"])  # The survivor keeps its real id (2), not "#1".
listing = prices.list_tracked_products()
survivor = ids["Product B, 10.9 kg"]

expect("the listing keeps the real id of each product", survivor != 1 and listing.startswith(f"#{survivor} Product B, 10.9 kg - "))
expect("the listing shows the price and the link", "3,345.00 MXN" in listing and "https://shop/b" in listing)
expect("the tool and the /tracked command give identical text", listing == format_watch_list(1))

prices.current_user_id.set(2)
expect("another user does not see these products", prices.list_tracked_products() == "You are not tracking any product yet.")
prices.current_user_id.set(0)
expect("without a user context nothing is listed", prices.list_tracked_products() == "No user context.")
prices.current_user_id.set(1)

# ---------- A one-time lookup never tracks anything ----------

before = storage.list_watches(1)
answer = prices.get_product_price("https://shop/a")
expect("a one-time price lookup returns the price", "1,420.00 MXN" in answer and "Product A, 3.9 kg" in answer)
expect("and does not add a tracked product", storage.list_watches(1) == before)
expect("an unreadable page is reported, not guessed", "Could not read a price" in prices.get_product_price("https://shop/none"))

# ---------- The model is told to quote ids and titles exactly ----------

docstring = prices.list_tracked_products.__doc__
expect("the tool asks the model to keep ids and titles as returned", "exactly as returned" in docstring and "renumber" in docstring)
expect("the system prompt forbids renumbering or renaming tracked products",
       "never renumber the list" in prompts.BASE_PROMPT and "never rename a product" in prompts.BASE_PROMPT)

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All price tool checks passed.")
