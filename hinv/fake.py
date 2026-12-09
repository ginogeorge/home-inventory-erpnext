"""An in-memory ERPNext for the tests and the offline demo. No network, no keys.

It keeps just enough of ERPNext's behaviour to make the safety rules testable:
warehouse names get the company abbreviation, batches that have expired are refused
on receipt, stock cannot go negative, Stock Reconciliation sets the count, and every
write is counted so a test can prove a dry run wrote nothing.
"""
from __future__ import annotations

import copy
import datetime as dt

from .backend import ERPError, SUBMITTABLE


class FakeERPNext:
    def __init__(self, company: str = "Sample Home", abbr: str = "SH", today: dt.date | None = None):
        self.company, self.abbr = company, abbr
        self.today = today or dt.date(2027, 1, 1)
        self.warehouses: dict[str, dict] = {}
        self.items: dict[str, dict] = {}
        self.batches: dict[str, dict] = {}
        self.ledger: dict[tuple, float] = {}          # (warehouse, item_code, batch_no) -> qty
        self.docs: list[dict] = []                    # everything inserted, in order
        self.writes = 0                               # insert + submit calls
        self.calls: list[str] = []
        self._n = 0
        for base, group in (("All Warehouses", 1), ("Stores", 0)):
            self.warehouses[f"{base} - {abbr}"] = {"name": f"{base} - {abbr}", "parent_warehouse": None if group else f"All Warehouses - {abbr}",
                                                   "is_group": group, "disabled": 0}
        self.warehouses[f"House - {abbr}"] = {"name": f"House - {abbr}", "parent_warehouse": f"All Warehouses - {abbr}",
                                              "is_group": 1, "disabled": 0}

    # -- reads ---------------------------------------------------------------
    def get_warehouses(self, company):
        self.calls.append("get_warehouses")
        return copy.deepcopy(list(self.warehouses.values()))

    def get_items(self):
        self.calls.append("get_items")
        return copy.deepcopy([i for i in self.items.values() if i["item_group"].startswith("Home ")])

    def get_batches(self):
        self.calls.append("get_batches")
        return copy.deepcopy(list(self.batches.values()))

    def get_stock(self, company):
        self.calls.append("get_stock")
        rows = []
        for (wh, code, bno), qty in sorted(self.ledger.items(), key=lambda kv: tuple(str(x) for x in kv[0])):
            if qty > 0:
                b = self.batches.get(bno) if bno else None
                rows.append({"warehouse": wh, "item_code": code, "batch_no": bno,
                             "expiry": b["expiry_date"] if b else None, "qty": qty})
        return rows

    # -- writes ----------------------------------------------------------------
    def insert(self, doc):
        self.writes += 1
        self.calls.append("insert " + doc["doctype"])
        doc = copy.deepcopy(doc)
        kind = doc["doctype"]
        if kind == "Warehouse":
            name = f"{doc['warehouse_name']} - {self.abbr}"
            if name in self.warehouses:
                raise ERPError(f"Warehouse {name} already exists")
            parent = self.warehouses.get(doc.get("parent_warehouse"))
            if parent is not None and not parent["is_group"]:
                raise ERPError(f"{parent['name']} is not a group; stock locations cannot have children")
            self.warehouses[name] = {"name": name, "parent_warehouse": doc.get("parent_warehouse"),
                                     "is_group": int(doc.get("is_group", 0)), "disabled": 0}
            doc["name"] = name
        elif kind == "Item":
            if doc["item_code"] in self.items:
                raise ERPError(f"Item {doc['item_code']} already exists")
            doc.setdefault("has_batch_no", 0)
            doc["name"] = doc["item_code"]
            self.items[doc["name"]] = {**doc, "barcodes": [b["barcode"] for b in doc.get("barcodes", [])]}
        elif kind == "Batch":
            if doc["batch_id"] in self.batches:
                raise ERPError(f"Batch {doc['batch_id']} already exists")
            doc["name"] = doc["batch_id"]
            self.batches[doc["name"]] = {"name": doc["name"], "item": doc["item"], "expiry_date": doc.get("expiry_date")}
        elif kind in SUBMITTABLE:
            self._n += 1
            doc["name"] = f"FAKE-{kind.split()[-1][:3].upper()}-{self._n:04d}"
            doc["docstatus"] = 0
        else:
            raise ERPError(f"fake ERPNext does not know {kind}")
        self.docs.append(doc)
        return copy.deepcopy(doc)

    def submit(self, doc):
        self.writes += 1
        self.calls.append("submit " + doc["doctype"])
        stored = next(d for d in self.docs if d["name"] == doc["name"])
        if stored["doctype"] == "Stock Reconciliation":
            for r in stored["items"]:
                self._check_receipt(r, r["warehouse"], r["qty"] > self.ledger.get((r["warehouse"], r["item_code"], r.get("batch_no")), 0))
                self.ledger[(r["warehouse"], r["item_code"], r.get("batch_no"))] = float(r["qty"])
        else:
            kind = stored["stock_entry_type"]
            for r in stored["items"]:
                if kind == "Material Receipt":
                    self._check_receipt(r, r["t_warehouse"], True)
                    k = (r["t_warehouse"], r["item_code"], r.get("batch_no"))
                    self.ledger[k] = self.ledger.get(k, 0.0) + float(r["qty"])
                elif kind == "Material Issue":
                    k = (r["s_warehouse"], r["item_code"], r.get("batch_no"))
                    if self.ledger.get(k, 0.0) < float(r["qty"]) - 1e-9:
                        raise ERPError(f"{r['item_code']}: not enough stock in {r['s_warehouse']}")
                    self.ledger[k] -= float(r["qty"])
                else:
                    raise ERPError(f"fake ERPNext does not know {kind}")
        stored["docstatus"] = 1
        return copy.deepcopy(stored)

    def _check_receipt(self, row, wh, incoming):
        w = self.warehouses.get(wh)
        if not w or w["is_group"]:
            raise ERPError(f"{wh} is a group or does not exist: stock can only sit in a leaf location")
        if self.items[row["item_code"]].get("has_batch_no") and not row.get("batch_no"):
            raise ERPError(f"{row['item_code']} needs a batch")
        b = self.batches.get(row.get("batch_no"))
        if incoming and b and b["expiry_date"] and dt.date.fromisoformat(str(b["expiry_date"])) < self.today:
            raise ERPError(f"Batch {b['name']} has expired on {b['expiry_date']}")
