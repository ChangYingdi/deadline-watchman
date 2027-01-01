"""Push notifications: webhook on band entry, deduped, off by default.

The patrol used to be wake-on-visit only. With WATCHMAN_WEBHOOK_URL
set (https only), a background timer patrols on an interval and each
item entering overdue/critical/urgent is POSTed once per band to the
webhook (Slack/Discord/ntfy-style JSON). The URL is configuration,
never code: it is not logged, not rendered, and not returned by the
API — only "configured: true/false" is. Without a URL nothing is
sent and the brief says so; this module never pretends a push
happened. Sender is injectable for tests; no test touches network.
"""
from __future__ import annotations

import json
import threading
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlsplit

PUSH_BANDS = ("overdue", "critical", "urgent")
MAX_TEXT = 500


def _default_sender(url, payload, timeout=5):
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "User-Agent": "deadline-watchman/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status


def alert_payload(entry, now):
    item = entry["item"]
    # Overdue is the highest band; "-5.0h away" reads as future time.
    # Mirror the engine's wording: passed Xh ago. Band (not the sign
    # of the rounded hours) decides, so -0.0h cannot slip through.
    if entry["band"] == "overdue":
        when = f"passed {abs(entry['hours_left']):.1f}h ago"
    else:
        when = f"{entry['hours_left']:.1f}h away"
    text = (f"[{entry['band']}] {item.title} — internal deadline "
            f"{when}. Next: {item.next_action or '—'}")[:MAX_TEXT]
    return {
        "text": text,  # Slack/Discord/ntfy compatible
        "band": entry["band"],
        "title": item.title[:200],
        "hours_left": entry["hours_left"],
        "next_action": (item.next_action or "")[:200],
        "patrolled_at": now.astimezone(timezone.utc).isoformat(),
    }


class Notifier:
    def __init__(self, url=None, sender=None):
        self._url = url or None
        self._sender = sender or _default_sender
        self._lock = threading.Lock()
        self.last_result = None  # {"at": iso, "ok": bool, "sent": n}

    @property
    def configured(self):
        return bool(self._url) and urlsplit(self._url).scheme == "https"

    def status(self):
        return {"configured": self.configured,
                "channel": "webhook" if self.configured else None,
                "last": self.last_result}

    def push_alerts(self, alerts, now=None):
        """POST each new alert once. Returns count actually sent.

        Failures are recorded, never raised into the patrol, and the
        alert stays deduped by the state store (no retry storm); the
        brief note is the fallback channel.
        """
        now = now or datetime.now(timezone.utc)
        if not self.configured or not alerts:
            return 0
        sent = 0
        ok = True
        with self._lock:
            for entry in alerts:
                if entry["band"] not in PUSH_BANDS:
                    continue
                try:
                    code = self._sender(self._url,
                                        alert_payload(entry, now))
                    if 200 <= int(code) < 300:
                        sent += 1
                    else:
                        ok = False
                except Exception:
                    ok = False
            self.last_result = {
                "at": now.astimezone(timezone.utc).isoformat(),
                "ok": ok and sent == len(
                    [a for a in alerts if a["band"] in PUSH_BANDS]),
                "sent": sent,
            }
        return sent


class PatrolTimer:
    """Background patrol so alerts fire without a visit.

    Interval from WATCHMAN_PATROL_SECONDS (default 900, floor 60).
    Daemon thread; stop() is clean for tests and shutdown.
    """

    def __init__(self, watchman, interval=900):
        self._watchman = watchman
        self.interval = max(60, int(interval))
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._loop, name="watchman-patrol", daemon=True)
        self._thread.start()

    def _loop(self):
        while not self._stop.wait(self.interval):
            try:
                self._watchman.run_patrol()
            except Exception:
                pass  # next tick retries; brief still serves

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
