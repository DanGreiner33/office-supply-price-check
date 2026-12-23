import json
import logging
import unittest
from pathlib import Path

from helpers import FAKE_KEY, FakeClock, FakeTransport, TempEnv, item

import lookup as L
import provider_config as cfg


def make(tmp: Path, transport, *, enabled=True, key=FAKE_KEY, clock=None, rate=None):
    clock = clock or FakeClock()
    ledger = L.CreditLedger(tmp / "office-price-check" / cfg.LEDGER_FILENAME, clock=clock)
    return L.PriceLookup(ledger=ledger, transport=transport, enabled=lambda: enabled,
                         key=lambda: key, rate=rate or L.RateLimiter(1000),
                         cache=L.TTLCache(cfg.CACHE_TTL_SECONDS, cfg.CACHE_MAX_ENTRIES, clock=clock))


ALL_THREE = [
    item("Walmart", "$10.00", "https://www.walmart.com/ip/123", delivery="Free delivery"),
    item("Target", "$11.50", "https://www.google.com/shopping/product/1"),
    item("Quill.com", "$9.75", "https://www.quill.com/p/9", delivery="$5.99 delivery"),
]


class ConfigTests(unittest.TestCase):
    def test_limits(self):
        self.assertEqual(cfg.MAX_CALLS_PER_LOOKUP, 4)
        self.assertEqual(cfg.DAY_LIMIT, 80)
        self.assertEqual(cfg.TRIAL_LIMIT, 200)
        self.assertEqual(cfg.REQUEST_RESERVE, 10)
        self.assertEqual(cfg.CACHE_TTL_SECONDS, 900)
        self.assertEqual(cfg.CACHE_MAX_ENTRIES, 100)
        self.assertEqual(cfg.RATE_LIMIT_PER_MINUTE, 6)
        self.assertEqual(cfg.CREDITS_PER_SEARCH, 2)

    def test_retailers(self):
        self.assertEqual([r.id for r in cfg.RETAILERS], ["walmart", "target", "quill", "costco", "sams"])
        self.assertNotIn("amazon", cfg.RETAILERS_BY_ID)
        self.assertEqual(cfg.FALLBACK_ORDER, ("quill", "target", "walmart"))
        self.assertEqual(set(cfg.LOOKUP_RETAILER_IDS), {"walmart", "target", "quill"})
        self.assertEqual(set(cfg.MEMBERSHIP_RETAILER_IDS), {"costco", "sams"})

    def test_provider_endpoint(self):
        self.assertEqual(cfg.SERPER_URL, "https://google.serper.dev/shopping")

    def test_lookup_off_by_default(self):
        with TempEnv():
            self.assertFalse(cfg.lookup_enabled())
        with TempEnv(PRICE_LOOKUP_ENABLED="true"):
            self.assertFalse(cfg.lookup_enabled())
        with TempEnv(PRICE_LOOKUP_ENABLED="1"):
            self.assertTrue(cfg.lookup_enabled())

    def test_ledger_path_needs_volume(self):
        with TempEnv(OSC_DATA_DIR=None):
            self.assertIsNone(cfg.ledger_path())
        with TempEnv(RAILWAY_VOLUME_MOUNT_PATH="/data"):
            self.assertEqual(str(cfg.ledger_path()), "/data/office-price-check/serper-credit-usage.json")


class ParsingTests(unittest.TestCase):
    def test_price(self):
        self.assertEqual(L.parse_price("$1,234.50"), 1234.5)
        self.assertEqual(L.parse_price("$12"), 12.0)
        self.assertIsNone(L.parse_price("call for price"))
        self.assertIsNone(L.parse_price(None))
        self.assertIsNone(L.parse_price("$0.00"))

    def test_shipping_only_when_explicit(self):
        self.assertEqual(L.parse_shipping("Free delivery")[0], 0.0)
        self.assertEqual(L.parse_shipping("$5.99 delivery")[0], 5.99)
        self.assertIsNone(L.parse_shipping("Free delivery over $35")[0])
        self.assertIsNone(L.parse_shipping("Free shipping with membership")[0])
        self.assertIsNone(L.parse_shipping("Delivery by Fri")[0])
        # seen live on staging, 15 Dec 2026: thresholds are not free shipping
        self.assertIsNone(L.parse_shipping("Free delivery on $35+")[0])
        self.assertIsNone(L.parse_shipping("Free delivery on $100+")[0])
        # a delivery date is not a condition (seen live: "Free delivery by Fri")
        self.assertEqual(L.parse_shipping("Free delivery by Thu")[0], 0.0)
        self.assertEqual(L.parse_shipping("Free delivery by Fri, Dec 19")[0], 0.0)
        self.assertEqual(L.parse_shipping("Free delivery by Dec 19")[0], 0.0)
        self.assertIsNone(L.parse_shipping("Free delivery by Fri on $35+")[0])
        self.assertIsNone(L.parse_shipping("Free delivery by Fri with Walmart+")[0])
        self.assertIsNone(L.parse_shipping("$5.99 delivery on orders under $35")[0])
        self.assertEqual(L.parse_shipping("Free shipping")[0], 0.0)
        self.assertEqual(L.parse_shipping(None), (None, None))

    def test_source_labels(self):
        self.assertEqual(L.classify_source("Walmart - Seller"), "walmart")
        self.assertEqual(L.classify_source("Quill.com"), "quill")
        self.assertEqual(L.classify_source("Sam's Club"), "sams")
        self.assertIsNone(L.classify_source("Amazon.com"))
        self.assertIsNone(L.classify_source("Staples"))

    def test_links_never_fabricated(self):
        o = L.offer_from_item(item("Target", "$5", "https://www.google.com/shopping/product/1"), "target", "x")
        self.assertIsNone(o["retailer_link"])
        self.assertEqual(o["google_listing_link"], "https://www.google.com/shopping/product/1")
        o = L.offer_from_item(item("Target", "$5", None), "target", "x")
        self.assertIsNone(o["retailer_link"])
        self.assertIsNone(o["google_listing_link"])
        o = L.offer_from_item(item("Target", "$5", "http://www.target.com/p/1"), "target", "x")
        self.assertIsNone(o["retailer_link"], "plain http is not accepted")
        o = L.offer_from_item(item("Target", "$5", "https://target.com.evil.example/p"), "target", "x")
        self.assertIsNone(o["retailer_link"])
        o = L.offer_from_item(item("Target", "$5", "https://www.target.com/p/1"), "target", "x")
        self.assertEqual(o["retailer_link"], "https://www.target.com/p/1")

    def test_never_invents_quantity_or_match(self):
        o = L.offer_from_item(item("Quill", "$5", title="Copy Paper, 10 Reams, 5000 Sheets"), "quill", "x")
        self.assertIsNone(o["quantity"])
        self.assertIsNone(o["ounces"])
        self.assertEqual(o["match"], "unverified")
        self.assertEqual(o["link_status"], "unchecked")

    def test_title_must_match_search(self):
        q = "copy paper 10 ream"
        self.assertTrue(L.title_matches(q, "Quill Brand 8.5 x 14 Copy Paper"))
        self.assertTrue(L.title_matches(q, "Copy Paper, 10 Reams, 5000 Sheets"))
        # seen live on staging, 15 Dec 2026
        self.assertFalse(L.title_matches(q, "Pen+gear Kraft Cardstock Paper"))
        self.assertFalse(L.title_matches(q, "Astrobrights Color Paper"))
        self.assertFalse(L.title_matches(q, None))
        self.assertTrue(L.title_matches("Sharpie markers 12 pack", "SHARPIE Permanent Markers, Fine, 12 Count"))
        self.assertTrue(L.title_matches("12 pk", "anything"), "no meaningful words accepts any title")

    def test_synonyms(self):
        q = "copy paper 10 ream"
        # seen live on staging, 15 Dec 2026: right product, different word
        self.assertTrue(L.title_matches(q, "Letter Printer Paper White up&up"))
        self.assertTrue(L.title_matches(q, "Multipurpose Paper, 8.5 x 11, 10 Reams"))
        self.assertTrue(L.title_matches("ballpoint pens", "BIC Round Stic Pen, Black, 60 Count"))
        self.assertTrue(L.title_matches("garbage bags 13 gallon", "Hefty Trash Bags, 13 Gallon"))
        self.assertTrue(L.title_matches("sticky notes 3x3", "Post-it Notes, 3 x 3 in"))
        self.assertTrue(L.title_matches("disinfecting wipes", "Clorox Disinfectant Wipes"))
        # still rejected
        self.assertFalse(L.title_matches(q, "Neenah Paper Creative Collection Premium Cardstock 65 lb"))
        self.assertFalse(L.title_matches(q, "Canon ZINK Photo Paper Pack"))
        self.assertFalse(L.title_matches("ballpoint pens", "Sharpie Permanent Markers"))
        # paper words only count as the same next to "paper"
        self.assertFalse(L.title_matches("printer ink black", "Copy Paper, 10 Reams"))

    def test_mismatched_title_skipped_and_reported(self):
        skipped = {}
        items = [item("Walmart", "$7.28", title="Pen+gear Kraft Cardstock Paper"),
                 item("Walmart", "$39.99", title="Pen+Gear Copy Paper, 10 Reams")]
        found = L.pick_offers(items, "copy paper 10 ream", "copy paper 10 ream", {"walmart"}, skipped)
        self.assertEqual(found["walmart"]["price"], 39.99)
        self.assertEqual(skipped, {"walmart": ["Pen+gear Kraft Cardstock Paper (didn't match your search)"]})

    def test_paper_sizes(self):
        self.assertEqual(L.paper_sizes("Quill Brand 8.5 x 14 Copy Paper"), {"legal"})
        self.assertEqual(L.paper_sizes('Copy Paper, 8.5" x 11", 10 Reams'), {"letter"})
        self.assertEqual(L.paper_sizes("Letter Printer Paper White up&up"), {"letter"})
        self.assertEqual(L.paper_sizes("Multipurpose Paper, Letter/Legal"), {"letter", "legal"})
        self.assertEqual(L.paper_sizes("Staples 8.5-inch x Copy Paper 20 lbs"), set())
        self.assertEqual(L.paper_sizes(None), set())

    def test_size_in_search_is_enforced(self):
        v = L.assess("legal copy paper", "Copy Paper 8.5 x 11, 10 Reams")
        self.assertFalse(v["keep"])
        self.assertEqual(v["why"], "different paper size")
        self.assertTrue(L.assess("legal copy paper", "Copy Paper 8.5 x 14")["keep"])
        self.assertTrue(L.assess("legal copy paper", "Copy Paper (no size stated)")["keep"])

    def test_letter_preferred_when_no_size_asked(self):
        items = [item("Quill", "$72.99", title="Quill Brand 8.5 x 14 Copy Paper"),
                 item("Quill", "$49.99", title="Quill Brand 8.5 x 11 Copy Paper, 10 Reams")]
        found = L.pick_offers(items, "copy paper 10 ream", "q", {"quill"})
        self.assertEqual(found["quill"]["price"], 49.99)
        self.assertEqual(found["quill"]["match_notes"], ["size: letter (8.5 × 11)"])

    def test_legal_still_shown_if_only_option_and_labelled(self):
        found = L.pick_offers([item("Quill", "$72.99", title="Quill Brand 8.5 x 14 Copy Paper")],
                              "copy paper 10 ream", "q", {"quill"})
        self.assertEqual(found["quill"]["match_notes"], ["size: legal (8.5 × 14)"])

    def test_matching_quantity_preferred(self):
        items = [item("Walmart", "$15.41", title="Staples Copy Paper 20 lbs 500/Ream"),
                 item("Walmart", "$44.97", title="Pen+Gear Copy Paper, 10 Reams")]
        found = L.pick_offers(items, "copy paper 10 ream", "q", {"walmart"})
        self.assertEqual(found["walmart"]["price"], 44.97)
        items = [item("Target", "$9", title="Copy Paper, 1 Ream"), item("Target", "$40", title="Copy Paper, 5 Reams")]
        self.assertEqual(L.pick_offers(items, "copy paper 10 ream", "q", {"target"})["target"]["price"], 9.0,
                         "a different quantity is not a reason to reorder between two mismatches")

    def test_quantities_and_count_hint(self):
        self.assertEqual(L.quantities("Copy Paper, 10 Reams, 5000 Sheets"), {"ream": 10, "sheet": 5000})
        self.assertEqual(L.quantities("Staples Copy Paper 500/Ream"), {})
        # seen live on staging, 15 Dec 2026
        self.assertEqual(L.quantities('TRU RED 8.5" x 11" Copy Paper, 20 lbs., 92 Brightness, '
                                      '500 Sheets/Ream, 10 Reams/Carton (TR56958)'), {"ream": 10})
        self.assertEqual(L.count_hint("copy paper 10 ream", "Copy Paper, 500 Sheets/Ream, 10 Reams/Carton"),
                         {"value": 10, "unit": "ream"})
        self.assertEqual(L.quantities("Copy Paper 5 Reams / Case"), {"ream": 5})
        self.assertEqual(L.quantities("BIC Pens, 60-Count"), {"count": 60})
        self.assertEqual(L.quantities("Sharpie Markers, Pack of 12"), {"pack": 12})
        self.assertEqual(L.quantities("Hefty Bags 13 Gallon, 90ct"), {"count": 90})
        self.assertEqual(L.count_hint("copy paper 10 ream", "Copy Paper, 10 Reams, 5000 Sheets"),
                         {"value": 10, "unit": "ream"})
        self.assertEqual(L.count_hint("pens", "BIC Pens, 60-Count"), {"value": 60, "unit": "count"})
        self.assertIsNone(L.count_hint("copy paper", "Staples Copy Paper 500/Ream"))

    def test_offer_never_fills_quantity(self):
        found = L.pick_offers([item("Quill", "$40", title="Copy Paper, 10 Reams")], "copy paper", "q", {"quill"})
        self.assertIsNone(found["quill"]["quantity"])
        self.assertEqual(found["quill"]["count_hint"], {"value": 10, "unit": "ream"})

    def test_first_ranked_result_wins(self):
        found = L.pick_offers([item("Walmart", "$20"), item("Walmart", "$1")], "q", "q", {"walmart"})
        self.assertEqual(found["walmart"]["price"], 20.0)

    def test_membership_results_dropped(self):
        items = [item("Costco", "$1", "https://www.costco.com/x", membership_verified=True),
                 item("Sam's Club", "$1", "https://www.samsclub.com/x", membership_verified=True)]
        self.assertEqual(L.pick_offers(items, "q", "q", {"costco", "sams", "walmart"}), {})


class LookupFlowTests(unittest.TestCase):
    def test_disabled_makes_no_calls(self):
        with TempEnv() as tmp:
            t = FakeTransport()
            pl = make(tmp, t, enabled=False)
            with self.assertRaises(L.LookupRefused) as cm:
                pl.lookup("paper")
            self.assertEqual(cm.exception.code, "disabled")
            self.assertEqual(t.calls, [])

    def test_no_key_makes_no_calls(self):
        with TempEnv() as tmp:
            t = FakeTransport()
            pl = make(tmp, t, key=None)
            with self.assertRaises(L.LookupRefused) as cm:
                pl.lookup("paper")
            self.assertEqual(cm.exception.code, "no_key")
            self.assertEqual(t.calls, [])

    def test_bad_query(self):
        with TempEnv() as tmp:
            pl = make(tmp, FakeTransport())
            for q in ["", "   ", None, 5, "x" * 121]:
                with self.assertRaises(L.LookupRefused):
                    pl.lookup(q)

    def test_one_call_when_general_search_finds_all(self):
        with TempEnv() as tmp:
            t = FakeTransport([(200, {"shopping": ALL_THREE, "credits": 1})])
            res = make(tmp, t).lookup("copy paper")
            self.assertEqual(len(t.calls), 1)
            body = t.calls[0]["body"]
            self.assertEqual(body, {"q": "copy paper", "gl": "us", "hl": "en"})
            self.assertEqual(t.calls[0]["headers"]["X-API-KEY"], FAKE_KEY)
            rows = res["rows"]
            self.assertEqual(rows["walmart"]["price"], 10.0)
            self.assertEqual(rows["walmart"]["shipping"], 0.0)
            self.assertEqual(rows["quill"]["shipping"], 5.99)
            self.assertIsNone(rows["target"]["shipping"])
            self.assertIsNone(rows["target"]["retailer_link"])
            self.assertEqual(rows["costco"]["status"], "manual_only")
            self.assertEqual(rows["sams"]["status"], "manual_only")

    def test_fallback_order_and_bound(self):
        with TempEnv() as tmp:
            t = FakeTransport()  # every search returns nothing
            res = make(tmp, t).lookup("tape")
            self.assertEqual([c["body"]["q"] for c in t.calls],
                             ["tape", "tape Quill", "tape Target", "tape Walmart"])
            self.assertLessEqual(len(t.calls), cfg.MAX_CALLS_PER_LOOKUP)
            for rid in ("walmart", "target", "quill"):
                self.assertEqual(res["rows"][rid]["status"], "not_found")
                self.assertIn("manual_search_url", res["rows"][rid])
                self.assertEqual(res["rows"][rid]["skipped_titles"], [])

    def test_mismatch_triggers_store_search(self):
        with TempEnv() as tmp:
            t = FakeTransport([
                (200, {"shopping": [item("Walmart", "$7.28", title="Kraft Cardstock Paper"),
                                    item("Target", "$5", title="Copy Paper 10 Ream"),
                                    item("Quill", "$40", title="Quill Copy Paper, 10 Reams")]}),
                (200, {"shopping": [item("Walmart", "$45", title="Copy Paper 10 Ream Case")]}),
            ])
            res = make(tmp, t).lookup("copy paper 10 ream")
            self.assertEqual([c["body"]["q"] for c in t.calls], ["copy paper 10 ream", "copy paper 10 ream Walmart"])
            self.assertEqual(res["rows"]["walmart"]["price"], 45.0)

    def test_fallback_only_for_missing(self):
        with TempEnv() as tmp:
            t = FakeTransport([
                (200, {"shopping": [ALL_THREE[0]]}),                     # walmart only
                (200, {"shopping": [item("Quill", "$3")]}),
                (200, {"shopping": [item("Target", "$4"), item("Walmart", "$0.50")]}),
            ])
            res = make(tmp, t).lookup("tape")
            self.assertEqual([c["body"]["q"] for c in t.calls], ["tape", "tape Quill", "tape Target"])
            self.assertEqual(res["rows"]["walmart"]["price"], 10.0, "fallback must not replace a found row")

    def test_targeted_fallback_only_fills_its_store(self):
        with TempEnv() as tmp:
            t = FakeTransport([
                (200, {"shopping": []}),
                (200, {"shopping": [item("Walmart", "$1"), item("Target", "$1")]}),  # "Quill" search
                (200, {"shopping": []}), (200, {"shopping": []}),
            ])
            res = make(tmp, t).lookup("tape")
            self.assertEqual(len(t.calls), 4)
            self.assertEqual(res["rows"]["quill"]["status"], "not_found")
            self.assertEqual(res["rows"]["target"]["status"], "not_found")

    def test_membership_never_filled_even_if_claimed(self):
        with TempEnv() as tmp:
            junk = [item("Costco", "$1", "https://www.costco.com/a", membership_verified=True),
                    item("Sam's Club", "$1", "https://www.samsclub.com/a", membership_verified=True)]
            t = FakeTransport(fn=lambda b: (200, {"shopping": junk}))
            res = make(tmp, t).lookup("tape")
            for rid in ("costco", "sams"):
                self.assertEqual(res["rows"][rid]["status"], "manual_only")
                self.assertNotIn("price", res["rows"][rid])

    def test_cache(self):
        with TempEnv() as tmp:
            clock = FakeClock()
            t = FakeTransport(fn=lambda b: (200, {"shopping": ALL_THREE}))
            pl = make(tmp, t, clock=clock)
            pl.lookup("Paper")
            first = len(t.calls)
            r2 = pl.lookup("  paper ")
            self.assertEqual(len(t.calls), first)
            self.assertTrue(r2["cached"])
            self.assertEqual(r2["calls_made"], 0)
            clock.t += cfg.CACHE_TTL_SECONDS + 1
            pl.lookup("paper")
            self.assertGreater(len(t.calls), first)

    def test_cache_size_bound(self):
        c = L.TTLCache(60, 3, clock=FakeClock())
        for i in range(5):
            c.put(str(i), {"i": i})
        self.assertIsNone(c.get("0"))
        self.assertEqual(c.get("4"), {"i": 4})

    def test_gate_one_lookup_at_a_time(self):
        with TempEnv() as tmp:
            pl = make(tmp, FakeTransport())
            pl._gate.acquire()
            try:
                with self.assertRaises(L.LookupRefused) as cm:
                    pl.lookup("tape")
                self.assertEqual(cm.exception.code, "busy")
                self.assertEqual(cm.exception.http_status, 429)
            finally:
                pl._gate.release()

    def test_rate_limit_stops_lookup(self):
        with TempEnv() as tmp:
            t = FakeTransport()
            pl = make(tmp, t, rate=L.RateLimiter(2, clock=FakeClock()))
            res = pl.lookup("tape")
            self.assertEqual(len(t.calls), 2)
            self.assertEqual(res["stopped"], "rate_limited")

    def test_rate_limiter_window(self):
        clock = FakeClock()
        rl = L.RateLimiter(6, clock=clock)
        self.assertTrue(all(rl.try_acquire() for _ in range(6)))
        self.assertFalse(rl.try_acquire())
        clock.t += 60
        self.assertTrue(rl.try_acquire())

    def test_error_responses_still_counted(self):
        with TempEnv() as tmp:
            t = FakeTransport([TimeoutError(), (500, None), (200, None), (200, {"shopping": []})])
            pl = make(tmp, t)
            res = pl.lookup("tape")
            self.assertEqual(len(t.calls), 4)
            self.assertEqual(pl.ledger.snapshot()["credits_used"], 8)
            self.assertEqual(res["calls_made"], 4)
            self.assertIsNone(res["stopped"])

    def test_failed_results_not_cached(self):
        with TempEnv() as tmp:
            t = FakeTransport([(500, None)] * 4)
            pl = make(tmp, t)
            pl.lookup("tape")
            pl.lookup("tape")
            self.assertEqual(len(t.calls), 8)

    def test_auth_failure_pauses(self):
        with TempEnv() as tmp:
            t = FakeTransport([(401, None)])
            pl = make(tmp, t)
            res = pl.lookup("tape")
            self.assertEqual(res["stopped"], "provider_auth")
            self.assertEqual(len(t.calls), 1)
            self.assertFalse(pl.status()["lookup_available"])

    def test_quota_pauses(self):
        with TempEnv() as tmp:
            pl = make(tmp, FakeTransport([(429, None)]))
            self.assertEqual(pl.lookup("tape")["stopped"], "provider_quota")
            self.assertFalse(pl.status()["lookup_available"])

    def test_unexpected_credit_cost_pauses(self):
        with TempEnv() as tmp:
            pl = make(tmp, FakeTransport([(200, {"shopping": ALL_THREE, "credits": 3})]))
            pl.lookup("tape")
            self.assertFalse(pl.status()["lookup_available"])
            self.assertEqual(pl.ledger.snapshot()["credits_used"], 3, "extra credit recorded")

    def test_expected_credit_cost_does_not_pause(self):
        with TempEnv() as tmp:
            pl = make(tmp, FakeTransport([(200, {"shopping": ALL_THREE, "credits": 2})]))
            pl.lookup("tape")
            self.assertTrue(pl.status()["lookup_available"])
            self.assertEqual(pl.ledger.snapshot()["credits_used"], 2)

    def test_unreadable_credit_report_pauses(self):
        with TempEnv() as tmp:
            pl = make(tmp, FakeTransport([(200, {"shopping": ALL_THREE, "credits": "??"})]))
            res = pl.lookup("tape")
            self.assertEqual(res["stopped"], "metering_paused")
            self.assertFalse(pl.status()["lookup_available"])

    def test_key_never_in_results_or_logs(self):
        with TempEnv() as tmp:
            t = FakeTransport([TimeoutError(), (500, None), (401, None)])
            pl = make(tmp, t)
            with self.assertLogs("price_lookup", level="DEBUG") as logs:
                logging.getLogger("price_lookup").debug("start")
                res = pl.lookup("tape")
            blob = json.dumps(res) + json.dumps(pl.status()) + "\n".join(logs.output)
            self.assertNotIn(FAKE_KEY, blob)


class LedgerTests(unittest.TestCase):
    def path(self, tmp):
        return tmp / "office-price-check" / cfg.LEDGER_FILENAME

    def test_created_and_persisted(self):
        with TempEnv() as tmp:
            led = L.CreditLedger(self.path(tmp), clock=FakeClock())
            self.assertTrue(self.path(tmp).exists())
            self.assertTrue(led.record_spend())
            again = L.CreditLedger(self.path(tmp), clock=FakeClock())
            self.assertEqual(again.snapshot()["credits_used"], 2)
            self.assertEqual(again.snapshot()["today_searches"], 1)

    def test_v1_ledger_upgraded_at_real_cost(self):
        with TempEnv() as tmp:
            p = self.path(tmp)
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({"version": 1, "trial_used": 1, "days": {"2026-12-15": 1}}))
            led = L.CreditLedger(p, clock=FakeClock())
            self.assertEqual(led.snapshot()["credits_used"], 2)
            self.assertFalse(led.snapshot()["paused"])
            on_disk = json.loads(p.read_text())
            self.assertEqual((on_disk["version"], on_disk["credits_used"]), (2, 2))

    def test_pause_survives_restart(self):
        with TempEnv() as tmp:
            led = L.CreditLedger(self.path(tmp), clock=FakeClock())
            led.pause("checked by a person later")
            again = L.CreditLedger(self.path(tmp), clock=FakeClock())
            self.assertEqual(again.check_can_spend(), "metering_paused")
            self.assertEqual(again.snapshot()["reason"], "checked by a person later")

    def test_no_volume_pauses(self):
        led = L.CreditLedger(None)
        self.assertEqual(led.check_can_spend(), "metering_paused")
        self.assertFalse(led.record_spend())

    def test_corrupt_ledger_pauses_and_is_not_overwritten(self):
        with TempEnv() as tmp:
            p = self.path(tmp)
            p.parent.mkdir(parents=True)
            p.write_text("{not json")
            led = L.CreditLedger(p)
            self.assertEqual(led.check_can_spend(), "metering_paused")
            self.assertTrue(led.snapshot()["paused"])
            self.assertEqual(p.read_text(), "{not json")

    def test_wrong_shape_pauses(self):
        with TempEnv() as tmp:
            p = self.path(tmp)
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({"version": 1, "trial_used": -3, "days": {}}))
            self.assertEqual(L.CreditLedger(p).check_can_spend(), "metering_paused")

    def test_write_failure_pauses(self):
        with TempEnv() as tmp:
            led = L.CreditLedger(self.path(tmp), clock=FakeClock())

            def boom(_):
                raise OSError("disk full")
            led._write = boom
            self.assertFalse(led.record_spend())
            self.assertEqual(led.check_can_spend(), "metering_paused")

    def test_trial_limit_keeps_reserve(self):
        with TempEnv() as tmp:
            p = self.path(tmp)
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({"version": 2, "credits_used": 188, "days": {}, "paused_reason": None}))
            led = L.CreditLedger(p, clock=FakeClock())
            self.assertIsNone(led.check_can_spend())
            self.assertTrue(led.record_spend())
            self.assertEqual(led.check_can_spend(), "trial_exhausted")  # 190 used, 10 kept back

    def test_day_limit(self):
        with TempEnv() as tmp:
            clock = FakeClock()
            led = L.CreditLedger(self.path(tmp), clock=clock)
            p = self.path(tmp)
            p.write_text(json.dumps({"version": 1, "trial_used": 80, "days": {led.today(): 80}}))
            led = L.CreditLedger(p, clock=clock)
            self.assertEqual(led.check_can_spend(), "day_limit")
            clock.t += 86400
            self.assertIsNone(led.check_can_spend())

    def test_lookup_stops_at_trial_limit(self):
        with TempEnv() as tmp:
            p = self.path(tmp)
            p.parent.mkdir(parents=True)
            p.write_text(json.dumps({"version": 2, "credits_used": 186, "days": {}, "paused_reason": None}))
            t = FakeTransport()
            pl = make(tmp, t)
            res = pl.lookup("tape")
            self.assertEqual(len(t.calls), 2)
            self.assertEqual(res["stopped"], "trial_exhausted")
            self.assertEqual(pl.ledger.snapshot()["credits_used"], 190)


if __name__ == "__main__":
    unittest.main()
