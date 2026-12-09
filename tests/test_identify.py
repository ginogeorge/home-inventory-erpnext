import json
import tempfile
import unittest
from pathlib import Path

from helpers import Base

from hinv import identify as ident
from hinv.cli import run
from hinv.config import HinvError

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "examples" / "sample_identify_reply.json"
BARCODE = "2000000000053"   # a valid EAN-13 in the internal-use range


def mk(payload: str) -> str:
    d = [int(c) for c in payload]
    return payload + str((10 - sum(x * (3 if i % 2 == 0 else 1) for i, x in enumerate(reversed(d))) % 10) % 10)


class CheckDigits(unittest.TestCase):
    def test_valid_codes(self):
        # EAN-13, EAN-8 and UPC-A, all built from the internal-use prefix 2
        for code, length in ((mk("200000000001"), 13), (mk("2000001"), 8), (mk("20000000000"), 12)):
            self.assertEqual(len(code), length)
            self.assertTrue(ident.gs1_valid(code), code)

    def test_wrong_digit_or_length_or_text(self):
        good = mk("200000000001")
        bad = good[:-1] + str((int(good[-1]) + 1) % 10)
        for code in (bad, "12345", "20000000000", "ABCDEFGHIJKLM", "", good + " "):
            self.assertFalse(ident.gs1_valid(code), code)

    def test_only_valid_decoder_codes_count(self):
        good = mk("200000000001")
        bad = good[:-1] + str((int(good[-1]) + 1) % 10)
        self.assertEqual(ident.valid_barcodes([good, bad, good, {"text": mk("2000001")}]), [good, mk("2000001")])


class Boxes(unittest.TestCase):
    def test_pixels_to_1000_units(self):
        self.assertEqual(ident.bbox_to_1000([392, 294, 1176, 882], 1568, 1176), [250, 250, 750, 750])

    def test_clamped_and_ordered(self):
        self.assertEqual(ident.bbox_to_1000([-50, 1300, 2000, 600], 1000, 1000), [0, 600, 1000, 1000])
        self.assertEqual(ident.bbox_to_1000([800, 900, 100, 200]), [100, 200, 800, 900])

    def test_missing_or_broken_box_means_whole_photo(self):
        for bb in (None, [], [1, 2, 3], "x", [1, 2, "a", 4]):
            self.assertEqual(ident.bbox_to_1000(bb, 100, 100), [0, 0, 1000, 1000])


class LooksLike(unittest.TestCase):
    def test_same_product_other_words(self):
        self.assertGreater(ident.looks_like("Tomatoes Canned 28 oz", "Canned Tomatoes 28 oz"), 0)
        self.assertGreater(ident.looks_like("Batteries AA 24 Pack", "AA Batteries 24-pack"), 0)    # order and filler ignored
        self.assertGreater(ident.looks_like("Wood Screw", "Wood Screws"), 0)                       # plural ignored

    def test_different_sizes_or_models_differ(self):
        self.assertEqual(ident.looks_like("Peanut Butter 16 oz", "Peanut Butter 28 oz"), 0)
        self.assertEqual(ident.looks_like("USB Flash Drive 1GB", "USB Flash Drive 2GB"), 0)

    def test_different_things_differ(self):
        self.assertEqual(ident.looks_like("Claw Hammer", "Tape Measure"), 0)
        self.assertEqual(ident.looks_like("", "Tape Measure"), 0)


class Image(unittest.TestCase):
    def test_png_and_jpeg_sizes(self):
        import struct
        png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", 640, 480) + b"\x08\x02\x00\x00\x00"
        self.assertEqual(ident.sniff(png), ("image/png", 640, 480))
        jpg = b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 4) + b"ab" + b"\xff\xc0" + struct.pack(">HBHH", 11, 8, 300, 400) + b"\x00" * 8
        self.assertEqual(ident.sniff(jpg), ("image/jpeg", 400, 300))

    def test_heic_is_refused_with_advice(self):
        with self.assertRaises(HinvError) as cm:
            ident.sniff(b"\x00\x00\x00\x18ftypheic" + b"\x00" * 20)
        self.assertIn("JPEG", str(cm.exception))


class Request(unittest.TestCase):
    def test_request_has_image_schema_and_default_model(self):
        spec = ident.load_spec()
        body = ident.build_request(spec, b"\xff\xd8abc", "image/jpeg", "prompt")
        self.assertEqual(body["model"], "claude-opus-5-5")
        self.assertEqual(body["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(body["messages"][0]["content"][0]["source"]["media_type"], "image/jpeg")
        self.assertEqual(ident.build_request(spec, b"x", "image/png", "p", model="other")["model"], "other")

    def test_prompt_lists_known_items_and_codes(self):
        p = ident.build_prompt(ident.load_spec(), ["Spaghetti 1 lb"], [BARCODE], (1568, 1176))
        self.assertIn("1568 x 1176 pixels", p)
        self.assertIn("- Spaghetti 1 lb", p)
        self.assertIn(BARCODE, p)

    def test_spec_keeps_the_rules_and_has_no_owner(self):
        text = ident.load_spec()["prompt"]
        for must in ("never invent", "Never guess a brand", "Never read digits yourself", "Never copy account numbers",
                     "Never invent a date", "one line per distinct product"):
            self.assertIn(must.lower(), text.lower())
        self.assertIn("the household's inventory", text)

    def test_refusal_and_truncation_are_reported(self):
        for reason in ("refusal", "max_tokens"):
            with self.assertRaises(HinvError):
                ident.parse_reply({"stop_reason": reason, "content": []})

    def test_no_key_no_call(self):
        import os
        old = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            with self.assertRaises(HinvError):
                ident.call_claude({})
        finally:
            if old:
                os.environ["ANTHROPIC_API_KEY"] = old

    def test_call_uses_the_transport_and_sends_the_key_as_a_header(self):
        seen = {}

        def transport(url, headers, body):
            seen.update(url=url, headers=headers, body=body)
            return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "{\"photo_note\": \"\", \"lines\": []}"}]}
        reply = ident.call_claude({"x": 1}, api_key="k-test", transport=transport)
        self.assertEqual(seen["headers"]["x-api-key"], "k-test")
        self.assertTrue(seen["url"].startswith("https://api.anthropic.com/"))
        self.assertEqual(ident.parse_reply(reply)["lines"], [])


class Review(Base):
    def review(self, box="B003", codes=(BARCODE,)):
        reply, size = ident.load_recorded_reply(SAMPLE)
        tree = self.st.tree()
        items = self.erp.get_items()
        return ident.build_review(ident.parse_reply(reply), box=tree.resolve_place(box), tree=tree,
                                  stock_rows=self.st.rows(tree, items), items=items, barcodes=list(codes), image_size=size)

    def test_warnings_and_ticks(self):
        rv = self.review()
        by = {ln.name: ln for ln in rv.lines}
        self.assertFalse(by["Spaghetti 1 lb"].keep)                       # already in this box
        self.assertIn("Already in this box: 3", by["Spaghetti 1 lb"].warnings[0])
        self.assertFalse(by["Peanut Butter 16 oz"].keep)                  # in another box
        self.assertIn("Kitchen > Pantry > L2 > B004", by["Peanut Butter 16 oz"].warnings[0])
        self.assertFalse(by["Tomatoes Canned 28 oz"].keep)                # new name that looks like a stocked item
        self.assertIn('Looks like "Canned Tomatoes 28 oz"', by["Tomatoes Canned 28 oz"].warnings[0])
        self.assertTrue(by["Black Beans 15 oz"].keep)
        self.assertTrue(by["Foil packet, contents unknown"].keep)         # UNSURE stays ticked until a person decides
        self.assertEqual(by["Foil packet, contents unknown"].sure, "UNSURE")
        self.assertEqual((rv.box_items, rv.box_units), (2, 11.0))

    def test_boxes_are_converted_and_clamped(self):
        rv = self.review()
        for ln in rv.lines:
            x0, y0, x1, y1 = ln.bbox
            self.assertTrue(0 <= x0 <= x1 <= 1000 and 0 <= y0 <= y1 <= 1000, ln.bbox)
        self.assertEqual(rv.lines[0].bbox, [61, 264, 390, 770])

    def test_a_barcode_counts_only_if_decoded_and_valid(self):
        self.assertEqual({ln.name: ln.barcode for ln in self.review().lines}["Black Beans 15 oz"], BARCODE)
        self.assertEqual({ln.name: ln.barcode for ln in self.review(codes=()).lines}["Black Beans 15 oz"], "")
        self.assertEqual(ident.valid_barcodes(["2000000000054"]), [])

    def test_same_photo_in_an_empty_box_flags_only_other_box_repeats(self):
        rv = self.review("B006")
        by = {ln.name: ln for ln in rv.lines}
        self.assertIn("already in Kitchen > Pantry > L1 > B003", by["Spaghetti 1 lb"].warnings[0])

    def test_table_text(self):
        t = ident.render_review(self.review())
        self.assertIn("[x]  Black Beans 15 oz", t)
        self.assertIn("UNSURE", t)
        self.assertIn("Nothing is posted until you confirm", t)

    def test_nothing_is_posted_without_yes(self):
        before = self.erp.writes
        out = []
        code = run(["identify", "--box", "B003", "--reply", str(SAMPLE), "--barcodes", BARCODE],
                   backend=self.erp, cfg=self.cfg, today=self.st.today, out=out.append)
        self.assertEqual(code, 0)
        self.assertEqual(self.erp.writes, before)
        self.assertIn("dry run", out[-1])

    def test_yes_posts_only_the_ticked_lines(self):
        out = []
        run(["identify", "--box", "B003", "--reply", str(SAMPLE), "--barcodes", BARCODE, "--yes"],
            backend=self.erp, cfg=self.cfg, today=self.st.today, out=out.append)
        bal = self.balance("B003")
        self.assertEqual(bal[("Black Beans 15 oz", "2027-11-30")], 3)
        self.assertEqual(bal[("Spaghetti 1 lb", "2027-01-20")], 3)          # unchanged: the duplicate was not ticked
        self.assertIn(("Foil packet, contents unknown", None), bal)
        self.assertNotIn(("Tomatoes Canned 28 oz", "2027-09-30"), bal)

    def test_full_cli_path_through_a_fake_claude(self):
        reply, _ = ident.load_recorded_reply(SAMPLE)
        # a 1568 x 1176 JPEG header is enough: the reader only needs the size
        import struct
        jpg = b"\xff\xd8\xff\xc0" + struct.pack(">HBHH", 11, 8, 1176, 1568) + b"\x00" * 8
        with tempfile.TemporaryDirectory() as tmp:
            photo = Path(tmp) / "box.jpg"
            photo.write_bytes(jpg)
            sent = {}

            def transport(url, headers, body):
                sent["prompt"] = body["messages"][0]["content"][1]["text"]
                return reply
            import os
            os.environ["ANTHROPIC_API_KEY"] = "k-test"
            try:
                out = []
                run(["identify", str(photo), "--box", "B003"], backend=self.erp, cfg=self.cfg, today=self.st.today,
                    out=out.append, claude_transport=transport)
            finally:
                del os.environ["ANTHROPIC_API_KEY"]
        self.assertIn("- Spaghetti 1 lb", sent["prompt"])
        self.assertIn("1568 x 1176", sent["prompt"])
        self.assertIn("Black Beans 15 oz", out[0])


if __name__ == "__main__":
    unittest.main()
