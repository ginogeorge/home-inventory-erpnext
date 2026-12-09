"""AI photo put-away: read one photo with Claude, then review before anything is posted.

The flow
    1. barcodes: read by software (a decoder), never by the model; only codes with a valid
       GS1 check digit count (EAN-13, UPC-A, EAN-8)
    2. Claude lists the products it sees as structured JSON (rules in identify/identify_spec.json)
    3. build_review() matches each line to existing items, converts the box from pixels to 0-1000
       units, and adds duplicate warnings
    4. a person reads the table; only an explicit confirm posts anything

Standard library only. The API key is read from ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import base64
import json
import os
import re
import struct
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .config import HinvError

SPEC_PATH = Path(__file__).resolve().parent.parent / "identify" / "identify_spec.json"
API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"
DEFAULT_MODEL = "claude-opus-5-5"
MAX_IMAGE_BYTES = 5_000_000


def load_spec(path: Path | None = None) -> dict:
    return json.loads((path or SPEC_PATH).read_text(encoding="utf-8"))


# ---- barcodes ---------------------------------------------------------------------------

def gs1_valid(code: str) -> bool:
    """True for an EAN-13, UPC-A (12 digits) or EAN-8 whose last digit is the right check digit."""
    if not re.fullmatch(r"\d+", code or "") or len(code) not in (8, 12, 13):
        return False
    digits = [int(c) for c in code]
    check = digits.pop()
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    return (10 - total % 10) % 10 == check


def valid_barcodes(decoded: list) -> list[str]:
    """Keep only decoder-read codes with a valid check digit (duplicates dropped, order kept)."""
    out: list[str] = []
    for c in decoded or []:
        text = str(c.get("text") if isinstance(c, dict) else c).strip()
        if gs1_valid(text) and text not in out:
            out.append(text)
    return out


def decode_barcodes(image_bytes: bytes) -> list[str]:
    """Optional: read barcodes with the zxing-cpp decoder (pip install zxing-cpp pillow). Empty list without it."""
    try:
        import io
        import zxingcpp  # type: ignore
        from PIL import Image  # type: ignore
        img = Image.open(io.BytesIO(image_bytes))
        return valid_barcodes([r.text for r in zxingcpp.read_barcodes(img)])
    except Exception:
        return []


# ---- image size and boxes ----------------------------------------------------------------

def sniff(data: bytes) -> tuple[str, int, int]:
    """(media type, width, height) of a JPEG or PNG, read from the header. HEIC and others are refused."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return "image/png", w, h
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            (length,) = struct.unpack(">H", data[i + 2:i + 4])
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                h, w = struct.unpack(">HH", data[i + 5:i + 9])
                return "image/jpeg", w, h
            i += 2 + length
        raise HinvError("could not read the size of this JPEG")
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftypheif"):
        raise HinvError("HEIC photos are not supported. Set the phone camera to 'Most Compatible' (JPEG) or export the photo as JPEG.")
    raise HinvError("unsupported image: use a JPEG or PNG photo")


def bbox_to_1000(bbox, width: int | None = None, height: int | None = None) -> list[int]:
    """Pixel box [x0,y0,x1,y1] -> 0-1000 units of the photo, clamped, corners in order.
    Without a size the box is taken as already in 0-1000 units. A missing or broken box means the whole photo."""
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or not all(isinstance(v, (int, float)) for v in bbox):
        return [0, 0, 1000, 1000]
    vals = list(bbox)
    if width and height:
        vals = [v * 1000.0 / (width if i % 2 == 0 else height) for i, v in enumerate(vals)]
    x0, y0, x1, y1 = (max(0, min(1000, round(v))) for v in vals)
    return [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]


# ---- the Claude call ---------------------------------------------------------------------

def build_prompt(spec: dict, known: list[str], barcodes: list[str], size: tuple[int, int] | None) -> str:
    text = spec["prompt"]
    if size:
        text += f"\n\nThis photo is {size[0]} x {size[1]} pixels (width x height). Give every bbox in pixels of this photo."
    text += "\n\nItems already in this box (copy the exact name into existing when it is the same product):\n"
    text += "\n".join("- " + str(k)[:140] for k in known[:400]) or "(none)"
    text += "\n\nBarcodes decoded exactly from this photo (the digits are certain):\n"
    text += "\n".join(barcodes[:50]) or "(none)"
    return text


def build_request(spec: dict, image: bytes, media_type: str, prompt: str, model: str | None = None,
                  effort: str | None = "low") -> dict:
    output = {"format": {"type": "json_schema", "schema": spec["schema"]}}
    if effort:
        output["effort"] = effort
    return {"model": model or os.environ.get("HINV_MODEL", DEFAULT_MODEL), "max_tokens": 16000, "output_config": output,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media_type,
                                             "data": base64.b64encode(image).decode()}},
                {"type": "text", "text": prompt}]}]}


def call_claude(body: dict, api_key: str | None = None, transport=None, timeout: int = 120) -> dict:
    """POST to the Messages API. `transport(url, headers, body) -> dict` lets tests run offline."""
    key = api_key or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise HinvError("set ANTHROPIC_API_KEY to read photos (or pass --reply with a recorded reply)")
    headers = {"x-api-key": key, "anthropic-version": API_VERSION, "content-type": "application/json"}
    if transport:
        return transport(API_URL, headers, body)
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise HinvError(f"Claude API answered {e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as e:
        raise HinvError(f"cannot reach the Claude API: {e.reason}") from None


def parse_reply(reply: dict) -> dict:
    """The structured result {photo_note, lines} from a Messages API reply."""
    if reply.get("stop_reason") == "refusal":
        raise HinvError("The model declined this photo; try another photo.")
    if reply.get("stop_reason") == "max_tokens":
        raise HinvError("Too many items in one photo; take closer photos of parts of the box.")
    text = "".join(b.get("text", "") for b in reply.get("content", []) if b.get("type") == "text")
    try:
        res = json.loads(text)
    except ValueError:
        raise HinvError("the reply was not valid JSON; try again") from None
    if not isinstance(res.get("lines"), list):
        raise HinvError("the reply had no 'lines' list")
    return res


def load_recorded_reply(path: Path) -> tuple[dict, tuple[int, int] | None]:
    """A saved reply (examples/sample_identify_reply.json): the API reply plus the photo size it was made for."""
    j = json.loads(Path(path).read_text(encoding="utf-8"))
    size = tuple(j["_photo_size"]) if j.get("_photo_size") else None
    return j, size  # type: ignore[return-value]


# ---- duplicate warnings --------------------------------------------------------------------

_FILLER = {"and", "with", "the", "for", "of", "in", "to", "on", "pack", "set", "kit", "bag", "box",
           "assorted", "old", "new", "model", "unknown"}


def _tokens(s: str) -> set[str]:
    out = set()
    for t in re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).split():
        if (len(t) > 1 or re.search(r"\d", t)) and t not in _FILLER:
            out.add(t[:-1] if len(t) > 3 and re.search(r"[^s]s$", t) else t)
    return out


def looks_like(a: str, b: str) -> float:
    """Score above 0 when two names probably mean the same product.

    Plurals and filler words are ignored. If both names carry a size or model number and they
    share none ('1GB' vs '2GB'), they are different items."""
    A, B = _tokens(a), _tokens(b)
    if not A or not B:
        return 0.0
    na = [t for t in A if re.search(r"\d", t)]
    nb = [t for t in B if re.search(r"\d", t)]
    if na and nb and not any(t in B for t in na):
        return 0.0
    n = len(A & B)
    j = n / (len(A) + len(B) - n)
    c = n / min(len(A), len(B))
    if j >= 0.6 or (c >= 0.75 and n >= 3) or (c >= 0.6 and n >= 4):
        return max(j, c * 0.9)
    return 0.0


# ---- the review table ------------------------------------------------------------------------

@dataclass
class ReviewLine:
    name: str
    code: str | None            # existing item code; None = a new item
    group: str
    qty: float
    uom: str
    expiry: str
    confidence: str
    estimated: bool
    bbox: list
    barcode: str
    note: str
    keep: bool = True
    warnings: list = field(default_factory=list)

    @property
    def sure(self) -> str:
        return {"high": "yes", "medium": "fairly"}.get(self.confidence, "UNSURE")

    def as_stock_line(self) -> dict:
        d = {"item_name": self.name, "group": self.group, "qty": self.qty, "uom": self.uom,
             "notes": self.note + (" Count is an estimate from the photo." if self.estimated else "")}
        if self.code:
            d["item_code"] = self.code
        if self.expiry:
            d["expiry"] = self.expiry
        if self.barcode:
            d["barcode"] = self.barcode
        return d


@dataclass
class Review:
    box: str
    path: str
    photo_note: str
    lines: list
    box_items: int = 0
    box_units: float = 0.0

    def kept(self) -> list[ReviewLine]:
        return [ln for ln in self.lines if ln.keep]


def build_review(result: dict, *, box: str, tree, stock_rows: list[dict], items: list[dict],
                 barcodes: list[str] | None = None, image_size: tuple[int, int] | None = None) -> Review:
    """Turn Claude's lines into review lines. Nothing here writes anything.

    stock_rows: Stock.rows() (with item_name and path); items: backend.get_items()."""
    codes = set(barcodes or [])
    by_code = {i["name"]: i for i in items}
    here = [r for r in stock_rows if tree.under(r["warehouse"], box)]
    item_stock: dict[str, dict] = {}
    for r in stock_rows:
        e = item_stock.setdefault(r["item_code"], {"name": r["item_name"], "boxes": {}})
        e["boxes"][r["warehouse"]] = e["boxes"].get(r["warehouse"], 0.0) + r["qty"]

    def where(entry):
        return ", ".join(f"{tree.path(w)} ({q:g})" for w, q in list(entry["boxes"].items())[:2] if q > 0)

    out = []
    for raw in result.get("lines", []):
        name = (raw.get("existing") or raw.get("item_name") or "").strip()[:140]
        if not name:
            continue
        bc = raw.get("barcode") or ""
        if bc not in codes:                      # only decoder-read, check-digit-valid codes count
            bc = ""
        item = next((i for i in items if bc and bc in i.get("barcodes", [])), None)
        if item is None:
            item = next((i for i in items if i["item_name"] == name), None)
        ln = ReviewLine(name=name, code=item["name"] if item else None, group=raw.get("group", "household"),
                        qty=float(raw.get("qty") or 0), uom=raw.get("uom") or "Nos", expiry=raw.get("expiry") or "",
                        confidence=raw.get("confidence", "low"), estimated=bool(raw.get("estimated")),
                        bbox=bbox_to_1000(raw.get("bbox"), *(image_size or (None, None))), barcode=bc,
                        note=raw.get("note") or "")
        entry = item_stock.get(ln.code) if ln.code else None
        if entry:
            in_here = sum(q for w, q in entry["boxes"].items() if tree.under(w, box))
            if in_here > 0:
                ln.warnings.append(f"Already in this box: {in_here:g}. Tick only if these are extra.")
            elif where(entry):
                ln.warnings.append(f"This item is already in {where(entry)}. If you moved it here, move it instead of adding it.")
        elif not ln.code:
            ranked = sorted(((looks_like(name, e["name"]), e) for e in item_stock.values()), key=lambda t: -t[0])
            for score, e in ranked[:2]:
                if score > 0 and where(e):
                    ln.warnings.append(f'Looks like "{e["name"]}", already in {where(e)}. If it is the same thing, leave this line out.')
        if ln.warnings:
            ln.keep = False
        out.append(ln)
    return Review(box=box, path=tree.path(box), photo_note=result.get("photo_note", ""), lines=out,
                  box_items=len({r["item_code"] for r in here}), box_units=sum(r["qty"] for r in here))


def render_review(rv: Review) -> str:
    """Plain-text review table. [x] lines are posted on confirm, [ ] lines are left out."""
    rows = [("", "Item", "Count", "Best before", "Item is", "Sure", "Note")]
    for ln in rv.lines:
        rows.append(("[x]" if ln.keep else "[ ]", ln.name, f"{ln.qty:g} {ln.uom}" + ("~" if ln.estimated else ""),
                     ln.expiry or "", "existing" if ln.code else "NEW", ln.sure, ln.note))
    widths = [max(len(r[i]) for r in rows) for i in range(6)]
    out = [f"Photo: {rv.photo_note}", f"Box:   {rv.path}"]
    if rv.box_items:
        out.append(f"This box already holds {rv.box_items} items ({rv.box_units:g} units). Add only what is not counted yet.")
    out.append("")
    for i, r in enumerate(rows):
        out.append("  ".join(r[c].ljust(widths[c]) for c in range(6)) + "  " + r[6])
        if i == 0:
            out.append("  ".join("-" * widths[c] for c in range(6)))
        else:
            for w in rv.lines[i - 1].warnings:
                out.append("      ! " + w)
    out += ["", "~ = count estimated from the photo. [ ] lines are left out unless you tick them.",
            "Nothing is posted until you confirm (--yes)."]
    return "\n".join(out)
