import json
import unittest

from helpers import FakeClock, RunningServer, TempEnv

import orders as O
import test_server


def store(tmp, clock=None, per_order=None, monthly=None):
    return O.OrderStore(tmp / "office-price-check" / O.FILENAME, clock=clock or FakeClock(),
                        limits=lambda: {"per_order": per_order, "monthly": monthly})


REQ = {"item": "copy paper 10 ream", "retailer": "walmart", "price": 58.94, "quantity": 2,
       "requested_by": "Pat", "note": "for the front office"}


class StoreTests(unittest.TestCase):
    def test_full_life_cycle_and_persistence(self):
        with TempEnv() as tmp:
            st = store(tmp)
            o = st.create(dict(REQ))
            self.assertEqual((o["id"], o["status"], o["total"]), (1, "requested", 117.88))
            st.update({"id": 1, "action": "approve", "by": "Lee"})
            st.update({"id": 1, "action": "ordered", "by": "Lee", "final_total": 121.5})
            o = st.update({"id": 1, "action": "received", "by": "Pat"})
            self.assertEqual(o["status"], "received")
            self.assertEqual([h["status"] for h in o["history"]], ["requested", "approved", "ordered", "received"])
            again = store(tmp)
            s = again.summary()
            self.assertEqual(s["orders"][0]["final_total"], 121.5)
            self.assertEqual(s["month"]["spent"], 121.5)
            self.assertEqual(again.create(dict(REQ))["id"], 2)

    def test_state_rules(self):
        with TempEnv() as tmp:
            st = store(tmp)
            st.create(dict(REQ))
            for action in ("ordered", "received"):
                with self.assertRaises(O.OrderError) as cm:
                    st.update({"id": 1, "action": action, "by": "Lee"})
                self.assertEqual(cm.exception.code, "bad_state")
            st.update({"id": 1, "action": "cancel", "by": "Lee"})
            with self.assertRaises(O.OrderError):
                st.update({"id": 1, "action": "approve", "by": "Lee"})
            with self.assertRaises(O.OrderError) as cm:
                st.update({"id": 99, "action": "approve", "by": "Lee"})
            self.assertEqual(cm.exception.code, "not_found")
            with self.assertRaises(O.OrderError) as cm:
                st.update({"id": 1, "action": "approve", "by": " "})
            self.assertEqual(cm.exception.code, "bad_by")

    def test_limits(self):
        with TempEnv() as tmp:
            st = store(tmp, per_order=100, monthly=150)
            st.create(dict(REQ))                                  # 117.88 > 100
            with self.assertRaises(O.OrderError) as cm:
                st.update({"id": 1, "action": "approve", "by": "Lee"})
            self.assertEqual(cm.exception.code, "over_order_limit")
            st.create(dict(REQ, quantity=1))                      # 58.94
            st.create(dict(REQ, quantity=1))
            st.create(dict(REQ, quantity=1))
            st.update({"id": 2, "action": "approve", "by": "Lee"})
            st.update({"id": 3, "action": "approve", "by": "Lee"})   # 117.88 this month
            with self.assertRaises(O.OrderError) as cm:
                st.update({"id": 4, "action": "approve", "by": "Lee"})  # would be 176.82
            self.assertEqual(cm.exception.code, "over_monthly_limit")
            # cancelled orders stop counting
            st.update({"id": 3, "action": "cancel", "by": "Lee"})
            st.update({"id": 4, "action": "approve", "by": "Lee"})

    def test_new_month_resets_spend(self):
        with TempEnv() as tmp:
            clock = FakeClock()
            st = store(tmp, clock=clock, monthly=100)
            st.create(dict(REQ, quantity=1))
            st.update({"id": 1, "action": "approve", "by": "Lee"})
            clock.t += 40 * 86400
            self.assertEqual(st.summary()["month"]["spent"], 0)

    def test_rejects_bad_requests(self):
        with TempEnv() as tmp:
            st = store(tmp)
            for change, code in (({"retailer": "amazon"}, "bad_retailer"), ({"price": 0}, "bad_price"),
                                 ({"price": "5"}, "bad_price"), ({"quantity": 0}, "bad_quantity"),
                                 ({"quantity": 1.5}, "bad_quantity"), ({"quantity": True}, "bad_quantity"),
                                 ({"item": ""}, "bad_item"), ({"requested_by": ""}, "bad_requested_by"),
                                 ({"note": "x" * 301}, "bad_note")):
                with self.assertRaises(O.OrderError) as cm:
                    st.create(dict(REQ, **change))
                self.assertEqual(cm.exception.code, code)

    def test_unreadable_file_is_never_overwritten(self):
        with TempEnv() as tmp:
            p = tmp / "office-price-check" / O.FILENAME
            p.parent.mkdir(parents=True)
            p.write_text("[]")
            st = store(tmp)
            with self.assertRaises(O.OrderError) as cm:
                st.create(dict(REQ))
            self.assertEqual(cm.exception.http_status, 503)
            self.assertEqual(p.read_text(), "[]")

    def test_env_limits(self):
        with TempEnv(ORDER_LIMIT_PER_ORDER="$1,000", ORDER_LIMIT_MONTHLY=""):
            self.assertEqual(O.env_limits(), {"per_order": 1000.0, "monthly": None})
        with TempEnv(ORDER_LIMIT_PER_ORDER="abc", ORDER_LIMIT_MONTHLY="-5"):
            self.assertEqual(O.env_limits(), {"per_order": None, "monthly": None})


class EndpointTests(unittest.TestCase):
    def test_endpoints(self):
        with TempEnv() as tmp:
            with RunningServer(test_server.app_with(tmp, orders=store(tmp, per_order=500))) as s:
                st, _, raw, _ = s.request("POST", "/api/orders", dict(REQ))
                self.assertEqual(st, 200)
                st, _, raw, _ = s.request("POST", "/api/orders/update", {"id": 1, "action": "approve", "by": "Lee"})
                self.assertEqual((st, json.loads(raw)["status"]), (200, "approved"))
                st, _, raw, _ = s.request("GET", "/api/orders")
                d = json.loads(raw)
                self.assertEqual((d["limits"]["per_order"], d["month"]["spent"]), (500, 117.88))
                st, _, _, _ = s.request("POST", "/api/orders", dict(REQ),
                                        headers={"Origin": "https://evil.example"})
                self.assertEqual(st, 403)

    def test_missing_store_is_503(self):
        with TempEnv() as tmp, RunningServer(test_server.app_with(tmp)) as s:
            st, _, _, _ = s.request("GET", "/api/orders")
            self.assertEqual(st, 503)


if __name__ == "__main__":
    unittest.main()
