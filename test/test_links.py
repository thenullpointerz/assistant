"""test_links.py - Lists product links from a Walmart category and a Sam's search."""

import _setup  # noqa: F401  (adds the project root to sys.path)

from pricewatch.links import list_product_links

PAGES = [
    "https://www.walmart.com.mx/browse/videojuegos/nintendo-switch/consolas/264999_265043_265046",
    "https://www.sams.com.mx/search?q=xbox%20series%20s",
]
for page in PAGES:
    links = list_product_links(page)
    print(f"--- {page}\n    {len(links)} product links")
    for link in links[:6]:
        print(f"    {link['name']}\n      {link['url']}")