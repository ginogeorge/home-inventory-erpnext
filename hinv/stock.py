"""Stock: set / add / remove, expiry, find and balance.

Modes
    set     the count in a box           -> Stock Reconciliation
    add     put things in                -> Stock Entry, Material Receipt
    remove  take things out              -> Stock Entry, Material Issue

Every write is a dry run unless the caller passes dry_run=False. A dry run reads, plans and
returns the exact documents it would send; it never calls insert or submit.

Perpetual inventory must be OFF on the company, so none of this posts to a ledger.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from .backend import SUBMITTABLE, Backend
from .config import Config, HinvError
from .locations import LocationPlan, Tree, plan_add_location

MODES = ("set", "add", "remove")


def slug(s: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "-", s.upper()).strip("-")[:50] or "ITEM"


def batch_id(item_code: str, expiry: dt.date) -> str:
    return f"{item_code}-{expiry:%Y%m%d}"


def bag_line(name: str, approx_count: int, group: str = "hardware", uom: str = "Nos") -> dict:
    """Loose small parts (screws, nails, pins): one bag line, qty 1, with the rough count in the note.
    A made-up exact count would be worse than an honest 'about'."""
    return {"item_name": name, "group": group, "qty": 1, "uom": uom, "notes": f"Bag, about {approx_count} pieces (estimate)"}


@dataclass
class Plan:
    """What an apply would do: documents in the order they would be sent."""
    docs: list = field(default_factory=list)
    summary: list = field(default_factory=list)
    new_items: list = field(default_factory=list)
    warehouse: str = ""

    def result(self, dry_run: bool, posted: list | None = None) -> dict:
        return {"dry_run": dry_run, "warehouse": self.warehouse, "summary": self.summary,
                "new_items": self.new_items, "payloads": self.docs, "posted": posted or []}


def post_docs(backend: Backend, docs: list[dict]) -> list[str]:
    """Insert (and submit, for stock documents) in order. Only called for a confirmed run."""
    names = []
    for d in docs:
        saved = backend.insert(d)
        if d["doctype"] in SUBMITTABLE:
            backend.submit(saved)
        names.append(f"{d['doctype']} {saved.get('name', '')}".strip())
    return names


class Stock:
    def __init__(self, backend: Backend, cfg: Config | None = None, today: dt.date | None = None):
        self.b = backend
        self.cfg = cfg or Config()
        self.today = today or dt.date.today()

    # -- reads -------------------------------------------------------------------
    def tree(self) -> Tree:
        return Tree(self.b.get_warehouses(self.cfg.company), self.cfg)

    def rows(self, tree: Tree | None = None, items: list | None = None) -> list[dict]:
        """Stock rows with item name, location path and expiry, sorted by path and name."""
        tree = tree or self.tree()
        names = {i["name"]: i["item_name"] for i in (items if items is not None else self.b.get_items())}
        out = []
        for r in self.b.get_stock(self.cfg.company):
            if tree.in_house(r["warehouse"]):
                exp = r.get("expiry")
                out.append({**r, "item_name": names.get(r["item_code"], r["item_code"]), "path": tree.path(r["warehouse"]),
                            "expiry": str(exp) if exp else None})
        return sorted(out, key=lambda r: (r["path"], r["item_name"], r["expiry"] or ""))

    def find(self, text: str) -> list[dict]:
        t = text.strip().lower()
        if not t:
            raise HinvError("find what? give a word such as 'drill'")
        return [r for r in self.rows() if t in r["item_name"].lower() or t in r["item_code"].lower()]

    def balance(self, warehouse: str | None = None) -> list[dict]:
        tree = self.tree()
        rows = self.rows(tree)
        if warehouse:
            wh = tree.resolve_place(warehouse)
            rows = [r for r in rows if tree.under(r["warehouse"], wh)]
        return rows

    def expiring(self, days: int = 7) -> dict:
        """Groceries expiring within `days` (already-expired ones included), earliest first."""
        limit = self.today + dt.timedelta(days=days)
        hits = []
        for r in self.rows():
            if r["expiry"] and dt.date.fromisoformat(r["expiry"]) <= limit:
                left = (dt.date.fromisoformat(r["expiry"]) - self.today).days
                hits.append({**r, "days_left": left, "expired": left < 0})
        hits.sort(key=lambda r: (r["expiry"], r["item_name"]))
        return {"today": self.today.isoformat(), "days": days, "count": len(hits),
                "expired": sum(1 for h in hits if h["expired"]), "rows": hits}

    def locations(self) -> list[dict]:
        """Every node of the tree, indented by depth, with item and unit counts on leaves."""
        tree = self.tree()
        counts: dict[str, list] = {}
        for r in self.rows(tree):
            c = counts.setdefault(r["warehouse"], [set(), 0.0])
            c[0].add(r["item_code"])
            c[1] += r["qty"]
        out = []

        def walk(wh, depth):
            for ch in tree.children(wh):
                n = tree.by_name[ch]
                items, units = (len(counts[ch][0]), counts[ch][1]) if ch in counts else (0, 0.0)
                out.append({"code": ch, "label": tree.short(ch), "path": tree.path(ch), "depth": depth,
                            "leaf": not n["is_group"], "items": items, "units": units})
                if n["is_group"]:
                    walk(ch, depth + 1)
        walk(self.cfg.root_wh, 0)
        return out

    # -- locations -----------------------------------------------------------------
    def add_location(self, room, storage=None, level=None, box=None, loose=False, prefix=None, dry_run=True) -> dict:
        plan: LocationPlan = plan_add_location(self.tree(), room, storage, level, box, loose, prefix)
        posted = [] if dry_run else post_docs(self.b, plan.docs)
        return {"dry_run": dry_run, "would_create": plan.created, "payloads": plan.docs, "labels": plan.labels,
                "notes": plan.notes, "posted": posted}

    # -- items ---------------------------------------------------------------------
    @staticmethod
    def match_item(line: dict, items: list[dict]) -> dict | None:
        """item_code, then barcode, then the exact name in a home group. None means a new item."""
        if line.get("item_code"):
            for i in items:
                if i["name"] == line["item_code"]:
                    return i
        if line.get("barcode"):
            for i in items:
                if str(line["barcode"]) in i.get("barcodes", []):
                    return i
        name = (line.get("item_name") or "").strip()[:140]
        for i in items:
            if i["item_name"] == name and i["item_group"].startswith("Home "):
                return i
        return None

    def _new_item_doc(self, line: dict, taken: set) -> dict:
        name = (line.get("item_name") or "").strip()
        if not name:
            raise HinvError("every line needs an item_name (or an existing item_code)")
        base = "HOME-" + slug(name)
        code, n = base, 2
        while code in taken:
            code, n = f"{base}-{n}", n + 1
        group = self.cfg.group_name(line.get("group"))
        doc = {"doctype": "Item", "item_code": code, "item_name": name[:140], "item_group": group,
               "stock_uom": line.get("uom") or "Nos", "is_stock_item": 1, "include_item_in_manufacturing": 0,
               "valuation_rate": float(line.get("valuation_rate") or 0), "description": line.get("notes") or name}
        if line.get("barcode"):
            doc["barcodes"] = [{"barcode": str(line["barcode"])}]
        if group == self.cfg.grocery_group:
            doc.update({"has_batch_no": 1, "has_expiry_date": 1, "create_new_batch": 0})
            if line.get("shelf_life_days"):
                doc["shelf_life_in_days"] = int(line["shelf_life_days"])
        taken.add(code)
        return doc

    # -- the one write path -----------------------------------------------------------
    def plan_apply(self, mode: str, warehouse: str, lines: list[dict], full_recount: bool = False) -> Plan:
        if mode not in MODES:
            raise HinvError(f"mode must be one of {', '.join(MODES)}")
        tree = self.tree()
        wh = tree.resolve_place(warehouse)
        if not tree.is_leaf(wh):
            raise HinvError(f"{tree.path(wh)} is a group (room, rack or level). Stock sits only in a box or an Open spot.")
        items = self.b.get_items()
        batches = {b["name"]: b for b in self.b.get_batches()}
        here = [r for r in self.b.get_stock(self.cfg.company) if r["warehouse"] == wh]
        plan = Plan(warehouse=wh)
        taken = {i["name"] for i in items}
        new_by_name: dict[str, dict] = {}
        new_batches: dict[str, dict] = {}
        rows: dict[tuple, dict] = {}   # (item_code, batch_no) -> {"qty", "expiry", "name"}

        for ln in lines:
            qty = float(ln.get("qty", 0))
            if qty < 0 or (qty == 0 and mode != "set") or qty != qty:
                raise HinvError(f"{ln.get('item_name', ln.get('item_code'))}: qty must be more than 0")
            it = self.match_item(ln, items)
            doc = None
            if it is None:
                key = (ln.get("item_name") or "").strip()
                doc = new_by_name.get(key) or self._new_item_doc(ln, taken)
                new_by_name[key] = doc
                code, is_batch, shelf, label = doc["item_code"], bool(doc.get("has_batch_no")), doc.get("shelf_life_in_days"), doc["item_name"]
            else:
                code, is_batch, shelf, label = it["name"], bool(it["has_batch_no"]), it.get("shelf_life_in_days"), it["item_name"]
            if not is_batch:
                if ln.get("expiry"):
                    raise HinvError(f"{label} has no expiry tracking (only the groceries group is batch and expiry tracked); drop the expiry")
                r = rows.setdefault((code, None), {"qty": 0.0, "expiry": None, "name": label})
                r["qty"] += qty
                continue
            # batch + expiry tracked
            exp = None
            if ln.get("expiry"):
                try:
                    exp = dt.date.fromisoformat(str(ln["expiry"]))
                except ValueError:
                    raise HinvError(f"{label}: expiry '{ln['expiry']}' must be YYYY-MM-DD") from None
            elif mode != "remove":
                days = ln.get("shelf_life_days") or shelf
                if not days:
                    raise HinvError(f"{label}: this grocery needs an expiry date (\"expiry\": \"YYYY-MM-DD\") or shelf_life_days")
                exp = self.today + dt.timedelta(days=int(days))
            if mode == "remove" and exp is None:
                left = qty   # earliest expiry first
                have = sorted((r for r in here if r["item_code"] == code and r["batch_no"] and r["qty"] > 0),
                              key=lambda r: (str(r.get("expiry") or "9999-12-31"), r["batch_no"]))
                for r in have:
                    take = min(left, r["qty"] - rows.get((code, r["batch_no"]), {}).get("qty", 0.0))
                    if take > 0:
                        e = rows.setdefault((code, r["batch_no"]), {"qty": 0.0, "expiry": r.get("expiry"), "name": label})
                        e["qty"] += take
                        left -= take
                    if left <= 0:
                        break
                if left > 1e-9:
                    raise HinvError(f"{label}: only {qty - left:g} in {tree.path(wh)}, cannot remove {qty:g}")
                continue
            bid = batch_id(code, exp)
            have_now = sum(x["qty"] for x in here if x["item_code"] == code and x["batch_no"] == bid)
            if mode == "remove" and bid not in batches:
                raise HinvError(f"{label}: there is no batch with best-before {exp.isoformat()}")
            if (mode == "add" or (mode == "set" and qty > have_now)) and exp < self.today:
                raise HinvError(f"{label}: best-before {exp.isoformat()} has already passed. ERPNext refuses to receive an expired batch; "
                                "keep expired food out of the inventory (or record it as household if you want to track it).")
            if bid not in batches and bid not in new_batches:
                new_batches[bid] = {"doctype": "Batch", "batch_id": bid, "item": code, "expiry_date": exp.isoformat()}
            r = rows.setdefault((code, bid), {"qty": 0.0, "expiry": exp.isoformat(), "name": label})
            r["qty"] += qty

        if mode == "remove":
            for (code, bno), r in rows.items():
                have = sum(x["qty"] for x in here if x["item_code"] == code and x["batch_no"] == bno)
                if r["qty"] > have + 1e-9:
                    raise HinvError(f"{r['name']}: only {have:g} in {tree.path(wh)}, cannot remove {r['qty']:g}")
        if mode == "set" and full_recount:
            for x in here:
                if (x["item_code"], x["batch_no"]) not in rows and x["qty"] > 0:
                    nm = next((i["item_name"] for i in items if i["name"] == x["item_code"]), x["item_code"])
                    rows[(x["item_code"], x["batch_no"])] = {"qty": 0.0, "expiry": x.get("expiry"), "name": nm}

        plan.docs.extend(new_by_name.values())
        plan.new_items = [d["item_code"] for d in new_by_name.values()]
        plan.docs.extend(new_batches.values())
        stock_rows = []
        for (code, bno), r in rows.items():
            row = {"item_code": code, "qty": r["qty"], "allow_zero_valuation_rate": 1}
            if mode == "set":
                row.update({"warehouse": wh, "valuation_rate": 0})
            else:
                row.update({"t_warehouse" if mode == "add" else "s_warehouse": wh, "basic_rate": 0})
            if bno:
                row.update({"batch_no": bno, "use_serial_batch_fields": 1})
            stock_rows.append(row)
            verb = {"set": "= ", "add": "+ ", "remove": "- "}[mode]
            plan.summary.append(f"{verb}{r['qty']:g} x {r['name']}" + (f" (best before {r['expiry']})" if r["expiry"] else "")
                                + (" [new item]" if code in plan.new_items else ""))
        if not stock_rows:
            raise HinvError("nothing to do: no lines")
        if mode == "set":
            plan.docs.append({"doctype": "Stock Reconciliation", "company": self.cfg.company,
                              "purpose": "Stock Reconciliation", "items": stock_rows})
        else:
            plan.docs.append({"doctype": "Stock Entry", "company": self.cfg.company,
                              "stock_entry_type": "Material Receipt" if mode == "add" else "Material Issue", "items": stock_rows})
        return plan

    def apply(self, mode: str, warehouse: str, lines: list[dict], dry_run: bool = True, full_recount: bool = False) -> dict:
        plan = self.plan_apply(mode, warehouse, lines, full_recount)
        if dry_run:
            return plan.result(True)
        return plan.result(False, post_docs(self.b, plan.docs))
