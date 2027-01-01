"""Persistent state on local disk: local CRUD overlay, reminder
dedupe, last patrol time. Writes are atomic (temp file + rename).
The source deadlines.json is never written by this module.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from datetime import timezone
from pathlib import Path

from .models import parse_item, parse_payload

DEFAULT_STATE = {"local_items": [], "reminded": [], "last_patrol": None}


class StateStore:
    def __init__(self, path):
        self.path = Path(path)
        self.recovered_from_corruption = False
        # The HTTP server is threaded; serialize every state access.
        self._lock = threading.RLock()
        self.data = self._load()

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return copy.deepcopy(DEFAULT_STATE)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            # Never crash the patrol on a torn state file; start clean
            # and surface the recovery in the brief.
            self.recovered_from_corruption = True
            return copy.deepcopy(DEFAULT_STATE)
        if not isinstance(raw, dict):
            self.recovered_from_corruption = True
            return copy.deepcopy(DEFAULT_STATE)
        # Valid JSON with wrong-typed fields is corruption too: reset
        # only the bad field, keep the rest, and say so in the brief.
        state = copy.deepcopy(DEFAULT_STATE)
        local = raw.get("local_items", [])
        if isinstance(local, list):
            state["local_items"] = [r for r in local if isinstance(r, dict)]
            if len(state["local_items"]) != len(local):
                self.recovered_from_corruption = True
        else:
            self.recovered_from_corruption = True
        reminded = raw.get("reminded", [])
        if isinstance(reminded, list):
            state["reminded"] = [r for r in reminded if isinstance(r, str)]
            if len(state["reminded"]) != len(reminded):
                self.recovered_from_corruption = True
        else:
            self.recovered_from_corruption = True
        last = raw.get("last_patrol")
        if last is None or isinstance(last, str):
            state["last_patrol"] = last
        else:
            self.recovered_from_corruption = True
        return state

    def _save_or_rollback(self, snapshot):
        try:
            self.save()
        except BaseException:
            # Memory must never claim an item the disk does not have.
            self.data = snapshot
            raise

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self.data, fh, ensure_ascii=False, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # --- local CRUD overlay (source list stays read-only) ---
    def local_items(self):
        return self.local_items_with_errors()[0]

    def local_items_with_errors(self):
        """Parsed local items plus one error string per skipped entry.

        A hand-edited or torn local entry must surface in the brief's
        parse-error count, never vanish silently: a watched deadline
        disappearing with zero errors reported is the exact failure
        this app exists to prevent.
        """
        with self._lock:
            items, errors = parse_payload(
                {"items": list(self.data["local_items"])}, origin="local")
            return items, [f"local {e}" for e in errors]

    def add_local(self, raw):
        with self._lock:
            item = parse_item(raw, origin="local")
            if any(e.item_id == item.item_id for e in self.local_items()):
                raise ValueError("an identical local item already exists")
            snapshot = copy.deepcopy(self.data)
            self.data["local_items"].append(item.to_dict())
            self._save_or_rollback(snapshot)
            return item

    def update_local_status(self, item_id, status):
        with self._lock:
            for raw in self.data["local_items"]:
                if isinstance(raw, dict) and raw.get("id") == item_id:
                    parse_item({**raw, "status": status}, origin="local")
                    snapshot = copy.deepcopy(self.data)
                    raw["status"] = status
                    self._save_or_rollback(snapshot)
                    return True
            return False

    def delete_local(self, item_id):
        with self._lock:
            kept = [r for r in self.data["local_items"]
                    if not (isinstance(r, dict) and r.get("id") == item_id)]
            if len(kept) == len(self.data["local_items"]):
                return False
            snapshot = copy.deepcopy(self.data)
            self.data["local_items"] = kept
            self._save_or_rollback(snapshot)
            return True

    # --- reminder dedupe / wake-up reconciliation ---
    def reconcile(self, brief, now):
        """Return (new_alerts, missed_patrol_note).

        An item alerts once per band; sleeping through a band change
        merges into a single note instead of a reminder storm.
        """
        with self._lock:
            return self._reconcile_locked(brief, now)

    def _reconcile_locked(self, brief, now):
        reminded = set(self.data["reminded"])
        new_alerts = []
        for entry in brief["active"]:
            if entry["band"] in ("overdue", "critical", "urgent"):
                key = f"{entry['item'].item_id}|{entry['band']}"
                if key not in reminded:
                    reminded.add(key)
                    new_alerts.append(entry)
        note = ""
        last = self.data.get("last_patrol")
        if last:
            try:
                from .models import parse_dt

                gap_h = (now - parse_dt(last)).total_seconds() / 3600.0
                if gap_h > 25:
                    note = (
                        f"Watchman was asleep for {gap_h:.0f}h; "
                        "missed reminders are merged into this brief."
                    )
            except ValueError:
                note = "Previous patrol time was unreadable; reconciled from scratch."
        snapshot = copy.deepcopy(self.data)
        self.data["reminded"] = sorted(reminded)
        self.data["last_patrol"] = now.astimezone(timezone.utc).isoformat()
        self._save_or_rollback(snapshot)
        return new_alerts, note
