"""Patrol engine: banding, ordering, and the one thing to do today."""
from __future__ import annotations

from datetime import timezone

BANDS = ("overdue", "critical", "urgent", "soon", "later")


def band_for(hours_left):
    if hours_left < 0:
        return "overdue"
    if hours_left < 6:
        return "critical"
    if hours_left < 24:
        return "urgent"
    if hours_left < 72:
        return "soon"
    return "later"


def sort_key(entry):
    item = entry["item"]
    return (
        item.internal_deadline,
        -item.external_open_items,
        -(item.prize_usd or 0.0),
        item.title.casefold(),
    )


def patrol(items, now):
    """Recompute every item against its internal deadline.

    Ordering (per spec): internal deadline ascending, external open
    items descending, prize USD descending. Submitted/closed items are
    listed separately and never picked as today's one thing.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    now = now.astimezone(timezone.utc)
    entries = []
    for item in items:
        hours = (item.internal_deadline - now).total_seconds() / 3600.0
        entries.append(
            {
                "item": item,
                "hours_left": round(hours, 2),
                "band": band_for(hours),
                "risk": bool(hours < 24 and item.status == "not_started" and item.active),
            }
        )
    active = sorted((e for e in entries if e["item"].active), key=sort_key)
    done = sorted((e for e in entries if not e["item"].active), key=sort_key)
    today = active[0] if active else None
    return {
        "now": now,
        "active": active,
        "done": done,
        "today": today,
        "today_reason": _reason(today) if today else "No active deadlines. Nothing is on fire.",
        "counts": {band: sum(1 for e in active if e["band"] == band) for band in BANDS},
    }


def _reason(entry):
    item, hours, band = entry["item"], entry["hours_left"], entry["band"]
    if band == "overdue":
        when = f"its internal deadline passed {-hours:.1f}h ago"
    else:
        when = f"its internal deadline is {hours:.1f}h away"
    parts = [f"Do this first because {when}"]
    if item.external_open_items:
        parts.append(f"{item.external_open_items} external step(s) are still open")
    if item.prize_usd and item.prize_usd >= 0.01:
        # Below one cent the formatted "$0.00 USD is at stake" misleads.
        parts.append(f"${item.prize_usd:,.2f} USD is at stake")
    if entry["risk"]:
        parts.append("it has not started yet — start now or consciously cut it")
    return "; ".join(parts) + "."
