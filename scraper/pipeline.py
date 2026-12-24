"""End-to-end LA Flip Watch v2 pipeline CLI: multi-source ingest -> dedupe -> Helium -> Neon -> deals.json -> render -> notify."""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path

import httpx
from dotenv import load_dotenv
from google import genai

from approval_queue import enqueue_deal
from render import DEALS_PATH, build_site
from scraper.config import (
    CRAIGSLIST_LA_QUERIES,
    FB_MARKETPLACE_QUERIES,
    OFFERUP_LA_QUERIES,
    TRADING_CARD_QUERIES,
    passes_hard_filters,
)
from scraper.models import NeonVerdict, RawListing
from scraper.scorer import TieredDealScorer
from scraper.sources.craigslist import (
    enrich_craigslist_listings,
    fetch_craigslist_la,
    fetch_craigslist_la_deep,
)
from scraper.sources.ebay_cards import fetch_ebay_trading_cards
from scraper.sources.estatesales import fetch_estatesales_la
from scraper.sources.facebook_marketplace import fetch_facebook_marketplace
from scraper.sources.offerup import fetch_offerup_la
from scraper.sources.reverb import fetch_reverb_gear
from scraper.storage import ListingStore

BASE_DIR = Path(__file__).resolve().parent.parent
LOGS_DIR = BASE_DIR / "logs"
LIVE_URL = "https://gheorgheorghe.github.io/la-flip-watch/"
DEFAULT_TELEGRAM_CHAT_ID = -5587805512

logger = logging.getLogger("la-flip-watch.pipeline")


def configure_logging() -> Path:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = LOGS_DIR / "last_scan.log"
    logging.basicConfig(
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        level=logging.INFO,
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(log_file, mode="w", encoding="utf-8"),
        ],
        force=True,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return log_file


def send_telegram_alert(
    verdicts: list[tuple[RawListing, NeonVerdict]],
    scanned_count: int,
    sources_label: str,
    notify_if_empty: bool = False,
    price_drops: dict[str, tuple[float, float]] | None = None,
) -> bool:
    """Push new actionable deals (with approval buttons) straight to Resell Endgame Telegram."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id_raw = os.environ.get("TELEGRAM_ALERT_CHAT_ID", str(DEFAULT_TELEGRAM_CHAT_ID)).strip()
    if not token:
        logger.warning("TELEGRAM_BOT_TOKEN not set; skipping Telegram notification.")
        return False

    price_drops = price_drops or {}
    actionable = [(l, v) for l, v in verdicts if v.decision == "actionable"]
    watchlist = [(l, v) for l, v in verdicts if v.decision == "watchlist"]

    if not actionable and not notify_if_empty:
        logger.info("No new actionable deals; staying quiet in Telegram.")
        return False

    sent_any = False
    try:
        # Send interactive approval card for each new actionable deal
        for listing, v in actionable[:5]:
            is_drop = listing.listing_id in price_drops
            enqueue_deal(
                deal_id=listing.listing_id,
                title=v.title,
                source=listing.source,
                location=listing.location,
                ask=v.ask,
                est_net=v.est_net,
                url=listing.url,
                draft_message=v.draft_message,
                is_price_drop=is_drop,
            )
            header = "📉 PRICE DROP DEAL" if is_drop else "🔥 NEW ACTIONABLE DEAL"
            drop_line = ""
            if is_drop:
                old_p, new_p = price_drops[listing.listing_id]
                drop_line = f"Was ${old_p:,.0f} → Now ${new_p:,.0f}\n"
            is_fb = listing.url.startswith("https://www.facebook.com/marketplace/item/")
            approve_lbl = "✅ Approve & Send (FB)" if is_fb else "✅ Approve"
            card_text = (
                f"{header}: {v.title}\n"
                f"{drop_line}"
                f"💵 Ask: ${v.ask:,} | Est. Net: +${v.est_net:,} ({v.margin_pct}%)\n"
                f"📍 {listing.source} · {listing.location}\n"
                f"📊 Comps: {v.sold_comps}\n"
                f"🔍 {v.condition}\n"
                + (f"🔗 {listing.url}\n" if listing.url else "")
                + f"\n✉️ Draft seller message:\n\"{v.draft_message}\""
            )
            keyboard = {
                "inline_keyboard": [
                    [
                        {"text": approve_lbl, "callback_data": f"approve:{listing.listing_id}"},
                        {"text": "✏️ Edit Draft", "callback_data": f"edit:{listing.listing_id}"},
                    ],
                    [
                        {"text": "📋 Copy Text", "callback_data": f"copy:{listing.listing_id}"},
                        {"text": "❌ Pass", "callback_data": f"pass:{listing.listing_id}"},
                    ],
                ]
            }
            r = httpx.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={
                    "chat_id": int(chat_id_raw),
                    "text": card_text,
                    "reply_markup": keyboard,
                    "disable_web_page_preview": False,
                },
                timeout=15.0,
            )
            r.raise_for_status()
            sent_any = True

        if not actionable and notify_if_empty:
            msg = (
                f"🔎 LA Flip Watch Scan ({sources_label}) — {scanned_count} listings checked\n"
                f"No new actionable deals cleared the bar (+{len(watchlist)} watchlist).\n"
                f"📱 Full report: {LIVE_URL}"
            )
            r = httpx.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": int(chat_id_raw), "text": msg},
                timeout=15.0,
            )
            r.raise_for_status()
            sent_any = True
        elif actionable:
            logger.info("Sent %d interactive deal approval card(s) to chat %s.", len(actionable[:5]), chat_id_raw)
        return sent_any
    except Exception as exc:
        logger.warning("Failed to send Telegram alert: %s", exc)
        return False


def merge_verdicts_into_deals(
    deals_data: dict,
    verdicts: list[tuple[RawListing, NeonVerdict]],
    scanned_count: int,
    sources_label: str = "Craigslist LA",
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
            "summary": f"Scan ({sources_label}) · {scanned_count} listings · +{added_deals} deals, +{added_watch} watchlist",
            "detail": "Deterministic multi-source ingest -> parallel Gemini Helium triage -> Gemini 4 Neon analyst.",
        },
    )
    deals_data["run_log"] = deals_data["run_log"][:15]
    return deals_data, added_deals, added_watch


def collect_listings(sources: list[str], max_per_query: int, deep: bool) -> list[RawListing]:
    all_items: list[RawListing] = []
    if "craigslist" in sources:
        logger.info("Ingesting Craigslist LA (deep=%s)...", deep)
        cl_cap = max(max_per_query, 120)
        if deep:
            all_items.extend(fetch_craigslist_la_deep(CRAIGSLIST_LA_QUERIES, max_per_query=cl_cap))
        else:
            all_items.extend(fetch_craigslist_la(CRAIGSLIST_LA_QUERIES, max_per_query=cl_cap))
    if "offerup" in sources:
        logger.info("Ingesting OfferUp LA...")
        all_items.extend(fetch_offerup_la(OFFERUP_LA_QUERIES, max_per_query=max_per_query))
    if "reverb" in sources:
        logger.info("Ingesting Reverb music/synth gear...")
        all_items.extend(fetch_reverb_gear(max_per_query=max_per_query))
    if "estatesales" in sources:
        logger.info("Ingesting EstateSales.net LA weekend sales...")
        all_items.extend(fetch_estatesales_la(max_sales=max_per_query * 2))
    if "ebay-cards" in sources:
        logger.info("Ingesting Erick's eBay Trading Card BIN + sold comps...")
        all_items.extend(fetch_ebay_trading_cards(TRADING_CARD_QUERIES, max_per_query=max_per_query))
    if "facebook" in sources:
        logger.info("Ingesting Facebook Marketplace LA (persistent Playwright profile)...")
        all_items.extend(fetch_facebook_marketplace(FB_MARKETPLACE_QUERIES, max_per_query=max_per_query))
    return all_items


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description="Run LA Flip Watch v2 scan pipeline.")
    parser.add_argument(
        "--sources",
        default="craigslist,offerup,reverb,estatesales,ebay-cards",
        help="Comma-separated sources: craigslist,offerup,reverb,estatesales,ebay-cards,facebook",
    )
    parser.add_argument("--deep", action="store_true", help="Deep multi-subarea Craigslist LA sweep.")
    parser.add_argument("--max-per-query", type=int, default=20)
    parser.add_argument("--max-score", type=int, default=250, help="Max unseen listings to send to Helium per run.")
    parser.add_argument("--dry-run", action="store_true", help="Scrape + hard filter only (no LLM calls).")
    parser.add_argument("--publish", action="store_true", help="Run publish.sh to push to GitHub Pages.")
    parser.add_argument("--notify", action="store_true", help="Push new actionable deals to Telegram.")
    parser.add_argument("--notify-always", action="store_true", help="Always post scan summary to Telegram.")
    args = parser.parse_args()

    # Load sibling telegram-gemini-bot/.env first (override=True beats stale shell GEMINI_API_KEY),
    # then let local la-flip-watch/.env override if present.
    sibling_env = BASE_DIR.parent / "telegram-gemini-bot" / ".env"
    if sibling_env.exists():
        load_dotenv(sibling_env, override=True)
    local_env = BASE_DIR / ".env"
    if local_env.exists():
        load_dotenv(local_env, override=True)

    sources = [s.strip().lower() for s in args.sources.split(",") if s.strip()]
    raw_listings = collect_listings(sources, max_per_query=args.max_per_query, deep=args.deep)
    logger.info("Fetched %d raw listings across %s.", len(raw_listings), sources)

    filtered = [item for item in raw_listings if passes_hard_filters(item.title, item.ask)[0]]
    store = ListingStore()
    unseen, price_drops = store.filter_unseen_or_price_drop(filtered)
    logger.info(
        "After hard filters & SQLite dedupe: %d candidates (%d price drops).",
        len(unseen),
        len(price_drops),
    )

    if args.dry_run or not unseen:
        logger.info("Dry-run or no unseen listings; done.")
        if args.notify_always:
            send_telegram_alert([], len(raw_listings), ", ".join(sources), notify_if_empty=True)
        return

    batch = unseen[: args.max_score]
    if len(unseen) > len(batch):
        logger.info("Capping this run to %d/%d unseen listings (--max-score).", len(batch), len(unseen))

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Missing GEMINI_API_KEY in .env.")

    client = genai.Client(api_key=api_key)
    scorer = TieredDealScorer(client=client)

    logger.info("Stage 1: Running parallel Gemini Helium triage on %d candidates...", len(batch))
    triaged = scorer.triage_batch(batch)
    promoted = [(item, t) for item, t in triaged if t.pass_to_neon]
    logger.info("Stage 1 complete: %d/%d promoted to Gemini 4 Neon.", len(promoted), len(triaged))

    # Sort promoted deals by estimated net profit and cap Stage-2 to top 15 per run so scans never time out
    promoted.sort(key=lambda pair: (pair[1].est_resale_usd - pair[0].ask), reverse=True)
    if len(promoted) > 15:
        logger.info("Capping Stage-2 analysis to top 15/%d promoted deals.", len(promoted))
        promoted = promoted[:15]

    # Enrich promoted Craigslist deals with full description & photo before multimodal Neon analysis
    cl_promoted = [item for item, _ in promoted if item.listing_id.startswith("cl-")]
    if cl_promoted:
        logger.info("Enriching %d promoted Craigslist listings with descriptions & photos...", len(cl_promoted))
        enrich_craigslist_listings(cl_promoted, max_enrich=len(cl_promoted), delay_seconds=0.4)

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
        deals_data,
        verdicts,
        scanned_count=len(raw_listings),
        sources_label=", ".join(sources),
    )
    DEALS_PATH.write_text(json.dumps(deals_data, indent=2), encoding="utf-8")
    build_site()
    logger.info("Updated deals.json (+%d deals, +%d watchlist) and re-rendered index.html.", added_deals, added_watch)

    if args.publish:
        subprocess.run([str(BASE_DIR / "publish.sh")], check=True)

    if args.notify or args.notify_always:
        send_telegram_alert(
            verdicts,
            scanned_count=len(raw_listings),
            sources_label=", ".join(sources),
            notify_if_empty=args.notify_always,
            price_drops=price_drops,
        )


if __name__ == "__main__":
    main()
