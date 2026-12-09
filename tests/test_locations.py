import unittest

from helpers import Base, empty

from hinv.config import HinvError
from hinv.locations import Tree, level_name, plan_add_location


class Naming(unittest.TestCase):
    def test_level_numbers(self):
        self.assertEqual(level_name(3), "L3")
        self.assertEqual(level_name("3"), "L3")
        self.assertEqual(level_name("L3"), "L3")
        self.assertEqual(level_name("Top"), "Top")

    def test_bad_names_are_refused(self):
        erp, st, cfg = empty()
        for bad in ("", "x" * 41, "-lead", "semi;colon", "slash/name"):
            with self.assertRaises(HinvError, msg=bad):
                plan_add_location(st.tree(), "Garage", box=bad)

    def test_warehouse_names_carry_the_abbreviation(self):
        erp, st, cfg = empty()
        plan = plan_add_location(st.tree(), "Garage", "Rack 1", 3, "auto")
        names = [d["warehouse_name"] for d in plan.docs]
        self.assertEqual(names, ["Garage", "Garage Rack 1", "Garage Rack 1 L3", "B001"])
        self.assertEqual(plan.labels[0]["code"], "B001 - SH")
        self.assertEqual(plan.labels[0]["where"], "Garage > Rack 1 > L3")

    def test_level_needs_storage(self):
        erp, st, cfg = empty()
        with self.assertRaises(HinvError):
            plan_add_location(st.tree(), "Garage", level=2, box="auto")

    def test_dry_run_creates_nothing(self):
        erp, st, cfg = empty()
        r = st.add_location("Garage", "Rack 1", 3, "auto")
        self.assertTrue(r["dry_run"])
        self.assertEqual(erp.writes, 0)
        self.assertEqual(len(r["payloads"]), 4)


class Uniqueness(Base):
    def test_auto_numbering_continues(self):
        r = self.st.add_location("Basement", "Metal Shelf", 3, "auto")
        self.assertEqual(r["labels"][0]["box"], "B007")

    def test_clash_is_refused_and_says_where(self):
        with self.assertRaises(HinvError) as cm:
            self.st.add_location("Basement", "Metal Shelf", 3, "b001")
        self.assertIn("Garage > Rack 1 > L1 > B001", str(cm.exception))

    def test_same_box_same_place_is_a_noop(self):
        r = self.st.add_location("Garage", "Rack 1", 1, "B001")
        self.assertEqual(r["would_create"], [])
        self.assertIn("nothing to change", r["notes"][0])

    def test_box_name_cannot_reuse_a_room(self):
        with self.assertRaises(HinvError):
            self.st.add_location("Garage", "Rack 1", 1, "Garage")

    def test_loose_makes_an_open_spot(self):
        r = self.st.add_location("Garage", "Rack 1", 4, loose=True)
        self.assertEqual(r["would_create"][-1], "Garage Rack 1 L4 Open")
        self.assertEqual(r["labels"][0]["box"], "Garage Rack 1 L4 Open")

    def test_paths_and_leaves(self):
        tree = self.st.tree()
        self.assertEqual(tree.path("B001 - SH"), "Garage > Rack 1 > L1 > B001")
        self.assertEqual(tree.path("Garage Metal Shelf L1 Open - SH"), "Garage > Metal Shelf > L1 > Open")
        self.assertTrue(tree.is_leaf("B001 - SH"))
        self.assertFalse(tree.is_leaf("Garage Rack 1 L1 - SH"))
        self.assertEqual(len(tree.places()), 8)

    def test_stock_only_in_leaf_locations(self):
        with self.assertRaises(HinvError) as cm:
            self.st.apply("add", "Garage Rack 1 L1", [{"item_name": "Hammer", "qty": 1}])
        self.assertIn("Stock sits only in a box", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
