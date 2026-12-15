"""Shared, hand-entered Costco and Sam's Club member prices.

Member prices are never looked up. A person types one; it is saved here with
the item (the search wording) and the time, so everyone on the shared login
sees it the next time that item is searched. Prices older than STALE_DAYS are
still returned but flagged as possibly out of date.

File shape (version 1), on the data volume next to the credit ledger:
  {"version": 1,
   "items": {"<normalized item>": {"costco": {"price": 12.34, "entered_at": "<ISO UTC>"},
                                    "sams":   {...}}}}

A missing file starts empty. A file that exists but can't be read is never
overwritten: the store reports itself unavailable until a person fixes it.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

import provider_config as cfg

FILENAME = "member-prices.json"
STALE_DAYS = 30
MAX_ITEMS = 2000
MAX_QUERY = 120
MAX_PRICE = 100_000
MEMBER_RETAILERS = tuple(r.id for r in cfg.RETAILERS if r.membership)   # ("costco", "sams")


class MemberPriceError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code, self.message, self.http_status = code, message, http_status


def normalize(q) -> str | None:
    """Same item = same words, ignoring case and extra spaces."""
    if not isinstance(q, str):
        return None
    n = re.sub(r"\s+", " ", q).strip().lower()
    return n if 0 < len(n) <= MAX_QUERY else None


def default_path() -> Path | None:
    d = cfg.data_dir()
    return d / FILENAME if d else None


class MemberPriceStore:
    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time,
                 stale_days: int = STALE_DAYS):
        self.path = Path(path) if path else None
        self._clock = clock
        self.stale_days = stale_days
        self._lock = threading.Lock()
        self.problem: str | None = None
        self._data: dict | None = None
        self._load()

    # -- persistence --
    @staticmethod
    def _valid(data) -> bool:
        if not (isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("items"), dict)):
            return False
        for k, v in data["items"].items():
            if not isinstance(k, str) or not isinstance(v, dict):
                return False
            for rid, e in v.items():
                if rid not in MEMBER_RETAILERS or not isinstance(e, dict):
                    return False
                if not isinstance(e.get("price"), (int, float)) or isinstance(e.get("price"), bool):
                    return False
                if not isinstance(e.get("entered_at"), str):
                    return False
        return True

    def _load(self) -> None:
        if self.path is None:
            self.problem = "No data volume configured; member prices can't be saved."
            return
        try:
            if not self.path.exists():
                self._data = {"version": 1, "items": {}}
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.problem = "Saved member prices can't be read. Check the file on the volume."
            return
        if not self._valid(data):
            self.problem = "Saved member prices file has an unexpected shape. Check it on the volume."
            return
        self._data = data

    def _write(self, data: dict) -> None:
        assert self.path is not None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".member-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, sort_keys=True)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    # -- API --
    def _now(self) -> _dt.datetime:
        return _dt.datetime.fromtimestamp(self._clock(), _dt.timezone.utc)

    def _view(self, entry: dict | None) -> dict | None:
        if not entry:
            return None
        try:
            when = _dt.datetime.fromisoformat(entry["entered_at"])
            if when.tzinfo is None:
                when = when.replace(tzinfo=_dt.timezone.utc)
            age = (self._now() - when).total_seconds() / 86400
        except (ValueError, TypeError):
            age = None
        return {"price": entry["price"], "entered_at": entry["entered_at"],
                "stale": age is None or age > self.stale_days}

    def _check(self, q) -> str:
        if self._data is None:
            raise MemberPriceError("unavailable", self.problem or "Member prices are unavailable.", 503)
        key = normalize(q)
        if key is None:
            raise MemberPriceError("bad_item", f"Item must be 1 to {MAX_QUERY} characters.")
        return key

    def get(self, q) -> dict:
        with self._lock:
            key = self._check(q)
            saved = self._data["items"].get(key, {})
            return {"item": key, "stale_days": self.stale_days,
                    "prices": {rid: self._view(saved.get(rid)) for rid in MEMBER_RETAILERS}}

    def set(self, q, retailer, price) -> dict:
        """Save a price, or clear it when price is None."""
        if retailer not in MEMBER_RETAILERS:
            raise MemberPriceError("bad_retailer", "Only Costco and Sam's Club prices are saved here.")
        if price is not None:
            if isinstance(price, bool) or not isinstance(price, (int, float)) or not (0 < price < MAX_PRICE):
                raise MemberPriceError("bad_price", "Price must be a number above 0.")
            price = round(float(price), 2)
        with self._lock:
            key = self._check(q)
            items = {k: dict(v) for k, v in self._data["items"].items()}
            entry = items.get(key, {})
            if price is None:
                entry.pop(retailer, None)
            else:
                if key not in items and len(items) >= MAX_ITEMS:
                    raise MemberPriceError("full", "The saved member price list is full.", 507)
                entry[retailer] = {"price": price,
                                   "entered_at": self._now().replace(microsecond=0).isoformat()}
            if entry:
                items[key] = entry
            else:
                items.pop(key, None)
            new = {"version": 1, "items": items}
            try:
                self._write(new)
            except OSError:
                raise MemberPriceError("write_failed", "Couldn't save the member price.", 503)
            self._data = new
        return self.get(q)
