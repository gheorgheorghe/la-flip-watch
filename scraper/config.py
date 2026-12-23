"""Rules, search queries, and hard filters for LA Flip Watch v2."""

from __future__ import annotations

import re

MAX_BUDGET_USD = 1000
MIN_PRICE_USD = 25
MIN_NET_PROFIT_USD = 75
MIN_MARGIN_PCT = 30.0
EBAY_FEE_RATE = 0.1325  # 13.25% standard final value fee estimate
DEFAULT_SHIPPING_USD = 25.0

LA_LAT = 34.0522
LA_LON = -118.2437
LA_RADIUS_MILES = 30

# Craigslist LA sub-areas for deeper local coverage
CRAIGSLIST_SUBAREAS = ["lac", "wst", "sfv", "sgv", "lgb"]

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
    re.compile(r"\b(replica|rep|ua batch|fake|bootleg|inspired by|proxy|custom card|orica)\b", re.I),
]

USED_SHOE_PATTERN = re.compile(
    r"\b(shoes?|sneakers?|boots?|loafers?|heels?|sandals?|jordans?|dunks?|yeezys?)\b",
    re.I,
)
NEW_SHOE_ALLOW_PATTERN = re.compile(
    r"\b(ds|deadstock|bnib|brand new|new in box|nwob|never worn)\b",
    re.I,
)

# Phase 1+ Craigslist LA & OfferUp LA queries by vertical
CRAIGSLIST_LA_QUERIES: dict[str, list[str]] = {
    "gear_furniture": [
        "moog",
        "fujifilm x100",
        "sony a7",
        "canon r6",
        "herman miller aeron",
        "aeron remastered",
        "herman miller embody",
        "logitech embody",
        "eames chair",
        "roland juno",
        "teenage engineering",
        "steam deck oled",
        "leica",
        "macbook pro m3",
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

OFFERUP_LA_QUERIES: dict[str, list[str]] = {
    "gear_furniture": [
        "fujifilm x100vi",
        "sony a7 iii",
        "moog synth",
        "herman miller aeron",
        "herman miller embody",
        "steam deck oled",
        "canon r6",
    ],
    "fashion": [
        "carhartt detroit jacket",
        "arcteryx jacket",
        "rick owens",
    ],
    "trading_cards": [
        "pokemon psa 10",
        "pokemon binder lot",
        "shohei ohtani psa",
    ],
}

# Curated high-signal list for polite Facebook Marketplace LA sweeps
FB_MARKETPLACE_QUERIES: dict[str, list[str]] = {
    "gear_furniture": [
        "fujifilm x100",
        "moog synth",
        "herman miller aeron",
        "herman miller embody",
        "sony a7",
        "eames chair",
    ],
    "fashion": [
        "carhartt detroit jacket",
        "arcteryx",
    ],
    "trading_cards": [
        "pokemon psa 10",
        "pokemon card collection",
        "sports cards psa 10",
    ],
}

# Erick's dedicated Trading Card scanner queries (eBay newly-listed BIN)
TRADING_CARD_QUERIES: dict[str, list[str]] = {
    "pokemon": [
        "Charizard ex 199 165",
        "Pikachu Grey Felt Hat 085",
        "Umbreon VMAX alt art",
        "Mega Charizard X ex",
    ],
    "sports": [
        "2018 Topps Chrome Shohei Ohtani 150",
        "Jayden Daniels Prizm Silver PSA",
        "Cooper Flagg Bowman Chrome auto",
    ],
    "one_piece": [
        "One Piece Manga Rare PSA 10",
        "Luffy Manga Rare OP05",
    ],
    "lorcana": [
        "Disney Lorcana Enchanted PSA 10",
        "Lorcana Elsa Enchanted",
    ],
    "mtg_yugioh": [
        "MTG Reserved List dual land",
        "Yu-Gi-Oh Starlight Rare PSA 10",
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
