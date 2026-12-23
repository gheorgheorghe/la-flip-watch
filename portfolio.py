"""Flip portfolio & ROI tracker persisted in portfolio.json."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PORTFOLIO_PATH = BASE_DIR / "portfolio.json"
DEFAULT_FEE_RATE = 0.1325


def load_portfolio(path: Path = PORTFOLIO_PATH) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_portfolio(entries: list[dict], path: Path = PORTFOLIO_PATH) -> None:
    path.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def parse_item_and_amount(args: list[str]) -> tuple[str, float, float | None]:
    """Parse flexible Telegram args like:
       - ['400', 'Moog', 'Sub', 'Phatty'] -> ('Moog Sub Phatty', 400.0, None)
       - ['Moog', 'Sub', 'Phatty', '760'] -> ('Moog Sub Phatty', 760.0, None)
       - ['Moog', 'Sub', 'Phatty', '760', '0'] -> ('Moog Sub Phatty', 760.0, 0.0)
    """
    tokens = [t.strip() for t in args if t.strip()]
    if len(tokens) < 2:
        raise ValueError("Provide an item name and dollar amount (e.g. /bought 400 Moog Sub Phatty).")

    def _to_num(s: str) -> float | None:
        cleaned = s.lstrip("$").replace(",", "")
        if re.fullmatch(r"\d+(?:\.\d{1,2})?", cleaned):
            return float(cleaned)
        return None

    first_num = _to_num(tokens[0])
    last_num = _to_num(tokens[-1])
    second_last_num = _to_num(tokens[-2]) if len(tokens) >= 3 else None

    if first_num is not None:
        item = " ".join(tokens[1:])
        return item, first_num, None
    if last_num is not None and second_last_num is not None and len(tokens) >= 3:
        item = " ".join(tokens[:-2])
        return item, second_last_num, last_num
    if last_num is not None:
        item = " ".join(tokens[:-1])
        return item, last_num, None

    raise ValueError("Could not find a dollar amount. Example: /bought 400 Moog Sub Phatty")


def record_buy(
    item: str,
    cost: float,
    buyer: str,
    path: Path = PORTFOLIO_PATH,
) -> dict:
    entries = load_portfolio(path)
    entry = {
        "id": f"flip-{int(datetime.now().timestamp())}-{len(entries) + 1}",
        "item": item.strip(),
        "buyer": buyer,
        "cost": round(cost, 2),
        "bought_at": datetime.now().strftime("%b %d, %Y"),
        "status": "holding",
        "sold_price": None,
        "fees": None,
        "net_profit": None,
        "roi_pct": None,
        "sold_at": None,
    }
    entries.insert(0, entry)
    save_portfolio(entries, path)
    return entry


def record_sell(
    item_query: str,
    sold_price: float,
    fees: float | None = None,
    seller: str = "",
    path: Path = PORTFOLIO_PATH,
) -> dict:
    entries = load_portfolio(path)
    q = item_query.strip().lower()
    target = None
    for entry in entries:
        if entry.get("status") == "holding" and q in entry.get("item", "").lower():
            target = entry
            break
    if target is None:
        # Also allow reverse substring match
        for entry in entries:
            if entry.get("status") == "holding" and entry.get("item", "").lower() in q:
                target = entry
                break
    if target is None:
        raise LookupError(f"No open holding matching '{item_query}'. Log it first with /bought.")

    actual_fees = round(sold_price * DEFAULT_FEE_RATE, 2) if fees is None else round(fees, 2)
    cost = float(target["cost"])
    net = round(sold_price - cost - actual_fees, 2)
    roi = round((net / cost * 100.0), 1) if cost > 0 else 0.0

    target["status"] = "sold"
    target["sold_price"] = round(sold_price, 2)
    target["fees"] = actual_fees
    target["net_profit"] = net
    target["roi_pct"] = roi
    target["sold_at"] = datetime.now().strftime("%b %d, %Y")
    if seller:
        target["seller"] = seller
    save_portfolio(entries, path)
    return target


def summarize_portfolio(entries: list[dict]) -> dict:
    holdings = [e for e in entries if e.get("status") == "holding"]
    sold = [e for e in entries if e.get("status") == "sold"]
    open_capital = round(sum(float(e.get("cost", 0)) for e in holdings), 2)
    realized_profit = round(sum(float(e.get("net_profit", 0) or 0) for e in sold), 2)
    sold_cost = sum(float(e.get("cost", 0)) for e in sold)
    avg_roi = round((realized_profit / sold_cost * 100.0), 1) if sold_cost > 0 else 0.0
    return {
        "open_count": len(holdings),
        "sold_count": len(sold),
        "open_capital": open_capital,
        "realized_profit": realized_profit,
        "avg_roi_pct": avg_roi,
    }
