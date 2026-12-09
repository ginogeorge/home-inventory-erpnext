"""Shared test setup: a fake ERPNext with a fixed 'today', and the sample house."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hinv.config import Config  # noqa: E402
from hinv.fake import FakeERPNext  # noqa: E402
from hinv.sample import build_house  # noqa: E402
from hinv.stock import Stock  # noqa: E402

TODAY = dt.date(2027, 1, 1)


def empty():
    cfg = Config()
    erp = FakeERPNext(cfg.company, cfg.abbr, TODAY)
    return erp, Stock(erp, cfg, TODAY), cfg


def house():
    erp, st, cfg = empty()
    build_house(st)
    erp.writes = 0
    erp.calls.clear()
    return erp, st, cfg


class Base(unittest.TestCase):
    def setUp(self):
        self.erp, self.st, self.cfg = house()

    def balance(self, box):
        return {(r["item_name"], r["expiry"]): r["qty"] for r in self.st.balance(box)}
