"""Rules, search queries, and hard filters for LA Flip Watch v2."""

from __future__ import annotations

import re

MAX_BUDGET_USD = 1000
MIN_PRICE_USD = 25
MIN_NET_PROFIT_USD = 75
MIN_MARGIN_PCT = 30.0
EBAY_FEE_RATE = 0.1325  # 13.25% standard final value fee estimate
DEFAULT_SHIPPING_USD = 25.0

PRIORITY_DESIGNER_BRANDS = [
    "Rick Owens",
    "Balenciaga",
    "Maison Margiela",
    "Arc'teryx",
    "Salomon",
    "Chrome Hearts",
    "Ralph Lauren",
    "Dior",
    "Amiri",
]

# Hard exclusions (deterministic, zero-token pre-filter)
BANNED_PATTERNS = [
    re.compile(r"\b(wtb|iso|looking for|in search of|wanted)\b", re.I),
    re.compile(r"\b(for parts|broken|non[- ]?working|as[- ]?is|cracked screen)\b", re.I),
    re.compile(r"\b(replica|rep|ua batch|fake|bootleg|inspired by)\b", re.I),
]

USED_SHOE_PATTERN = re.compile(
    r"\b(shoes?|sneakers?|boots?|loafers?|heels?|sandals?|jordans?|dunks?|yeezys?)\b",
    re.I,
)
NEW_SHOE_ALLOW_PATTERN = re.compile(
    r"\b(ds|deadstock|bnib|brand new|new in box|nwob|never worn)\b",
    re.I,
)

# Phase 1 Craigslist LA queries by vertical
CRAIGSLIST_LA_QUERIES: dict[str, list[str]] = {
    "gear_furniture": [
        "moog",
        "fujifilm x100",
        "sony a7",
        "canon r6",
        "herman miller aeron",
        "eames chair",
        "roland juno",
        "teenage engineering",
        "steam deck oled",
    ],
    "fashion": [
        "rick owens",
        "arcteryx",
        "carhartt detroit",
        "maison margiela",
        "chrome hearts",
        "dior homme",
    ],
    "trading_cards": [
        "pokemon psa 10",
        "charizard psa",
        "ohtani topps chrome",
        "pokemon collection binder",
        "one piece manga rare",
    ],
}


def passes_hard_filters(title: str, price: int | float | None) -> tuple[bool, str]:
    """Fast deterministic gate before spending any LLM tokens."""
    if price is None or price < MIN_PRICE_USD:
        return False, "price_too_low_or_missing"
    if price > MAX_BUDGET_USD:
        return False, "over_budget"

    for pat in BANNED_PATTERNS:
        if pat.search(title):
            return False, "banned_keyword"

    # Hard rule: skip all used shoes; new/deadstock sneakers only.
    if USED_SHOE_PATTERN.search(title) and not NEW_SHOE_ALLOW_PATTERN.search(title):
        return False, "used_shoes_excluded"

    return True, "ok"


def estimate_net_profit(
    ask: float,
    est_resale: float,
    fee_rate: float = EBAY_FEE_RATE,
    shipping: float = DEFAULT_SHIPPING_USD,
) -> tuple[float, float]:
    """Return (est_net_usd, margin_pct) after eBay fees and shipping."""
    net = est_resale * (1.0 - fee_rate) - shipping - ask
    margin = (net / ask * 100.0) if ask > 0 else 0.0
    return round(net, 2), round(margin, 1)
