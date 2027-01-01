"""HTTP brief page (standard library only).

GET /            brief page; visiting it wakes the patrol
GET /api/brief   same patrol as JSON
GET /healthz     liveness
POST /items      add a local item (form, writes off unless
                 WATCHMAN_ALLOW_WRITES=1); source list read-only
POST /items/delete   delete a local item by id (source items: 403)
POST /items/status   update a local item's status by id (source: 403)

No external writes exist in this server at all.
"""
from __future__ import annotations

import json
import os
from dataclasses import replace
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .connectors import (GitHubConnector, LocalFileConnector,
                         MachinesConnector, fetch_with_fallback)
from .engine import patrol
from .notify import Notifier, PatrolTimer
from .render import render_brief
from .state import StateStore

MAX_BODY = 16_384
BASE = Path(__file__).resolve().parent.parent


class Watchman:
    def __init__(self, deadlines_path=None, state_path=None,
                 github_fetcher=None, github_url=None,
                 machines_fetcher=None, machines_url=None,
                 allow_writes=None, webhook_url=None,
                 webhook_sender=None):
        # Public demo is read-only by default: POST writes need
        # WATCHMAN_ALLOW_WRITES=1 (local use) or allow_writes=True.
        self.allow_writes = (os.environ.get("WATCHMAN_ALLOW_WRITES") == "1"
                             if allow_writes is None else allow_writes)
        self.machines = MachinesConnector(
            **({"url": machines_url} if machines_url else
               ({"url": os.environ["MACHINES_GATEWAY_URL"]}
                if os.environ.get("MACHINES_GATEWAY_URL") else {})),
            fetcher=machines_fetcher)
        self.local = LocalFileConnector(deadlines_path or BASE / "deadlines.json")
        self.github = GitHubConnector(
            **({"url": github_url} if github_url else {}),
            fetcher=github_fetcher)
        self.store = StateStore(state_path or BASE / "state.json")
        self.notifier = Notifier(
            url=webhook_url or os.environ.get("WATCHMAN_WEBHOOK_URL"),
            sender=webhook_sender)

    def run_patrol(self, now=None):
        now = now or datetime.now(timezone.utc)
        fetch = fetch_with_fallback(self.github, self.local)
        local_items, local_errors = self.store.local_items_with_errors()
        if local_errors:
            # Copy, never mutate: fetch may be the connector's cached
            # result shared across patrols, and appending in place
            # would grow its error list on every visit.
            fetch = replace(fetch, errors=fetch.errors + local_errors)
        items = fetch.items + local_items
        brief = patrol(items, now)
        alerts, note = self.store.reconcile(brief, now)
        self.notifier.push_alerts(alerts, now)
        if self.store.recovered_from_corruption:
            note = (note + " State file was corrupt and has been rebuilt.").strip()
        # Structured patrol log: counts and today's title only,
        # never account identifiers or file bodies.
        print(json.dumps({
            "patrol_at": now.isoformat(),
            "source": fetch.source,
            "connector_status": fetch.status,
            "items": len(items),
            "parse_errors": len(fetch.errors),
            "today": brief["today"]["item"].title if brief["today"] else None,
        }), flush=True)
        return brief, fetch, alerts, note


def brief_json(brief, fetch, alerts, note, machines=None, notify=None):
    def entry_dict(entry):
        data = entry["item"].to_dict()
        data.update(hours_left=entry["hours_left"], band=entry["band"],
                    risk=entry["risk"])
        return data

    return {
        "patrolled_at": brief["now"].isoformat(),
        "source": fetch.source,
        "connector_status": fetch.status,
        "connector_detail": fetch.detail,
        "machines": machines,
        "notify": notify,
        "parse_errors": fetch.errors,
        "note": note,
        "new_alerts": len(alerts),
        "counts": brief["counts"],
        "today": entry_dict(brief["today"]) if brief["today"] else None,
        "today_reason": brief["today_reason"],
        "active": [entry_dict(e) for e in brief["active"]],
        "done": [entry_dict(e) for e in brief["done"]],
    }


def make_handler(watchman):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep logs free of request noise
            pass

        def _send(self, code, body, content_type="text/html; charset=utf-8"):
            data = body.encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass  # client went away; nothing else to do

        @property
        def _route(self):
            # Query strings (bookmarks, health checks) must not 404.
            return urlsplit(self.path).path

        def do_GET(self):
            try:
                if self._route == "/healthz":
                    return self._send(200, "ok", "text/plain")
                if self._route == "/api/brief":
                    brief, fetch, alerts, note = watchman.run_patrol()
                    return self._send(200, json.dumps(
                        brief_json(brief, fetch, alerts, note,
                                   machines=watchman.machines.status(),
                                   notify=watchman.notifier.status()),
                        ensure_ascii=False), "application/json")
                if self._route == "/":
                    brief, fetch, alerts, note = watchman.run_patrol()
                    return self._send(200, render_brief(
                        brief, fetch, fetch.errors, note, alerts,
                        machines=watchman.machines.status(),
                        notify=watchman.notifier.status()))
            except Exception:
                # Never drop the connection or leak internals.
                return self._send(500, "internal error", "text/plain")
            return self._send(404, "not found", "text/plain")

        def do_POST(self):
            if not watchman.allow_writes:
                return self._send(403, "read-only demo: writes disabled "
                                  "(set WATCHMAN_ALLOW_WRITES=1 locally)",
                                  "text/plain")
            # Browsers send Origin on form POSTs; a cross-origin simple
            # request must not add/delete local items. No Origin (curl,
            # same-machine tooling) stays allowed.
            origin = self.headers.get("Origin")
            if origin is not None and urlsplit(origin).netloc != self.headers.get("Host", ""):
                return self._send(403, "cross-origin POST refused", "text/plain")
            try:
                length = int(self.headers.get("Content-Length", 0))
            except ValueError:
                return self._send(400, "bad content length", "text/plain")
            if length < 0:
                return self._send(400, "bad content length", "text/plain")
            if length == 0 or length > MAX_BODY:
                return self._send(413, "body too large", "text/plain")
            form = {k: v[0] for k, v in parse_qs(
                self.rfile.read(length).decode("utf-8", "replace")).items()}
            try:
                if self._route == "/items":
                    raw = {
                        "title": form.get("title", ""),
                        "deadline_official": form.get("deadline_official", ""),
                        "next_action": form.get("next_action", ""),
                    }
                    if form.get("internal_deadline_hours_before"):
                        raw["internal_deadline_hours_before"] = float(
                            form["internal_deadline_hours_before"])
                    if form.get("prize_usd"):
                        raw["prize_usd"] = float(form["prize_usd"])
                    watchman.store.add_local(raw)
                elif self._route == "/items/delete":
                    if not watchman.store.delete_local(form.get("id", "")):
                        return self._send(
                            403, "only local items can be deleted; "
                                 "the source list is read-only", "text/plain")
                elif self._route == "/items/status":
                    if not watchman.store.update_local_status(
                            form.get("id", ""), form.get("status", "")):
                        return self._send(
                            403, "only local items can be updated; "
                                 "the source list is read-only", "text/plain")
                else:
                    return self._send(404, "not found", "text/plain")
            except (ValueError, TypeError, OverflowError) as exc:
                return self._send(400, f"invalid item: {exc}", "text/plain")
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    return Handler


class WatchmanHTTPServer(ThreadingHTTPServer):
    # Default listen backlog (5) resets connections under a burst of
    # simultaneous patrol/add requests; daemon threads never block exit.
    daemon_threads = True
    request_queue_size = 128


def make_server(watchman, host="127.0.0.1", port=8080):
    return WatchmanHTTPServer((host, port), make_handler(watchman))


def main():
    port = int(os.environ.get("PORT", "8080"))
    # On a Sprite, point STATE_PATH at the persistent disk.
    watchman = Watchman(
        deadlines_path=os.environ.get("DEADLINES_PATH") or None,
        state_path=os.environ.get("STATE_PATH") or None,
        github_url=os.environ.get("GITHUB_DEADLINES_URL") or None,
    )
    server = make_server(watchman,host=os.environ.get("HOST", "0.0.0.0"),  port=port)
    # Timer patrol: alerts push without waiting for a visit.
    try:
        interval = int(os.environ.get("WATCHMAN_PATROL_SECONDS", "900"))
    except ValueError:
        interval = 900
    PatrolTimer(watchman, interval=interval).start()
    print(f"Deadline Watchman listening on 127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
