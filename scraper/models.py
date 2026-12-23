"""Data models for LA Flip Watch v2."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RawListing:
    listing_id: str
    vertical: str
    source: str
    title: str
    ask: float
    location: str
    url: str
    description: str = ""
    image_url: str = ""


@dataclass
class HeliumTriage:
    listing_id: str
    brand_model: str
    category: str
    est_resale_usd: float
    scam_risk: str  # "low" | "medium" | "high"
    is_used_shoes: bool
    pass_to_neon: bool
    reason: str


@dataclass
class NeonVerdict:
    listing_id: str
    decision: str  # "actionable" | "watchlist" | "pass"
    title: str
    badge: str
    badge_style: str  # "pick" | "green" | "gold" | "warn"
    ask: int
    est_net: int
    margin_pct: int
    sold_comps: str
    net_breakdown: str
    condition: str
    safety: str
    draft_message: str
    risk_label: str = ""
    extra: dict = field(default_factory=dict)
