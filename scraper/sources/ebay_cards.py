"""Erick's Trading Card Scanner: eBay newly-listed BIN + real 90-day sold-comp verification."""

from __future__ import annotations

import hashlib
import logging
import re
import statistics
import time
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from scraper.config import MAX_BUDGET_USD, MIN_PRICE_USD
from scraper.models import RawListing

logger = logging.getLogger("la-flip-watch.ebay-cards")

EBAY_SEARCH_URL = "https://www.ebay.com/sch/i.html"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class SoldCompStats:
    query: str
    median_usd: float
    low_usd: float
    high_usd: float
    sample_count: int
    source: str

    def summary(self) -> str:
        return (
            f"${self.median_usd:,.0f} median "
            f"(${self.low_usd:,.0f}–${self.high_usd:,.0f}, {self.sample_count} sales via {self.source})"
        )


def _parse_ebay_price(raw: str) -> float | None:
    m = re.search(r"\$([0-9,]+(?:\.[0-9]{2})?)", raw or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_ebay_search_html(html_text: str, sub_vertical: str) -> list[RawListing]:
    """Parse eBay newly-listed Buy-It-Now search results HTML."""
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[RawListing] = []

    for node in soup.select("li.s-item, li.s-card"):
        title_el = node.select_one(".s-item__title, .s-card__title")
        price_el = node.select_one(".s-item__price, .s-card__price")
        link_el = node.select_one("a.s-item__link, a.s-card__link")
        img_el = node.select_one("img")
        if not title_el or not price_el or not link_el:
            continue

        title = title_el.get_text(" ", strip=True)
        if not title or title.lower().startswith("shop on ebay"):
            continue
        price = _parse_ebay_price(price_el.get_text(" ", strip=True))
        url = str(link_el.get("href") or "").split("?")[0].strip()
        if not url or price is None:
            continue

        img_url = str(img_el.get("src") or "") if img_el else ""
        lid = "ebay-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        results.append(
            RawListing(
                listing_id=lid,
                vertical=f"trading_cards:{sub_vertical}",
                source="eBay BIN",
                title=title,
                ask=price,
                location="Online (eBay)",
                url=url,
                image_url=img_url,
            )
        )
    return results


def parse_sold_prices_from_html(html_text: str) -> list[float]:
    """Extract sold listing prices from eBay completed/sold HTML."""
    soup = BeautifulSoup(html_text, "html.parser")
    prices: list[float] = []
    for node in soup.select("li.s-item, li.s-card"):
        title_el = node.select_one(".s-item__title, .s-card__title")
        price_el = node.select_one(".s-item__price, .s-card__price")
        if not title_el or not price_el:
            continue
        if title_el.get_text(" ", strip=True).lower().startswith("shop on ebay"):
            continue
        val = _parse_ebay_price(price_el.get_text(" ", strip=True))
        if val is not None and val > 5:
            prices.append(val)
    return prices


def compute_comp_stats(query: str, prices: list[float], source: str = "eBay 90d sold") -> SoldCompStats | None:
    if not prices:
        return None
    trimmed = sorted(prices)
    # Trim extreme outliers when sample size >= 6
    if len(trimmed) >= 6:
        cut = max(1, len(trimmed) // 10)
        trimmed = trimmed[cut:-cut]
    return SoldCompStats(
        query=query,
        median_usd=round(statistics.median(trimmed), 2),
        low_usd=round(min(trimmed), 2),
        high_usd=round(max(trimmed), 2),
        sample_count=len(prices),
        source=source,
    )


def fetch_sold_comps(query: str, client: httpx.Client | None = None) -> SoldCompStats | None:
    """Fetch 90-day eBay sold comps (gracefully returns None if eBay blocks/403s)."""
    params = urlencode(
        {
            "_nkw": query,
            "LH_Complete": "1",
            "LH_Sold": "1",
            "_sop": "13",  # Ended recently
        }
    )
    url = f"{EBAY_SEARCH_URL}?{params}"
    owns_client = client is None
    http = client or httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True)
    try:
        resp = http.get(url)
        if resp.status_code in {403, 429, 503}:
            logger.warning("eBay sold comps blocked (%s) for %r", resp.status_code, query)
            return None
        resp.raise_for_status()
        prices = parse_sold_prices_from_html(resp.text)
        return compute_comp_stats(query, prices)
    except Exception as exc:
        logger.warning("Sold comps lookup failed for %r: %s", query, exc)
        return None
    finally:
        if owns_client:
            http.close()


def fetch_ebay_trading_cards(
    queries_by_game: dict[str, list[str]],
    max_per_query: int = 10,
    delay_seconds: float = 1.5,
    attach_comps: bool = True,
) -> list[RawListing]:
    """Scan eBay newly-listed Buy-It-Now trading cards and attach real sold comps."""
    all_listings: list[RawListing] = []
    seen_urls: set[str] = set()

    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        for game, queries in queries_by_game.items():
            for query in queries:
                comp_note = ""
                if attach_comps:
                    stats = fetch_sold_comps(query, client=client)
                    if stats:
                        comp_note = f"Verified sold comps for '{query}': {stats.summary()}"
                    if delay_seconds > 0:
                        time.sleep(delay_seconds * 0.5)

                params = urlencode(
                    {
                        "_nkw": query,
                        "LH_BIN": "1",  # Buy It Now only
                        "_sop": "10",   # Newly listed
                        "_udlo": MIN_PRICE_USD,
                        "_udhi": MAX_BUDGET_USD,
                    }
                )
                url = f"{EBAY_SEARCH_URL}?{params}"
                try:
                    resp = client.get(url)
                    if resp.status_code in {403, 429, 503}:
                        logger.warning("eBay BIN blocked (%s) for %r", resp.status_code, query)
                        continue
                    resp.raise_for_status()
                except Exception as exc:
                    logger.warning("eBay BIN query %r failed: %s", query, exc)
                    continue

                for item in parse_ebay_search_html(resp.text, sub_vertical=game)[:max_per_query]:
                    if item.url not in seen_urls:
                        seen_urls.add(item.url)
                        if comp_note:
                            item.description = comp_note
                        all_listings.append(item)

                if delay_seconds > 0:
                    time.sleep(delay_seconds)

    return all_listings
