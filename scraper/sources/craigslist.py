"""Deep deterministic Craigslist LA scraper: sub-areas, pagination, and full listing enrichment."""

from __future__ import annotations

import hashlib
import logging
import re
import time
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from scraper.config import CRAIGSLIST_SUBAREAS, MAX_BUDGET_USD, MIN_PRICE_USD
from scraper.models import RawListing

logger = logging.getLogger("la-flip-watch.craigslist")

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


def parse_craigslist_html(html_text: str, vertical: str, subarea: str = "") -> list[RawListing]:
    """Parse Craigslist LA search results HTML into RawListing objects."""
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[RawListing] = []
    source_label = f"Craigslist LA ({subarea.upper()})" if subarea else "Craigslist LA"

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
        location = loc_el.get_text(" ", strip=True) if loc_el else (subarea.upper() or "Los Angeles")
        if not url or not title or price is None:
            continue

        lid = "cl-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        results.append(
            RawListing(
                listing_id=lid,
                vertical=vertical,
                source=source_label,
                title=title,
                ask=price,
                location=location,
                url=url,
            )
        )
    return results


def parse_craigslist_detail_html(html_text: str) -> tuple[str, str]:
    """Extract (description, primary_image_url) from a Craigslist posting page."""
    soup = BeautifulSoup(html_text, "html.parser")
    body = soup.select_one("#postingbody")
    desc = ""
    if body:
        for qr in body.select(".print-information"):
            qr.decompose()
        desc = " ".join(body.get_text(" ", strip=True).split())[:1500]

    img_url = ""
    og_img = soup.find("meta", property="og:image")
    if og_img and og_img.get("content"):
        img_url = str(og_img["content"]).strip()
    else:
        img = soup.select_one(".gallery img, #thumbs img")
        if img and img.get("src"):
            img_url = str(img["src"]).strip()
    return desc, img_url


def enrich_craigslist_listings(
    listings: list[RawListing],
    max_enrich: int = 25,
    delay_seconds: float = 0.6,
) -> list[RawListing]:
    """Fetch full posting descriptions and photo URLs for Craigslist candidates."""
    enriched = 0
    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        for item in listings:
            if enriched >= max_enrich or not item.url.startswith("http"):
                break
            if item.description and item.image_url:
                continue
            try:
                resp = client.get(item.url)
                resp.raise_for_status()
                desc, img = parse_craigslist_detail_html(resp.text)
                if desc:
                    item.description = desc
                if img:
                    item.image_url = img
                enriched += 1
            except Exception as exc:
                logger.debug("Could not enrich %s: %s", item.url, exc)
            if delay_seconds > 0:
                time.sleep(delay_seconds)
    return listings


def fetch_craigslist_la(
    queries_by_vertical: dict[str, list[str]],
    subareas: list[str] | None = None,
    pages_per_query: int = 1,
    max_per_query: int = 120,
    delay_seconds: float = 0.35,
    enrich: bool = False,
) -> list[RawListing]:
    """Poll Craigslist LA across sub-areas, queries, and optional pagination."""
    areas = subareas if subareas is not None else [""]
    all_listings: list[RawListing] = []
    seen_urls: set[str] = set()

    with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
        for area in areas:
            base = (
                f"https://losangeles.craigslist.org/search/{area}/sss"
                if area
                else "https://losangeles.craigslist.org/search/sss"
            )
            for vertical, queries in queries_by_vertical.items():
                for query in queries:
                    for page in range(pages_per_query):
                        params = urlencode(
                            {
                                "query": query,
                                "min_price": MIN_PRICE_USD,
                                "max_price": MAX_BUDGET_USD,
                                "sort": "date",
                                "s": page * 120,
                            }
                        )
                        url = f"{base}?{params}"
                        try:
                            resp = client.get(url)
                            resp.raise_for_status()
                        except Exception as exc:
                            logger.warning("Craigslist query %r (%s) failed: %s", query, area or "all", exc)
                            break

                        parsed = parse_craigslist_html(resp.text, vertical=vertical, subarea=area)
                        if not parsed:
                            break
                        for item in parsed[:max_per_query]:
                            if item.url not in seen_urls:
                                seen_urls.add(item.url)
                                all_listings.append(item)

                        if delay_seconds > 0:
                            time.sleep(delay_seconds)

    if enrich and all_listings:
        enrich_craigslist_listings(all_listings, max_enrich=25)
    return all_listings


def fetch_craigslist_la_deep(
    queries_by_vertical: dict[str, list[str]],
    max_per_query: int = 120,
) -> list[RawListing]:
    """Deep sweep across all 5 LA sub-areas with 2 pages per query."""
    return fetch_craigslist_la(
        queries_by_vertical=queries_by_vertical,
        subareas=CRAIGSLIST_SUBAREAS,
        pages_per_query=2,
        max_per_query=max_per_query,
        delay_seconds=0.35,
        enrich=False,
    )
