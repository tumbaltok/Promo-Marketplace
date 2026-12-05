"""Persistent deduplication state so Discord is not spammed with identical deals."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict

from promo_monitor.models import PromoCandidate


class NotificationState:
    """Tracks last notified price and timestamp per (source, product, variant)."""

    def __init__(self, path: str = "data/seen_promos.json", cooldown_hours: float = 12.0):
        self.path = Path(path)
        self.cooldown = timedelta(hours=cooldown_hours)
        self._records: Dict[str, dict] = self._load()

    def _load(self) -> Dict[str, dict]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(self._records, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, self.path)

    def should_notify(self, candidate: PromoCandidate, now: datetime = None) -> bool:
        """Notify if unseen, price dropped further, or cooldown elapsed."""
        now = now or datetime.now(timezone.utc)
        rec = self._records.get(candidate.dedup_key)
        if not rec:
            return True

        prev_price = rec.get("price")
        if isinstance(prev_price, int) and candidate.price < prev_price:
            return True

        raw_ts = rec.get("notified_at")
        if not raw_ts:
            return True
        try:
            prev_ts = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
        except ValueError:
            return True
        return (now - prev_ts) >= self.cooldown

    def mark_notified(self, candidate: PromoCandidate, now: datetime = None) -> None:
        now = now or datetime.now(timezone.utc)
        self._records[candidate.dedup_key] = {
            "title": candidate.title,
            "price": candidate.price,
            "url": candidate.url,
            "notified_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
