#!/usr/bin/env python3
"""Render judge media from the real local brief (dev-only, Pillow).

Frames are labelled "local render" — they show the actual patrol
output on the shipped deadlines.json, not a fabricated live capture.
Machines frame uses a clearly-labelled SAMPLE payload because the
live org honestly has zero Fly apps; the video is a 15s slideshow
of the three frames (ffmpeg). Runtime stays stdlib-only.
"""
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from watchman.connectors import MachinesConnector  # noqa: E402
from watchman.engine import patrol  # noqa: E402
from watchman.models import parse_payload  # noqa: E402

BASE = Path(__file__).resolve().parent.parent
MEDIA = BASE / "media"
W, H = 1280, 720
BG, INK, MUTED, ACCENT, RED = "#0f172a", "#f1f5f9", "#94a3b8", "#38bdf8", "#f87171"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(size, bold=False):
    return ImageFont.truetype(BOLD if bold else FONT, size)


def frame(title, lines, path):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 10], fill=ACCENT)
    d.text((64, 56), title, font=font(44, True), fill=INK)
    y = 138
    for text, size, color, bold in lines:
        d.text((64, y), text, font=font(size, bold), fill=color)
        y += size + 18
    d.text((64, H - 56), "Deadline Watchman · local render of real patrol output",
           font=font(20), fill=MUTED)
    img.save(path)
    return path


def main():
    MEDIA.mkdir(exist_ok=True)
    payload = json.loads((BASE / "deadlines.json").read_text())
    items, errors = parse_payload(payload, origin="source")
    assert not errors, errors
    brief = patrol(items, datetime.now(timezone.utc))
    done = [e["item"] for e in brief["done"]]
    lines = [("Your deadlines live in a Sprite that never sleeps on them —", 28, MUTED, False),
             ("and your API keys never move in.", 28, MUTED, False), ("", 16, INK, False)]
    for item in done:
        lines.append((f"✓ {item.title}  ${item.prize_usd:,.2f} USD  ·  {item.status}",
                      30, INK, True))
        lines.append((f"    next: {item.next_action}", 24, MUTED, False))
    lines.append(("", 16, INK, False))
    lines.append(("Patrol bands overdue / <6h / <24h / <72h / later · one thing today, with why",
                  24, ACCENT, False))
    f1 = frame("Deadline Watchman — the brief", lines, MEDIA / "01-brief.png")

    sample = {"apps": [
        {"name": "deadline-watchman", "status": "deployed",
         "machine_count": 2, "deployed": True},
        {"name": "api", "status": "suspended", "machine_count": 1,
         "deployed": False}]}
    machines = MachinesConnector(fetcher=lambda u: sample).status()
    lines = [("SAMPLE payload — live org honestly has 0 Fly apps (a Sprite is not an app)",
              24, RED, True), ("", 16, INK, False),
             (f"connector: {machines['status']} · {machines['apps']} app(s) · "
              f"{machines['machines_total']} machine(s) total", 30, INK, True)]
    for a in machines["apps_detail"]:
        lines.append((f"• {a['name']} ({a['status']}, {a['machine_count']} machine(s)"
                      f"{', deployed' if a.get('deployed') else ''})", 28, INK, False))
    lines += [("", 16, INK, False),
              ("Read via Sprites gateway sprite.internal — token injected by gateway,",
               24, MUTED, False),
              ("never seen by this code. Read-only GET only.", 24, MUTED, False)]
    f2 = frame("Fly.io Machines connector (read-only)", lines,
               MEDIA / "02-machines-sample.png")

    lines = [("Timer patrol (default 15 min) — no visit needed", 30, INK, True),
             ("Item enters overdue / <6h / <24h  →  one webhook POST per band", 28, INK, False),
             ("Slack / Discord / ntfy JSON · deduped in state.json · no retry storm", 24, MUTED, False),
             ("", 16, INK, False),
             ("WATCHMAN_WEBHOOK_URL=https://…  (https only, never logged or rendered)", 26, ACCENT, False),
             ("Not configured? The brief says so — no push is ever faked.", 26, ACCENT, False),
             ("", 16, INK, False),
             ("Zero credentials in the Sprite · stdlib only · 50+ tests", 24, MUTED, False)]
    f3 = frame("Push notifications", lines, MEDIA / "03-push.png")

    video = MEDIA / "demo-15s.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loop", "1", "-t", "5", "-i", str(f1),
         "-loop", "1", "-t", "5", "-i", str(f2),
         "-loop", "1", "-t", "5", "-i", str(f3),
         "-filter_complex",
         "[0][1][2]concat=n=3:v=1:a=0,format=yuv420p[v]",
         "-map", "[v]", "-r", "30", str(video)],
        check=True, capture_output=True)
    for p in (f1, f2, f3, video):
        print(p.name, p.stat().st_size)


if __name__ == "__main__":
    main()
