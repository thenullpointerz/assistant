"""
search.py - Finds candidate product pages on the web.

It only returns candidates. Choosing the right one is left to the assistant
(the model), so pricewatch itself needs no AI and no fixed list of stores.
"""

from ddgs import DDGS  # DuckDuckGo search client (free, no API key).


class SearchError(Exception):
    """Raised when the web search fails."""


def find_candidates(product: str, store: str = "", max_results: int = 8) -> list[dict]:
    """Searches '<product> <store>' and returns [{title, url, snippet}, ...]."""
    query = f"{product} {store}".strip()
    try:
        results = DDGS().text(query, max_results=max_results)
    except Exception as error:
        raise SearchError(f"Search failed: {error}") from error
    return [
        {"title": item["title"], "url": item["href"], "snippet": item["body"]}
        for item in results
    ]