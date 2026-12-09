import datetime as dt
import unittest

from helpers import TODAY, Base, empty

from hinv.config import HinvError
from hinv.stock import Stock, batch_id, bag_line


class Modes(Base):
    def test_dry_run_is_the_default_and_writes_nothing(self):
        r = self.st.apply("add", "B001", [{"item_name": "Claw Hammer 16 oz", "group": "tools", "qty": 1}])
        self.assertTrue(r["dry_run"])
        self.assertEqual(self.erp.writes, 0)
        self.assertEqual([p["doctype"] for p in r["payloads"]], ["Item", "Stock Entry"])
        self.assertEqual(r["payloads"][1]["stock_entry_type"], "Material Receipt")
        self.assertEqual(r["posted"], [])
        self.assertNotIn(("Claw Hammer 16 oz", None), self.balance("B001"))

    def test_add_posts_a_material_receipt(self):
        self.st.apply("add", "B001", [{"item_name": "Tape Measure 25 ft", "qty": 1}], dry_run=False)
        self.assertEqual(self.balance("B001")[("Tape Measure 25 ft", None)], 3)
        self.assertEqual(self.erp.docs[-1]["stock_entry_type"], "Material Receipt")

    def test_remove_posts_a_material_issue(self):
        r = self.st.apply("remove", "B001", [{"item_name": "Tape Measure 25 ft", "qty": 1}])
        self.assertEqual(r["payloads"][0]["stock_entry_type"], "Material Issue")
        self.assertEqual(r["payloads"][0]["items"][0]["s_warehouse"], "B001 - SH")
        self.st.apply("remove", "B001", [{"item_name": "Tape Measure 25 ft", "qty": 1}], dry_run=False)
        self.assertEqual(self.balance("B001")[("Tape Measure 25 ft", None)], 1)

    def test_remove_more_than_there_is_is_refused(self):
        with self.assertRaises(HinvError):
            self.st.apply("remove", "B001", [{"item_name": "Tape Measure 25 ft", "qty": 5}])

    def test_set_is_a_stock_reconciliation(self):
        r = self.st.apply("set", "B001", [{"item_name": "Tape Measure 25 ft", "qty": 7}])
        self.assertEqual(r["payloads"][0]["doctype"], "Stock Reconciliation")
        self.st.apply("set", "B001", [{"item_name": "Tape Measure 25 ft", "qty": 7}], dry_run=False)
        self.assertEqual(self.balance("B001")[("Tape Measure 25 ft", None)], 7)
        self.assertEqual(self.balance("B001")[("Cordless Drill 20V", None)], 1)   # others untouched

    def test_full_recount_zeroes_what_is_not_listed(self):
        self.st.apply("set", "B001", [{"item_name": "Tape Measure 25 ft", "qty": 2}], full_recount=True, dry_run=False)
        self.assertEqual(list(self.balance("B001")), [("Tape Measure 25 ft", None)])

    def test_unknown_mode_and_box(self):
        with self.assertRaises(HinvError):
            self.st.apply("move", "B001", [{"item_name": "x", "qty": 1}])
        with self.assertRaises(HinvError):
            self.st.apply("add", "B999", [{"item_name": "x", "qty": 1}])

    def test_zero_or_negative_qty_refused(self):
        for q in (0, -1):
            with self.assertRaises(HinvError):
                self.st.apply("add", "B001", [{"item_name": "Tape Measure 25 ft", "qty": q}])


class Matching(Base):
    def test_match_order_code_barcode_name_then_new(self):
        items = self.erp.get_items()
        drill = next(i for i in items if i["item_name"] == "Cordless Drill 20V")
        m = Stock.match_item
        self.assertEqual(m({"item_code": drill["name"], "item_name": "zzz"}, items)["name"], drill["name"])
        self.assertEqual(m({"barcode": "2000000000015", "item_name": "zzz"}, items)["name"], drill["name"])
        self.assertEqual(m({"item_name": "Cordless Drill 20V"}, items)["name"], drill["name"])
        self.assertIsNone(m({"item_name": "Cordless Drill 18V"}, items))

    def test_new_item_code_is_home_dash_name(self):
        r = self.st.apply("add", "B001", [{"item_name": "Claw Hammer 16 oz", "qty": 1}])
        self.assertEqual(r["new_items"], ["HOME-CLAW-HAMMER-16-OZ"])

    def test_existing_item_is_not_created_twice(self):
        r = self.st.apply("add", "B001", [{"item_name": "Painter's Tape", "qty": 1}])
        self.assertEqual(r["new_items"], [])

    def test_same_new_name_twice_is_one_item(self):
        r = self.st.apply("add", "B001", [{"item_name": "Hammer", "qty": 1}, {"item_name": "Hammer", "qty": 2}])
        self.assertEqual(r["new_items"], ["HOME-HAMMER"])
        self.assertEqual(r["payloads"][-1]["items"][0]["qty"], 3)

    def test_bag_line_has_qty_one_and_a_rough_count(self):
        ln = bag_line("Brass Pins Bag", 200)
        self.assertEqual(ln["qty"], 1)
        self.assertIn("about 200", ln["notes"])
        r = self.st.apply("add", "B002", [ln])
        self.assertEqual(r["payloads"][-1]["items"][0]["qty"], 1)


class Expiry(Base):
    def test_grocery_without_expiry_is_refused(self):
        with self.assertRaises(HinvError) as cm:
            self.st.apply("add", "B003", [{"item_name": "Rice 2 lb", "group": "groceries", "qty": 1}])
        self.assertIn("expiry", str(cm.exception))

    def test_shelf_life_days_is_accepted(self):
        r = self.st.apply("add", "B003", [{"item_name": "Rice 2 lb", "group": "groceries", "qty": 1, "shelf_life_days": 365}])
        batch = next(d for d in r["payloads"] if d["doctype"] == "Batch")
        self.assertEqual(batch["expiry_date"], "2028-01-01")
        self.assertEqual(batch["batch_id"], "HOME-RICE-2-LB-20280101")

    def test_new_grocery_item_is_batch_and_expiry_tracked(self):
        r = self.st.apply("add", "B003", [{"item_name": "Rice 2 lb", "group": "groceries", "qty": 1, "expiry": "2027-05-05"}])
        item = r["payloads"][0]
        self.assertEqual((item["has_batch_no"], item["has_expiry_date"], item["create_new_batch"]), (1, 1, 0))
        self.assertEqual(r["payloads"][-1]["items"][0]["batch_no"], "HOME-RICE-2-LB-20270505")

    def test_expired_batch_is_refused_on_add_and_set(self):
        for mode in ("add", "set"):
            with self.assertRaises(HinvError) as cm:
                self.st.apply(mode, "B003", [{"item_name": "Spaghetti 1 lb", "qty": 1, "expiry": "2026-12-31"}])
            self.assertIn("already passed", str(cm.exception))

    def test_expiry_on_a_non_grocery_is_refused(self):
        with self.assertRaises(HinvError):
            self.st.apply("add", "B001", [{"item_name": "Tape Measure 25 ft", "qty": 1, "expiry": "2027-05-05"}])

    def test_bad_date_text(self):
        with self.assertRaises(HinvError):
            self.st.apply("add", "B003", [{"item_name": "Spaghetti 1 lb", "qty": 1, "expiry": "next week"}])

    def test_same_item_two_dates_two_batches(self):
        self.assertEqual(self.balance("B003")[("Canned Tomatoes 28 oz", "2027-01-12")], 4)
        self.assertEqual(self.balance("B003")[("Canned Tomatoes 28 oz", "2027-09-30")], 4)
        self.assertEqual(batch_id("HOME-X", dt.date(2027, 3, 4)), "HOME-X-20270304")

    def test_remove_takes_earliest_expiry_first(self):
        r = self.st.apply("remove", "B003", [{"item_name": "Canned Tomatoes 28 oz", "qty": 5}])
        rows = r["payloads"][0]["items"]
        self.assertEqual([(x["batch_no"], x["qty"]) for x in rows],
                         [("HOME-CANNED-TOMATOES-28-OZ-20270112", 4.0), ("HOME-CANNED-TOMATOES-28-OZ-20270930", 1.0)])

    def test_remove_with_a_date_takes_that_batch(self):
        r = self.st.apply("remove", "B003", [{"item_name": "Canned Tomatoes 28 oz", "qty": 2, "expiry": "2027-09-30"}])
        self.assertEqual(r["payloads"][0]["items"][0]["batch_no"], "HOME-CANNED-TOMATOES-28-OZ-20270930")
        with self.assertRaises(HinvError):
            self.st.apply("remove", "B003", [{"item_name": "Canned Tomatoes 28 oz", "qty": 2, "expiry": "2030-01-01"}])

    def test_an_expired_batch_can_still_be_thrown_out(self):
        later = Stock(self.erp, self.cfg, dt.date(2027, 3, 1))     # Jan batches are now past
        r = later.apply("remove", "B003", [{"item_name": "Spaghetti 1 lb", "qty": 3}], dry_run=False)
        self.assertTrue(r["posted"])
        self.assertNotIn(("Spaghetti 1 lb", "2027-01-20"), self.balance("B003"))

    def test_expiring_report(self):
        rep = self.st.expiring(30)
        self.assertEqual([r["item_name"] for r in rep["rows"]], ["Canned Tomatoes 28 oz", "Spaghetti 1 lb"])
        self.assertEqual(rep["rows"][0]["days_left"], 11)
        self.assertEqual(rep["expired"], 0)
        later = Stock(self.erp, self.cfg, dt.date(2027, 2, 1)).expiring(7)
        self.assertEqual((later["count"], later["expired"]), (2, 2))
        self.assertTrue(later["rows"][0]["expired"])
        self.assertEqual(self.st.expiring(365)["count"], 5)


class Reads(Base):
    def test_find_balance_locations(self):
        self.assertEqual([r["path"] for r in self.st.find("DRILL")], ["Garage > Rack 1 > L1 > B001"])
        self.assertEqual(len(self.st.balance()), 15)
        self.assertEqual(len(self.st.balance("Garage Rack 1 L1")), 3)    # a group includes what is under it
        tree = {r["label"]: (r["items"], r["units"]) for r in self.st.locations() if r["leaf"]}
        self.assertEqual(tree["B003"], (2, 11.0))
        with self.assertRaises(HinvError):
            self.st.find("  ")

    def test_company_abbreviation_is_configurable(self):
        from hinv.config import Config
        c = Config(company="Other Home", abbr="OH")
        self.assertEqual(c.wh("Garage"), "Garage - OH")
        self.assertEqual(c.base("Garage - OH"), "Garage")


if __name__ == "__main__":
    unittest.main()
