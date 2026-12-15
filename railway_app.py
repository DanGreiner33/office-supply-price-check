"""Builds the hosted (Railway) app: same server, with a shared login,
an exact-origin check on writes, and HSTS.

Required variables (names only; values live in Railway, never in git):
  PRICE_CHECK_USERNAME   shared username
  PRICE_CHECK_PASSWORD   shared password, at least 12 characters
  PRICE_CHECK_ORIGIN     the public https origin, e.g. https://name.up.railway.app
Optional:
  PRICE_LOOKUP_ENABLED   "1" turns live lookup on (default off)
  SERPER_API_KEY         provider key (Railway secret only)
Injected by Railway: PORT, RAILWAY_VOLUME_MOUNT_PATH
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

import lookup as lookup_mod
import member_prices as mp_mod
import orders as orders_mod
import provider_config as cfg
from server import App, BasicAuth

MIN_PASSWORD_LENGTH = 12


class ConfigError(Exception):
    pass


def _origin(value: str) -> str:
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/") \
            or parts.query or parts.fragment or parts.username or parts.password:
        raise ConfigError("PRICE_CHECK_ORIGIN must be a bare https origin like https://name.up.railway.app")
    port = f":{parts.port}" if parts.port else ""
    return f"https://{parts.hostname.lower()}{port}"


def load_settings(env=None) -> dict:
    env = os.environ if env is None else env
    user = env.get("PRICE_CHECK_USERNAME", "").strip()
    pw = env.get("PRICE_CHECK_PASSWORD", "")
    origin = env.get("PRICE_CHECK_ORIGIN", "")
    problems = []
    if not user:
        problems.append("PRICE_CHECK_USERNAME is not set")
    if len(pw) < MIN_PASSWORD_LENGTH:
        problems.append(f"PRICE_CHECK_PASSWORD must be at least {MIN_PASSWORD_LENGTH} characters")
    if not origin:
        problems.append("PRICE_CHECK_ORIGIN is not set")
    if problems:
        # Names only; never echo values.
        raise ConfigError("; ".join(problems))
    return {"username": user, "password": pw, "origin": _origin(origin)}


def build_app(env=None, *, transport=lookup_mod.urllib_transport) -> App:
    s = load_settings(env)
    ledger = lookup_mod.CreditLedger(cfg.ledger_path())
    lk = lookup_mod.PriceLookup(ledger=ledger, transport=transport)
    return App(lookup=lk, auth=BasicAuth(s["username"], s["password"]),
               allowed_origin=s["origin"], hsts=True,
               member_prices=mp_mod.MemberPriceStore(mp_mod.default_path()),
               orders=orders_mod.OrderStore(orders_mod.default_path()))
