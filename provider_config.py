"""Fixed settings for the price lookup provider (Serper Google Shopping).

Everything that limits spend lives here so it can be reviewed in one place.
Nothing in this file reads or stores the API key itself; see ``api_key()``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus

# --- Provider -------------------------------------------------------------

SERPER_URL = "https://google.serper.dev/shopping"
SERPER_GL = "us"
SERPER_HL = "en"
REQUEST_TIMEOUT_SECONDS = 12

# --- Spend limits (local safety limits, not Serper's) ---------------------

MAX_CALLS_PER_LOOKUP = 4      # one general search + up to three fallbacks
DAY_LIMIT = 80                # searches per UTC day (each costs CREDITS_PER_SEARCH)
TRIAL_LIMIT = 200             # non-renewing trial credits (not searches)
REQUEST_RESERVE = 10          # credits never spent, kept as a safety margin
CREDITS_PER_SEARCH = 2        # Serper charges 2 credits per Shopping search (seen 15 Dec 2026)
CACHE_TTL_SECONDS = 15 * 60   # 15 minutes
CACHE_MAX_ENTRIES = 100
RATE_LIMIT_PER_MINUTE = 6     # searches per minute, per process

LEDGER_SUBDIR = "office-price-check"
LEDGER_FILENAME = "serper-credit-usage.json"

# --- Retailers ------------------------------------------------------------


@dataclass(frozen=True)
class Retailer:
    id: str
    name: str
    domains: tuple[str, ...]          # retailer-owned hosts (and their subdomains)
    source_names: tuple[str, ...]     # lower-case "source" labels Google Shopping uses
    search_url: str                   # manual search URL template; {q} is url-encoded
    lookup: bool                      # may be filled by the provider
    membership: bool                  # member pricing; manual entry only
    note: str

    def manual_search_url(self, query: str) -> str:
        return self.search_url.format(q=quote_plus(query.strip()))


RETAILERS: tuple[Retailer, ...] = (
    Retailer("walmart", "Walmart", ("walmart.com",), ("walmart", "walmart.com"),
             "https://www.walmart.com/search?q={q}", True, False,
             "Shipping varies; check at checkout"),
    Retailer("target", "Target", ("target.com",), ("target", "target.com"),
             "https://www.target.com/s?searchTerm={q}", True, False,
             "Shipping varies; check at checkout"),
    Retailer("quill", "Quill", ("quill.com",), ("quill", "quill.com"),
             "https://www.quill.com/search?keywords={q}", True, False,
             "Shipping varies; check at checkout"),
    Retailer("costco", "Costco", ("costco.com",), ("costco", "costco.com"),
             "https://www.costco.com/CatalogSearch?keyword={q}", False, True,
             "Member price: enter manually"),
    Retailer("sams", "Sam's Club", ("samsclub.com",), ("sam's club", "sams club", "samsclub.com"),
             "https://www.samsclub.com/s/{q}", False, True,
             "Member price: enter manually"),
)

RETAILERS_BY_ID = {r.id: r for r in RETAILERS}

# Order of retailer-specific fallback searches for stores the general search missed.
FALLBACK_ORDER: tuple[str, ...] = ("quill", "target", "walmart")

LOOKUP_RETAILER_IDS = tuple(r.id for r in RETAILERS if r.lookup)
MEMBERSHIP_RETAILER_IDS = tuple(r.id for r in RETAILERS if r.membership)


# --- Environment ----------------------------------------------------------

def lookup_enabled() -> bool:
    """Live lookup runs only when PRICE_LOOKUP_ENABLED is exactly "1"."""
    return os.environ.get("PRICE_LOOKUP_ENABLED", "0").strip() == "1"


def api_key() -> str | None:
    """Read the Serper key from the process environment only. Never log it."""
    key = os.environ.get("SERPER_API_KEY", "").strip()
    return key or None


def data_dir() -> Path | None:
    """Where the credit ledger lives.

    Railway injects RAILWAY_VOLUME_MOUNT_PATH when a volume is attached.
    OSC_DATA_DIR is for local runs and tests. With neither, there is no
    durable place to meter credits, so lookups stay paused.
    """
    base = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or os.environ.get("OSC_DATA_DIR")
    if not base:
        return None
    return Path(base) / LEDGER_SUBDIR


def ledger_path() -> Path | None:
    d = data_dir()
    return d / LEDGER_FILENAME if d else None
