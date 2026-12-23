"""SQLite deduplication & price-drop tracker for seen listings."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from scraper.models import RawListing

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "la_flip_watch.db"


class ListingStore:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS seen_listings (
                    listing_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    vertical TEXT NOT NULL,
                    title TEXT NOT NULL,
                    ask REAL NOT NULL,
                    last_ask REAL,
                    url TEXT NOT NULL,
                    decision TEXT DEFAULT 'pending',
                    first_seen_at TEXT NOT NULL
                )
                """
            )
            # Safe migration for existing DBs created before last_ask existed
            cols = {
                row[1]
                for row in conn.execute("PRAGMA table_info(seen_listings)").fetchall()
            }
            if "last_ask" not in cols:
                conn.execute("ALTER TABLE seen_listings ADD COLUMN last_ask REAL")
                conn.execute("UPDATE seen_listings SET last_ask = ask WHERE last_ask IS NULL")
            conn.commit()

    def filter_unseen(self, listings: list[RawListing]) -> list[RawListing]:
        """Return unseen listings (legacy helper)."""
        items, _ = self.filter_unseen_or_price_drop(listings, min_drop_pct=100.0)
        return items

    def filter_unseen_or_price_drop(
        self,
        listings: list[RawListing],
        min_drop_pct: float = 15.0,
        min_drop_usd: float = 25.0,
    ) -> tuple[list[RawListing], dict[str, tuple[float, float]]]:
        """Return (candidates, price_drops) where price_drops maps listing_id -> (old_ask, new_ask)."""
        if not listings:
            return [], {}
        ids = [item.listing_id for item in listings]
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT listing_id, COALESCE(last_ask, ask), decision FROM seen_listings WHERE listing_id IN ({placeholders})",
                ids,
            ).fetchall()
        seen_map = {row[0]: (float(row[1]), str(row[2])) for row in rows}

        candidates: list[RawListing] = []
        price_drops: dict[str, tuple[float, float]] = {}

        for item in listings:
            if item.listing_id not in seen_map:
                candidates.append(item)
                continue
            old_ask, prev_decision = seen_map[item.listing_id]
            if prev_decision == "passed_by_user":
                continue
            drop_usd = old_ask - item.ask
            drop_pct = (drop_usd / old_ask * 100.0) if old_ask > 0 else 0.0
            if drop_usd >= min_drop_usd or (drop_usd > 0 and drop_pct >= min_drop_pct):
                price_drops[item.listing_id] = (old_ask, item.ask)
                tag = f"📉 PRICE DROP: was ${old_ask:.0f} -> now ${item.ask:.0f} (-{drop_pct:.0f}%)"
                item.description = f"{tag}. {item.description}".strip()
                candidates.append(item)

        return candidates, price_drops

    def mark_seen(self, listing: RawListing, decision: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO seen_listings
                    (listing_id, source, vertical, title, ask, last_ask, url, decision, first_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(listing_id) DO UPDATE SET
                    last_ask = excluded.last_ask,
                    decision = excluded.decision
                """,
                (
                    listing.listing_id,
                    listing.source,
                    listing.vertical,
                    listing.title,
                    listing.ask,
                    listing.ask,
                    listing.url,
                    decision,
                    now,
                ),
            )
            conn.commit()
