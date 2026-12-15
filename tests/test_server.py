import base64
import unittest

from helpers import FAKE_KEY, FakeClock, FakeTransport, RunningServer, TempEnv, item

import lookup as L
import provider_config as cfg
import server


def app_with(tmp, transport=None, enabled=True, fetch=None, **kw):
    ledger = L.CreditLedger(tmp / "office-price-check" / cfg.LEDGER_FILENAME, clock=FakeClock())
    lk = L.PriceLookup(ledger=ledger, transport=transport or FakeTransport(),
                       enabled=lambda: enabled, key=lambda: FAKE_KEY, rate=L.RateLimiter(1000))
    lc = server.LinkChecker(fetch=fetch or (lambda h, p, t: (200, None)), per_minute=1000)
    return server.App(lookup=lk, link_checker=lc, **kw)


class RouteTests(unittest.TestCase):
    def test_pages_and_headers(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp)) as s:
            st, h, raw, _ = s.request("GET", "/")
            self.assertEqual(st, 200)
            self.assertIn(b"Office supply price check", raw)
            self.assertIn("script-src 'self';", h["content-security-policy"])
            self.assertNotIn("unsafe-inline", h["content-security-policy"])
            self.assertEqual(h["x-content-type-options"], "nosniff")
            self.assertEqual(h["x-frame-options"], "DENY")
            self.assertEqual(h["referrer-policy"], "no-referrer")
            for f, ct in (("/app.js", "javascript"), ("/styles.css", "text/css")):
                st, h, _, _ = s.request("GET", f)
                self.assertEqual(st, 200)
                self.assertIn(ct, h["content-type"])

    def test_legacy_served_with_its_own_csp(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp)) as s:
            st, h, _, _ = s.request("GET", "/legacy")
            self.assertEqual(st, 308)
            self.assertEqual(h["location"], "/legacy/")
            st, h, raw, _ = s.request("GET", "/legacy/")
            self.assertEqual(st, 200)
            self.assertIn(b"const KEY='osc-v2';", raw)
            self.assertIn("'unsafe-inline'", h["content-security-policy"])

    def test_path_traversal_and_unknown_files(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp)) as s:
            for p in ("/../server.py", "/%2e%2e/server.py", "/..%2fserver.py", "/nope.html",
                      "/legacy/../../lookup.py", "/api/nothing"):
                st, _, raw, _ = s.request("GET", p)
                self.assertEqual(st, 404, p)
                self.assertNotIn(b"import", raw)

    def test_healthz(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp)) as s:
            st, _, _, j = s.request("GET", "/healthz")
            self.assertEqual((st, j), (200, {"ok": True}))

    def test_status_never_exposes_key(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp)) as s:
            st, _, raw, j = s.request("GET", "/api/status")
            self.assertEqual(st, 200)
            self.assertTrue(j["lookup_available"])
            self.assertNotIn(FAKE_KEY.encode(), raw)
            self.assertEqual([r["id"] for r in j["retailers"]], ["walmart", "target", "costco", "sams", "quill"])


class LookupApiTests(unittest.TestCase):
    def test_lookup_ok(self):
        t = FakeTransport([(200, {"shopping": [item("Walmart", "$3", "https://www.walmart.com/ip/1"),
                                                item("Target", "$4"), item("Quill", "$5")]})])
        with TempEnv() as tmp, RunningServer(app_with(tmp, t)) as s:
            st, _, raw, j = s.request("POST", "/api/lookup", {"q": "pens"})
            self.assertEqual(st, 200)
            self.assertEqual(j["rows"]["walmart"]["price"], 3.0)
            self.assertNotIn(FAKE_KEY.encode(), raw)

    def test_lookup_disabled_gives_manual_links(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp, enabled=False)) as s:
            st, _, _, j = s.request("POST", "/api/lookup", {"q": "pens"})
            self.assertEqual(st, 503)
            self.assertEqual(j["error"], "disabled")
            self.assertEqual(j["manual_search_urls"]["quill"], "https://www.quill.com/search?keywords=pens")

    def test_post_requires_same_origin(self):
        t = FakeTransport()
        with TempEnv() as tmp, RunningServer(app_with(tmp, t)) as s:
            st, _, _, j = s.request("POST", "/api/lookup", {"q": "pens"}, {"Origin": "https://evil.example"})
            self.assertEqual(st, 403)
            # no Origin header at all (the helper adds one, so go direct)
            import http.client
            c = http.client.HTTPConnection("127.0.0.1", s.port)
            c.request("POST", "/api/lookup", body=b'{"q":"pens"}',
                      headers={"Content-Type": "application/json"})
            self.assertEqual(c.getresponse().status, 403)
            c.close()
            self.assertEqual(t.calls, [], "no search runs for a refused request")

    def test_post_requires_json(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp)) as s:
            st, *_ = s.request("POST", "/api/lookup", b"q=pens", {"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(st, 415)
            st, *_ = s.request("POST", "/api/lookup", b"{bad")
            self.assertEqual(st, 400)
            st, *_ = s.request("POST", "/api/lookup", b"[1]")
            self.assertEqual(st, 400)

    def test_body_size_limit(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp)) as s:
            st, *_ = s.request("POST", "/api/lookup", {"q": "x" * (server.MAX_BODY + 10)})
            self.assertEqual(st, 413)


class LinkCheckTests(unittest.TestCase):
    def check(self, url, fetch):
        return server.LinkChecker(fetch=fetch, per_minute=1000).check(url)

    def test_rejects_non_retailer_hosts(self):
        calls = []
        f = lambda h, p, t: calls.append(h) or (200, None)  # noqa: E731
        for url in ("https://example.com/", "http://www.target.com/p", "https://169.254.169.254/",
                    "https://target.com.evil.example/", "file:///etc/passwd", "https://localhost/", None, 3):
            self.assertEqual(self.check(url, f)["result"], "rejected", url)
        self.assertEqual(calls, [])

    def test_loads_is_not_called_verified(self):
        r = self.check("https://www.target.com/p/1", lambda h, p, t: (200, None))
        self.assertEqual(r["result"], "loads")
        self.assertIn("not confirmed", r["detail"])
        self.assertNotIn("verified", r["result"])

    def test_offsite_redirect_not_followed(self):
        calls = []

        def f(h, p, t):
            calls.append(h)
            return 302, "https://evil.example/x"
        r = self.check("https://www.walmart.com/ip/1", f)
        self.assertEqual(r["result"], "redirected_offsite")
        self.assertEqual(calls, ["www.walmart.com"])

    def test_onsite_redirect_followed(self):
        seq = [(301, "/ip/2"), (200, None)]
        r = self.check("https://www.walmart.com/ip/1", lambda h, p, t: seq.pop(0))
        self.assertEqual(r["result"], "loads")
        self.assertEqual(r["final_url"], "https://www.walmart.com/ip/2")

    def test_blocked_and_missing(self):
        self.assertEqual(self.check("https://www.quill.com/a", lambda h, p, t: (403, None))["result"], "unknown")
        self.assertEqual(self.check("https://www.quill.com/a", lambda h, p, t: (404, None))["result"], "not_found")

        def boom(h, p, t):
            raise OSError("no route")
        self.assertEqual(self.check("https://www.quill.com/a", boom)["result"], "unknown")

    def test_api_route(self):
        with TempEnv() as tmp, RunningServer(app_with(tmp)) as s:
            st, _, _, j = s.request("POST", "/api/check-link", {"url": "https://www.costco.com/x.html"})
            self.assertEqual((st, j["result"]), (200, "loads"))


class AuthTests(unittest.TestCase):
    def hdr(self, u, p):
        return {"Authorization": "Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()}

    def test_auth_everywhere_except_healthz(self):
        with TempEnv() as tmp:
            app = app_with(tmp, auth=server.BasicAuth("team", "p" * 30))
            with RunningServer(app) as s:
                self.assertEqual(s.request("GET", "/healthz")[0], 200)
                for p in ("/", "/legacy/", "/app.js", "/api/status"):
                    st, h, _, _ = s.request("GET", p)
                    self.assertEqual(st, 401, p)
                    self.assertIn("Basic", h["www-authenticate"])
                self.assertEqual(s.request("POST", "/api/lookup", {"q": "x"})[0], 401)
                self.assertEqual(s.request("GET", "/", headers=self.hdr("team", "wrong"))[0], 401)
                self.assertEqual(s.request("GET", "/", headers={"Authorization": "Basic !!!"})[0], 401)
                self.assertEqual(s.request("GET", "/", headers=self.hdr("team", "p" * 30))[0], 200)


if __name__ == "__main__":
    unittest.main()
