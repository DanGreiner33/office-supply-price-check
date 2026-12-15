"""HTTP server for the price check tool. Python standard library only.

Routes
  GET  /                 new tool (public/index.html)
  GET  /legacy/          old manual-entry tool, unchanged (localStorage key osc-v2)
  GET  /<file>           other files under public/
  GET  /healthz          liveness check, never needs a login
  GET  /api/status       whether live lookup is available, and credit use
  POST /api/lookup       {"q": "..."} -> one row per retailer
  POST /api/check-link   {"url": "..."} -> does a retailer link load?
  GET  /api/member-prices?q=...   saved Costco / Sam's Club member prices for an item
  POST /api/member-prices {"q", "retailer", "price"}  save (or clear, price null) one
  GET  /api/orders        order requests, spending limits and this month's spend
  POST /api/orders        request an order
  POST /api/orders/update {"id", "action", "by"}  approve / ordered / received / cancel

Run locally (no login, lookup off unless PRICE_LOOKUP_ENABLED=1):
  python server.py            # http://127.0.0.1:8000
For Railway, railway_start.py runs this through railway_app.py instead.
"""

from __future__ import annotations

import base64
import hmac
import http.client
import json
import logging
import mimetypes
import os
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urljoin, urlsplit

import lookup as lookup_mod
import member_prices as mp_mod
import orders as orders_mod
import provider_config as cfg

log = logging.getLogger("price_server")

ROOT = Path(__file__).resolve().parent
PUBLIC_DIR = ROOT / "public"
MAX_BODY = 4096
STATIC_TYPES = {".html", ".css", ".js", ".svg", ".png", ".ico", ".txt", ".json"}

CSP_APP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
           "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
           "object-src 'none'")
# The legacy page is one file with inline script and style, kept byte-for-byte.
CSP_LEGACY = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
              "style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; "
              "frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'")


# --------------------------------------------------------------------------
# Link check (separate, user-triggered action)
# --------------------------------------------------------------------------

LinkFetcher = Callable[[str, str, float], tuple]  # (host, path, timeout) -> (status, location|None)


def https_head(host: str, path: str, timeout: float) -> tuple:
    conn = http.client.HTTPSConnection(host, 443, timeout=timeout)
    try:
        conn.request("GET", path or "/", headers={
            "User-Agent": "Mozilla/5.0 (price-check link test)",
            "Accept": "text/html", "Range": "bytes=0-0"})
        resp = conn.getresponse()
        resp.read(1024)
        return resp.status, resp.getheader("Location")
    finally:
        conn.close()


class LinkChecker:
    """Checks that a retailer link loads. It does not confirm the product,
    price or variant; the result is reported as such."""

    MAX_REDIRECTS = 3

    def __init__(self, fetch: LinkFetcher = https_head, per_minute: int = 10):
        self.fetch = fetch
        self.rate = lookup_mod.RateLimiter(per_minute)

    @staticmethod
    def retailer_for(url: str):
        host = lookup_mod._host(url)
        for r in cfg.RETAILERS:
            if lookup_mod.host_matches(host, r.domains):
                return r
        return None

    def check(self, url) -> dict:
        if not isinstance(url, str) or len(url) > 2000:
            return {"result": "rejected", "detail": "Not a link."}
        r = self.retailer_for(url)
        if r is None:
            return {"result": "rejected",
                    "detail": "Only https links on Walmart, Target, Costco, Sam's Club or Quill can be checked."}
        if not self.rate.try_acquire():
            return {"result": "rate_limited", "detail": "Too many link checks; wait a minute."}
        current = url
        for _ in range(self.MAX_REDIRECTS + 1):
            parts = urlsplit(current)
            path = parts.path or "/"
            if parts.query:
                path += "?" + parts.query
            try:
                status, location = self.fetch(parts.hostname, path, 8.0)
            except Exception as e:  # noqa: BLE001
                return {"result": "unknown", "detail": f"Could not reach the site ({type(e).__name__})."}
            if status in (301, 302, 303, 307, 308) and location:
                nxt = urljoin(current, location)
                if not lookup_mod.host_matches(lookup_mod._host(nxt), r.domains):
                    return {"result": "redirected_offsite", "http_status": status,
                            "detail": "The link redirects away from the retailer."}
                current = nxt
                continue
            if 200 <= status < 300 or status == 206:
                return {"result": "loads", "http_status": status, "final_url": current,
                        "detail": "Page loads. Product, price and variant are not confirmed."}
            if status in (404, 410):
                return {"result": "not_found", "http_status": status, "detail": "Page not found."}
            if status in (403, 429, 503):
                return {"result": "unknown", "http_status": status,
                        "detail": "The retailer blocked the automated check. Open the link to confirm."}
            return {"result": "unknown", "http_status": status, "detail": f"Unexpected status {status}."}
        return {"result": "unknown", "detail": "Too many redirects."}


# --------------------------------------------------------------------------
# App wiring
# --------------------------------------------------------------------------

@dataclass
class BasicAuth:
    username: str
    password: str

    def ok(self, header: str | None) -> bool:
        if not header or not header.startswith("Basic "):
            return False
        try:
            raw = base64.b64decode(header[6:].strip(), validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        user, sep, pw = raw.partition(":")
        if not sep:
            return False
        u_ok = hmac.compare_digest(user.encode(), self.username.encode())
        p_ok = hmac.compare_digest(pw.encode(), self.password.encode())
        return u_ok and p_ok


@dataclass
class App:
    lookup: lookup_mod.PriceLookup
    link_checker: LinkChecker = field(default_factory=LinkChecker)
    public_dir: Path = PUBLIC_DIR
    auth: BasicAuth | None = None
    allowed_origin: str | None = None   # e.g. https://example.up.railway.app
    hsts: bool = False
    member_prices: mp_mod.MemberPriceStore | None = None
    orders: orders_mod.OrderStore | None = None


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "PriceCheck"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        # -- logging: method, path and status only (no headers, no bodies) --
        def log_message(self, fmt, *args):  # noqa: N802
            log.info("%s %s", self.address_string(), fmt % args)

        def log_request(self, code="-", size="-"):
            path = self.path.split("?", 1)[0][:200]
            log.info("%s %s %s", self.command, path, code)

        # -- helpers --
        def _headers(self, status: int, ctype: str, length: int, csp: str = CSP_APP,
                     extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Security-Policy", csp)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cache-Control", "no-store")
            if app.hsts:
                self.send_header("Strict-Transport-Security", "max-age=31536000")
            if self.command == "POST":
                # A refused POST may leave its body unread; never reuse that connection.
                self.send_header("Connection", "close")
                self.close_connection = True
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        def _json(self, status: int, obj: dict, extra: dict | None = None):
            body = json.dumps(obj).encode("utf-8")
            self._headers(status, "application/json; charset=utf-8", len(body), extra=extra)
            if self.command != "HEAD":
                self.wfile.write(body)

        def _authorized(self) -> bool:
            if app.auth is None:
                return True
            if app.auth.ok(self.headers.get("Authorization")):
                return True
            body = b"Login required."
            self._headers(401, "text/plain; charset=utf-8", len(body),
                          extra={"WWW-Authenticate": 'Basic realm="Office Supply Price Check", charset="UTF-8"'})
            if self.command != "HEAD":
                self.wfile.write(body)
            return False

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin:
                return False
            if app.allowed_origin:
                return hmac.compare_digest(origin.rstrip("/"), app.allowed_origin.rstrip("/"))
            host = self.headers.get("Host", "")
            return origin in (f"http://{host}", f"https://{host}")

        # -- GET --
        def do_HEAD(self):  # noqa: N802
            self.do_GET()

        def do_GET(self):  # noqa: N802
            path = urlsplit(self.path).path
            if path == "/healthz":
                return self._json(200, {"ok": True})
            if not self._authorized():
                return
            if path == "/api/status":
                return self._json(200, app.lookup.status())
            if path == "/api/member-prices":
                q = parse_qs(urlsplit(self.path).query).get("q", [""])[0]
                return self._member(lambda store: store.get(q))
            if path == "/api/orders":
                return self._orders(lambda store: store.summary())
            if path == "/legacy":
                return self._redirect("/legacy/")
            if path.startswith("/api/"):
                return self._json(404, {"error": "not_found"})
            self._static(path)

        def _member(self, fn):
            if app.member_prices is None:
                return self._json(503, {"error": "unavailable", "message": "Member prices are unavailable."})
            try:
                return self._json(200, fn(app.member_prices))
            except mp_mod.MemberPriceError as e:
                return self._json(e.http_status, {"error": e.code, "message": e.message})

        def _orders(self, fn):
            if app.orders is None:
                return self._json(503, {"error": "unavailable", "message": "Orders are unavailable."})
            try:
                return self._json(200, fn(app.orders))
            except orders_mod.OrderError as e:
                return self._json(e.http_status, {"error": e.code, "message": e.message})

        def _redirect(self, to: str):
            self._headers(308, "text/plain", 0, extra={"Location": to})

        def _static(self, path: str):
            if path.endswith("/"):
                path += "index.html"
            rel = path.lstrip("/")
            base = app.public_dir.resolve()
            target = (base / rel).resolve()
            if (base not in target.parents) or not target.is_file() or target.suffix not in STATIC_TYPES:
                return self._json(404, {"error": "not_found"})
            data = target.read_bytes()
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            legacy = (base / "legacy") in target.parents
            self._headers(200, ctype, len(data), csp=CSP_LEGACY if legacy else CSP_APP)
            if self.command != "HEAD":
                self.wfile.write(data)

        # -- POST --
        def do_POST(self):  # noqa: N802
            path = urlsplit(self.path).path
            if not self._authorized():
                return
            if not self._origin_ok():
                return self._json(403, {"error": "bad_origin", "message": "Request came from another site."})
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self._json(415, {"error": "bad_type", "message": "Send JSON."})
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                return self._json(413, {"error": "too_large"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json(400, {"error": "bad_json"})
            if not isinstance(body, dict):
                return self._json(400, {"error": "bad_json"})

            if path == "/api/lookup":
                try:
                    return self._json(200, app.lookup.lookup(body.get("q")))
                except lookup_mod.LookupRefused as e:
                    q = body.get("q") if isinstance(body.get("q"), str) else ""
                    manual = {r.id: r.manual_search_url(q) for r in cfg.RETAILERS} if q.strip() else {}
                    return self._json(e.http_status, {"error": e.code, "message": e.message,
                                                      "manual_search_urls": manual})
                except Exception:  # noqa: BLE001
                    log.exception("lookup failed")
                    return self._json(500, {"error": "internal", "message": "Lookup failed."})
            if path == "/api/check-link":
                return self._json(200, app.link_checker.check(body.get("url")))
            if path == "/api/member-prices":
                return self._member(lambda store: store.set(body.get("q"), body.get("retailer"),
                                                            body.get("price")))
            if path == "/api/orders":
                return self._orders(lambda store: store.create(body))
            if path == "/api/orders/update":
                return self._orders(lambda store: store.update(body))
            return self._json(404, {"error": "not_found"})

    return Handler


def build_default_app(**overrides) -> App:
    ledger = lookup_mod.CreditLedger(cfg.ledger_path())
    overrides.setdefault("member_prices", mp_mod.MemberPriceStore(mp_mod.default_path()))
    overrides.setdefault("orders", orders_mod.OrderStore(orders_mod.default_path()))
    return App(lookup=lookup_mod.PriceLookup(ledger=ledger), **overrides)


def serve(app: App, host: str, port: int) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    return httpd


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    os.environ.setdefault("OSC_DATA_DIR", str(ROOT / "data"))
    port = int(os.environ.get("PORT", "8000"))
    httpd = serve(build_default_app(), "127.0.0.1", port)
    log.info("Local server on http://127.0.0.1:%s (no login; local use only)", port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
