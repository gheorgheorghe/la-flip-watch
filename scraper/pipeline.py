"""End-to-end LA Flip Watch v2 pipeline CLI: ingest -> dedupe -> Helium -> Neon -> deals.json -> render."""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from render import DEALS_PATH, build_site
from scraper.config import CRAIGSLIST_LA_QUERIES, passes_hard_filters
from scraper.models import NeonVerdict, RawListing
from scraper.scorer import TieredDealScorer
from scraper.sources.craigslist import fetch_craigslist_la
from scraper.storage import ListingStore

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("la-flip-watch.pipeline")

BASE_DIR = Path(__file__).resolve().parent.parent


def merge_verdicts_into_deals(
    deals_data: dict,
    verdicts: list[tuple[RawListing, NeonVerdict]],
    scanned_count: int,
) -> tuple[dict, int, int]:
    """Merge new actionable deals and watchlist items into deals.json without duplicates."""
    existing_ids = {d.get("id") for d in deals_data.get("actionable_deals", [])}
    existing_watch = {w.get("title") for w in deals_data.get("watchlist", [])}

    added_deals = 0
    added_watch = 0
    for listing, verdict in verdicts:
        if verdict.decision == "actionable" and listing.listing_id not in existing_ids:
            deals_data.setdefault("actionable_deals", []).insert(
                0,
                {
                    "id": listing.listing_id,
                    "title": verdict.title,
                    "badge": verdict.badge,
                    "badge_style": verdict.badge_style,
                    "ask": verdict.ask,
                    "est_net": verdict.est_net,
                    "margin_pct": verdict.margin_pct,
                    "risk_label": verdict.risk_label,
                    "source": listing.source,
                    "location": listing.location,
                    "category": listing.vertical.replace("_", " ").title(),
                    "sold_comps": verdict.sold_comps,
                    "net_breakdown": verdict.net_breakdown,
                    "condition": verdict.condition,
                    "safety": verdict.safety,
                    "url": listing.url,
                    "draft_message": verdict.draft_message,
                },
            )
            existing_ids.add(listing.listing_id)
            added_deals += 1
        elif verdict.decision == "watchlist" and verdict.title not in existing_watch:
            deals_data.setdefault("watchlist", []).insert(
                0,
                {
                    "title": verdict.title,
                    "meta": f"${verdict.ask} · Est. ${verdict.est_net} net ({verdict.margin_pct}%)",
                    "source": f"{listing.source} · {listing.location}",
                    "badge": verdict.badge,
                    "badge_style": verdict.badge_style,
                    "draft_message": verdict.draft_message,
                },
            )
            existing_watch.add(verdict.title)
            added_watch += 1

    now_label = datetime.now().strftime("%b %d, %I:%M %p")
    deals_data.setdefault("meta", {})["listings_scanned"] = (
        int(deals_data.get("meta", {}).get("listings_scanned", 0)) + scanned_count
    )
    deals_data["meta"]["subtitle"] = f"Resell Endgame · Updated {now_label} · Gheorghe & Erick"
    deals_data.setdefault("run_log", []).insert(
        0,
        {
            "timestamp": now_label,
            "summary": f"Phase 1 scan · {scanned_count} listings · +{added_deals} deals, +{added_watch} watchlist",
            "detail": "Deterministic Craigslist LA ingest -> parallel Gemini Helium triage -> Gemini 4 Neon analyst.",
        },
    )
    deals_data["run_log"] = deals_data["run_log"][:15]
    return deals_data, added_deals, added_watch


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LA Flip Watch v2 scan pipeline.")
    parser.add_argument("--max-per-query", type=int, default=10)
    parser.add_argument("--dry-run", action="store_true", help="Scrape + hard filter only (no LLM calls).")
    parser.add_argument("--publish", action="store_true", help="Run publish.sh to push to GitHub Pages.")
    args = parser.parse_args()

    # Load .env from repo or fallback to sibling telegram-gemini-bot/.env
    load_dotenv(BASE_DIR / ".env", override=True)
    if not os.environ.get("GEMINI_API_KEY"):
        load_dotenv(BASE_DIR.parent / "telegram-gemini-bot" / ".env", override=True)

    logger.info("Starting Craigslist LA deterministic ingest...")
    raw_listings = fetch_craigslist_la(CRAIGSLIST_LA_QUERIES, max_per_query=args.max_per_query)
    logger.info("Fetched %d raw listings.", len(raw_listings))

    filtered = [item for item in raw_listings if passes_hard_filters(item.title, item.ask)[0]]
    store = ListingStore()
    unseen = store.filter_unseen(filtered)
    logger.info("After hard filters & SQLite dedupe: %d unseen candidates.", len(unseen))

    if args.dry_run or not unseen:
        logger.info("Dry-run or no unseen listings; done.")
        return

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Missing GEMINI_API_KEY in .env.")

    client = genai.Client(api_key=api_key)
    scorer = TieredDealScorer(client=client)

    logger.info("Stage 1: Running parallel Gemini Helium triage on %d candidates...", len(unseen))
    triaged = scorer.triage_batch(unseen)
    promoted = [(item, t) for item, t in triaged if t.pass_to_neon]
    logger.info("Stage 1 complete: %d/%d promoted to Gemini 4 Neon.", len(promoted), len(triaged))

    verdicts: list[tuple[RawListing, NeonVerdict]] = []
    for item, t in triaged:
        if not t.pass_to_neon:
            store.mark_seen(item, "pass_helium")

    for item, t in promoted:
        try:
            verdict = scorer.analyze_with_neon(item, t)
            verdicts.append((item, verdict))
            store.mark_seen(item, verdict.decision)
        except Exception as exc:
            logger.warning("Neon analysis failed for %s: %s", item.listing_id, exc)

    deals_data = json.loads(DEALS_PATH.read_text(encoding="utf-8"))
    deals_data, added_deals, added_watch = merge_verdicts_into_deals(
        deals_data, verdicts, scanned_count=len(raw_listings)
    )
    DEALS_PATH.write_text(json.dumps(deals_data, indent=2), encoding="utf-8")
    build_site()
    logger.info("Updated deals.json (+%d deals, +%d watchlist) and re-rendered index.html.", added_deals, added_watch)

    if args.publish:
        subprocess.run([str(BASE_DIR / "publish.sh")], check=True)


if __name__ == "__main__":
    main()
