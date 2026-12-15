"""Shared order requests: requested -> approved -> ordered -> received.

Nothing here buys anything. A person asks for an item, another person (or the
same one) approves it, someone places the order on the store's own site, then
marks it ordered and later received. The app never holds store logins or
payment details.

Spending limits come from the environment, in dollars; blank means no limit:
  ORDER_LIMIT_PER_ORDER  an order whose total is above this can't be approved
  ORDER_LIMIT_MONTHLY    approvals stop once this calendar month's (UTC) spend
                         would go above it

Month spend = approved, ordered and received orders approved this month,
using the final total when one was entered, else the requested total.

File shape (version 1), on the data volume next to the other files:
  {"version": 1, "next_id": int, "orders": [ {...}, ... ]}
A file that exists but can't be read is never overwritten.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

import provider_config as cfg

FILENAME = "orders.json"
MAX_ORDERS = 5000
MAX_TEXT = 120
MAX_NOTE = 300
MAX_PRICE = 100_000
MAX_QTY = 1000
STATUSES = ("requested", "approved", "ordered", "received", "cancelled")
RETAILER_IDS = tuple(r.id for r in cfg.RETAILERS)
# action -> (statuses it may start from, status it leads to)
ACTIONS = {
    "approve": (("requested",), "approved"),
    "ordered": (("approved",), "ordered"),
    "received": (("ordered",), "received"),
    "cancel": (("requested", "approved"), "cancelled"),
}


class OrderError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code, self.message, self.http_status = code, message, http_status


def default_path() -> Path | None:
    d = cfg.data_dir()
    return d / FILENAME if d else None


def _limit(name: str) -> float | None:
    raw = os.environ.get(name, "").strip().replace("$", "").replace(",", "")
    if not raw:
        return None
    try:
        v = float(raw)
    except ValueError:
        return None
    return v if v > 0 else None


def env_limits() -> dict:
    return {"per_order": _limit("ORDER_LIMIT_PER_ORDER"), "monthly": _limit("ORDER_LIMIT_MONTHLY")}


def _text(v, name: str, limit: int, required: bool) -> str:
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise OrderError("bad_" + name, f"{name.replace('_', ' ').capitalize()} must be text.")
    v = " ".join(v.split())
    if required and not v:
        raise OrderError("bad_" + name, f"{name.replace('_', ' ').capitalize()} is required.")
    if len(v) > limit:
        raise OrderError("bad_" + name, f"{name.replace('_', ' ').capitalize()} is too long.")
    return v


def _money(v, name: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (0 < v < MAX_PRICE):
        raise OrderError("bad_" + name, f"{name.replace('_', ' ').capitalize()} must be a number above 0.")
    return round(float(v), 2)


class OrderStore:
    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time,
                 limits: Callable[[], dict] = env_limits):
        self.path = Path(path) if path else None
        self._clock = clock
        self._limits = limits
        self._lock = threading.Lock()
        self.problem: str | None = None
        self._data: dict | None = None
        self._load()

    # -- persistence --
    def _load(self) -> None:
        if self.path is None:
            self.problem = "No data volume configured; orders can't be saved."
            return
        try:
            if not self.path.exists():
                self._data = {"version": 1, "next_id": 1, "orders": []}
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.problem = "The orders file can't be read. Check it on the volume."
            return
        ok = (isinstance(data, dict) and data.get("version") == 1 and isinstance(data.get("next_id"), int)
              and isinstance(data.get("orders"), list)
              and all(isinstance(o, dict) and isinstance(o.get("id"), int) and o.get("status") in STATUSES
                      for o in data["orders"]))
        if not ok:
            self.problem = "The orders file has an unexpected shape. Check it on the volume."
            return
        self._data = data

    def _write(self, data: dict) -> None:
        assert self.path is not None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".orders-", suffix=".tmp")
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

    def _commit(self, data: dict) -> None:
        try:
            self._write(data)
        except OSError:
            raise OrderError("write_failed", "Couldn't save the order.", 503)
        self._data = data

    def _ready(self) -> None:
        if self._data is None:
            raise OrderError("unavailable", self.problem or "Orders are unavailable.", 503)

    # -- helpers --
    def _now(self) -> str:
        return _dt.datetime.fromtimestamp(self._clock(), _dt.timezone.utc).replace(microsecond=0).isoformat()

    def _month(self) -> str:
        return self._now()[:7]

    @staticmethod
    def _amount(o: dict) -> float:
        return o["final_total"] if isinstance(o.get("final_total"), (int, float)) else o["total"]

    def _month_spend(self, orders: list) -> float:
        m = self._month()
        return round(sum(self._amount(o) for o in orders
                         if o["status"] in ("approved", "ordered", "received")
                         and str(o.get("approved_at") or "")[:7] == m), 2)

    # -- API --
    def summary(self) -> dict:
        with self._lock:
            self._ready()
            orders = self._data["orders"]
            return {"orders": list(reversed(orders))[:200],
                    "limits": self._limits(),
                    "month": {"month": self._month(), "spent": self._month_spend(orders)}}

    def create(self, body: dict) -> dict:
        retailer = body.get("retailer")
        if retailer not in RETAILER_IDS:
            raise OrderError("bad_retailer", "Unknown store.")
        item = _text(body.get("item"), "item", MAX_TEXT, True)
        price = _money(body.get("price"), "price")
        qty = body.get("quantity")
        if isinstance(qty, bool) or not isinstance(qty, int) or not (1 <= qty <= MAX_QTY):
            raise OrderError("bad_quantity", f"Quantity must be a whole number from 1 to {MAX_QTY}.")
        who = _text(body.get("requested_by"), "requested_by", 60, True)
        note = _text(body.get("note"), "note", MAX_NOTE, False)
        with self._lock:
            self._ready()
            if len(self._data["orders"]) >= MAX_ORDERS:
                raise OrderError("full", "The order list is full.", 507)
            now = self._now()
            order = {"id": self._data["next_id"], "item": item, "retailer": retailer, "price": price,
                     "quantity": qty, "total": round(price * qty, 2), "requested_by": who, "note": note,
                     "status": "requested", "created_at": now,
                     "approved_by": None, "approved_at": None, "ordered_at": None,
                     "final_total": None, "received_at": None,
                     "history": [{"at": now, "status": "requested", "by": who}]}
            new = {"version": 1, "next_id": order["id"] + 1, "orders": self._data["orders"] + [order]}
            self._commit(new)
        return order

    def update(self, body: dict) -> dict:
        action = body.get("action")
        if action not in ACTIONS:
            raise OrderError("bad_action", "Unknown action.")
        oid = body.get("id")
        if isinstance(oid, bool) or not isinstance(oid, int):
            raise OrderError("bad_id", "Unknown order.")
        by = _text(body.get("by"), "by", 60, True)
        final_total = None
        if action == "ordered" and body.get("final_total") is not None:
            final_total = _money(body.get("final_total"), "final_total")
        with self._lock:
            self._ready()
            orders = [dict(o) for o in self._data["orders"]]
            o = next((x for x in orders if x["id"] == oid), None)
            if o is None:
                raise OrderError("not_found", "Unknown order.", 404)
            starts, to = ACTIONS[action]
            if o["status"] not in starts:
                raise OrderError("bad_state", f"This order is {o['status']}; it can't be marked {to}.", 409)
            now = self._now()
            if action == "approve":
                lim = self._limits()
                if lim.get("per_order") is not None and o["total"] > lim["per_order"]:
                    raise OrderError("over_order_limit",
                                     f"${o['total']:.2f} is above the per-order limit of ${lim['per_order']:.2f}.", 409)
                if lim.get("monthly") is not None:
                    after = self._month_spend(orders) + o["total"]
                    if after > lim["monthly"]:
                        raise OrderError("over_monthly_limit",
                                         f"Approving would bring this month to ${after:.2f}, above the "
                                         f"monthly limit of ${lim['monthly']:.2f}.", 409)
                o["approved_by"], o["approved_at"] = by, now
            elif action == "ordered":
                o["ordered_at"] = now
                o["final_total"] = final_total
            elif action == "received":
                o["received_at"] = now
            o["status"] = to
            o["history"] = list(o.get("history") or []) + [{"at": now, "status": to, "by": by}]
            self._commit({"version": 1, "next_id": self._data["next_id"], "orders": orders})
        return o
