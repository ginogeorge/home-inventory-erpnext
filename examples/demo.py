"""Offline demo: a made-up house on an in-memory ERPNext. No network, no API keys.

    python examples/demo.py

It builds the sample house through the same code the CLI uses, then prints the location tree,
a find, a box, the expiring report, a dry-run Material Receipt, a refused expired batch, and an AI photo
review built from a recorded reply (no API call). "Today" is fixed so the output is stable.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hinv import identify as ident  # noqa: E402
from hinv.cli import run  # noqa: E402
from hinv.config import Config, HinvError  # noqa: E402
from hinv.fake import FakeERPNext  # noqa: E402
from hinv.sample import build_house  # noqa: E402
from hinv.stock import Stock, bag_line  # noqa: E402

TODAY = dt.date(2027, 1, 1)
DECODED_BARCODES = ["2000000000053", "2000000000054"]  # the second has a wrong check digit and is ignored


def title(text: str) -> None:
    print(f"\n=== {text} ===")


def main() -> None:
    cfg = Config()
    erp = FakeERPNext(cfg.company, cfg.abbr, TODAY)
    st = Stock(erp, cfg, TODAY)
    build_house(st)
    cli = lambda *argv, **kw: run(list(argv), backend=erp, cfg=cfg, today=TODAY, **kw)

    title("Locations (items per box)")
    cli("locations")

    title("find drill")
    cli("find", "drill")

    title("What is in B003 (the pantry box)")
    cli("balance", "--warehouse", "B003")

    title("Expiring within 30 days of 2027-01-01")
    cli("expiring", "--days", "30")

    title("Dry run: put 2 painter's tapes and a bag of screws into B001")
    req = {"mode": "add", "warehouse": "B001", "items": [
        {"item_name": "Painter's Tape", "qty": 2}, bag_line("Drywall Screws Bag", 80)]}
    with tempfile.TemporaryDirectory() as tmp:
        req_path = Path(tmp) / "request.json"
        req_path.write_text(json.dumps(req))
        before = erp.writes
        cli("apply", str(req_path))
    print(f"ERPNext writes during the dry run: {erp.writes - before}")

    title("An expired grocery is refused")
    try:
        st.apply("add", "B003", [{"item_name": "Spaghetti 1 lb", "qty": 1, "expiry": "2026-11-30"}], dry_run=False)
    except HinvError as e:
        print("refused:", e)

    title("AI photo put-away from a recorded reply (no API call) into B003")
    reply, size = ident.load_recorded_reply(ROOT / "examples" / "sample_identify_reply.json")
    tree = st.tree()
    items = erp.get_items()
    review = ident.build_review(ident.parse_reply(reply), box=tree.resolve_place("B003"), tree=tree,
                                stock_rows=st.rows(tree, items), items=items,
                                barcodes=ident.valid_barcodes(DECODED_BARCODES), image_size=size)
    print(ident.render_review(review))
    print(f"\n{len(review.kept())} of {len(review.lines)} lines are ticked; the others stay out unless you tick them.")


if __name__ == "__main__":
    main()
