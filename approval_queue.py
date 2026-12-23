"""Persistent Deal Outreach Approval Queue (approval_queue.json)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
QUEUE_PATH = BASE_DIR / "approval_queue.json"


def load_queue(path: Path = QUEUE_PATH) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_queue(queue: dict[str, dict], path: Path = QUEUE_PATH) -> None:
    path.write_text(json.dumps(queue, indent=2), encoding="utf-8")


def enqueue_deal(
    deal_id: str,
    title: str,
    source: str,
    location: str,
    ask: int,
    est_net: int,
    url: str,
    draft_message: str,
    is_price_drop: bool = False,
    path: Path = QUEUE_PATH,
) -> dict:
    queue = load_queue(path)
    entry = {
        "deal_id": deal_id,
        "title": title,
        "source": source,
        "location": location,
        "ask": ask,
        "est_net": est_net,
        "url": url,
        "draft_message": draft_message,
        "is_price_drop": is_price_drop,
        "status": "pending",
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    queue[deal_id] = entry
    save_queue(queue, path)
    return entry


def get_draft(deal_id: str, path: Path = QUEUE_PATH) -> dict | None:
    return load_queue(path).get(deal_id)


def update_draft_text(deal_id: str, new_text: str, path: Path = QUEUE_PATH) -> dict | None:
    queue = load_queue(path)
    if deal_id not in queue:
        return None
    queue[deal_id]["draft_message"] = new_text.strip()
    queue[deal_id]["status"] = "pending"
    save_queue(queue, path)
    return queue[deal_id]


def mark_status(deal_id: str, status: str, by: str = "", path: Path = QUEUE_PATH) -> dict | None:
    queue = load_queue(path)
    if deal_id not in queue:
        return None
    queue[deal_id]["status"] = status
    if by:
        queue[deal_id]["updated_by"] = by
    queue[deal_id]["updated_at"] = datetime.now().isoformat(timespec="seconds")
    save_queue(queue, path)
    return queue[deal_id]


def approve_and_execute(deal_id: str, who: str, path: Path = QUEUE_PATH) -> dict:
    """Approve a queued deal: auto-send if Facebook Marketplace, else return 1-tap copy info."""
    d = get_draft(deal_id, path=path)
    if not d:
        raise LookupError(f"Draft '{deal_id}' not found.")
    url = str(d.get("url", ""))
    msg = str(d.get("draft_message", ""))
    if url.startswith("https://www.facebook.com/marketplace/item/"):
        from scraper.sources.facebook_marketplace import send_fb_marketplace_message

        ok, info = send_fb_marketplace_message(url, msg)
        mark_status(deal_id, "sent" if ok else "approved_manual", by=who, path=path)
        return {"mode": "fb", "ok": ok, "info": info, "msg": msg, "url": url}

    mark_status(deal_id, "approved_manual", by=who, path=path)
    return {"mode": "manual", "ok": True, "info": "Approved for 1-tap send", "msg": msg, "url": url}


if __name__ == "__main__":
    import sys

    if len(sys.argv) >= 4 and sys.argv[1] == "approve":
        print(json.dumps(approve_and_execute(sys.argv[2], sys.argv[3])))

