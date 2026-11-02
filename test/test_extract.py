"""test_extract.py - Tests price and title extraction on fake product pages (offline)."""

import _setup  # noqa: F401  (adds the project root to sys.path)

import sys
from pathlib import Path

from pricewatch import check as pw_check
from pricewatch import extract, storage
from pricewatch.extract import PriceInfo

sys.stdout.reconfigure(encoding="utf-8")

# Throwaway database so real data is never touched.
storage.DB_PATH = Path("memory") / "test_extract.db"
storage.DB_PATH.unlink(missing_ok=True)
storage.init_db()

failures = []


def expect(name: str, condition: bool) -> None:
    print(("OK    " if condition else "FAIL  ") + name)
    if not condition:
        failures.append(name)


def read(html: str) -> PriceInfo:
    """Runs extract_price on a fake page, without touching the network."""
    extract.fetch_html = lambda url: (url, html)
    return extract.extract_price("https://shop.example/product")


MICRODATA = (
    '<meta itemprop="price" property="product:price:amount" content="3345.0 "/>'
    '<meta itemprop="priceCurrency" property="product:price:currency" content="MXN"/>'
)

# ---------- The page that broke the title (a replica of the real Petco one) ----------

broken = (
    "<html><head>\n\t<title>\n\t\t&lt;p&gt;Hill&#039;s Prescription Diet Metabolic + Mobility | Petco Chile&lt;/p&gt;</title></head>"
    "<body><h1 class='name'>Hill&#039;s Prescription Diet Metabolic + Mobility Croquetas para Perro Adulto, 10.9 kg</h1>"
    + MICRODATA + "</body></html>"
)
info = read(broken)
expect("the price is read from Microdata", info.price == 3345.0 and info.currency == "MXN")
expect("the <h1> product name wins over the wrong <title>",
       info.title == "Hill's Prescription Diet Metabolic + Mobility Croquetas para Perro Adulto, 10.9 kg")

only_title = (
    "<html><head><title>\n\t\t&lt;p&gt;Hill&#039;s Metabolic | Petco Chile&lt;/p&gt;</title></head><body>" + MICRODATA + "</body></html>"
)
info = read(only_title)
expect("an escaped <title> is cleaned: no tags, no entities, no stray spaces",
       info.title == "Hill's Metabolic | Petco Chile")

# ---------- Title sources and their order ----------

with_og = (
    '<html><head><meta property="og:title" content="Name &amp; Brand 5 kg"/><title>Other title</title></head>'
    "<body><h1>Heading</h1>" + MICRODATA + "</body></html>"
)
expect("og:title comes first, with entities decoded", read(with_og).title == "Name & Brand 5 kg")

nested = "<html><body><h1><span> Nested   <b>Name</b> </span></h1>" + MICRODATA + "</body></html>"
expect("tags inside the <h1> are removed", read(nested).title == "Nested Name")

empty_h1 = "<html><head><title>Fallback title</title></head><body><h1> </h1>" + MICRODATA + "</body></html>"
expect("an empty <h1> falls back to <title>", read(empty_h1).title == "Fallback title")

expect("no title anywhere gives an empty title", read("<html><body>" + MICRODATA + "</body></html>").title == "")

# ---------- JSON-LD pages ----------

json_ld = (
    '<html><head><script type="application/ld+json">'
    '{"@type": "Product", "name": "Console &amp; Controller &#039;Pro&#039;", '
    '"offers": {"price": "11,047.36", "priceCurrency": "MXN", "availability": "https://schema.org/InStock"}}'
    "</script><title>Ignored</title></head><body><h1>Ignored too</h1></body></html>"
)
info = read(json_ld)
expect("JSON-LD price, currency and stock are read", (info.price, info.currency, info.in_stock) == (11047.36, "MXN", True))
expect("a JSON-LD name is cleaned and takes priority", info.title == "Console & Controller 'Pro'")

# ---------- Pages without a price ----------

try:
    read("<html><head><title>No price here</title></head><body><h1>x</h1></body></html>")
    raised = False
except extract.PriceNotFound:
    raised = True
expect("a page without a price raises PriceNotFound", raised)

# ---------- Checks repair stored titles ----------

pw_check.PAUSE_SECONDS = 0  # No pause between products in the test.
watch_id = storage.add_watch(1, "https://shop.example/product", "&lt;p&gt;Old bad title&lt;/p&gt;")

pw_check.extract_price = lambda url: PriceInfo("Good title 10.9 kg", 100.0, "MXN", None, url)
result = pw_check.check_all()[0]
stored = storage.list_watches(1)[0]["title"]
expect("a check replaces a bad stored title", stored == "Good title 10.9 kg")
expect("and reports the fixed title in its result", result["title"] == "Good title 10.9 kg")

pw_check.extract_price = lambda url: PriceInfo("", 90.0, "MXN", None, url)
result = pw_check.check_all()[0]
expect("an empty title never overwrites a good one", storage.list_watches(1)[0]["title"] == "Good title 10.9 kg")
expect("the price is still recorded", result["price"] == 90.0)

pw_check.extract_price = lambda url: PriceInfo("Good title 10.9 kg", 80.0, "MXN", None, url)
before = storage.list_watches(1)[0]
pw_check.check_all()
expect("an unchanged title is left alone", storage.list_watches(1)[0] == before)

# ---------- Result ----------

print()
if failures:
    print(f"{len(failures)} check(s) FAILED")
    sys.exit(1)
print("All extraction checks passed.")
