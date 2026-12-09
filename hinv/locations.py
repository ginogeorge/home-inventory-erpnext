"""The location tree: Room > Storage > Level > Box, kept as ERPNext Warehouses.

    House - SH                         (root group, one per company)
      Garage - SH                      room
        Garage Rack 1 - SH             storage (rack, shelf unit, cabinet)
          Garage Rack 1 L3 - SH        level
            B001 - SH                  box: the only place stock lives (a leaf)
            Garage Rack 1 L3 Open - SH optional "Open" spot for things with no box

Display path (repeats removed): Garage > Rack 1 > L3 > B001.
The QR label of a box holds its exact warehouse name, so a scan opens one place only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import Config, HinvError

LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 #._-]{0,39}$")


def clean(name, what: str) -> str:
    s = str(name if name is not None else "").strip()
    if not LABEL_RE.match(s):
        raise HinvError(f"{what} '{s}': use 1-40 characters, letters, numbers, spaces and # . _ - (starting with a letter or number)")
    return s


def level_name(level) -> str:
    """3 or '3' -> 'L3'; 'L3' stays; text such as 'Top' is allowed."""
    s = str(level).strip()
    if re.fullmatch(r"\d{1,3}", s):
        return "L" + str(int(s))
    return clean(s, "Level")


class Tree:
    """Read-only view of the warehouses of one company."""

    def __init__(self, warehouses: list[dict], cfg: Config):
        self.cfg = cfg
        self.by_name = {w["name"]: w for w in warehouses if not w.get("disabled")}

    # -- names and paths -------------------------------------------------------
    def label(self, wh: str) -> str:
        return self.cfg.base(wh)

    def short(self, wh: str) -> str:
        w = self.by_name.get(wh)
        name = self.label(wh)
        parent = self.label(w["parent_warehouse"]) if w and w.get("parent_warehouse") else ""
        return name[len(parent) + 1:] if parent and name.startswith(parent + " ") else name

    def path(self, wh: str) -> str:
        parts, cur, seen = [], wh, set()
        while cur and cur in self.by_name and cur not in self.cfg.top_level and cur not in seen:
            seen.add(cur)
            parts.append(self.short(cur))
            cur = self.by_name[cur].get("parent_warehouse")
        return " > ".join(reversed(parts))

    def under(self, wh: str, group: str) -> bool:
        cur, seen = wh, set()
        while cur and cur not in seen:
            if cur == group:
                return True
            seen.add(cur)
            cur = (self.by_name.get(cur) or {}).get("parent_warehouse")
        return False

    # -- what exists -----------------------------------------------------------
    def in_house(self, wh: str) -> bool:
        return wh != self.cfg.root_wh and self.under(wh, self.cfg.root_wh)

    def is_leaf(self, wh: str) -> bool:
        w = self.by_name.get(wh)
        return bool(w) and not w["is_group"]

    def places(self) -> list[str]:
        """Every leaf location under the house (boxes and Open spots), sorted by path."""
        return sorted((n for n, w in self.by_name.items() if not w["is_group"] and self.in_house(n)), key=self.path)

    def children(self, wh: str) -> list[str]:
        return sorted((n for n, w in self.by_name.items() if w.get("parent_warehouse") == wh), key=self.path)

    def find_label(self, label: str) -> str | None:
        """Case-insensitive lookup by label or full name; None when nothing matches."""
        want = label.strip().lower()
        for n in self.by_name:
            if n.lower() == want or self.label(n).lower() == want:
                return n
        return None

    def resolve_place(self, label: str) -> str:
        wh = self.find_label(label)
        if not wh or not self.in_house(wh):
            raise HinvError(f"No location '{label}' in {self.cfg.company}. Run 'locations' to list them, or 'add-location' to create it.")
        return wh

    def next_box(self, prefix: str | None = None) -> str:
        p = prefix or self.cfg.box_prefix
        rx = re.compile(re.escape(p) + r"(\d+)$")
        top = max([int(m.group(1)) for n in self.by_name if (m := rx.match(self.label(n)))] or [0])
        return f"{p}{top + 1:03d}"


@dataclass
class LocationPlan:
    docs: list = field(default_factory=list)      # Warehouse documents that would be created
    labels: list = field(default_factory=list)    # [{"code", "box", "where"}] label data for the box / Open spot
    notes: list = field(default_factory=list)

    @property
    def created(self) -> list:
        return [d["warehouse_name"] for d in self.docs]


def plan_add_location(tree: Tree, room: str, storage=None, level=None, box=None, loose: bool = False,
                      prefix: str | None = None) -> LocationPlan:
    """Work out which warehouses are missing for Room > Storage > Level > Box. Creates nothing.

    box: None, a name (1-40 characters), or "auto" for the next B001-style number.
    loose: also make an "Open" spot on the deepest level, for things that sit on it with no box."""
    cfg = tree.cfg
    if level is not None and not storage:
        raise HinvError("A level needs a storage (rack or shelf unit) to sit on.")
    plan = LocationPlan()
    planned: dict[str, str | None] = {}   # warehouse name -> parent, for what this plan creates

    def exists(wh):
        return wh in tree.by_name or wh in planned

    def ensure(base: str, parent_wh: str, is_group: bool) -> str:
        wh = cfg.wh(base)
        cur = tree.by_name.get(wh)
        if cur:
            if cur.get("parent_warehouse") != parent_wh or bool(cur["is_group"]) != is_group:
                raise HinvError(f"'{base}' is already used at {tree.path(wh)}; pick a different name.")
            return wh
        if wh in planned:
            raise HinvError(f"'{base}' would be used twice in this request; pick different names.")
        planned[wh] = parent_wh
        plan.docs.append({"doctype": "Warehouse", "warehouse_name": base, "company": cfg.company,
                          "parent_warehouse": parent_wh, "is_group": 1 if is_group else 0})
        return wh

    def label_path(wh: str) -> str:
        # the path of a place that may not exist yet
        parts = []
        cur = wh
        while cur and cur not in cfg.top_level:
            parent = (tree.by_name.get(cur) or {}).get("parent_warehouse") or planned.get(cur)
            name = cfg.base(cur)
            pname = cfg.base(parent) if parent and parent not in cfg.top_level else ""
            parts.append(name[len(pname) + 1:] if pname and name.startswith(pname + " ") else name)
            cur = parent
        return " > ".join(reversed(parts))

    room_b = clean(room, "Room")
    parent = ensure(room_b, cfg.root_wh, True)
    base = room_b
    if storage:
        base = f"{room_b} {clean(storage, 'Storage')}"
        parent = ensure(base, parent, True)
    if level is not None:
        base = f"{base} {level_name(level)}"
        parent = ensure(base, parent, True)
    if loose:
        open_b = f"{base} Open"
        wh = ensure(open_b, parent, False)
        plan.labels.append({"code": wh, "box": open_b, "where": label_path(parent)})
    if box is not None:
        label = tree.next_box(prefix) if str(box).strip().lower() == "auto" else clean(box, "Box name")
        wh = cfg.wh(label)
        existing = tree.by_name.get(wh) or (tree.by_name.get(tree.find_label(label) or ""))
        if existing:
            if existing["name"] == wh and existing.get("parent_warehouse") == parent and not existing["is_group"]:
                plan.notes.append(f"Box {label} is already there; nothing to change.")
                plan.labels.append({"code": wh, "box": label, "where": label_path(parent)})
                return plan
            raise HinvError(f"Box name '{label}' is already used at {tree.path(existing['name'])}. "
                            "Box names must be unique in the house so a QR code points to one place only.")
        ensure(label, parent, False)
        plan.labels.append({"code": wh, "box": label, "where": label_path(parent)})
    return plan
