"""Polite Facebook Marketplace LA scraper using a persistent local Playwright browser profile.

First-time setup (user logs in manually in a visible Chromium window):
    uv run python -m scraper.sources.facebook_marketplace --login

Subsequent sweeps reuse `.fb_profile/` at a slow, human-like cadence without storing passwords
or bypassing CAPTCHAs/2FA.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import random
import re
import time
from pathlib import Path
from urllib.parse import urlencode

from scraper.config import MAX_BUDGET_USD, MIN_PRICE_USD
from scraper.models import RawListing

logger = logging.getLogger("la-flip-watch.facebook")

DEFAULT_PROFILE_DIR = Path(__file__).resolve().parent.parent.parent / ".fb_profile"
FB_LA_SEARCH_URL = "https://www.facebook.com/marketplace/losangeles/search"


def parse_fb_card_text(text: str, href: str, vertical: str, image_url: str = "") -> RawListing | None:
    """Parse a Facebook Marketplace listing card's visible text into a RawListing."""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if len(lines) < 2:
        return None

    price: float | None = None
    price_idx = -1
    for i, line in enumerate(lines):
        m = re.match(r"^\$([0-9,]+(?:\.[0-9]{2})?)$", line)
        if m:
            price = float(m.group(1).replace(",", ""))
            price_idx = i
            break
    if price is None:
        return None

    remaining = [
        line
        for i, line in enumerate(lines)
        if i != price_idx and line.lower() not in {"just listed", "pending", "sold", "new"}
    ]
    if not remaining:
        return None
    title = remaining[0]
    location = remaining[1] if len(remaining) > 1 else "Los Angeles, CA"

    url = href if href.startswith("http") else f"https://www.facebook.com{href}"
    url = url.split("?")[0]
    lid = "fb-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
    return RawListing(
        listing_id=lid,
        vertical=vertical,
        source="Facebook Marketplace LA",
        title=title,
        ask=price,
        location=location,
        url=url,
        image_url=image_url,
    )


def interactive_login(profile_dir: Path = DEFAULT_PROFILE_DIR) -> None:
    """Open a visible Chromium window so the user can sign in to Facebook manually."""
    from playwright.sync_api import sync_playwright

    profile_dir.mkdir(parents=True, exist_ok=True)
    print(f"Opening visible Chromium with persistent profile: {profile_dir}")
    print("Log into Facebook Marketplace in the browser window, then press Enter here to save & close.")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=False,
            viewport={"width": 1280, "height": 900},
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.facebook.com/marketplace/losangeles/", wait_until="domcontentloaded")
        input("Press Enter once you are signed in and see LA Marketplace listings... ")
        ctx.close()
    print("Saved Facebook Marketplace browser profile.")


def fetch_facebook_marketplace(
    queries_by_vertical: dict[str, list[str]],
    profile_dir: Path = DEFAULT_PROFILE_DIR,
    max_per_query: int = 10,
    min_delay: float = 4.0,
    max_delay: float = 8.0,
    headless: bool = True,
) -> list[RawListing]:
    """Run a polite, slow LA Marketplace sweep using the saved persistent browser profile."""
    if not profile_dir.exists():
        logger.warning(
            "Facebook Marketplace profile not found at %s. "
            "Run `uv run python -m scraper.sources.facebook_marketplace --login` first.",
            profile_dir,
        )
        return []

    from playwright.sync_api import sync_playwright

    all_listings: list[RawListing] = []
    seen_urls: set[str] = set()

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
            viewport={"width": 1280, "height": 900},
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            for vertical, queries in queries_by_vertical.items():
                for query in queries:
                    params = urlencode(
                        {
                            "query": query,
                            "minPrice": MIN_PRICE_USD,
                            "maxPrice": MAX_BUDGET_USD,
                            "sortBy": "creation_time_descend",
                            "exact": "false",
                        }
                    )
                    url = f"{FB_LA_SEARCH_URL}?{params}"
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=25000)
                        page.wait_for_timeout(2500)
                    except Exception as exc:
                        logger.warning("FB Marketplace query %r failed: %s", query, exc)
                        continue

                    # Stop cleanly if Facebook asks for login or a checkpoint
                    current = page.url.lower()
                    if "login" in current or "checkpoint" in current:
                        logger.warning(
                            "Facebook Marketplace requires re-login/checkpoint (%s). Stopping FB sweep.",
                            page.url,
                        )
                        return all_listings

                    cards = page.eval_on_selector_all(
                        'a[href*="/marketplace/item/"]',
                        """els => els.map(el => ({
                            href: el.getAttribute('href') || '',
                            text: el.innerText || '',
                            img: (el.querySelector('img') || {}).src || ''
                        }))""",
                    )
                    added = 0
                    for card in cards:
                        item = parse_fb_card_text(
                            card.get("text", ""),
                            card.get("href", ""),
                            vertical=vertical,
                            image_url=card.get("img", ""),
                        )
                        if item and item.url not in seen_urls:
                            seen_urls.add(item.url)
                            all_listings.append(item)
                            added += 1
                            if added >= max_per_query:
                                break

                    time.sleep(random.uniform(min_delay, max_delay))
        finally:
            ctx.close()

    return all_listings


def send_fb_marketplace_message(
    listing_url: str,
    message_text: str,
    profile_dir: Path = DEFAULT_PROFILE_DIR,
    headless: bool = True,
) -> tuple[bool, str]:
    """Send an explicitly user-approved message to a Facebook Marketplace seller.

    Never bypasses login/CAPTCHA/checkpoints; aborts cleanly if Facebook asks for verification.
    """
    if not listing_url.startswith("https://www.facebook.com/marketplace/item/"):
        return False, "Not a Facebook Marketplace item URL."
    if not profile_dir.exists():
        return False, "No saved Facebook profile found. Run --login first."

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
            viewport={"width": 1280, "height": 900},
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            page.goto(listing_url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(2500)
            cur = page.url.lower()
            if "login" in cur or "checkpoint" in cur:
                return False, "Facebook requires re-login or checkpoint — message NOT sent."

            # Locate the seller message textarea or Message button
            box = page.locator('textarea[placeholder*="message" i], textarea').first
            if box.count() == 0:
                msg_btn = page.get_by_role("button", name=re.compile(r"message", re.I)).first
                if msg_btn.count() > 0:
                    msg_btn.click()
                    page.wait_for_timeout(1500)
                    box = page.locator('textarea, div[contenteditable="true"][role="textbox"]').first

            if box.count() == 0:
                return False, "Could not locate Facebook message box on this listing."

            box.click()
            box.fill(message_text)
            page.wait_for_timeout(600)

            send_btn = page.get_by_role("button", name=re.compile(r"^send", re.I)).first
            if send_btn.count() == 0:
                return False, "Filled message, but could not find Send button."

            send_btn.click()
            page.wait_for_timeout(1500)
            return True, "Message sent via Facebook Marketplace."
        except Exception as exc:
            return False, f"Facebook send error: {type(exc).__name__}: {exc}"
        finally:
            ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Facebook Marketplace persistent-profile helper.")
    parser.add_argument("--login", action="store_true", help="Open a visible browser to sign in once.")
    args = parser.parse_args()
    if args.login:
        interactive_login()
    else:
        parser.print_help()
