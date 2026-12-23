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

# Phase 1+ Craigslist LA & OfferUp LA queries by vertical (deep multi-thousand listing sweep)
CRAIGSLIST_LA_QUERIES: dict[str, list[str]] = {
    "gear_furniture": [
        # Cameras & lenses
        "fujifilm x100",
        "fujifilm xt",
        "sony a7",
        "sony fx30",
        "canon r6",
        "canon r5",
        "canon 5d",
        "leica",
        "ricoh gr",
        "mamiya",
        "yashica",
        "hasselblad",
        # Music, synths, guitars & studio audio
        "moog",
        "roland juno",
        "prophet synth",
        "elektron",
        "teenage engineering",
        "akai mpc",
        "sp404",
        "fender telecaster",
        "fender stratocaster",
        "gibson les paul",
        "gibson sg",
        "universal audio",
        "neumann",
        "pioneer cdj",
        "technics 1200",
        # Pro tech & gaming
        "macbook pro m3",
        "macbook pro m2",
        "ipad pro m4",
        "steam deck oled",
        "ps5",
        # Designer furniture
        "herman miller aeron",
        "aeron remastered",
        "herman miller embody",
        "logitech embody",
        "eames chair",
        "steelcase leap",
        "knoll",
        "ligne roset",
    ],
    "fashion": [
        "rick owens",
        "balenciaga",
        "maison margiela",
        "arcteryx",
        "salomon",
        "chrome hearts",
        "dior homme",
        "amiri",
        "carhartt detroit",
        "stone island",
        "prada",
        "raf simons",
        "vintage ralph lauren",
    ],
    "trading_cards": [
        "pokemon psa 10",
        "charizard psa",
        "pokemon collection binder",
        "pokemon booster box",
        "one piece manga rare",
        "one piece psa 10",
        "lorcana enchanted",
        "gundam card game",
        "dragon ball god rare",
        "magic the gathering",
        "yugioh psa 10",
        "ohtani topps chrome",
        "sports cards psa 10",
        "lego star wars ucs",
        "vintage kenner star wars",
    ],
}

OFFERUP_LA_QUERIES: dict[str, list[str]] = {
    "gear_furniture": [
        "fujifilm x100vi",
        "fujifilm x100v",
        "sony a7 iii",
        "sony a7 iv",
        "canon r6",
        "leica",
        "moog synth",
        "roland synth",
        "teenage engineering",
        "akai mpc",
        "herman miller aeron",
        "herman miller embody",
        "eames chair",
        "steam deck oled",
        "macbook pro m3",
    ],
    "fashion": [
        "carhartt detroit jacket",
        "arcteryx jacket",
        "rick owens",
        "chrome hearts",
        "balenciaga",
        "maison margiela",
    ],
    "trading_cards": [
        "pokemon psa 10",
        "pokemon binder lot",
        "charizard psa",
        "shohei ohtani psa",
        "one piece card game",
        "lorcana enchanted",
        "gundam card game",
        "dragon ball card game",
        "lego star wars ucs",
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
        "lego star wars ucs",
    ],
    "fashion": [
        "carhartt detroit jacket",
        "arcteryx",
        "rick owens",
    ],
    "trading_cards": [
        "pokemon psa 10",
        "pokemon card collection",
        "sports cards psa 10",
        "one piece tcg",
        "magic the gathering collection",
    ],
}

# Erick's dedicated Trading Card & Collectibles scanner queries (eBay newly-listed BIN)
TRADING_CARD_QUERIES: dict[str, list[str]] = {
    "pokemon": [
        "Charizard ex 199 165",
        "Pikachu Grey Felt Hat 085",
        "Umbreon VMAX alt art",
        "Mega Charizard X ex",
        "Mega Gengar ex SIR",
    ],
    "sports": [
        "2018 Topps Chrome Shohei Ohtani 150",
        "Jayden Daniels Prizm Silver PSA",
        "Caleb Williams Prizm Silver PSA",
        "Cooper Flagg Bowman Chrome auto",
        "Wembanyama Prizm Silver PSA 10",
        "Paul Skenes Bowman Chrome auto",
        "Lamine Yamal Topps Chrome",
    ],
    "one_piece": [
        "One Piece Manga Rare PSA 10",
        "Luffy Manga Rare OP05",
        "One Piece Alt Art Leader PSA 10",
    ],
    "lorcana": [
        "Disney Lorcana Enchanted PSA 10",
        "Lorcana Elsa Enchanted",
        "Lorcana First Chapter Enchanted",
    ],
    "gundam": [
        "Gundam Card Game LR+ PSA 10",
        "Gundam Card Game LR++",
        "Gundam Card Game Edition Beta",
    ],
    "dragon_ball": [
        "Dragon Ball Super God Rare GDR",
        "Dragon Ball Fusion World SCR Alt Art",
    ],
    "mtg_yugioh": [
        "MTG Reserved List dual land",
        "MTG Lord of the Rings serialized",
        "Yu-Gi-Oh Starlight Rare PSA 10",
        "Yu-Gi-Oh LOB 1st Edition PSA",
    ],
    "star_wars": [
        "Topps Star Wars Chrome auto",
        "Star Wars Unlimited Showcase",
        "LEGO Star Wars UCS retired",
        "Vintage Kenner Star Wars AFA",
    ],
    "niche_tcg": [
        "Weiss Schwarz SSP PSA 10",
        "Flesh and Blood Cold Foil 1st",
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
