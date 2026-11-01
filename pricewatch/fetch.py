"""
fetch.py - Safe page download for pricewatch.

Only public http(s) URLs are allowed, and every redirect is re-checked so a
malicious site cannot bounce us to an internal address (router, localhost...).
"""

import ipaddress
import socket
from urllib.parse import urljoin, urlparse

import httpx

HEADERS = {"User-Agent": "Mozilla/5.0 (pricewatch)"}
MAX_REDIRECTS = 4


class FetchError(Exception):
    """Raised when a page cannot be downloaded safely."""


def is_public_url(url: str) -> bool:
    """True only for http(s) URLs whose host resolves to public IPs."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    try:
        addresses = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror:
        return False
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


def fetch_html(url: str) -> tuple[str, str]:
    """Downloads a page. Returns (final_url, html). Raises FetchError."""
    # Follow redirects by hand so that every hop passes is_public_url().
    for _ in range(MAX_REDIRECTS):
        if not is_public_url(url):
            raise FetchError("Blocked: only public http(s) URLs are allowed.")
        try:
            response = httpx.get(url, headers=HEADERS, timeout=20, follow_redirects=False)
        except httpx.HTTPError as error:
            raise FetchError(f"Could not open the page: {error}") from error
        if response.is_redirect:
            url = urljoin(url, response.headers["location"])
            continue
        if response.status_code != 200:
            raise FetchError(f"The site answered HTTP {response.status_code} (it may block bots).")
        return url, response.text
    raise FetchError("Too many redirects.")