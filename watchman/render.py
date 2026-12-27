"""Brief page rendering. Every external string is escaped; the page
never echoes account identifiers or credentials."""
from __future__ import annotations

import html
from datetime import timedelta, timezone

CST = timezone(timedelta(hours=8))
BAND_LABEL = {
    "overdue": "OVERDUE",
    "critical": "<6h",
    "urgent": "<24h",
    "soon": "<72h",
    "later": "later",
}


def _fmt(dt):
    return dt.astimezone(CST).strftime("%Y-%m-%d %H:%M CST")


def _prize(item):
    return f"${item.prize_usd:,.2f} USD" if item.prize_usd is not None else "—"


def _row(entry):
    item = entry["item"]
    risk = ' <strong class="risk">not started — start or cut</strong>' if entry["risk"] else ""
    note = f" ({html.escape(item.deadline_note)})" if item.deadline_note else ""
    action = html.escape(item.next_action) or "—"
    return (
        f'<li class="band-{entry["band"]}">'
        f"<strong>{html.escape(item.title)}</strong>{risk}<br>"
        f"internal {_fmt(item.internal_deadline)} · official "
        f"{_fmt(item.deadline_official)}{note} · {BAND_LABEL[entry['band']]} "
        f"({entry['hours_left']:.1f}h) · {_prize(item)} · "
        f"status {html.escape(item.status)} · next: {action}</li>"
    )


def render_brief(brief, fetch, parse_errors=(), note="", new_alerts=()):
    today = brief["today"]
    if today:
        item = today["item"]
        today_html = (
            f"<h2>Today, only this one: {html.escape(item.title)}</h2>"
            f"<p>{html.escape(brief['today_reason'])}</p>"
            f"<p>Next action: {html.escape(item.next_action) or '—'} · "
            f"internal deadline {_fmt(item.internal_deadline)} · {_prize(item)}</p>"
        )
    else:
        today_html = "<h2>Today: nothing on fire.</h2><p>No active deadlines.</p>"
    degraded = (
        '<p class="degraded">External state not updated (local mode). '
        f"{html.escape(fetch.detail)}</p>"
        if fetch.status != "connected"
        else f"<p>Data source: {html.escape(fetch.source)} · {html.escape(fetch.detail)}</p>"
    )
    errors_html = (
        f"<p>{len(parse_errors)} entr(ies) failed to parse and were skipped.</p>"
        if parse_errors else ""
    )
    note_html = f"<p>{html.escape(note)}</p>" if note else ""
    alerts_html = (
        f"<p>{len(new_alerts)} new urgent alert(s) since the last patrol.</p>"
        if new_alerts else ""
    )
    active_rows = "".join(_row(e) for e in brief["active"]) or "<li>No active items.</li>"
    done_rows = "".join(_row(e) for e in brief["done"])
    done_html = f"<h3>Submitted / closed</h3><ul>{done_rows}</ul>" if done_rows else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Deadline Watchman</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:44rem;margin:2rem auto;padding:0 1rem;line-height:1.5}}
.band-overdue,.band-critical{{color:#b00020}} .band-urgent{{color:#b26a00}}
.risk{{color:#b00020}} .degraded{{background:#fff3cd;padding:.5rem .75rem;border-radius:.5rem}}
label{{display:block;margin:.4rem 0}} input,select{{width:100%;padding:.35rem}}
</style></head><body>
<h1>Deadline Watchman</h1>
<p>Your deadlines live in a Sprite that never sleeps on them — and your
API keys never move in.</p>
{degraded}{note_html}{alerts_html}{errors_html}
{today_html}
<h3>All active deadlines (internal deadline order)</h3>
<ul>{active_rows}</ul>
{done_html}
<h3>Add a local deadline</h3>
<p>Source list (GitHub / deadlines.json) is read-only; additions live in
local state only. Nothing is written to any external system.</p>
<form method="post" action="/items">
<label>Title <input name="title" required maxlength="200"></label>
<label>Official deadline (ISO, with offset)
<input name="deadline_official" required placeholder="2027-01-01T00:00:00-08:00"></label>
<label>Hours before official = internal deadline
<input name="internal_deadline_hours_before" type="number" min="0" value="48"></label>
<label>Prize USD (optional) <input name="prize_usd" type="number" min="0" step="0.01"></label>
<label>Next action <input name="next_action" maxlength="200"></label>
<button type="submit">Add</button>
</form>
<p>Patrolled at {_fmt(brief['now'])}.</p>
</body></html>"""
