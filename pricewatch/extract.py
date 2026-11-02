"""
extract.py - Reads a product's price from its page.

Most online stores publish the price in a JSON-LD block (the format meant for
Google). Reading it is free, exact and needs no AI.
"""

import json
import re
from dataclasses import dataclass
from html import unescape

from pricewatch.fetch import fetch_html

# Finds every <script type="application/ld+json"> block in the HTML.
JSON_LD_PATTERN = re.compile(
    r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.DOTALL
)
# Microdata: the older schema.org format, e.g. <span itemprop="price">3470.0</span>.
PRICE_TAG = re.compile(
    r'<(\w+)([^>]*\bitemprop=["\']price["\'][^>]*)>([^<]*)', re.IGNORECASE
)
CURRENCY_TAG = re.compile(
    r'<[^>]*itemprop=["\']priceCurrency["\'][^>]*>', re.IGNORECASE
)
OG_TITLE = re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']', re.IGNORECASE
)
H1 = re.compile(r"<h1[^>]*>(.*?)</h1>", re.IGNORECASE | re.DOTALL)
TITLE_TAG = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _attr(tag: str, name: str) -> str | None:
    """Value of an HTML attribute inside a tag string, or None."""
    match = re.search(rf'\b{name}=["\']([^"\']*)["\']', tag, re.IGNORECASE)
    return match.group(1) if match else None


def _clean_text(text: str) -> str:
    """Turns a title scraped from HTML into plain text.

    Some stores publish titles with escaped markup, e.g. "&lt;p&gt;Name&lt;/p&gt;".
    Unescape, drop any tags, unescape what the tags hid (&#039;) and tidy the spaces.
    """
    text = unescape(text)
    text = re.sub(r"<[^>]+>", "", text)
    return " ".join(unescape(text).split())


def _page_title(html: str) -> str:
    """The best product name on the page: og:title, then the <h1> heading, then <title>.

    The <h1> is usually the full product name (with size or weight), and some
    stores publish a wrong <title>, so it comes before it.
    """
    for pattern in (OG_TITLE, H1, TITLE_TAG):
        match = pattern.search(html)
        if match:
            title = _clean_text(match.group(1))
            if title:
                return title
    return ""


def _read_microdata(url: str, html: str) -> "PriceInfo | None":
    """Fallback for stores that publish the price as Microdata instead of JSON-LD."""
    match = PRICE_TAG.search(html)
    if not match:
        return None
    # The price is either in a content="..." attribute or in the tag's text.
    raw = _attr(match.group(2), "content") or match.group(3)
    try:
        price = float(re.sub(r"[^\d.]", "", raw.replace(",", "")))
    except ValueError:
        return None
    if price <= 0:
        return None

    currency_tag = CURRENCY_TAG.search(html)
    currency = (_attr(currency_tag.group(0), "content") or "") if currency_tag else ""

    return PriceInfo(title=_page_title(html), price=price, currency=currency, in_stock=None, url=url)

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
                title=_clean_text(str(product.get("name", ""))),
                price=price,
                currency=currency,
                in_stock=("InStock" in availability) if availability else None,
                url=final_url,
            )

        # No JSON-LD price found: try the Microdata format before giving up.
    microdata = _read_microdata(final_url, html)
    if microdata is not None:
        return microdata

    raise PriceNotFound("No structured price found on this page.")