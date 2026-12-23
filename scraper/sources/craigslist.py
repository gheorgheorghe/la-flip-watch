"""Deterministic Craigslist LA listing fetcher (zero LLM tokens)."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from scraper.config import MAX_BUDGET_USD, MIN_PRICE_USD
from scraper.models import RawListing

logger = logging.getLogger("la-flip-watch.craigslist")

CL_SEARCH_URL = "https://losangeles.craigslist.org/search/sss"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def parse_price(raw: str) -> float | None:
    cleaned = re.sub(r"[^0-9.]", "", raw or "")
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_craigslist_html(html_text: str, vertical: str) -> list[RawListing]:
    """Parse static Craigslist LA search results HTML into RawListing objects."""
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[RawListing] = []

    for node in soup.select("li.cl-static-search-result"):
        link = node.find("a")
        title_el = node.select_one(".title")
        price_el = node.select_one(".price")
        loc_el = node.select_one(".location")
        if not link or not title_el:
            continue

        url = str(link.get("href") or "").strip()
        title = title_el.get_text(" ", strip=True)
        price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
        location = loc_el.get_text(" ", strip=True) if loc_el else "Los Angeles"
        if not url or not title or price is None:
            continue

        lid = "cl-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        results.append(
            RawListing(
                listing_id=lid,
                vertical=vertical,
                source="Craigslist LA",
                title=title,
                ask=price,
                location=location,
                url=url,
            )
        )
    return results


def fetch_craigslist_la(
    queries_by_vertical: dict[str, list[str]],
    max_per_query: int = 15,
    delay_seconds: float = 1.0,
) -> list[RawListing]:
    """Poll Craigslist LA across configured vertical queries."""
    all_listings: list[RawListing] = []
    seen_urls: set[str] = set()

    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        for vertical, queries in queries_by_vertical.items():
            for query in queries:
                params = urlencode(
                    {
                        "query": query,
                        "min_price": MIN_PRICE_USD,
                        "max_price": MAX_BUDGET_USD,
                        "sort": "date",
                    }
                )
                url = f"{CL_SEARCH_URL}?{params}"
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                except Exception as exc:
                    logger.warning("Craigslist query %r failed: %s", query, exc)
                    continue

                parsed = parse_craigslist_html(resp.text, vertical=vertical)
                for item in parsed[:max_per_query]:
                    if item.url not in seen_urls:
                        seen_urls.add(item.url)
                        all_listings.append(item)

                if delay_seconds > 0:
                    time.sleep(delay_seconds)

    return all_listings
