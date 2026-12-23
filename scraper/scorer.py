"""Tiered Flash-Lite (batched Stage-1 triage) -> Gemini 4 Neon (multimodal Stage-2 deal analyst)."""

from __future__ import annotations

import base64
import json
import logging
import time

import httpx
from google import genai

from scraper.config import (
    MIN_MARGIN_PCT,
    MIN_NET_PROFIT_USD,
    estimate_net_profit,
)
from scraper.models import HeliumTriage, NeonVerdict, RawListing

logger = logging.getLogger("la-flip-watch.scorer")

HELIUM_MODEL = "gemini-3.5-flash-lite"
NEON_MODEL = "gemini-helium"
FALLBACK_ANALYST_MODEL = "gemini-3.5-flash-lite"
MAX_IMAGE_BYTES = 8 * 1024 * 1024

HELIUM_SYSTEM = (
    "You are a fast resell triage worker for LA Flip Watch (max budget $1,000, "
    "min $75 net profit or 30% margin after 13.25% eBay fees + shipping, NO used shoes). "
    "Given a listing, return ONLY a compact JSON object with keys: "
    "brand_model (str), category (str), est_resale_usd (number), "
    "scam_risk ('low'|'medium'|'high'), is_used_shoes (bool), "
    "pass_to_neon (bool), reason (short str). Be conservative on resale estimates."
)

BATCH_TRIAGE_SYSTEM = (
    "You are a fast resell triage analyst for LA Flip Watch (max budget $1,000, "
    "min $75 net profit or 30% margin, NO used shoes). "
    "For shippable items (cameras, synths, fashion, cards), assume ~13.25% eBay fees + $25 shipping. "
    "For bulky LA local furniture (Herman Miller Aeron/Embody, Eames, designer chairs), assume LOCAL CASH RESALE (0% fees, $0 shipping): "
    "note that Aeron Remastered sells for ~$650-$725 locally in LA, Classic Aeron ~$380-$475, and Logitech Embody ~$850-$1,000. "
    "You will receive a JSON array of listings. Return ONLY a JSON array of objects, one per input listing, "
    "each with keys: listing_id (str), brand_model (str), category (str), est_resale_usd (number), "
    "local_cash_flip (bool), scam_risk ('low'|'medium'|'high'), is_used_shoes (bool), pass_to_neon (bool), reason (short str). "
    "Be strict and conservative: only set pass_to_neon=true for genuine underpriced resell deals."
)

NEON_SYSTEM = (
    "You are the senior multimodal deal analyst (Gemini 4 Neon) for LA Flip Watch (Gheorghe & Erick). "
    "Evaluate a pre-screened resell candidate—and when a listing photo is attached, inspect it carefully: "
    "(1) For trading cards: evaluate centering (L/R, T/B), corners, edges, whitening, and raw->PSA 10 odds; "
    "(2) For designer fashion: check tags, stitching, hardware, print quality, and replica red flags; "
    "(3) For gear/cameras/furniture: inspect visible wear, damage, missing knobs/accessories. "
    "Return ONLY a JSON object with keys: "
    "decision ('actionable'|'watchlist'|'pass'), title (clean str), badge (str), "
    "badge_style ('pick'|'green'|'gold'|'warn'), sold_comps (str), condition (str, include visual photo findings), "
    "safety (str), risk_label (str, empty if low risk), draft_message (concise cash-pickup "
    "or offer text ready to copy-paste to the seller)."
)


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _extract_json(text: str) -> dict:
    text = _strip_fences(text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1:
        text = text[start : end + 1]
    return json.loads(text)


def _extract_json_list(text: str) -> list[dict]:
    text = _strip_fences(text)
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end != -1:
        text = text[start : end + 1]
    data = json.loads(text)
    return data if isinstance(data, list) else []


def fetch_listing_image(url: str) -> tuple[str, str] | None:
    """Download a listing photo and return (base64_str, mime_type), or None on failure."""
    if not url or not url.startswith("http"):
        return None
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True) as client:
            resp = client.get(url)
            resp.raise_for_status()
            ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if not ctype.startswith("image/"):
                return None
            if len(resp.content) > MAX_IMAGE_BYTES or len(resp.content) == 0:
                return None
            return base64.b64encode(resp.content).decode("ascii"), ctype
    except Exception as exc:
        logger.debug("Could not fetch listing photo %s: %s", url, exc)
        return None


class TieredDealScorer:
    def __init__(
        self,
        client: genai.Client,
        helium_model: str = HELIUM_MODEL,
        neon_model: str = NEON_MODEL,
        max_workers: int = 4,
        batch_size: int = 25,
        inspect_photos: bool = True,
    ) -> None:
        self.client = client
        self.helium_model = helium_model
        self.neon_model = neon_model
        self.max_workers = max_workers
        self.batch_size = batch_size
        self.inspect_photos = inspect_photos

    def _build_triage(self, listing: RawListing, data: dict) -> HeliumTriage:
        est_resale = float(data.get("est_resale_usd", 0) or 0)
        is_local = bool(data.get("local_cash_flip", False)) or any(
            k in listing.title.lower() for k in ("aeron", "embody", "eames", "herman miller", "chair")
        )
        net, margin = (
            estimate_net_profit(listing.ask, est_resale, fee_rate=0.0, shipping=0.0)
            if is_local
            else estimate_net_profit(listing.ask, est_resale)
        )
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
        return self._build_triage(listing, data)

    def triage_batch(self, listings: list[RawListing]) -> list[tuple[RawListing, HeliumTriage]]:
        """Score listings in chunks of `batch_size` per Flash-Lite call (avoids 429 RPM limits)."""
        results: list[tuple[RawListing, HeliumTriage]] = []
        for idx in range(0, len(listings), self.batch_size):
            chunk = listings[idx : idx + self.batch_size]
            by_id = {item.listing_id: item for item in chunk}
            payload = [
                {
                    "listing_id": item.listing_id,
                    "vertical": item.vertical,
                    "source": item.source,
                    "location": item.location,
                    "title": item.title,
                    "ask": round(item.ask, 2),
                    "description": (item.description or "")[:300],
                }
                for item in chunk
            ]
            for attempt in range(2):
                try:
                    interaction = self.client.interactions.create(
                        model=self.helium_model,
                        input=json.dumps(payload),
                        system_instruction=BATCH_TRIAGE_SYSTEM,
                        store=False,
                    )
                    rows = _extract_json_list(interaction.output_text or "[]")
                    for row in rows:
                        lid = str(row.get("listing_id", ""))
                        if lid in by_id:
                            results.append((by_id[lid], self._build_triage(by_id[lid], row)))
                    break
                except Exception as exc:
                    if attempt == 0 and any(code in str(exc) for code in ("429", "503")):
                        logger.warning("Batch triage chunk %d rate-limited (%s); retrying in 4s...", idx // self.batch_size, exc)
                        time.sleep(4.0)
                    else:
                        logger.warning("Batch triage chunk %d failed: %s", idx // self.batch_size, exc)
            if idx + self.batch_size < len(listings):
                time.sleep(1.0)
        return results

    def analyze_with_neon(
        self,
        listing: RawListing,
        triage: HeliumTriage,
        photo_override: tuple[str, str] | None = None,
    ) -> NeonVerdict:
        """Stage-2 multimodal senior deal analysis (inspects listing photo when available)."""
        is_local = any(
            k in listing.title.lower() for k in ("aeron", "embody", "eames", "herman miller", "chair")
        )
        net, margin = (
            estimate_net_profit(listing.ask, triage.est_resale_usd, fee_rate=0.0, shipping=0.0)
            if is_local
            else estimate_net_profit(listing.ask, triage.est_resale_usd)
        )
        prompt = (
            f"Listing: {listing.title}\n"
            f"Vertical: {listing.vertical} | Source: {listing.source} ({listing.location})\n"
            f"Ask: ${listing.ask:.0f} | URL: {listing.url}\n"
            f"Description: {(listing.description or '(none)')[:500]}\n"
            f"Stage-1 Triage: brand_model={triage.brand_model}, est_resale=${triage.est_resale_usd:.0f}, "
            f"est_net=${net:.0f} ({margin:.0f}%), scam_risk={triage.scam_risk}, note={triage.reason}"
        )

        photo = photo_override
        if photo is None and self.inspect_photos and listing.image_url:
            photo = fetch_listing_image(listing.image_url)

        if photo is not None:
            img_b64, mime_type = photo
            payload: object = [
                {"type": "text", "text": prompt},
                {"type": "image", "mime_type": mime_type, "data": img_b64},
            ]
        else:
            payload = prompt

        try:
            interaction = self.client.interactions.create(
                model=self.neon_model,
                input=payload,
                system_instruction=NEON_SYSTEM,
                store=False,
            )
        except Exception as exc:
            logger.warning(
                "Stage-2 model %s failed (%s); falling back to %s.",
                self.neon_model,
                type(exc).__name__,
                FALLBACK_ANALYST_MODEL,
            )
            interaction = self.client.interactions.create(
                model=FALLBACK_ANALYST_MODEL,
                input=payload,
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
            extra={"photo_inspected": photo is not None},
        )
