"""Deterministic OfferUp LA scraper (parses __NEXT_DATA__ / search HTML)."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from scraper.config import LA_LAT, LA_LON, LA_RADIUS_MILES, MAX_BUDGET_USD, MIN_PRICE_USD
from scraper.models import RawListing

logger = logging.getLogger("la-flip-watch.offerup")

OFFERUP_SEARCH_URL = "https://offerup.com/search"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def _extract_listings_from_next_data(data: object, vertical: str) -> list[RawListing]:
    """Recursively find OfferUp listing dicts inside __NEXT_DATA__ JSON."""
    found: list[RawListing] = []
    seen_ids: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            # OfferUp tile/listing objects typically have listingId/id + title + price
            lid_raw = node.get("listingId") or node.get("id")
            title = node.get("title")
            price_raw = node.get("price")
            if lid_raw and title and price_raw is not None:
                try:
                    price = float(re.sub(r"[^0-9.]", "", str(price_raw)))
                except ValueError:
                    price = None
                if price is not None and MIN_PRICE_USD <= price <= MAX_BUDGET_USD:
                    lid = f"ou-{lid_raw}"
                    if lid not in seen_ids:
                        seen_ids.add(lid)
                        loc = str(
                            node.get("locationName")
                            or (node.get("location") or {}).get("city")
                            or "Los Angeles"
                        )
                        img = ""
                        image_obj = node.get("image") or {}
                        if isinstance(image_obj, dict):
                            img = str(image_obj.get("url") or "")
                        url = f"https://offerup.com/item/detail/{lid_raw}"
                        found.append(
                            RawListing(
                                listing_id=lid,
                                vertical=vertical,
                                source="OfferUp LA",
                                title=str(title).strip(),
                                ask=price,
                                location=loc,
                                url=url,
                                image_url=img,
                            )
                        )
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    return found


def parse_offerup_html(html_text: str, vertical: str) -> list[RawListing]:
    """Parse OfferUp search HTML via embedded __NEXT_DATA__ or anchor fallback."""
    soup = BeautifulSoup(html_text, "html.parser")
    next_script = soup.find("script", id="__NEXT_DATA__")
    if next_script and next_script.string:
        try:
            payload = json.loads(next_script.string)
            items = _extract_listings_from_next_data(payload, vertical=vertical)
            if items:
                return items
        except json.JSONDecodeError:
            pass

    # Fallback: parse item detail links
    results: list[RawListing] = []
    seen: set[str] = set()
    for a in soup.select('a[href*="/item/detail/"]'):
        href = str(a.get("href") or "")
        url = href if href.startswith("http") else f"https://offerup.com{href}"
        if url in seen:
            continue
        text = " ".join(a.get_text(" ", strip=True).split())
        m = re.search(r"\$([0-9,]+(?:\.[0-9]{2})?)", text)
        if not m:
            continue
        price = float(m.group(1).replace(",", ""))
        title = re.sub(r"\$[0-9,]+(?:\.[0-9]{2})?", "", text).strip(" -·")
        if not title:
            continue
        seen.add(url)
        lid = "ou-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        results.append(
            RawListing(
                listing_id=lid,
                vertical=vertical,
                source="OfferUp LA",
                title=title,
                ask=price,
                location="Los Angeles",
                url=url,
            )
        )
    return results


def fetch_offerup_la(
    queries_by_vertical: dict[str, list[str]],
    max_per_query: int = 12,
    delay_seconds: float = 1.5,
) -> list[RawListing]:
    """Poll OfferUp LA across configured queries."""
    all_listings: list[RawListing] = []
    seen_urls: set[str] = set()

    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        for vertical, queries in queries_by_vertical.items():
            for query in queries:
                params = urlencode(
                    {
                        "q": query,
                        "lat": LA_LAT,
                        "lon": LA_LON,
                        "radius": LA_RADIUS_MILES,
                        "price_min": MIN_PRICE_USD,
                        "price_max": MAX_BUDGET_USD,
                    }
                )
                url = f"{OFFERUP_SEARCH_URL}?{params}"
                try:
                    resp = client.get(url)
                    if resp.status_code in {403, 429}:
                        logger.warning("OfferUp rate-limited/blocked (%s) on %r", resp.status_code, query)
                        continue
                    resp.raise_for_status()
                except Exception as exc:
                    logger.warning("OfferUp query %r failed: %s", query, exc)
                    continue

                for item in parse_offerup_html(resp.text, vertical=vertical)[:max_per_query]:
                    if item.url not in seen_urls:
                        seen_urls.add(item.url)
                        all_listings.append(item)

                if delay_seconds > 0:
                    time.sleep(delay_seconds)

    return all_listings
