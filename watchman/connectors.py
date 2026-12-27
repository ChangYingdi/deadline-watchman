"""Connector interface layer (read-only).

The Box connector is reached through the Sprites connector gateway:
OAuth credentials live on the gateway/connector side and never enter
this process. Locally (and until Box is authorized) no gateway fetcher
is injected, so BoxConnector honestly reports itself as not connected
and the chain degrades to the local read-only deadlines.json. Nothing
here writes to any external system.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .models import parse_payload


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


class BoxConnector:
    """Read deadlines.json from Box via an injected gateway fetcher.

    `fetcher` is supplied by the Sprite runtime once the user has
    authorized Box in the Sprites connector directory; it returns the
    parsed JSON payload of the Box file. Without it, this connector is
    not connected — it never fabricates Box data.
    """

    name = "box"

    def __init__(self, fetcher=None):
        self._fetcher = fetcher

    def fetch(self):
        if self._fetcher is None:
            return FetchResult(
                [], "box", "degraded",
                detail="Box connector not connected yet; local mode.",
            )
        try:
            payload = self._fetcher("deadlines.json")
        except Exception as exc:  # gateway/network failure: degrade, don't crash
            return FetchResult(
                [], "box", "degraded",
                detail=f"Box fetch failed ({type(exc).__name__}); local mode.",
            )
        if not _has_items_list(payload):
            return FetchResult(
                [], "box", "degraded",
                detail="Box file did not contain an items list; local mode.",
            )
        items, errors = parse_payload(payload, origin="source")
        return FetchResult(items, "box", "connected", errors=errors,
                           detail="Read deadlines.json from Box (read-only).")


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
