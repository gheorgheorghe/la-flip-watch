"""Public Reverb listings fetcher (synths, studio gear, guitars — zero API key required)."""

from __future__ import annotations

import hashlib
import logging
import time

import httpx

from scraper.config import MAX_BUDGET_USD, MIN_PRICE_USD
from scraper.models import RawListing

logger = logging.getLogger("la-flip-watch.reverb")

REVERB_API_URL = "https://api.reverb.com/api/listings/all"
HEADERS = {
    "Accept": "application/hal+json",
    "Accept-Version": "3.0",
    "User-Agent": "LAFlipWatch/0.2 (+https://gheorgheorghe.github.io/la-flip-watch/)",
}

DEFAULT_REVERB_QUERIES = [
    "moog sub phatty",
    "moog subsequent",
    "roland juno",
    "teenage engineering op-1",
    "elektron digitakt",
    "sequential prophet",
    "roland sp-404",
]


def parse_reverb_json(payload: dict) -> list[RawListing]:
    """Parse Reverb HAL+JSON listings response into RawListing objects."""
    results: list[RawListing] = []
    for item in payload.get("listings") or []:
        rid = str(item.get("id") or "").strip()
        title = str(item.get("title") or "").strip()
        price_obj = item.get("price") or {}
        try:
            price = float(price_obj.get("amount"))
        except (TypeError, ValueError):
            continue
        if not title or price < MIN_PRICE_USD or price > MAX_BUDGET_USD:
            continue

        links = item.get("_links") or {}
        url = str((links.get("web") or {}).get("href") or "").strip()
        if not url and rid:
            url = f"https://reverb.com/item/{rid}"

        photos = item.get("photos") or []
        img_url = ""
        if photos and isinstance(photos[0], dict):
            img_url = str(((photos[0].get("_links") or {}).get("large_crop") or {}).get("href") or "")

        cond = str((item.get("condition") or {}).get("display_name") or "")
        shop = item.get("shop") or {}
        loc = str(shop.get("name") or "Online (Reverb)")
        lid = "rev-" + hashlib.sha1((rid or url).encode("utf-8")).hexdigest()[:12]
        results.append(
            RawListing(
                listing_id=lid,
                vertical="gear_furniture",
                source="Reverb",
                title=title,
                ask=price,
                location=loc,
                url=url,
                description=f"Condition: {cond}" if cond else "",
                image_url=img_url,
            )
        )
    return results


def fetch_reverb_gear(
    queries: list[str] | None = None,
    max_per_query: int = 8,
    delay_seconds: float = 0.6,
) -> list[RawListing]:
    """Fetch recently listed music/synth gear from Reverb's public JSON API."""
    qlist = queries or DEFAULT_REVERB_QUERIES
    all_listings: list[RawListing] = []
    seen_urls: set[str] = set()

    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        for query in qlist:
            params = {
                "query": query,
                "price_min": MIN_PRICE_USD,
                "price_max": MAX_BUDGET_USD,
                "sort": "published_at|desc",
                "per_page": min(max_per_query, 24),
            }
            try:
                resp = client.get(REVERB_API_URL, params=params)
                if resp.status_code in {403, 429}:
                    logger.warning("Reverb blocked/rate-limited (%s) on %r", resp.status_code, query)
                    continue
                resp.raise_for_status()
            except Exception as exc:
                logger.warning("Reverb query %r failed: %s", query, exc)
                continue

            for item in parse_reverb_json(resp.json())[:max_per_query]:
                if item.url not in seen_urls:
                    seen_urls.add(item.url)
                    all_listings.append(item)

            if delay_seconds > 0:
                time.sleep(delay_seconds)

    return all_listings
