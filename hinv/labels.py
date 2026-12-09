"""QR labels for boxes and shelves.

The QR code holds the exact ERPNext warehouse name (for example "B001 - SH"), so the scan button in
ERPNext, or the screen in erpnext/home_inventory_page.js, opens that one place. The box name is printed
big and its path below it.

label_data() needs nothing but the standard library. make_pdf() needs the optional packages
`qrcode` and `reportlab` (pip install qrcode reportlab); without them AVAILABLE is False.
"""
from __future__ import annotations

from .locations import Tree

try:  # optional
    import qrcode
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.units import inch
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas
    AVAILABLE = True
except ImportError:  # pragma: no cover - depends on the environment
    AVAILABLE = False

LAYOUTS = ("8up", "2x1")


def label_data(tree: Tree, boxes: list[str] | None = None, under: str | None = None) -> list[dict]:
    """[{"code", "box", "where"}] for the chosen boxes (by name), everything under a place, or every box."""
    places = tree.places()
    if boxes:
        chosen = [tree.resolve_place(b) for b in boxes]
    elif under:
        root = tree.resolve_place(under)
        chosen = [p for p in places if tree.under(p, root)]
    else:
        chosen = places
    out = []
    for wh in chosen:
        parent = tree.by_name[wh].get("parent_warehouse")
        out.append({"code": wh, "box": tree.label(wh), "where": tree.path(parent) if parent else ""})
    return out


def _need():
    if not AVAILABLE:
        raise RuntimeError("label PDFs need the optional packages: pip install qrcode reportlab")


def _fit(text, font, size, width, minimum=7):
    while size > minimum and stringWidth(text, font, size) > width:
        size -= 0.5
    while stringWidth(text, font, size) > width and len(text) > 3:
        text = text[:-2] + "..."
    return text, size


def _parts(where: str):
    for part in where.split(" > "):
        if part[:1] == "L" and part[1:].isdigit():
            part = "Level " + part[1:]
        if part:
            yield part


def make_pdf(labels: list[dict], out_path: str, layout: str = "8up", footer: str = "scan the box first, then the items") -> str:
    """Write the label PDF. 8up = 8 labels per US Letter page (cut on the dashed lines); 2x1 = one 2 x 1 inch label per page."""
    _need()
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {LAYOUTS}")
    if layout == "2x1":
        return _pdf_2x1(labels, out_path)
    c = canvas.Canvas(out_path, pagesize=letter)
    w, h = 3.75 * inch, 2.3 * inch
    x0, top = 0.4 * inch, letter[1] - 0.45 * inch
    for i, lab in enumerate(labels):
        if i and i % 8 == 0:
            c.showPage()
        k = i % 8
        x, y = x0 + (k % 2) * (w + 0.2 * inch), top - (k // 2 + 1) * h - (k // 2) * 0.15 * inch
        c.setDash(3, 3)
        c.rect(x, y, w, h)
        c.setDash()
        q = 1.9 * inch
        c.drawImage(ImageReader(qrcode.make(lab["code"], box_size=10, border=1).get_image()), x + 0.12 * inch, y + (h - q) / 2, q, q)
        tx, tw = x + 2.1 * inch, w - 2.2 * inch
        name = "OPEN SPOT" if lab["box"].endswith(" Open") else lab["box"].upper()
        text, size = _fit(name, "Helvetica-Bold", 24, tw, 11)
        c.setFont("Helvetica-Bold", size)
        c.drawString(tx, y + h - 0.55 * inch, text)
        c.setFont("Helvetica", 9)
        ty = y + h - 0.85 * inch
        for part in _parts(lab.get("where") or ""):
            if ty > y + 0.4 * inch:
                c.drawString(tx, ty, _fit(part, "Helvetica", 9, tw)[0])
                ty -= 0.17 * inch
        c.setFont("Helvetica", 6)
        c.drawString(tx, y + 0.15 * inch, _fit(lab["code"], "Helvetica", 6, tw)[0])
    c.setFont("Helvetica", 7)
    c.drawString(0.4 * inch, 0.3 * inch, f"{footer} - cut on dashed lines")
    c.save()
    return out_path


def _pdf_2x1(labels, out_path):
    w, h = 2 * inch, 1 * inch
    c = canvas.Canvas(out_path, pagesize=(w, h))
    for lab in labels:
        q = 0.86 * inch
        c.drawImage(ImageReader(qrcode.make(lab["code"], box_size=10, border=1).get_image()), 0.06 * inch, (h - q) / 2, q, q)
        tx, tw = 0.98 * inch, w - 1.04 * inch
        name = "OPEN SPOT" if lab["box"].endswith(" Open") else lab["box"].upper()
        text, size = _fit(name, "Helvetica-Bold", 17, tw, 8)
        c.setFont("Helvetica-Bold", size)
        c.drawString(tx, h - 0.34 * inch, text)
        c.setFont("Helvetica", 7)
        ty = h - 0.52 * inch
        for part in list(_parts(lab.get("where") or ""))[:3]:
            c.drawString(tx, ty, _fit(part, "Helvetica", 7, tw, 5)[0])
            ty -= 0.12 * inch
        c.showPage()
    c.save()
    return out_path
