"""The only place that talks to ERPNext: a small REST client built on urllib.

Everything above this file depends on five read/write calls (the Backend protocol),
so the tests and the demo can swap in the in-memory fake from hinv/fake.py.

Written against the ERPNext v15 REST API (/api/resource and /api/method). It is a
template: try it on a test site first.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Protocol

from .config import HinvError

SUBMITTABLE = {"Stock Entry", "Stock Reconciliation"}


class ERPError(HinvError):
    """ERPNext (or the network) refused a call."""


class Backend(Protocol):
    def get_warehouses(self, company: str) -> list[dict]: ...      # name, parent_warehouse, is_group, disabled
    def get_items(self) -> list[dict]: ...                           # name, item_name, item_group, has_batch_no, stock_uom, barcodes
    def get_batches(self) -> list[dict]: ...                         # name, item, expiry_date
    def get_stock(self, company: str) -> list[dict]: ...             # warehouse, item_code, batch_no, expiry, qty
    def insert(self, doc: dict) -> dict: ...
    def submit(self, doc: dict) -> dict: ...


Transport = Callable[[str, str, "dict | None", "dict | None"], dict]


class ERPClient:
    """REST client. url/key/secret come from ERPNEXT_URL, ERPNEXT_API_KEY, ERPNEXT_API_SECRET."""

    def __init__(self, url: str, key: str, secret: str, transport: Transport | None = None, timeout: int = 60):
        self.url = url.rstrip("/")
        self.auth = f"token {key}:{secret}"
        self.timeout = timeout
        self._transport = transport or self._urllib

    @classmethod
    def from_env(cls) -> "ERPClient":
        try:
            return cls(os.environ["ERPNEXT_URL"], os.environ["ERPNEXT_API_KEY"], os.environ["ERPNEXT_API_SECRET"])
        except KeyError as e:
            raise ERPError(f"set the environment variable {e.args[0]} (see README: set up ERPNext)") from None

    # -- transport ---------------------------------------------------------
    def _urllib(self, method: str, path: str, params: dict | None, body: dict | None) -> dict:
        url = self.url + path
        if params:
            url += "?" + urllib.parse.urlencode({k: json.dumps(v) if not isinstance(v, str) else v for k, v in params.items()})
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": self.auth, "Accept": "application/json", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            raise ERPError(f"ERPNext answered {e.code} for {method} {path}: {_server_message(e.read())}") from None
        except urllib.error.URLError as e:
            raise ERPError(f"cannot reach ERPNext at {self.url}: {e.reason}") from None

    def _call(self, method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
        return self._transport(method, path, params, body)

    # -- reads ---------------------------------------------------------------
    def _list(self, doctype: str, fields: list[str], filters: list | None = None, parent: str | None = None) -> list[dict]:
        params = {"doctype": doctype, "fields": fields, "filters": filters or [], "limit_page_length": 0}
        if parent:
            params["parent"] = parent
        return self._call("GET", "/api/method/frappe.client.get_list", params).get("message", [])

    def get_warehouses(self, company: str) -> list[dict]:
        return self._list("Warehouse", ["name", "parent_warehouse", "is_group", "disabled"], [["company", "=", company]])

    def get_items(self) -> list[dict]:
        items = self._list("Item", ["name", "item_name", "item_group", "has_batch_no", "stock_uom", "shelf_life_in_days"],
                           [["item_group", "like", "Home %"], ["disabled", "=", 0]])
        codes = {i["name"] for i in items}
        bars: dict[str, list[str]] = {}
        for b in self._list("Item Barcode", ["parent", "barcode"], [], parent="Item"):
            if b["parent"] in codes:
                bars.setdefault(b["parent"], []).append(b["barcode"])
        return [{**i, "barcodes": bars.get(i["name"], [])} for i in items]

    def get_batches(self) -> list[dict]:
        return self._list("Batch", ["name", "item", "expiry_date"])

    def get_stock(self, company: str) -> list[dict]:
        """Quantity per location (and batch) for items in this company's warehouses.

        Batch items are summed from submitted Serial and Batch Bundles (so expired batches still show);
        everything else comes from Bin."""
        whs = {w["name"] for w in self.get_warehouses(company)}
        items = {i["name"]: i for i in self.get_items()}
        batches = {b["name"]: b for b in self.get_batches()}
        rows: list[dict] = []
        bundles = [b["name"] for b in self._list("Serial and Batch Bundle", ["name"], [
            ["docstatus", "=", 1], ["is_cancelled", "=", 0], ["company", "=", company]])]
        sums: dict[tuple, float] = {}
        if bundles:
            for e in self._list("Serial and Batch Entry", ["parent", "batch_no", "warehouse", "qty"],
                                [["parent", "in", bundles]], parent="Serial and Batch Bundle"):
                if e.get("batch_no") and e["warehouse"] in whs:
                    k = (e["warehouse"], e["batch_no"])
                    sums[k] = sums.get(k, 0.0) + float(e["qty"])
        for (wh, bno), qty in sums.items():
            b = batches.get(bno)
            if qty > 0 and b and b["item"] in items:
                rows.append({"warehouse": wh, "item_code": b["item"], "batch_no": bno,
                             "expiry": b.get("expiry_date"), "qty": qty})
        for b in self._list("Bin", ["warehouse", "item_code", "actual_qty"], [["actual_qty", ">", 0]]):
            it = items.get(b["item_code"])
            if it and not it["has_batch_no"] and b["warehouse"] in whs:
                rows.append({"warehouse": b["warehouse"], "item_code": b["item_code"], "batch_no": None,
                             "expiry": None, "qty": float(b["actual_qty"])})
        return rows

    # -- writes (only called after a confirmed, non-dry run) -------------------
    def insert(self, doc: dict) -> dict:
        return self._call("POST", "/api/resource/" + urllib.parse.quote(doc["doctype"]), None, doc).get("data", {})

    def submit(self, doc: dict) -> dict:
        return self._call("POST", "/api/method/frappe.client.submit", None, {"doc": doc}).get("message", {})


def _server_message(raw: bytes) -> str:
    try:
        j = json.loads(raw.decode())
        msg = j.get("exception") or j.get("_server_messages") or j.get("message") or ""
        return str(msg)[:300]
    except (ValueError, UnicodeDecodeError):
        return raw.decode("utf-8", "replace")[:300]
