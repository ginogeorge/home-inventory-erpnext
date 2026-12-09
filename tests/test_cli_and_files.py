import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import Base

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from hinv.cli import run  # noqa: E402


class Cli(Base):
    def cli(self, *argv):
        out = []
        code = run(list(argv), backend=self.erp, cfg=self.cfg, today=self.st.today, out=out.append)
        return code, "\n".join(out)

    def test_read_commands(self):
        for argv, needle in ((("find", "drill"), "Cordless Drill 20V"), (("balance", "--warehouse", "B003"), "Spaghetti 1 lb"),
                             (("locations",), "Holiday Lights"), (("expiring", "--days", "30"), "Canned Tomatoes 28 oz")):
            code, text = self.cli(*argv)
            self.assertEqual(code, 0, argv)
            self.assertIn(needle, text)

    def test_json_flag(self):
        code, text = self.cli("--json", "expiring", "--days", "30")
        self.assertEqual(json.loads(text)["count"], 2)

    def test_apply_is_a_dry_run_unless_yes(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = Path(tmp) / "r.json"
            req.write_text(json.dumps({"mode": "add", "warehouse": "B001", "items": [{"item_name": "Claw Hammer", "qty": 1}]}))
            _, text = self.cli("apply", str(req))
            self.assertIn("dry run", text)
            self.assertEqual(self.erp.writes, 0)
            _, text = self.cli("apply", str(req), "--yes")
            self.assertIn("posted:", text)
            self.assertGreater(self.erp.writes, 0)

    def test_add_location_dry_run_then_yes(self):
        code, text = self.cli("add-location", "--room", "Attic", "--storage", "Shelf", "--level", "2", "--box", "auto")
        self.assertIn("dry run", text)
        self.assertEqual(self.erp.writes, 0)
        self.cli("add-location", "--room", "Attic", "--storage", "Shelf", "--level", "2", "--box", "auto", "--yes")
        self.assertIn("Attic Shelf L2 - SH", self.erp.warehouses)
        self.assertIn("B007 - SH", self.erp.warehouses)

    def test_errors_are_one_plain_line_and_exit_2(self):
        code, text = self.cli("balance", "--warehouse", "Nowhere")
        self.assertEqual(code, 2)
        self.assertTrue(text.startswith("hinv: No location 'Nowhere'"))

    def test_labels_command_prints_json_without_out(self):
        code, text = self.cli("labels", "--boxes", "B002")
        self.assertEqual(json.loads(text)[0]["code"], "B002 - SH")


class Files(unittest.TestCase):
    def test_server_script_is_up_to_date_and_runs_like_the_python_code(self):
        import build_server_script
        self.assertEqual((ROOT / "erpnext" / "server_script_identify.py").read_text(encoding="utf-8"), build_server_script.build())
        from hinv import identify as ident
        reply = json.loads((ROOT / "examples" / "sample_identify_reply.json").read_text(encoding="utf-8"))

        class Settings:
            enabled, model, effort = 1, "", "low"
            def get_password(self, field, raise_exception=False):
                return "test-key"

        sent = {}

        class Frappe:
            session = type("S", (), {"user": "Administrator"})()
            form_dict = {"image": "A" * 2000, "known": "[]", "barcodes": "[]", "width": 1568, "height": 1176}
            response = {}
            db = type("DB", (), {"get_all": staticmethod(lambda *a, **k: [])})
            get_doc = staticmethod(lambda name: Settings())
            @staticmethod
            def throw(m):
                raise RuntimeError(m)
            @staticmethod
            def make_post_request(url, json=None, headers=None):
                sent.update(url=url, headers=headers)
                return reply

        exec(compile((ROOT / "erpnext" / "server_script_identify.py").read_text(encoding="utf-8"), "server_script", "exec"),
             {"frappe": Frappe, "json": json})
        server = [ln["bbox"] for ln in Frappe.response["message"]["lines"]]
        python = [ident.bbox_to_1000(ln["bbox"], 1568, 1176) for ln in ident.parse_reply(reply)["lines"]]
        self.assertEqual(server, python)                                 # same conversion in both places
        self.assertEqual(sent["headers"]["x-api-key"], "test-key")

    def test_settings_doctype_has_a_password_field_for_the_key(self):
        doc = json.loads((ROOT / "erpnext" / "home_inventory_settings.json").read_text(encoding="utf-8"))
        key = next(f for f in doc["fields"] if f["fieldname"] == "anthropic_api_key")
        self.assertEqual((doc["issingle"], key["fieldtype"]), (1, "Password"))
        self.assertEqual([p["role"] for p in doc["permissions"]], ["System Manager"])

    @unittest.skipUnless(shutil.which("node"), "node is optional")
    def test_screen_passes_node_check(self):
        r = subprocess.run(["node", "--check", str(ROOT / "erpnext" / "home_inventory_page.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_screen_has_one_place_to_edit_and_no_post_without_confirm(self):
        js = (ROOT / "erpnext" / "home_inventory_page.js").read_text(encoding="utf-8")
        self.assertIn("const CO = 'Sample Home';", js)
        self.assertIn("const ABBR = 'SH';", js)
        self.assertEqual(js.count("function moveDialog("), 1)            # the two dialogs have different names
        self.assertIn("Nothing is posted until you press Confirm", js)
        self.assertIn("ADAPTED FROM A WORKING SETUP", js)

    def test_sample_files_agree(self):
        house = json.loads((ROOT / "sample_data" / "sample_house.json").read_text(encoding="utf-8"))
        self.assertEqual((house["company"], house["abbr"]), ("Sample Home", "SH"))
        from hinv.identify import gs1_valid
        for entry in house["stock"]:
            for it in entry["items"]:
                if it.get("barcode"):
                    self.assertTrue(gs1_valid(it["barcode"]), it["barcode"])
                    self.assertTrue(it["barcode"].startswith("2"))


class PrivacyScan(unittest.TestCase):
    def test_barcodes_are_not_card_numbers_but_card_numbers_still_fail(self):
        import privacy_scan
        ok = privacy_scan.scan_text("a", '"barcode": "2000000000015"', [])
        self.assertEqual([h for h in ok if h.level == "BLOCK"], [])
        bad = privacy_scan.scan_text("a", "card 4111 1111 1111 1111", [])  # privacy-ok: deliberate test data
        self.assertEqual([h.kind for h in bad if h.level == "BLOCK"], ["card_like_number"])
        bad2 = privacy_scan.scan_text("a", "contact: someone@real-domain.org host 10.1.2.3", [])  # privacy-ok: deliberate test data
        self.assertEqual(sorted(h.kind for h in bad2 if h.level == "BLOCK"), ["email", "ipv4"])


if __name__ == "__main__":
    unittest.main()



class ReportSqlTest(unittest.TestCase):
    def test_report_sql_starts_with_select(self):
        # Frappe refuses a Query Report whose query does not start with SELECT (check_safe_sql_query),
        # so the file must not open with a comment. Found on a test site, 2026-12-09.
        from pathlib import Path
        sql = (Path(__file__).resolve().parent.parent / "erpnext" / "home_stock_detail.sql").read_text(encoding="utf-8")
        self.assertTrue(sql.strip().lower().startswith("select"))
