"""
links.py - Lists the product pages linked from a category or search page.

Many stores load their listings with JavaScript, but the product paths are
still present in the raw HTML (often inside embedded JSON), so a regular
expression over the HTML finds them without running a browser.
"""

import re
from urllib.parse import urljoin

from pricewatch.fetch import fetch_html

# Path prefixes that commonly identify a product page (/ip/, /dp/, /p/...).
PRODUCT_PATH = re.compile(
    r"/(?:ip|dp|p|producto|product|products|item)/[A-Za-z0-9\-_%.~/]+", re.IGNORECASE
)


def _name_from_path(path: str) -> str:
    """Builds a readable name from the URL slug, e.g. 'consola-xbox-series-s'."""
    segments = [s for s in path.strip("/").split("/")[1:] if not s.isdigit()]
    slug = max(segments, key=len) if segments else path
    return slug.replace("-", " ").replace("_", " ")


def list_product_links(page_url: str, max_links: int = 30) -> list[dict]:
    """Returns [{name, url}, ...] of product pages found in a page."""
    final_url, html = fetch_html(page_url)

    results, seen = [], set()
    for path in PRODUCT_PATH.findall(html):
        path = path.rstrip("/.")
        # A real product path has an id (4+ digits). This skips asset URLs
        # and navigation links that only share the same prefix.
        if not re.search(r"\d{4,}", path) or path in seen:
            continue
        seen.add(path)
        results.append({"name": _name_from_path(path), "url": urljoin(final_url, path)})
        if len(results) >= max_links:
            break
    return results