import json
import unittest

from helpers import FakeClock, RunningServer, TempEnv

import member_prices as MP
import test_server


class StoreTests(unittest.TestCase):
    def test_save_read_clear_and_persist(self):
        with TempEnv() as tmp:
            clock = FakeClock()
            path = tmp / "office-price-check" / MP.FILENAME
            st = MP.MemberPriceStore(path, clock=clock)
            self.assertEqual(st.get("Copy Paper")["prices"], {"costco": None, "sams": None})
            out = st.set("  Copy   PAPER ", "costco", 49.999)
            self.assertEqual(out["item"], "copy paper")
            self.assertEqual(out["prices"]["costco"]["price"], 50.0)
            self.assertFalse(out["prices"]["costco"]["stale"])
            self.assertIsNone(out["prices"]["sams"])
            # a fresh store reads it back from disk
            again = MP.MemberPriceStore(path, clock=clock)
            self.assertEqual(again.get("copy paper")["prices"]["costco"]["price"], 50.0)
            # older than 30 days -> still returned, flagged stale
            clock.t += 31 * 86400
            self.assertTrue(again.get("copy paper")["prices"]["costco"]["stale"])
            again.set("copy paper", "costco", None)
            self.assertEqual(json.loads(path.read_text())["items"], {})

    def test_rejects_bad_input(self):
        with TempEnv() as tmp:
            st = MP.MemberPriceStore(tmp / "m.json")
            for args, code in ((("x", "walmart", 5), "bad_retailer"), (("x", "costco", 0), "bad_price"),
                               (("x", "costco", -1), "bad_price"), (("x", "costco", True), "bad_price"),
                               (("x", "costco", "5"), "bad_price"), (("", "costco", 5), "bad_item"),
                               (("y" * 121, "costco", 5), "bad_item")):
                with self.assertRaises(MP.MemberPriceError) as cm:
                    st.set(*args)
                self.assertEqual(cm.exception.code, code)

    def test_unreadable_file_is_never_overwritten(self):
        with TempEnv() as tmp:
            p = tmp / "m.json"
            p.write_text("{not json")
            st = MP.MemberPriceStore(p)
            with self.assertRaises(MP.MemberPriceError) as cm:
                st.set("paper", "costco", 5)
            self.assertEqual(cm.exception.http_status, 503)
            self.assertEqual(p.read_text(), "{not json")

    def test_no_volume_means_unavailable(self):
        st = MP.MemberPriceStore(None)
        with self.assertRaises(MP.MemberPriceError) as cm:
            st.get("paper")
        self.assertEqual(cm.exception.code, "unavailable")


class EndpointTests(unittest.TestCase):
    def test_get_and_post(self):
        with TempEnv() as tmp:
            store = MP.MemberPriceStore(tmp / "m.json", clock=FakeClock())
            with RunningServer(test_server.app_with(tmp, member_prices=store)) as s:
                st, _, raw, _ = s.request("POST", "/api/member-prices",
                                          {"q": "Copy paper", "retailer": "sams", "price": 41.5})
                self.assertEqual(st, 200)
                st, _, raw, _ = s.request("GET", "/api/member-prices?q=copy%20paper")
                self.assertEqual(st, 200)
                self.assertEqual(json.loads(raw)["prices"]["sams"]["price"], 41.5)
                st, _, raw, _ = s.request("POST", "/api/member-prices",
                                          {"q": "copy paper", "retailer": "target", "price": 1})
                self.assertEqual(st, 400)
                st, _, _, _ = s.request("POST", "/api/member-prices",
                                        {"q": "copy paper", "retailer": "sams", "price": 1},
                                        headers={"Origin": "https://evil.example"})
                self.assertEqual(st, 403)

    def test_missing_store_is_503(self):
        with TempEnv() as tmp, RunningServer(test_server.app_with(tmp)) as s:
            st, _, _, _ = s.request("GET", "/api/member-prices?q=x")
            self.assertEqual(st, 503)


if __name__ == "__main__":
    unittest.main()
