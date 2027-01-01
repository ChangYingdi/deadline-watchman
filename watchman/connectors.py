"""Connector interface layer (read-only).

The deadline list lives in a public GitHub repo and is read from its
raw URL through the Sprites GitHub connector route: no OAuth token or
API key ever enters this process, and nothing here writes to GitHub.
If the raw fetch fails for any reason (repo not public yet, network,
malformed payload) the chain degrades honestly to the local read-only
deadlines.json and says so in the brief.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from .models import parse_payload

DEFAULT_GITHUB_URL = (
    "https://raw.githubusercontent.com/ChangYingdi/"
    "deadline-watchman/main/deadlines.json"
)
MAX_PAYLOAD_BYTES = 262_144  # 256 KiB: a deadline list, not a dump


def _has_items_list(payload):
    """True only for a payload shape parse_payload can actually read.

    A connected-but-unreadable payload (raw text, scalar, wrong keys)
    must degrade to the local list, not masquerade as an empty list.
    A legitimately empty {"items": []} still counts as connected.
    """
    if isinstance(payload, list):
        return True
    return isinstance(payload, dict) and isinstance(payload.get("items"), list)


@dataclass
class FetchResult:
    items: list
    source: str
    status: str  # "connected" | "degraded"
    errors: list = field(default_factory=list)
    detail: str = ""


def _fetch_raw(url, timeout):
    """GET a public raw file; returns bytes. No credentials attached."""
    request = urllib.request.Request(
        url, headers={"User-Agent": "deadline-watchman/1.0",
                 "Cache-Control": "no-cache", "Pragma": "no-cache"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(MAX_PAYLOAD_BYTES + 1)


class GitHubConnector:
    """Read deadlines.json from a public GitHub repo raw URL.

    `fetcher` is injectable for tests: it receives the URL and returns
    bytes, text, or an already-parsed payload. The default fetcher is a
    plain unauthenticated HTTPS GET — the repo must be public for the
    raw URL to resolve; until then the fetch fails and the chain
    degrades to local mode instead of pretending to be connected.
    """

    name = "github"

    def __init__(self, url=DEFAULT_GITHUB_URL, fetcher=None, timeout=3,
                 cache_ttl=60):
        self.url = url
        self._fetcher = fetcher
        self._timeout = timeout
        self._cache_ttl = cache_ttl
        self._lock = threading.Lock()
        self._cached = None  # (monotonic_ts, FetchResult)

    def fetch(self):
        # Patrol runs on every HTTP visit; cache for cache_ttl seconds
        # so a burst neither hammers GitHub nor serializes on the
        # network timeout. Degraded results are cached too.
        with self._lock:
            now = time.monotonic()
            if self._cached and now - self._cached[0] < self._cache_ttl:
                return self._cached[1]
            result = self._fetch_uncached()
            self._cached = (now, result)
            return result

    def _fetch_uncached(self):
        if urlsplit(self.url).scheme != "https":
            return FetchResult(
                [], "github", "degraded",
                detail="GitHub source URL is not https; local mode.",
            )
        try:
            if self._fetcher is not None:
                payload = self._fetcher(self.url)
            else:
                payload = _fetch_raw(self.url, self._timeout)
        except Exception as exc:  # network/HTTP failure: degrade, don't crash
            return FetchResult(
                [], "github", "degraded",
                detail=f"GitHub fetch failed ({type(exc).__name__}); local mode.",
            )
        if isinstance(payload, (bytes, bytearray)):
            if len(payload) > MAX_PAYLOAD_BYTES:
                return FetchResult(
                    [], "github", "degraded",
                    detail="GitHub file too large; local mode.",
                )
            try:
                payload = payload.decode("utf-8-sig")
            except UnicodeDecodeError:
                return FetchResult(
                    [], "github", "degraded",
                    detail="GitHub file is not UTF-8; local mode.",
                )
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                return FetchResult(
                    [], "github", "degraded",
                    detail="GitHub file is not valid JSON; local mode.",
                )
        if not _has_items_list(payload):
            return FetchResult(
                [], "github", "degraded",
                detail="GitHub file did not contain an items list; local mode.",
            )
        items, errors = parse_payload(payload, origin="source")
        return FetchResult(
            items, "github", "connected", errors=errors,
            detail="Read deadlines.json from GitHub (read-only).")


class LocalFileConnector:
    """Read-only local deadlines.json. This file is never written."""

    name = "local"

    def __init__(self, path):
        self.path = Path(path)

    def fetch(self):
        try:
            # utf-8-sig: a BOM from a Windows editor is not corruption.
            text = self.path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            return FetchResult([], "local", "degraded",
                               detail=f"Local list unreadable ({type(exc).__name__}).")
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return FetchResult([], "local", "degraded",
                               detail="Local list is not valid JSON.")
        if not _has_items_list(payload):
            return FetchResult([], "local", "degraded",
                               errors=["payload has no items list"],
                               detail="Local list has no items list.")
        items, errors = parse_payload(payload, origin="source")
        return FetchResult(items, "local", "connected", errors=errors,
                           detail="Read local deadlines.json (read-only).")


DEFAULT_MACHINES_GATEWAY = (
    "http://sprite.internal/v1/gateway/custom_api/"
    "QL5O1H2tLoxImovhwf67MA/v1/apps?org_slug=yingdi-chang"
)


class MachinesConnector:
    """Read Fly Machines app list via the Sprites connector gateway.

    The gateway (sprite.internal) injects the org's read-only token;
    no credential ever enters this process. Only GET is issued.
    Outside a Sprite the gateway host does not resolve and the
    status degrades honestly instead of pretending to be connected.
    """

    name = "fly_machines"

    def __init__(self, url=DEFAULT_MACHINES_GATEWAY, fetcher=None,
                 timeout=3, cache_ttl=60):
        self.url = url
        self._fetcher = fetcher
        self._timeout = timeout
        self._cache_ttl = cache_ttl
        self._lock = threading.Lock()
        self._cached = None

    def status(self):
        with self._lock:
            now = time.monotonic()
            if self._cached and now - self._cached[0] < self._cache_ttl:
                return self._cached[1]
            result = self._status_uncached()
            self._cached = (now, result)
            return result

    def _status_uncached(self):
        parts = urlsplit(self.url)
        if not (parts.scheme == "https" or
                (parts.scheme == "http" and
                 parts.hostname == "sprite.internal")):
            return {"connector": self.name, "status": "degraded",
                    "detail": "Machines gateway URL not allowed."}
        try:
            payload = (self._fetcher(self.url) if self._fetcher
                       else _fetch_raw(self.url, self._timeout))
            if isinstance(payload, (bytes, bytearray)):
                payload = json.loads(payload.decode("utf-8-sig"))
            elif isinstance(payload, str):
                payload = json.loads(payload)
            apps = payload.get("apps") if isinstance(payload, dict) else payload
            if not isinstance(apps, list):
                raise ValueError("no apps list")
        except Exception as exc:
            return {"connector": self.name, "status": "degraded",
                    "detail": f"Machines gateway unreachable "
                              f"({type(exc).__name__})."}
        # Real work, not just a count: name each app, its state, how
        # many machines back it and whether it is deployed, so the
        # brief shows what the org actually runs right now. Fields
        # the API omits stay absent — never invented. An org with no
        # Fly app honestly reports apps=0 (a Sprite is not an app).
        # Aggregates cover every well-formed app; only the display
        # rows are capped. Truncating the aggregates at the display
        # cap made apps / apps_by_status / machines_total disagree
        # past 20 apps, and malformed non-dict entries inflated the
        # app count without appearing anywhere else.
        detail_apps = []
        by_status = {}
        machines_total = 0
        app_count = 0
        for a in apps:
            if not isinstance(a, dict):
                continue
            app_count += 1
            status = str(a.get("status", "unknown"))[:32]
            by_status[status] = by_status.get(status, 0) + 1
            count = a.get("machine_count")
            valid_count = (isinstance(count, int)
                           and not isinstance(count, bool)
                           and 0 <= count <= 100_000)
            if valid_count:
                machines_total += count
            if len(detail_apps) >= 20:
                continue
            entry = {"name": str(a.get("name", "?"))[:64],
                     "status": status}
            if valid_count:
                entry["machine_count"] = count
            if isinstance(a.get("deployed"), bool):
                entry["deployed"] = a["deployed"]
            if a.get("created_at"):
                entry["created_at"] = str(a["created_at"])[:40]
            detail_apps.append(entry)
        return {"connector": self.name, "status": "connected",
                "apps": app_count, "apps_detail": detail_apps,
                "apps_by_status": by_status,
                "machines_total": machines_total,
                "detail": "Read Machines apps via Sprites connector "
                          "gateway (read-only)."}


def fetch_with_fallback(primary, fallback):
    """Try the external connector; degrade to local with the reason kept."""
    result = primary.fetch()
    if result.status == "connected":
        return result
    local = fallback.fetch()
    local.status = "degraded"
    local.detail = f"{result.detail} {local.detail}".strip()
    local.errors = result.errors + local.errors
    return local
