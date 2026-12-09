"""Command line: python -m hinv <command> ...

    find <text>                           where is my ...
    balance [--warehouse W]               what is in a box (or everywhere)
    locations                             the tree with item counts
    expiring [--days N]                   groceries expiring soon, expired ones included
    add-location --room R [...]           create Room > Storage > Level > Box (dry run unless --yes)
    apply <request.json>                  set / add / remove stock (dry run unless --yes)
    labels [--boxes ...] --out file.pdf   QR label PDF (needs qrcode + reportlab)
    identify <photo> --box B              photo -> review table (posting needs --yes)

Reads need ERPNEXT_URL, ERPNEXT_API_KEY and ERPNEXT_API_SECRET. Every write is a dry run unless --yes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import identify as ident
from . import labels as lab
from .backend import ERPClient
from .config import Config, HinvError
from .stock import Stock

DRY = "(dry run: nothing was written; add --yes to post)"


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="hinv", description="Home inventory on ERPNext")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text (read commands)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("find"); s.add_argument("text")
    s = sub.add_parser("balance"); s.add_argument("--warehouse", "-w")
    sub.add_parser("locations")
    s = sub.add_parser("expiring"); s.add_argument("--days", type=int, default=7)
    s = sub.add_parser("add-location")
    s.add_argument("--room", required=True); s.add_argument("--storage"); s.add_argument("--level")
    s.add_argument("--box", help='a name (1-40 characters) or "auto" for the next B001')
    s.add_argument("--loose", action="store_true", help="also make an Open spot for loose items")
    s.add_argument("--prefix"); s.add_argument("--yes", action="store_true")
    s = sub.add_parser("apply"); s.add_argument("request", type=Path, help="JSON file: {mode, warehouse, full_recount, items:[...]}")
    s.add_argument("--yes", action="store_true")
    s = sub.add_parser("labels")
    s.add_argument("--boxes", nargs="*"); s.add_argument("--under"); s.add_argument("--out", type=Path)
    s.add_argument("--layout", choices=lab.LAYOUTS, default="8up")
    s = sub.add_parser("identify")
    s.add_argument("photo", nargs="?", type=Path); s.add_argument("--box", required=True)
    s.add_argument("--reply", type=Path, help="a recorded reply instead of calling Claude (offline)")
    s.add_argument("--barcodes", nargs="*", default=[], help="codes read by your own decoder")
    s.add_argument("--model"); s.add_argument("--effort", default="low"); s.add_argument("--yes", action="store_true")
    return ap


def _table(rows: list[tuple], head: tuple) -> str:
    rows = [head] + rows
    w = [max(len(str(r[i])) for r in rows) for i in range(len(head))]
    return "\n".join("  ".join(str(c).ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in rows)


def run(argv: list[str], backend=None, cfg: Config | None = None, today: dt.date | None = None,
        out=print, claude_transport=None) -> int:
    a = _parser().parse_args(argv)
    cfg = cfg or Config.from_env()
    try:
        st = Stock(backend or ERPClient.from_env(), cfg, today)
        return _dispatch(a, st, out, claude_transport)
    except HinvError as e:
        out(f"hinv: {e}")
        return 2


def _dispatch(a, st: Stock, out, claude_transport) -> int:
    j = lambda obj: out(json.dumps(obj, indent=1, default=str))
    if a.cmd == "find":
        rows = st.find(a.text)
        if a.json:
            j(rows)
        else:
            out(_table([(r["item_name"], f"{r['qty']:g}", r["path"], r["expiry"] or "") for r in rows], ("Item", "Qty", "Where", "Best before"))
                if rows else f"Nothing called '{a.text}' is in stock.")
    elif a.cmd == "balance":
        rows = st.balance(a.warehouse)
        if a.json:
            j(rows)
        else:
            out(_table([(r["path"], r["item_name"], f"{r['qty']:g}", r["expiry"] or "") for r in rows], ("Where", "Item", "Qty", "Best before"))
                if rows else "Nothing in stock there.")
    elif a.cmd == "locations":
        rows = st.locations()
        if a.json:
            j(rows)
        else:
            for r in rows:
                tail = f"  ({r['items']} items, {r['units']:g} units)" if r["leaf"] else ""
                out("  " * r["depth"] + r["label"] + tail)
    elif a.cmd == "expiring":
        r = st.expiring(a.days)
        if a.json:
            j(r)
        else:
            out(f"Expiring within {a.days} days of {r['today']}: {r['count']} ({r['expired']} already expired)")
            out(_table([(x["item_name"], f"{x['qty']:g}", x["path"], x["expiry"] + (" EXPIRED" if x["expired"] else f" ({x['days_left']} d)"))
                        for x in r["rows"]], ("Item", "Qty", "Where", "Best before")) if r["rows"] else "Nothing expiring.")
    elif a.cmd == "add-location":
        r = st.add_location(a.room, a.storage, a.level, a.box, a.loose, a.prefix, dry_run=not a.yes)
        out(json.dumps(r, indent=1))
        out(DRY if r["dry_run"] else "created: " + ", ".join(r["would_create"]))
    elif a.cmd == "apply":
        req = json.loads(a.request.read_text(encoding="utf-8"))
        r = st.apply(req["mode"], req["warehouse"], req["items"], dry_run=not a.yes, full_recount=bool(req.get("full_recount")))
        out("\n".join(r["summary"]))
        if r["dry_run"]:
            out(json.dumps(r["payloads"], indent=1))
            out(DRY)
        else:
            out("posted: " + ", ".join(r["posted"]))
    elif a.cmd == "labels":
        data = lab.label_data(st.tree(), a.boxes, a.under)
        if not a.out:
            j(data)
        else:
            lab.make_pdf(data, str(a.out), a.layout)
            out(f"{len(data)} labels written to {a.out}")
    elif a.cmd == "identify":
        return _identify(a, st, out, claude_transport)
    return 0


def _identify(a, st: Stock, out, claude_transport) -> int:
    tree = st.tree()
    box = tree.resolve_place(a.box)
    items = st.b.get_items()
    rows = st.rows(tree, items)
    spec = ident.load_spec()
    codes = ident.valid_barcodes(a.barcodes)
    size = None
    if a.reply:
        reply, size = ident.load_recorded_reply(a.reply)
    else:
        if not a.photo:
            raise HinvError("give the photo to read, or --reply with a recorded reply")
        data = a.photo.read_bytes()
        if len(data) > ident.MAX_IMAGE_BYTES:
            raise HinvError("photo is over 5 MB; shrink it to about 1500 px on the long side")
        media, w, h = ident.sniff(data)
        size = (w, h)
        codes = codes or ident.decode_barcodes(data)
        known = sorted({r["item_name"] for r in rows if tree.under(r["warehouse"], box)})
        body = ident.build_request(spec, data, media, ident.build_prompt(spec, known, codes, size), a.model, a.effort)
        reply = ident.call_claude(body, transport=claude_transport)
    review = ident.build_review(ident.parse_reply(reply), box=box, tree=tree, stock_rows=rows, items=items,
                                barcodes=codes, image_size=size)
    out(ident.render_review(review))
    kept = review.kept()
    if not a.yes:
        out(f"\n{len(kept)} lines would be added. {DRY}")
        return 0
    if not kept:
        raise HinvError("nothing ticked: every line was left out")
    r = st.apply("add", box, [ln.as_stock_line() for ln in kept], dry_run=False)
    out("posted: " + ", ".join(r["posted"]))
    return 0


def main() -> None:  # pragma: no cover
    sys.exit(run(sys.argv[1:]))
