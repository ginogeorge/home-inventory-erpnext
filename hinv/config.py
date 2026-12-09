"""Settings that name things: the company, its abbreviation and the item groups.

Everything else in the package asks a Config instead of hard-coding "Sample Home" or "SH".
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


class HinvError(Exception):
    """A refusal with a plain-language reason (bad name, expired batch, unknown box, ...)."""


DEFAULT_GROUPS = {
    "groceries": "Home Groceries",
    "tools": "Home Tools",
    "power tools": "Home Power Tools",
    "hardware": "Home Hardware & Fasteners",
    "household": "Home Household",
}


@dataclass(frozen=True)
class Config:
    company: str = "Sample Home"
    abbr: str = "SH"          # the company abbreviation ERPNext appends to every warehouse name
    root: str = "House"       # group warehouse that holds every room
    box_prefix: str = "B"     # "auto" boxes are B001, B002, ...
    groups: dict = field(default_factory=lambda: dict(DEFAULT_GROUPS))

    @property
    def suffix(self) -> str:
        return f" - {self.abbr}"

    @property
    def root_wh(self) -> str:
        return self.wh(self.root)

    @property
    def top_level(self) -> set:
        """Warehouses that are never a place to keep things."""
        return {self.root_wh, self.wh("All Warehouses")}

    @property
    def grocery_group(self) -> str:
        return self.groups["groceries"]

    def wh(self, base: str) -> str:
        """Full ERPNext warehouse name for a base name: 'Garage' -> 'Garage - SH'."""
        return base + self.suffix

    def base(self, wh: str) -> str:
        return wh[: -len(self.suffix)] if wh.endswith(self.suffix) else wh

    def group_name(self, key: str) -> str:
        """'tools' -> 'Home Tools'. Unknown keys fall back to the household group."""
        k = (key or "household").strip()
        if k in self.groups.values():
            return k
        return self.groups.get(k.lower(), self.groups["household"])

    @classmethod
    def from_env(cls) -> "Config":
        return cls(company=os.environ.get("HINV_COMPANY", cls.company),
                   abbr=os.environ.get("HINV_ABBR", cls.abbr))
