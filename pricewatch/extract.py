"""
extract.py - Reads a product's price from its page.

Most online stores publish the price in a JSON-LD block (the format meant for
Google). Reading it is free, exact and needs no AI.
"""

import json
import re
from dataclasses import dataclass

from pricewatch.fetch import fetch_html

# Finds every <script type="application/ld+json"> block in the HTML.
JSON_LD_PATTERN = re.compile(
    r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.DOTALL
)


class PriceNotFound(Exception):
    """Raised when the page has no readable price."""


@dataclass
class PriceInfo:
    title: str
    price: float
    currency: str
    in_stock: bool | None  # None when the store does not say.
    url: str


def _iter_products(data):
    """Yields every dict of type Product inside a JSON-LD structure."""
    if isinstance(data, list):
        for item in data:
            yield from _iter_products(item)
    elif isinstance(data, dict):
        if "Product" in str(data.get("@type")):
            yield data
        for item in data.get("@graph", []):  # Some sites nest items in @graph.
            yield from _iter_products(item)


def _read_offer(offers):
    """Returns (price, currency, availability) from the first usable offer."""
    if isinstance(offers, dict):
        offers = [offers]
    for offer in offers or []:
        # AggregateOffer uses lowPrice instead of price.
        raw = offer.get("price") or offer.get("lowPrice")
        if raw in (None, ""):
            continue
        try:
            price = float(str(raw).replace(",", ""))
        except ValueError:
            continue
        return price, offer.get("priceCurrency", ""), str(offer.get("availability", ""))
    return None


def extract_price(url: str) -> PriceInfo:
    """Downloads the product page and returns its price. Raises PriceNotFound."""
    final_url, html = fetch_html(url)

    for block in JSON_LD_PATTERN.findall(html):
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue  # Ignore malformed blocks.
        for product in _iter_products(data):
            offer = _read_offer(product.get("offers"))
            if offer is None:
                continue
            price, currency, availability = offer
            return PriceInfo(
                title=str(product.get("name", "")).strip(),
                price=price,
                currency=currency,
                in_stock=("InStock" in availability) if availability else None,
                url=final_url,
            )

    raise PriceNotFound("No structured price found on this page.")