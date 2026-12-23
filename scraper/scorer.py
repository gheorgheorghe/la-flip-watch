"""Tiered Helium (parallel triage) -> Neon (senior deal analyst) scoring pipeline."""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

from google import genai

from scraper.config import (
    MIN_MARGIN_PCT,
    MIN_NET_PROFIT_USD,
    estimate_net_profit,
)
from scraper.models import HeliumTriage, NeonVerdict, RawListing

logger = logging.getLogger("la-flip-watch.scorer")

HELIUM_MODEL = "gemini-3.5-flash-lite"
NEON_MODEL = "gemini-4-neon"

HELIUM_SYSTEM = (
    "You are a fast resell triage worker for LA Flip Watch (max budget $1,000, "
    "min $75 net profit or 30% margin after 13.25% eBay fees + shipping, NO used shoes). "
    "Given a listing, return ONLY a compact JSON object with keys: "
    "brand_model (str), category (str), est_resale_usd (number), "
    "scam_risk ('low'|'medium'|'high'), is_used_shoes (bool), "
    "pass_to_neon (bool), reason (short str). Be conservative on resale estimates."
)

NEON_SYSTEM = (
    "You are the senior deal analyst (Gemini 4 Neon) for LA Flip Watch (Gheorghe & Erick). "
    "Evaluate a pre-screened resell candidate and return ONLY a JSON object with keys: "
    "decision ('actionable'|'watchlist'|'pass'), title (clean str), badge (str), "
    "badge_style ('pick'|'green'|'gold'|'warn'), sold_comps (str), condition (str), "
    "safety (str), risk_label (str, empty if low risk), draft_message (concise cash-pickup "
    "or offer text ready to copy-paste to the seller). Be strict on scam/replica red flags."
)


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1:
        text = text[start : end + 1]
    return json.loads(text)


class TieredDealScorer:
    def __init__(
        self,
        client: genai.Client,
        helium_model: str = HELIUM_MODEL,
        neon_model: str = NEON_MODEL,
        max_workers: int = 8,
    ) -> None:
        self.client = client
        self.helium_model = helium_model
        self.neon_model = neon_model
        self.max_workers = max_workers

    def triage_one(self, listing: RawListing) -> HeliumTriage:
        prompt = (
            f"Vertical: {listing.vertical}\n"
            f"Source: {listing.source} ({listing.location})\n"
            f"Title: {listing.title}\n"
            f"Ask: ${listing.ask:.0f}\n"
            f"Description: {listing.description or '(none)'}"
        )
        interaction = self.client.interactions.create(
            model=self.helium_model,
            input=prompt,
            system_instruction=HELIUM_SYSTEM,
            store=False,
        )
        data = _extract_json(interaction.output_text or "{}")
        est_resale = float(data.get("est_resale_usd", 0) or 0)
        net, margin = estimate_net_profit(listing.ask, est_resale)
        is_used = bool(data.get("is_used_shoes", False))
        meets_bar = (net >= MIN_NET_PROFIT_USD or margin >= MIN_MARGIN_PCT) and not is_used
        pass_to_neon = bool(data.get("pass_to_neon", False)) and meets_bar

        return HeliumTriage(
            listing_id=listing.listing_id,
            brand_model=str(data.get("brand_model", listing.title)),
            category=str(data.get("category", listing.vertical)),
            est_resale_usd=est_resale,
            scam_risk=str(data.get("scam_risk", "medium")),
            is_used_shoes=is_used,
            pass_to_neon=pass_to_neon,
            reason=str(data.get("reason", "")),
        )

    def triage_batch(self, listings: list[RawListing]) -> list[tuple[RawListing, HeliumTriage]]:
        """Fan out Stage-1 triage across parallel Helium workers."""
        results: list[tuple[RawListing, HeliumTriage]] = []
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            future_map = {pool.submit(self.triage_one, item): item for item in listings}
            for fut in as_completed(future_map):
                listing = future_map[fut]
                try:
                    triage = fut.result()
                    results.append((listing, triage))
                except Exception as exc:
                    logger.warning("Helium triage failed for %s: %s", listing.listing_id, exc)
        return results

    def analyze_with_neon(self, listing: RawListing, triage: HeliumTriage) -> NeonVerdict:
        """Stage-2 senior deal analysis on high-margin candidates."""
        net, margin = estimate_net_profit(listing.ask, triage.est_resale_usd)
        prompt = (
            f"Listing: {listing.title}\n"
            f"Vertical: {listing.vertical} | Source: {listing.source} ({listing.location})\n"
            f"Ask: ${listing.ask:.0f} | URL: {listing.url}\n"
            f"Helium Triage: brand_model={triage.brand_model}, est_resale=${triage.est_resale_usd:.0f}, "
            f"est_net=${net:.0f} ({margin:.0f}%), scam_risk={triage.scam_risk}, note={triage.reason}"
        )
        interaction = self.client.interactions.create(
            model=self.neon_model,
            input=prompt,
            system_instruction=NEON_SYSTEM,
            store=False,
        )
        data = _extract_json(interaction.output_text or "{}")
        return NeonVerdict(
            listing_id=listing.listing_id,
            decision=str(data.get("decision", "watchlist")),
            title=str(data.get("title", triage.brand_model)),
            badge=str(data.get("badge", "Actionable")),
            badge_style=str(data.get("badge_style", "green")),
            ask=int(round(listing.ask)),
            est_net=int(round(net)),
            margin_pct=int(round(margin)),
            sold_comps=str(data.get("sold_comps", f"~${triage.est_resale_usd:.0f} est. market")),
            net_breakdown=f"~${int(round(net))} net after ~13.25% fees and ~$25 shipping",
            condition=str(data.get("condition", "Verify condition in person")),
            safety=str(data.get("safety", "Meet in person, never prepay")),
            draft_message=str(data.get("draft_message", "")),
            risk_label=str(data.get("risk_label", "")),
        )
