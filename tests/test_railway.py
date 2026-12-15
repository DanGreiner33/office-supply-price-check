import base64
import hashlib
import json
import re
import unittest
from pathlib import Path

from helpers import ROOT, FakeTransport, RunningServer, TempEnv

import provider_config as cfg
import railway_app
import railway_start

GOOD = {"PRICE_CHECK_USERNAME": "team", "PRICE_CHECK_PASSWORD": "x" * 32,
        "PRICE_CHECK_ORIGIN": "https://price-check-staging.up.railway.app"}


class SettingsTests(unittest.TestCase):
    def test_good(self):
        s = railway_app.load_settings(GOOD)
        self.assertEqual(s["origin"], "https://price-check-staging.up.railway.app")

    def test_minimum_password_length_is_12(self):
        self.assertEqual(railway_app.MIN_PASSWORD_LENGTH, 12)
        railway_app.load_settings({**GOOD, "PRICE_CHECK_PASSWORD": "x" * 12})
        with self.assertRaises(railway_app.ConfigError):
            railway_app.load_settings({**GOOD, "PRICE_CHECK_PASSWORD": "x" * 11})

    def test_refuses_missing_or_weak(self):
        for bad in ({}, {**GOOD, "PRICE_CHECK_PASSWORD": "short"},
                    {**GOOD, "PRICE_CHECK_USERNAME": " "}, {**GOOD, "PRICE_CHECK_ORIGIN": ""},
                    {**GOOD, "PRICE_CHECK_ORIGIN": "http://insecure.example"},
                    {**GOOD, "PRICE_CHECK_ORIGIN": "https://x.example/path"}):
            with self.assertRaises(railway_app.ConfigError):
                railway_app.load_settings(bad)

    def test_error_never_echoes_password(self):
        try:
            railway_app.load_settings({**GOOD, "PRICE_CHECK_PASSWORD": "secret-but-short"})
        except railway_app.ConfigError as e:
            self.assertNotIn("secret-but-short", str(e))


class HostedAppTests(unittest.TestCase):
    def auth(self):
        tok = base64.b64encode(f"team:{'x' * 32}".encode()).decode()
        return {"Authorization": "Basic " + tok}

    def test_hosted_app(self):
        with TempEnv(**GOOD, PRICE_LOOKUP_ENABLED="0") as tmp:
            t = FakeTransport()
            app = railway_app.build_app(GOOD, transport=t)
            with RunningServer(app) as s:
                self.assertEqual(s.request("GET", "/healthz")[0], 200)
                self.assertEqual(s.request("GET", "/")[0], 401)
                st, h, _, _ = s.request("GET", "/", headers=self.auth())
                self.assertEqual(st, 200)
                self.assertIn("max-age", h["strict-transport-security"])
                # a POST from the local host origin is refused: only the configured origin counts
                st, *_ = s.request("POST", "/api/lookup", {"q": "pens"}, self.auth())
                self.assertEqual(st, 403)
                hdr = {**self.auth(), "Origin": GOOD["PRICE_CHECK_ORIGIN"]}
                st, _, _, j = s.request("POST", "/api/lookup", {"q": "pens"}, hdr)
                self.assertEqual((st, j["error"]), (503, "disabled"))
                self.assertEqual(t.calls, [])
            # the ledger was created on the "volume"
            self.assertTrue((tmp / "office-price-check" / cfg.LEDGER_FILENAME).exists())


class StartTests(unittest.TestCase):
    def test_port(self):
        self.assertEqual(railway_start.read_port({"PORT": "9123"}), 9123)
        self.assertEqual(railway_start.read_port({}), 8080)
        for bad in ("abc", "0", "70000"):
            with self.assertRaises(SystemExit):
                railway_start.read_port({"PORT": bad})

    def test_init_volume_does_not_overwrite(self):
        with TempEnv() as tmp:
            d = tmp / "office-price-check"
            d.mkdir()
            ledger = d / cfg.LEDGER_FILENAME
            ledger.write_text('{"version": 1, "trial_used": 42, "days": {}}')
            chowned = []
            self.assertEqual(railway_start.init_volume(chown=lambda p, u, g: chowned.append((Path(p).name, u, g)),
                                                       is_root=True), "ready")
            self.assertEqual(json.loads(ledger.read_text())["trial_used"], 42)
            self.assertIn(("office-price-check", 10001, 10001), chowned)
            self.assertIn((cfg.LEDGER_FILENAME, 10001, 10001), chowned)

    def test_init_volume_without_volume(self):
        with TempEnv(OSC_DATA_DIR=None):
            self.assertEqual(railway_start.init_volume(is_root=False), "no-volume")

    def test_drop_privileges(self):
        class FakeOS:
            def __init__(self):
                self.uid = 0
                self.calls = []

            def geteuid(self): return self.uid
            def getuid(self): return self.uid
            def setgroups(self, g): self.calls.append(("setgroups", g))
            def setgid(self, g): self.calls.append(("setgid", g))

            def setuid(self, u):
                self.calls.append(("setuid", u))
                self.uid = u
        f = FakeOS()
        self.assertTrue(railway_start.drop_privileges(osmod=f))
        self.assertEqual(f.calls, [("setgroups", []), ("setgid", 10001), ("setuid", 10001)])
        self.assertFalse(railway_start.drop_privileges(osmod=f))  # already unprivileged

    def test_drop_privileges_fails_closed(self):
        class Stuck:
            def geteuid(self): return 0
            def getuid(self): return 0
            def setgroups(self, g): pass
            def setgid(self, g): pass
            def setuid(self, u): pass
        with self.assertRaises(SystemExit):
            railway_start.drop_privileges(osmod=Stuck())


class DeployFileTests(unittest.TestCase):
    def test_railway_json(self):
        d = json.loads((ROOT / "railway.json").read_text())
        self.assertEqual(d["build"]["builder"], "DOCKERFILE")
        self.assertEqual(d["deploy"]["healthcheckPath"], "/healthz")
        self.assertEqual(d["deploy"]["healthcheckTimeout"], 120)
        self.assertEqual(d["deploy"]["restartPolicyType"], "ON_FAILURE")
        self.assertEqual(d["deploy"]["restartPolicyMaxRetries"], 3)
        self.assertEqual(d["deploy"]["numReplicas"], 1)

    def test_dockerfile(self):
        txt = (ROOT / "Dockerfile").read_text()
        self.assertIn("FROM python:3.12-slim", txt)
        self.assertIn("PRICE_LOOKUP_ENABLED=0", txt)
        self.assertIn('CMD ["python", "railway_start.py"]', txt)
        self.assertNotRegex(txt, r"SERPER_API_KEY|PRICE_CHECK_PASSWORD")

    def test_no_secrets_in_repo(self):
        pattern = re.compile(r"(SERPER_API_KEY|PRICE_CHECK_PASSWORD)\s*=\s*['\"]?[A-Za-z0-9]{16,}")
        for p in ROOT.rglob("*"):
            if p.is_file() and ".git" not in p.parts and p.suffix in {".py", ".js", ".html", ".json", ".md", ""}:
                self.assertIsNone(pattern.search(p.read_text(errors="ignore")), str(p))


class LegacyTests(unittest.TestCase):
    ORIGINAL_SHA256 = "d8bf5c87302c95858218bba72b83703e2a0b809451494acbbd157baebcf25f9b"

    def test_legacy_is_original_plus_banner_only(self):
        txt = (ROOT / "public" / "legacy" / "index.html").read_text(encoding="utf-8")
        lines = txt.splitlines(keepends=True)
        banner = [ln for ln in lines if 'class="legacy-note"' in ln]
        self.assertEqual(len(banner), 1)
        original = "".join(ln for ln in lines if 'class="legacy-note"' not in ln)
        self.assertEqual(hashlib.sha256(original.encode("utf-8")).hexdigest(), self.ORIGINAL_SHA256)

    def test_legacy_storage_schema(self):
        txt = (ROOT / "public" / "legacy" / "index.html").read_text(encoding="utf-8")
        self.assertIn("const KEY='osc-v2';", txt)
        self.assertIn("const data={ q:$q.value, norm:$norm.value, rows:{}, cap:CAP };", txt)
        self.assertIn("data.rows[r.id]={price:r.price,qty:r.qty,oz:r.oz,ship:r.ship};", txt)

    def test_new_page_uses_its_own_key(self):
        js = (ROOT / "public" / "app.js").read_text()
        self.assertIn("const KEY = 'osc-v3';", js)
        self.assertNotIn("localStorage.setItem('osc-v2'", js)
        self.assertNotIn("amazon", js.lower())


if __name__ == "__main__":
    unittest.main()
