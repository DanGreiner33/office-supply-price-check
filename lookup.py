"""Live price lookup through Serper Google Shopping, with hard spend limits.

Design rules (from the project handoff):
- One general search, then bounded retailer-specific fallbacks for missing
  stores in the order Quill, Target, Walmart. At most MAX_CALLS_PER_LOOKUP.
- Credits are metered in a ledger on disk. If the ledger cannot be read or
  written, lookups pause (fail closed). No automatic top-ups.
- Costco and Sam's Club are never filled from provider results, whatever the
  provider claims about membership.
- Never invent quantity, ounces, product match, shipping or links. Unknown
  stays unknown (None). Google listing URLs are kept as provenance, not as
  retailer links.
- The API key is only read from the environment and never returned or logged.
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict, deque
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

import provider_config as cfg

log = logging.getLogger("price_lookup")

# A transport takes (url, headers, json_body, timeout) and returns
# (http_status, parsed_json_or_None). It may raise on network errors.
Transport = Callable[[str, dict, dict, float], tuple]


class LookupRefused(Exception):
    """A lookup refused before any search was made."""

    def __init__(self, code: str, message: str, http_status: int = 503):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


# --------------------------------------------------------------------------
# Transport
# --------------------------------------------------------------------------

def urllib_transport(url: str, headers: dict, body: dict, timeout: float) -> tuple:
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https URL)
            raw = resp.read(2_000_000)
            status = resp.status
    except urllib.error.HTTPError as e:
        return e.code, None
    try:
        return status, json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return status, None


# --------------------------------------------------------------------------
# Credit ledger
# --------------------------------------------------------------------------

class CreditLedger:
    """Counts credits and searches spent, on disk, so limits survive restarts.

    File shape (version 2):
      {"version": 2, "credits_used": int, "days": {"YYYY-MM-DD": searches},
       "paused_reason": str | null}
    Version 1 files counted searches as one credit each; they are upgraded by
    multiplying by CREDITS_PER_SEARCH (the real cost).

    A missing file is created fresh. A file that exists but cannot be parsed,
    or any write failure, pauses lookups. A pause is written to the file, so
    it survives restarts and redeploys until a person clears paused_reason.
    """

    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time):
        self.path = Path(path) if path else None
        self._clock = clock
        self._lock = threading.Lock()
        self.paused_reason: str | None = None
        self._data = None
        self._load()

    # -- persistence --
    @staticmethod
    def empty() -> dict:
        return {"version": 2, "credits_used": 0, "days": {}, "paused_reason": None}

    def _load(self) -> None:
        if self.path is None:
            self.paused_reason = "No data volume configured; credit use cannot be recorded."
            return
        try:
            if not self.path.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._data = self.empty()
                self._write(self._data)
                return
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if self._valid_v1(data):
                data = {"version": 2,
                        "credits_used": data["trial_used"] * cfg.CREDITS_PER_SEARCH,
                        "days": data["days"], "paused_reason": None}
                self._write(data)
            if not self._valid(data):
                raise ValueError("ledger has an unexpected shape")
            self._data = data
            self.paused_reason = data["paused_reason"]
        except Exception as e:  # noqa: BLE001 - any failure must fail closed
            self._data = None
            self.paused_reason = f"Credit ledger unreadable ({type(e).__name__}); lookups paused."

    @staticmethod
    def _days_ok(days) -> bool:
        return isinstance(days, dict) and all(
            isinstance(k, str) and isinstance(v, int) and v >= 0 for k, v in days.items())

    @classmethod
    def _valid_v1(cls, d) -> bool:
        return (isinstance(d, dict) and d.get("version") == 1
                and isinstance(d.get("trial_used"), int) and d["trial_used"] >= 0
                and cls._days_ok(d.get("days")))

    @classmethod
    def _valid(cls, d) -> bool:
        return (isinstance(d, dict) and d.get("version") == 2
                and isinstance(d.get("credits_used"), int) and d["credits_used"] >= 0
                and cls._days_ok(d.get("days"))
                and (d.get("paused_reason") is None or isinstance(d.get("paused_reason"), str)))

    def _write(self, data: dict) -> None:
        assert self.path is not None
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".ledger-", suffix=".tmp")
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

    # -- accounting --
    def today(self) -> str:
        return _dt.datetime.fromtimestamp(self._clock(), _dt.timezone.utc).date().isoformat()

    def snapshot(self) -> dict:
        with self._lock:
            if self._data is None:
                return {"paused": True, "reason": self.paused_reason,
                        "credits_used": None, "today_searches": None}
            used = self._data["credits_used"]
            return {
                "paused": self.paused_reason is not None,
                "reason": self.paused_reason,
                "credits_used": used,
                "credits_per_search": cfg.CREDITS_PER_SEARCH,
                "trial_limit": cfg.TRIAL_LIMIT,
                "reserve": cfg.REQUEST_RESERVE,
                "credits_left_to_spend": max(0, cfg.TRIAL_LIMIT - cfg.REQUEST_RESERVE - used),
                "today_searches": self._data["days"].get(self.today(), 0),
                "day_limit": cfg.DAY_LIMIT,
            }

    def check_can_spend(self) -> str | None:
        """Return None if one more search is allowed, else a reason code."""
        with self._lock:
            if self._data is None or self.paused_reason:
                return "metering_paused"
            if self._data["credits_used"] + cfg.CREDITS_PER_SEARCH > cfg.TRIAL_LIMIT - cfg.REQUEST_RESERVE:
                return "trial_exhausted"
            if self._data["days"].get(self.today(), 0) + 1 > cfg.DAY_LIMIT:
                return "day_limit"
            return None

    def _commit(self, new: dict) -> bool:
        try:
            self._write(new)
        except Exception as e:  # noqa: BLE001
            self.paused_reason = f"Credit ledger write failed ({type(e).__name__}); lookups paused."
            return False
        self._data = new
        return True

    def record_spend(self) -> bool:
        """Record one search at its expected cost. Called BEFORE the request
        goes out, so a crash or timeout never leaves spent credits
        unrecorded. Returns False (and pauses) if the write fails."""
        with self._lock:
            if self._data is None or self.paused_reason:
                return False
            new = json.loads(json.dumps(self._data))
            new["credits_used"] += cfg.CREDITS_PER_SEARCH
            day = self.today()
            new["days"][day] = new["days"].get(day, 0) + 1
            for k in sorted(new["days"])[:-60]:   # keep the file small: last 60 days
                del new["days"][k]
            return self._commit(new)

    def record_extra(self, credits: int) -> None:
        """Add credits the provider charged beyond the expected cost."""
        with self._lock:
            if self._data is None or credits <= 0:
                return
            new = json.loads(json.dumps(self._data))
            new["credits_used"] += credits
            self._commit(new)

    def pause(self, reason: str) -> None:
        """Pause lookups and write the reason to the ledger so it survives restarts."""
        with self._lock:
            self.paused_reason = reason
            if self._data is None:
                return
            new = json.loads(json.dumps(self._data))
            new["paused_reason"] = reason
            try:
                self._write(new)
                self._data = new
            except Exception:  # noqa: BLE001 - still paused in memory
                pass


# --------------------------------------------------------------------------
# Rate limiter and cache
# --------------------------------------------------------------------------

class RateLimiter:
    def __init__(self, per_minute: int, clock: Callable[[], float] = time.monotonic):
        self.per_minute = per_minute
        self._clock = clock
        self._hits: deque[float] = deque()
        self._lock = threading.Lock()

    def try_acquire(self) -> bool:
        with self._lock:
            now = self._clock()
            while self._hits and now - self._hits[0] >= 60:
                self._hits.popleft()
            if len(self._hits) >= self.per_minute:
                return False
            self._hits.append(now)
            return True


class TTLCache:
    def __init__(self, ttl: float, max_entries: int, clock: Callable[[], float] = time.monotonic):
        self.ttl, self.max_entries, self._clock = ttl, max_entries, clock
        self._d: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            item = self._d.get(key)
            if not item:
                return None
            ts, val = item
            if self._clock() - ts > self.ttl:
                del self._d[key]
                return None
            self._d.move_to_end(key)
            return json.loads(json.dumps(val))

    def put(self, key: str, val: dict) -> None:
        with self._lock:
            self._d[key] = (self._clock(), json.loads(json.dumps(val)))
            self._d.move_to_end(key)
            while len(self._d) > self.max_entries:
                self._d.popitem(last=False)


# --------------------------------------------------------------------------
# Parsing provider results
# --------------------------------------------------------------------------

_PRICE_RE = re.compile(r"\$\s*(\d{1,6}(?:,\d{3})*(?:\.\d{1,2})?)")


def parse_price(text) -> float | None:
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return round(float(text), 2) if text > 0 else None
    if not isinstance(text, str):
        return None
    m = _PRICE_RE.search(text)
    if not m:
        return None
    v = float(m.group(1).replace(",", ""))
    return round(v, 2) if v > 0 else None


def parse_shipping(text) -> tuple[float | None, str | None]:
    """Only explicit statements count. Returns (amount_or_None, raw_text)."""
    if not isinstance(text, str) or not text.strip():
        return None, None
    raw = text.strip()[:120]
    low = raw.lower()
    # Free only when the text says nothing else: any amount, "+", threshold or
    # condition ("on $35+", "over $25", "with membership") means not known.
    # "Free delivery by Fri" / "by Dec 18" is a date, not a condition.
    _when = r"(?: by (?:mon|tue|wed|thu|fri|sat|sun)[a-z]*(?:,? [a-z]{3,9} \d{1,2})?| by [a-z]{3,9} \d{1,2})?"
    if re.fullmatch(rf"free (delivery|shipping){_when}\.?", low):
        return 0.0, raw
    m = re.fullmatch(r"\$\s*(\d{1,4}(?:\.\d{1,2})?)\s*(delivery|shipping)\.?", low)
    if m:
        return round(float(m.group(1)), 2), raw
    return None, raw


def _host(url) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname:
        return None
    return parts.hostname.lower()


def host_matches(host: str | None, domains) -> bool:
    return bool(host) and any(host == d or host.endswith("." + d) for d in domains)


def classify_source(source) -> str | None:
    if not isinstance(source, str):
        return None
    s = source.strip().lower()
    s = re.sub(r"\s*-\s*.*$", "", s)  # "Walmart - Seller" -> "walmart"
    for r in cfg.RETAILERS:
        if s in r.source_names:
            return r.id
    return None


def offer_from_item(item: dict, retailer_id: str, search_label: str) -> dict:
    r = cfg.RETAILERS_BY_ID[retailer_id]
    link = item.get("link") if isinstance(item.get("link"), str) else None
    host = _host(link)
    retailer_link = link if host_matches(host, r.domains) else None
    google_link = link if (link and not retailer_link and host and
                           (host == "google.com" or host.endswith(".google.com"))) else None
    ship_amt, ship_raw = parse_shipping(item.get("delivery"))
    return {
        "retailer": retailer_id,
        "title": str(item.get("title") or "")[:200] or None,
        "price": parse_price(item.get("price")),
        "price_text": str(item.get("price"))[:40] if item.get("price") is not None else None,
        "shipping": ship_amt,
        "shipping_text": ship_raw,
        "quantity": None,          # never inferred
        "ounces": None,            # never inferred
        "retailer_link": retailer_link,
        "google_listing_link": google_link,
        "link_status": "unchecked",
        "match": "unverified",     # a person must confirm the variant
        "source": "serper_google_shopping",
        "search": search_label,
        "provider_source_label": str(item.get("source") or "")[:60] or None,
        "manual_search_url": r.manual_search_url(search_label),
    }


FILLER_WORDS = frozenset({
    "the", "and", "for", "with", "pack", "packs", "count", "pcs", "piece", "pieces",
    "box", "boxes", "case", "cases", "bulk", "each", "per", "set", "lot", "brand",
})


# Words that mean the same thing in an office-supply listing. Each word maps
# to one shared form, after a plural "s" is removed. Keep groups narrow: a
# wrong synonym lets the wrong product through.
_SYNONYM_GROUPS = (
    ("pen", ("pen", "ballpoint", "rollerball")),
    ("trash", ("trash", "garbage", "waste", "refuse")),
    ("bag", ("bag", "liner")),
    ("sticky", ("sticky", "post")),          # "Post-it notes"
    ("clip", ("clip", "paperclip")),
    ("disinfect", ("disinfect", "disinfecting", "disinfectant", "sanitizing", "sanitizer")),
    ("tissue", ("tissue", "kleenex")),
)
SYNONYMS = {w: canon for canon, words in _SYNONYM_GROUPS for w in words}
# Only when "paper" is in the same text, so "printer ink" never matches copy paper.
PAPER_SYNONYMS = {w: "copy" for w in
                  ("copy", "printer", "printing", "multipurpose", "multiuse", "laser", "inkjet")}


def _words(text: str) -> set[str]:
    raw = []
    for w in re.findall(r"[a-z]+", text.lower()):
        if len(w) >= 3 and w not in FILLER_WORDS:
            raw.append(w[:-1] if w.endswith("s") and len(w) > 3 else w)
    paper = "paper" in raw
    return {(PAPER_SYNONYMS.get(w, w) if paper else w) for w in (SYNONYMS.get(w, w) for w in raw)}


# --- Paper size -----------------------------------------------------------

_X = r"\s*(?:x|×|by)\s*"
_SIZE_PATTERNS = {
    "letter": (rf"\b8\.5\s*(?:in(?:ch)?|\"|”)?{_X}11\b", r"\bletter\b"),
    "legal": (rf"\b8\.5\s*(?:in(?:ch)?|\"|”)?{_X}14\b", r"\blegal\b"),
    "tabloid": (rf"\b11\s*(?:in(?:ch)?|\"|”)?{_X}17\b", r"\btabloid\b", r"\bledger\b"),
    "a4": (r"\ba4\b",),
}
SIZE_LABELS = {"letter": "letter (8.5 × 11)", "legal": "legal (8.5 × 14)",
               "tabloid": "tabloid (11 × 17)", "a4": "A4"}


def paper_sizes(text) -> set[str]:
    """Paper sizes a text names explicitly. Empty when none is stated."""
    if not isinstance(text, str):
        return set()
    low = text.lower()
    return {size for size, pats in _SIZE_PATTERNS.items() if any(re.search(p, low) for p in pats)}


# --- Quantities ------------------------------------------------------------

_UNIT_WORDS = {
    "ream": "ream", "reams": "ream", "rm": "ream", "rms": "ream",
    "sheet": "sheet", "sheets": "sheet",
    "pack": "pack", "packs": "pack", "pk": "pack",
    "count": "count", "ct": "count", "pcs": "count", "pc": "count",
    "piece": "count", "pieces": "count",
    "roll": "roll", "rolls": "roll", "box": "box", "boxes": "box",
    "bag": "bag", "bags": "bag", "pen": "pen", "pens": "pen",
    "case": "case", "cases": "case",
}
_UNIT_RE = "|".join(sorted(_UNIT_WORDS, key=len, reverse=True))
# "10 reams", "10-ream", "12ct"; but not "500/ream" (sheets per ream)
# "10 reams", "10-ream", "12ct", "10 Reams/Carton"; "500 Sheets/Ream" is per ream, skipped below
_QTY_RE = re.compile(rf"(?<![\d./])(\d{{1,5}})\s*-?\s*({_UNIT_RE})\b(?:\s*/\s*([a-z]+))?")
# What follows "/" when the number is the whole package ("10 Reams/Carton")
_CONTAINERS = {"carton", "ctn", "case", "cs", "box", "bx", "pack", "pk", "pkg", "package"}
_PACK_OF_RE = re.compile(r"\b(?:pack|box|case|set) of (\d{1,5})\b")


def quantities(text) -> dict[str, int]:
    """Explicit "number + unit" statements, first one per unit."""
    out: dict[str, int] = {}
    if not isinstance(text, str):
        return out
    low = text.lower()
    for m in _QTY_RE.finditer(low):
        if low[max(0, m.start() - 1):m.start()] == "/":
            continue
        if m.group(3) and m.group(3) not in _CONTAINERS:
            continue          # "500 sheets/ream": per ream, not per package
        unit = _UNIT_WORDS[m.group(2)]
        n = int(m.group(1))
        if n > 0:
            out.setdefault(unit, n)
    m = _PACK_OF_RE.search(low)
    if m and int(m.group(1)) > 0:
        out.setdefault("pack", int(m.group(1)))
    return out


# Which stated quantity to offer as the row's Count, most useful first.
_COUNT_UNIT_ORDER = ("ream", "count", "pack", "pen", "roll", "bag", "box", "sheet", "case")


def count_hint(query: str, title) -> dict | None:
    """A count stated in the title, for the person to accept or ignore.
    Prefers the unit the search used ("10 ream" -> reams)."""
    have = quantities(title)
    if not have:
        return None
    for unit in list(quantities(query)) + list(_COUNT_UNIT_ORDER):
        if unit in have:
            return {"value": have[unit], "unit": unit}
    return None


# --- Scoring ---------------------------------------------------------------

def assess(query: str, title) -> dict:
    """How well a result title fits the search.

    Hard rules (keep False): fewer than half of the search words, or a paper
    size that contradicts one the search names. Otherwise a score ranks the
    store's candidates; the best one is shown."""
    if not isinstance(title, str) or not title.strip():
        return {"keep": False, "why": "no title", "score": 0.0, "notes": []}
    want = _words(query)
    have = _words(title)
    frac = (len(want & have) / len(want)) if want else 1.0
    if want and 2 * len(want & have) < len(want):
        return {"keep": False, "why": "didn't match your search", "score": frac, "notes": []}

    notes: list[str] = []
    score = frac
    q_sizes, t_sizes = paper_sizes(query), paper_sizes(title)
    if t_sizes:
        notes.append("size: " + " / ".join(SIZE_LABELS[s] for s in sorted(t_sizes)))
    if q_sizes and t_sizes and not (q_sizes & t_sizes):
        return {"keep": False, "why": "different paper size", "score": score, "notes": notes}
    if q_sizes and t_sizes & q_sizes:
        score += 0.5
    elif not q_sizes and "paper" in _words(query) and t_sizes and "letter" not in t_sizes:
        score -= 0.5          # no size asked for: prefer standard letter paper

    q_qty, t_qty = quantities(query), quantities(title)
    for unit, n in q_qty.items():
        if unit in t_qty:
            score += 0.3 if t_qty[unit] == n else -0.3
    return {"keep": True, "why": None, "score": score, "notes": notes}


def title_matches(query: str, title) -> bool:
    """True if the title passes the hard rules in assess()."""
    return assess(query, title)["keep"]


def pick_offers(items, query: str, search_label: str, wanted: set[str],
                skipped: dict[str, list] | None = None) -> dict[str, dict]:
    """The best-fitting usable result per wanted retailer.

    Every result for a store is scored with assess(); the highest score wins,
    and Google's order breaks ties. Results that map to Costco or Sam's Club
    are dropped here, whatever they claim (e.g. membership_verified: true).
    Rejected titles are listed in `skipped` by store, with the reason.
    """
    best: dict[str, tuple[float, int, dict]] = {}
    if not isinstance(items, list):
        return {}
    for pos, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        rid = classify_source(item.get("source"))
        if rid is None:
            # fall back on the link host if the label is unrecognised
            host = _host(item.get("link"))
            rid = next((r.id for r in cfg.RETAILERS if host_matches(host, r.domains)), None)
        if rid is None or rid in cfg.MEMBERSHIP_RETAILER_IDS or rid not in wanted:
            continue
        offer = offer_from_item(item, rid, search_label)
        if offer["price"] is None:
            continue
        verdict = assess(query, offer["title"])
        if not verdict["keep"]:
            if skipped is not None and offer["title"]:
                lst = skipped.setdefault(rid, [])
                entry = f"{offer['title']} ({verdict['why']})"
                if entry not in lst and len(lst) < 3:
                    lst.append(entry)
            continue
        offer["match_notes"] = verdict["notes"]
        offer["count_hint"] = count_hint(query, offer["title"])
        if rid not in best or verdict["score"] > best[rid][0]:
            best[rid] = (verdict["score"], pos, offer)
    return {rid: v[2] for rid, v in best.items()}


# --------------------------------------------------------------------------
# The lookup service
# --------------------------------------------------------------------------

def normalize_query(q) -> str:
    if not isinstance(q, str):
        raise LookupRefused("bad_query", "Type an item to look up.", 400)
    q = re.sub(r"\s+", " ", q).strip()
    if not q:
        raise LookupRefused("bad_query", "Type an item to look up.", 400)
    if len(q) > 120:
        raise LookupRefused("bad_query", "Keep the item under 120 characters.", 400)
    return q


class PriceLookup:
    def __init__(self, *, ledger: CreditLedger, transport: Transport = urllib_transport,
                 enabled: Callable[[], bool] = cfg.lookup_enabled,
                 key: Callable[[], str | None] = cfg.api_key,
                 rate: RateLimiter | None = None, cache: TTLCache | None = None):
        self.ledger = ledger
        self.transport = transport
        self._enabled = enabled
        self._key = key
        self.rate = rate or RateLimiter(cfg.RATE_LIMIT_PER_MINUTE)
        self.cache = cache or TTLCache(cfg.CACHE_TTL_SECONDS, cfg.CACHE_MAX_ENTRIES)
        self._gate = threading.Lock()

    def status(self) -> dict:
        enabled = self._enabled()
        has_key = self._key() is not None
        ledger = self.ledger.snapshot()
        available = enabled and has_key and not ledger["paused"]
        if not enabled:
            why = "Live lookup is turned off. Enter prices by hand."
        elif not has_key:
            why = "Live lookup has no provider key configured. Enter prices by hand."
        elif ledger["paused"]:
            why = ledger["reason"]
        else:
            why = None
        return {"lookup_available": available, "reason": why, "credits": ledger,
                "retailers": [{"id": r.id, "name": r.name, "lookup": r.lookup,
                               "membership": r.membership, "note": r.note}
                              for r in cfg.RETAILERS],
                "max_calls_per_lookup": cfg.MAX_CALLS_PER_LOOKUP}

    def lookup(self, raw_query) -> dict:
        q = normalize_query(raw_query)
        manual = {r.id: r.manual_search_url(q) for r in cfg.RETAILERS}

        if not self._enabled():
            raise LookupRefused("disabled", "Live lookup is turned off. Enter prices by hand.", 503)
        key = self._key()
        if not key:
            raise LookupRefused("no_key", "Live lookup has no provider key configured.", 503)

        cache_key = q.lower()
        cached = self.cache.get(cache_key)
        if cached is not None:
            cached["cached"] = True
            cached["calls_made"] = 0
            return cached

        if not self._gate.acquire(blocking=False):
            raise LookupRefused("busy", "Another lookup is running. Try again in a moment.", 429)
        try:
            return self._run(q, key, manual, cache_key)
        finally:
            self._gate.release()

    def _search(self, key: str, query: str) -> tuple[str, list | None]:
        """One metered search. Returns (outcome, items)."""
        reason = self.ledger.check_can_spend()
        if reason:
            return reason, None
        if not self.rate.try_acquire():
            return "rate_limited", None
        if not self.ledger.record_spend():
            return "metering_paused", None
        headers = {"X-API-KEY": key, "Content-Type": "application/json"}
        body = {"q": query, "gl": cfg.SERPER_GL, "hl": cfg.SERPER_HL}
        try:
            status, data = self.transport(cfg.SERPER_URL, headers, body, cfg.REQUEST_TIMEOUT_SECONDS)
        except Exception as e:  # noqa: BLE001
            log.warning("provider request failed: %s", type(e).__name__)
            return "provider_error", None
        if status in (401, 403):
            self.ledger.pause("Provider rejected the key; lookups paused until a person checks it.")
            return "provider_auth", None
        if status == 429 or status == 402:
            self.ledger.pause("Provider reports no credits or rate limit; lookups paused.")
            return "provider_quota", None
        if status != 200 or not isinstance(data, dict):
            log.warning("provider returned status %s", status)
            return "provider_error", None
        credits = data.get("credits")
        if credits is not None and not isinstance(credits, (int, float)):
            self.ledger.pause("Provider credit report unreadable; lookups paused.")
            return "metering_paused", None
        if isinstance(credits, (int, float)) and credits > cfg.CREDITS_PER_SEARCH:
            # Charged more than expected: count the difference, then stop so a
            # person can check the price before more credits go.
            extra = int(-(-(credits - cfg.CREDITS_PER_SEARCH) // 1))  # round up
            self.ledger.record_extra(extra)
            self.ledger.pause(f"Provider charged {credits} credits for one search "
                              f"(expected {cfg.CREDITS_PER_SEARCH}); lookups paused.")
        return "ok", data.get("shopping")

    def _run(self, q: str, key: str, manual: dict, cache_key: str) -> dict:
        offers: dict[str, dict] = {}
        searches: list[dict] = []
        skipped: dict[str, list] = {}
        stopped: str | None = None
        wanted = set(cfg.LOOKUP_RETAILER_IDS)

        plan = [(q, None)] + [(f"{q} {cfg.RETAILERS_BY_ID[rid].name}", rid) for rid in cfg.FALLBACK_ORDER]
        for search_query, target in plan:
            if len(searches) >= cfg.MAX_CALLS_PER_LOOKUP:
                break
            missing = wanted - set(offers)
            if not missing:
                break
            if target is not None and target not in missing:
                continue
            outcome, items = self._search(key, search_query)
            searches.append({"query": search_query, "for": target or "all", "outcome": outcome})
            if outcome != "ok":
                if outcome in ("metering_paused", "trial_exhausted", "day_limit", "rate_limited",
                               "provider_auth", "provider_quota"):
                    stopped = outcome
                    break
                continue
            want_now = {target} if target else missing
            for rid, offer in pick_offers(items, q, q, want_now & missing, skipped).items():
                offers[rid] = offer

        rows = {}
        for r in cfg.RETAILERS:
            if r.membership:
                rows[r.id] = {"retailer": r.id, "status": "manual_only",
                              "note": "Membership retailer. Enter the member price yourself.",
                              "manual_search_url": manual[r.id]}
            elif r.id in offers:
                rows[r.id] = {"status": "found", **offers[r.id]}
            else:
                rows[r.id] = {"retailer": r.id, "status": "not_found",
                              "manual_search_url": manual[r.id],
                              "skipped_titles": skipped.get(r.id, [])}

        result = {"query": q, "rows": rows, "searches": searches,
                  "calls_made": sum(1 for s in searches if s["outcome"] not in
                                    ("metering_paused", "trial_exhausted", "day_limit", "rate_limited")),
                  "stopped": stopped, "cached": False,
                  "credits": self.ledger.snapshot()}
        if not stopped and any(s["outcome"] == "ok" for s in searches):
            self.cache.put(cache_key, result)
        return result
