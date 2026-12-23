"""EstateSales.net Los Angeles weekend estate sale scout (high-value local arbitrage)."""

from __future__ import annotations

import hashlib
import logging
import re

import httpx
from bs4 import BeautifulSoup

from scraper.models import RawListing

logger = logging.getLogger("la-flip-watch.estatesales")

ESTATE_SALES_LA_URL = "https://www.estatesales.net/CA/Los-Angeles"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

HIGH_SIGNAL_KEYWORDS = re.compile(
    r"\b(mid[- ]?century|mcm|eames|herman miller|camera|leica|nikon|canon|fujifilm|"
    r"synth|moog|vinyl|audio|hi[- ]?fi|mcintosh|marantz|pokemon|baseball cards|trading cards|"
    r"designer|vintage clothing|carhartt|rolex|watch|guitar|fender|gibson)\b",
    re.I,
)


def parse_estatesales_html(html_text: str) -> list[RawListing]:
    """Parse EstateSales.net LA listing cards into RawListing objects."""
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[RawListing] = []
    seen_urls: set[str] = set()

    for link in soup.select('a[href*="/CA/"]'):
        href = str(link.get("href") or "").strip()
        if not re.search(r"/CA/[^/]+/\d+/\d+", href):
            continue
        url = href if href.startswith("http") else f"https://www.estatesales.net{href}"
        if url in seen_urls:
            continue

        text = " ".join(link.get_text(" ", strip=True).split())
        if len(text) < 8:
            continue
        seen_urls.add(url)

        img = link.find("img")
        img_url = str(img.get("src") or img.get("data-src") or "") if img else ""
        matched = sorted({m.group(0).lower() for m in HIGH_SIGNAL_KEYWORDS.finditer(text)})
        note = f"Keywords: {', '.join(matched)}" if matched else "Local LA estate sale"

        lid = "es-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
        results.append(
            RawListing(
                listing_id=lid,
                vertical="estate_sales",
                source="EstateSales.net LA",
                title=text[:140],
                ask=100.0,  # Nominal placeholder (estate sales price items on-site)
                location="Los Angeles, CA",
                url=url,
                description=note,
                image_url=img_url,
            )
        )
    return results


def fetch_estatesales_la(max_sales: int = 20, only_high_signal: bool = False) -> list[RawListing]:
    """Fetch active/upcoming Los Angeles estate sales from EstateSales.net."""
    try:
        with httpx.Client(headers=HEADERS, timeout=15.0, follow_redirects=True) as client:
            resp = client.get(ESTATE_SALES_LA_URL)
            if resp.status_code in {403, 429}:
                logger.warning("EstateSales.net blocked (%s).", resp.status_code)
                return []
            resp.raise_for_status()
            sales = parse_estatesales_html(resp.text)
            if only_high_signal:
                sales = [s for s in sales if s.description.startswith("Keywords:")]
            return sales[:max_sales]
    except Exception as exc:
        logger.warning("EstateSales.net fetch failed: %s", exc)
        return []
