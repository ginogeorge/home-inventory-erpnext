import tempfile
import unittest
from pathlib import Path

from helpers import Base

from hinv import labels


class LabelData(Base):
    def test_label_data_for_all_boxes_one_box_and_a_room(self):
        tree = self.st.tree()
        self.assertEqual(len(labels.label_data(tree)), 8)
        one = labels.label_data(tree, ["b001"])
        self.assertEqual(one, [{"code": "B001 - SH", "box": "B001", "where": "Garage > Rack 1 > L1"}])
        self.assertEqual(len(labels.label_data(tree, under="Kitchen")), 2)

    def test_qr_holds_the_exact_warehouse_name(self):
        for lab in labels.label_data(self.st.tree()):
            self.assertTrue(lab["code"].endswith(" - SH"))
            self.assertIn(lab["box"] + " - SH", lab["code"])


@unittest.skipUnless(labels.AVAILABLE, "qrcode and reportlab are optional")
class Pdf(Base):
    def test_both_layouts_write_a_pdf(self):
        data = labels.label_data(self.st.tree())
        with tempfile.TemporaryDirectory() as tmp:
            for layout in labels.LAYOUTS:
                out = Path(tmp) / f"{layout}.pdf"
                labels.make_pdf(data, str(out), layout)
                self.assertTrue(out.read_bytes().startswith(b"%PDF"))
                self.assertGreater(out.stat().st_size, 1000)

    def test_8up_is_one_page_for_eight_labels_and_2x1_is_one_per_page(self):
        data = labels.label_data(self.st.tree())
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.pdf", Path(tmp) / "b.pdf"
            labels.make_pdf(data, str(a), "8up")
            labels.make_pdf(data, str(b), "2x1")
            self.assertEqual(a.read_bytes().count(b"/Type /Page\n"), 1)
            self.assertEqual(b.read_bytes().count(b"/Type /Page\n"), 8)

    def test_unknown_layout(self):
        with self.assertRaises(ValueError):
            labels.make_pdf([], "x.pdf", "9up")


if __name__ == "__main__":
    unittest.main()
