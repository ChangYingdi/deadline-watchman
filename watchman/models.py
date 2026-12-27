"""Data model and tolerant parsing for Deadline Watchman.

External list content is data, never instructions: titles are stored as
plain text and escaped at render time; nothing in a title can change
patrol logic.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

STATUSES = ("not_started", "in_progress", "submitted", "closed")
ACTIVE_STATUSES = ("not_started", "in_progress")
MAX_TITLE_LEN = 200


def parse_dt(value):
    """Parse an ISO-8601 datetime; require an explicit UTC offset."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("datetime must be a non-empty ISO string")
    text = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("datetime must carry a timezone offset")
    return dt.astimezone(timezone.utc)


def _is_number(value):
    # NaN/inf (which Python's json parser accepts) are not usable numbers:
    # they poison sorting and render as "$nan USD" / invalid JSON.
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value))


@dataclass(frozen=True)
class Item:
    title: str
    deadline_official: datetime
    internal_deadline: datetime
    deadline_note: str = ""
    prize_usd: float | None = None
    next_action: str = ""
    status: str = "not_started"
    external_open_items: int = 0
    origin: str = "source"  # "source" (read-only list) or "local" (CRUD overlay)
    item_id: str = field(default="")

    def __post_init__(self):
        if not self.item_id:
            raw = f"{self.title}|{self.deadline_official.isoformat()}|{self.origin}"
            object.__setattr__(
                self, "item_id", hashlib.sha256(raw.encode()).hexdigest()[:12]
            )

    @property
    def active(self):
        return self.status in ACTIVE_STATUSES

    def to_dict(self):
        return {
            "id": self.item_id,
            "title": self.title,
            "deadline_official": self.deadline_official.isoformat(),
            "deadline_note": self.deadline_note,
            "internal_deadline": self.internal_deadline.isoformat(),
            "prize_usd": self.prize_usd,
            "next_action": self.next_action,
            "status": self.status,
            "external_open_items": self.external_open_items,
            "origin": self.origin,
        }


def parse_item(raw, origin="source"):
    """Parse one raw dict into an Item, raising ValueError with a reason."""
    if not isinstance(raw, dict):
        raise ValueError("item is not an object")
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("title missing")
    title = title.strip()[:MAX_TITLE_LEN]
    official = parse_dt(raw.get("deadline_official"))
    if raw.get("internal_deadline"):
        internal = parse_dt(raw["internal_deadline"])
    else:
        hours = raw.get("internal_deadline_hours_before", 48)
        if not _is_number(hours) or hours < 0:
            raise ValueError("internal_deadline_hours_before must be >= 0")
        try:
            internal = official - timedelta(hours=float(hours))
        except OverflowError:
            # Absurd offsets (1e18h, or year-0001 minus 48h) must be a
            # counted parse error, never a patrol-crashing exception.
            raise ValueError("internal deadline is out of range") from None
    if internal > official:
        raise ValueError("internal deadline is after the official deadline")
    prize = raw.get("prize_usd")
    if prize is not None:
        if not _is_number(prize) or prize < 0:
            raise ValueError("prize_usd must be a non-negative number")
        prize = float(prize)
        if prize == 0:
            prize = 0.0  # normalize -0.0 so it never renders "$-0.00 USD"
    status = raw.get("status", "not_started")
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    external = raw.get("external_open_items", 0)
    if not isinstance(external, int) or isinstance(external, bool) or external < 0:
        raise ValueError("external_open_items must be a non-negative integer")
    note = raw.get("deadline_note", "")
    action = raw.get("next_action", "")
    if not isinstance(note, str) or not isinstance(action, str):
        raise ValueError("deadline_note/next_action must be strings")
    item_id = raw.get("id", "")
    if not isinstance(item_id, str):
        raise ValueError("id must be a string")
    return Item(
        title=title,
        deadline_official=official,
        internal_deadline=internal,
        deadline_note=note.strip()[:MAX_TITLE_LEN],
        prize_usd=prize,
        next_action=action.strip()[:MAX_TITLE_LEN],
        status=status,
        external_open_items=external,
        origin=origin,
        item_id=item_id.strip()[:64],
    )


def parse_payload(payload, origin="source"):
    """Parse a whole list payload tolerantly.

    Returns (items, errors). A malformed entry is skipped and counted;
    it never crashes the whole patrol.
    """
    if isinstance(payload, dict):
        raw_items = payload.get("items")
    else:
        raw_items = payload
    if not isinstance(raw_items, list):
        return [], ["payload has no items list"]
    items, errors = [], []
    seen_ids = set()
    for index, raw in enumerate(raw_items):
        try:
            item = parse_item(raw, origin=origin)
        except (ValueError, TypeError, OverflowError) as exc:
            errors.append(f"item {index}: {exc}")
            continue
        if item.item_id in seen_ids:
            # Duplicate entries (same explicit id, or identical
            # title+deadline) would double-count and collide in the
            # reminder-dedupe keys; keep the first, count the rest.
            errors.append(f"item {index}: duplicate entry skipped")
            continue
        seen_ids.add(item.item_id)
        items.append(item)
    return items, errors
