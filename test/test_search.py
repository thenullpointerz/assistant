"""test_search.py - Checks that product search returns pages of the store."""

import _setup  # noqa: F401  (adds the project root to sys.path)

from pricewatch.search import find_candidates

for product, store in [("xbox series s", "Sam's Club"), ("nintendo switch", "Walmart")]:
    print(f"--- {product} @ {store}")
    for item in find_candidates(product, store):
        print(f"  {item['url']}\n    {item['title']}")