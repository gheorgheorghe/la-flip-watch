"""SQLite deduplication store for seen listings and scan runs."""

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
                    url TEXT NOT NULL,
                    decision TEXT DEFAULT 'pending',
                    first_seen_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def filter_unseen(self, listings: list[RawListing]) -> list[RawListing]:
        if not listings:
            return []
        ids = [item.listing_id for item in listings]
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT listing_id FROM seen_listings WHERE listing_id IN ({placeholders})",
                ids,
            ).fetchall()
        seen = {row[0] for row in rows}
        return [item for item in listings if item.listing_id not in seen]

    def mark_seen(self, listing: RawListing, decision: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO seen_listings
                    (listing_id, source, vertical, title, ask, url, decision, first_seen_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    listing.listing_id,
                    listing.source,
                    listing.vertical,
                    listing.title,
                    listing.ask,
                    listing.url,
                    decision,
                    now,
                ),
            )
            conn.commit()
