"""Load sample_data/sample_house.json into any backend (the fake one in tests and the demo)."""
from __future__ import annotations

import json
from pathlib import Path

from .stock import Stock

SAMPLE_PATH = Path(__file__).resolve().parent.parent / "sample_data" / "sample_house.json"


def load_house(path: Path | None = None) -> dict:
    return json.loads((path or SAMPLE_PATH).read_text(encoding="utf-8"))


def build_house(st: Stock, house: dict | None = None) -> dict:
    """Create the locations, then put the stock in. Uses the real write path (dry_run=False)."""
    house = house or load_house()
    for loc in house["locations"]:
        st.add_location(loc["room"], loc.get("storage"), loc.get("level"), loc.get("box"), loc.get("loose", False), dry_run=False)
    for entry in house["stock"]:
        st.apply("add", entry["box"], entry["items"], dry_run=False)
    return house
