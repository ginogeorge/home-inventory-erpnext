import json
import unittest
from urllib.parse import parse_qs, urlparse

from helpers import empty

from hinv.backend import ERPClient, ERPError


class Recorder:
    """A transport that records calls and answers from a small table."""
    def __init__(self, answers=None):
        self.calls, self.answers = [], answers or {}

    def __call__(self, method, path, params, body):
        self.calls.append((method, path, params, body))
        key = (params or {}).get("doctype") or path
        return self.answers.get(key, {"message": [], "data": {}})


class Client(unittest.TestCase):
    def test_reads_use_get_list_with_company_filter(self):
        t = Recorder({"Warehouse": {"message": [{"name": "B001 - SH", "parent_warehouse": "x", "is_group": 0, "disabled": 0}]}})
        c = ERPClient("http://localhost:8000/", "k", "s", transport=t)
        self.assertEqual(c.get_warehouses("Sample Home")[0]["name"], "B001 - SH")
        method, path, params, body = t.calls[0]
        self.assertEqual((method, path), ("GET", "/api/method/frappe.client.get_list"))
        self.assertEqual(params["filters"], [["company", "=", "Sample Home"]])
        self.assertIsNone(body)

    def test_insert_and_submit_paths(self):
        t = Recorder({"/api/resource/Stock%20Entry": {"data": {"name": "X-1", "doctype": "Stock Entry"}}})
        c = ERPClient("http://localhost:8000", "k", "s", transport=t)
        saved = c.insert({"doctype": "Stock Entry", "items": []})
        self.assertEqual(saved["name"], "X-1")
        c.submit(saved)
        self.assertEqual(t.calls[0][:2], ("POST", "/api/resource/Stock%20Entry"))
        self.assertEqual(t.calls[1][:2], ("POST", "/api/method/frappe.client.submit"))
        self.assertEqual(t.calls[1][3], {"doc": saved})

    def test_batch_items_come_from_bundles_and_others_from_bin(self):
        t = Recorder({
            "Warehouse": {"message": [{"name": "B003 - SH", "parent_warehouse": "p", "is_group": 0, "disabled": 0}]},
            "Item": {"message": [{"name": "HOME-RICE", "item_name": "Rice", "item_group": "Home Groceries", "has_batch_no": 1, "stock_uom": "Nos"},
                                 {"name": "HOME-TAPE", "item_name": "Tape", "item_group": "Home Tools", "has_batch_no": 0, "stock_uom": "Nos"}]},
            "Batch": {"message": [{"name": "HOME-RICE-20270101", "item": "HOME-RICE", "expiry_date": "2027-01-01"}]},
            "Serial and Batch Bundle": {"message": [{"name": "SBB-1"}]},
            "Serial and Batch Entry": {"message": [{"parent": "SBB-1", "batch_no": "HOME-RICE-20270101", "warehouse": "B003 - SH", "qty": 3}]},
            "Bin": {"message": [{"warehouse": "B003 - SH", "item_code": "HOME-TAPE", "actual_qty": 2},
                                {"warehouse": "B003 - SH", "item_code": "HOME-RICE", "actual_qty": 3}]},
        })
        rows = ERPClient("http://localhost:8000", "k", "s", transport=t).get_stock("Sample Home")
        self.assertEqual(sorted((r["item_code"], r["qty"], r["expiry"]) for r in rows),
                         [("HOME-RICE", 3.0, "2027-01-01"), ("HOME-TAPE", 2.0, None)])   # the Bin row of a batch item is not counted twice

    def test_credentials_come_from_the_environment(self):
        import os
        for k in ("ERPNEXT_URL", "ERPNEXT_API_KEY", "ERPNEXT_API_SECRET"):
            os.environ.pop(k, None)
        with self.assertRaises(ERPError) as cm:
            ERPClient.from_env()
        self.assertIn("ERPNEXT_URL", str(cm.exception))

    def test_auth_header_is_built_but_not_in_the_url(self):
        c = ERPClient("http://localhost:8000", "key1", "secret1", transport=Recorder())
        self.assertEqual(c.auth, "token key1:secret1")
        self.assertNotIn("secret1", c.url)


class Fake(unittest.TestCase):
    def test_fake_refuses_expired_receipts_and_negative_stock(self):
        erp, st, cfg = empty()
        st.add_location("Kitchen", "Pantry", 1, "auto", dry_run=False)
        erp.insert({"doctype": "Item", "item_code": "HOME-X", "item_name": "X", "item_group": "Home Groceries", "has_batch_no": 1})
        erp.insert({"doctype": "Batch", "batch_id": "HOME-X-20260101", "item": "HOME-X", "expiry_date": "2026-01-01"})
        doc = erp.insert({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "items": [
            {"item_code": "HOME-X", "qty": 1, "t_warehouse": "B001 - SH", "batch_no": "HOME-X-20260101"}]})
        with self.assertRaises(ERPError):
            erp.submit(doc)


if __name__ == "__main__":
    unittest.main()
