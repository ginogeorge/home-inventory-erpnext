# Home Inventory on ERPNext

[![tests](https://github.com/ginogeorge/home-inventory-erpnext/actions/workflows/tests.yml/badge.svg)](https://github.com/ginogeorge/home-inventory-erpnext/actions/workflows/tests.yml) ![license](https://img.shields.io/badge/license-PolyForm%20Noncommercial%201.0.0-blue) ![commercial license](https://img.shields.io/badge/commercial%20license-available-green)

A template for keeping a home inventory in [ERPNext](https://erpnext.com): every room, rack, shelf level and box is a warehouse; every box has a QR label; groceries carry best-before dates and show up in an "expiring" report; and a photo of a box can be read by Claude into a review table that you confirm before anything is posted. Every write is a dry run unless you say otherwise.

The write-up that goes with it, with what worked and what broke: **[How I Built a Home Inventory on ERPNext: QR Labels, Expiry Dates and AI Photo Put-Away](https://ginojohn.com/home-inventory-erpnext)**.

> For general information only. The sample house is made up. See [Use at your own risk](#use-at-your-own-risk).

```mermaid
flowchart LR
    A[Photo of a box] --> B[Barcode decoder<br/>check digit]
    A --> C[Claude<br/>structured JSON]
    B --> D[Review table<br/>duplicate warnings]
    C --> D
    D --> E{You confirm}
    E --> F[Stock Entry /<br/>Stock Reconciliation]
    F --> G[(ERPNext)]
    G --> H[Find, box contents,<br/>expiring, QR labels]
```

## Try it in one minute

```bash
python examples/demo.py
```

No ERPNext, no API keys, no network. It builds a made-up house in an in-memory ERPNext, then prints the location tree with counts, a `find drill`, one box's contents, the groceries expiring in 30 days (with a fixed "today"), a dry-run Material Receipt, a refused expired batch, and a photo review built from a recorded reply with one UNSURE line and three duplicate warnings. Python 3.11+, standard library only.

## What's in the repo

| Path | What it is |
|---|---|
| [`hinv/locations.py`](hinv/locations.py) | Room > Storage > Level > Box as warehouses with a company suffix (`Garage Rack 1 L3 - SH`), unique box names, `auto` numbering, optional Open spot |
| [`hinv/stock.py`](hinv/stock.py) | `set` / `add` / `remove`, item matching, batch and expiry rules, earliest-expiry-first removal, `find`, `balance`, `expiring` |
| [`hinv/identify.py`](hinv/identify.py) | Claude photo reading, GS1 check digits, pixel to 0-1000 boxes, duplicate warnings, review table |
| [`hinv/labels.py`](hinv/labels.py) | QR label data and the PDF writer (2 x 1 inch, or 8 per Letter page) |
| [`hinv/cli.py`](hinv/cli.py) | `python -m hinv ...` |
| [`hinv/backend.py`](hinv/backend.py), [`hinv/fake.py`](hinv/fake.py) | The ERPNext REST client (urllib) and an in-memory fake for tests and the demo |
| [`identify/identify_spec.json`](identify/identify_spec.json) | The rules and JSON schema the model follows |
| [`erpnext/`](erpnext/) | The in-ERPNext pieces: [`home_inventory_page.js`](erpnext/home_inventory_page.js) (the screen), [`server_script_identify.py`](erpnext/server_script_identify.py), [`home_inventory_settings.json`](erpnext/home_inventory_settings.json), [`home_stock_detail.sql`](erpnext/home_stock_detail.sql), [`INSTALL.md`](erpnext/INSTALL.md) |
| [`sample_data/sample_house.json`](sample_data/sample_house.json) | A made-up house: Garage, Kitchen, Basement, 8 places, 12 items |
| [`examples/demo.py`](examples/demo.py), [`examples/sample_identify_reply.json`](examples/sample_identify_reply.json) | The offline demo and a recorded Claude reply |
| [`tests/`](tests/) | Offline unit tests |
| [`docs/architecture.md`](docs/architecture.md), [`docs/lessons.md`](docs/lessons.md) | How it fits together, and what went wrong along the way |
| [`tools/privacy_scan.py`](tools/privacy_scan.py), [`tools/build_server_script.py`](tools/build_server_script.py) | CI scan for IPs, e-mails, tokens and card-like numbers; builds the server script from the spec |

## Set up ERPNext

This targets **ERPNext v15**. Do it on a test site first.

1. **Company.** Create a company for the house (the sample is `Sample Home`, abbreviation `SH`). On the company, leave **Enable Perpetual Inventory** unticked. That is what keeps every stock movement out of your ledgers; see [why](docs/architecture.md#why-perpetual-inventory-is-off). Never use a company that holds real books.
2. **Item groups.** Create five groups under All Item Groups: `Home Groceries`, `Home Tools`, `Home Power Tools`, `Home Hardware & Fasteners`, `Home Household`. The CLI maps the short keys `groceries`, `tools`, `power tools`, `hardware`, `household` to them.
3. **Warehouse tree.** Create one group warehouse called `House` under the company's `All Warehouses`. Everything else comes from the CLI:

   ```bash
   python -m hinv add-location --room Garage --storage "Rack 1" --level 3 --box auto           # dry run
   python -m hinv add-location --room Garage --storage "Rack 1" --level 3 --box auto --yes     # creates Garage, Garage Rack 1, L3 and B001
   ```

   Rooms, storage and levels are group warehouses; a box is a leaf and the only place stock lives. Add `--loose` for an "Open" spot for things that sit on a level with no box.
4. **Batch and expiry.** Nothing to switch on globally: the CLI creates new grocery items with batch tracking and expiry on. In Stock Settings, tick **Use Serial / Batch Fields** (so a row can name its batch), and leave negative stock off.
5. **An API user with only stock roles.** Create a user, give it **Stock User**, **Stock Manager** and **Item Manager** and nothing else (no Accounts roles, no System Manager). Open the user, API Access, Generate Keys. The key is shown once.
6. **Environment variables.** Never put these in the repo:

   ```bash
   export ERPNEXT_URL=http://localhost:8000
   export ERPNEXT_API_KEY=...
   export ERPNEXT_API_SECRET=...
   export HINV_COMPANY="Sample Home"      # your company name
   export HINV_ABBR=SH                    # its abbreviation
   export ANTHROPIC_API_KEY=...           # only for `identify`
   ```

## The commands

`python -m hinv [--json] <command>`. Reads need the three ERPNext variables. Everything that writes is a **dry run unless you add `--yes`**.

| Command | What it does |
|---|---|
| `find <text>` | Where is my ...: item, quantity, path, best-before |
| `balance [--warehouse W]` | What is in a box (or under a room, rack or level, or everywhere) |
| `locations` | The tree with item and unit counts per box |
| `expiring [--days N]` | Groceries expiring within N days (default 7), already-expired ones included |
| `add-location --room R [--storage S] [--level L] [--box NAME\|auto] [--loose] [--prefix P] [--yes]` | Create the missing parts of Room > Storage > Level > Box and print the label data |
| `apply <request.json> [--yes]` | `set` / `add` / `remove` stock from a file (see below) |
| `labels [--boxes B ...] [--under ROOM] [--layout 8up\|2x1] [--out file.pdf]` | QR labels; without `--out` it prints the label data |
| `identify <photo> --box B [--reply file] [--barcodes ...] [--model M] [--yes]` | Read a photo into a review table; posting needs `--yes` |

A request file for `apply`:

```json
{"mode": "add", "warehouse": "B001",
 "items": [{"item_name": "Cordless Drill 20V", "group": "power tools", "qty": 1},
           {"item_name": "Spaghetti 1 lb", "group": "groceries", "qty": 3, "expiry": "2027-03-31"}]}
```

- `set` is the count in that box (Stock Reconciliation); `"full_recount": true` also zeroes anything in the box that is not listed. `add` puts things in (Material Receipt). `remove` takes them out (Material Issue).
- Items are matched by `item_code`, then `barcode`, then exact `item_name` in a home group; otherwise a new `HOME-<NAME>` item is made.
- Groceries are batch and expiry tracked, one batch per date (`<item>-YYYYMMDD`). `add` refuses a grocery with no date (unless `shelf_life_days` is given) and refuses a date that has passed. `remove` without a date takes the earliest date first.
- Loose small parts are one bag line, quantity 1, with the rough count in `notes` (`hinv.stock.bag_line()`).

## Labels

```bash
pip install qrcode reportlab                        # only for the PDF; everything else is standard library
python -m hinv labels --out labels.pdf              # every box, 8 per Letter page, cut on the dashed lines
python -m hinv labels --boxes B001 "Holiday Lights" --layout 2x1 --out small.pdf
```

The QR holds the exact warehouse name (`B001 - SH`), so the scan button in ERPNext, or the screen below, opens that one box. The box name is printed big with its path under it. Box names are unique in the house on purpose: a duplicate would make the QR ambiguous. Pick names you will keep and print once the layout settles; a rename makes the old label wrong.

## The screen inside ERPNext

[`erpnext/home_inventory_page.js`](erpnext/home_inventory_page.js) is a Custom HTML Block with four tabs: **Find**, **Box** (contents, put in, take out, set count, add item, upload photos), **Expiring** and **Locations** (new box, new room, rack or level, move a box). A scan box accepts a typed or USB-scanned code, and **Scan with camera** reads a box label or a product barcode. Every post shows a summary and waits for Confirm; it makes Stock Entries and Stock Reconciliations only, never a ledger entry. It works in a phone browser too.

It is **adapted from a working setup**: test it on a test site first. The company comes from one constant at the top. Install steps, including the one decision you must make yourself (server scripts), are in [`erpnext/INSTALL.md`](erpnext/INSTALL.md).

## AI photo put-away

```bash
export ANTHROPIC_API_KEY=...
python -m hinv identify box.jpg --box B003            # prints the review table, posts nothing
python -m hinv identify box.jpg --box B003 --yes      # posts the ticked lines as one Material Receipt
python -m hinv identify --box B003 --reply examples/sample_identify_reply.json     # offline, recorded reply
```

1. Photos must be JPEG or PNG (set the phone camera to the most compatible format; shrink to about 1500 px on the long side).
2. Barcodes are read by a decoder, never by the model. Install `zxing-cpp` and `pillow` to decode automatically, or pass your own with `--barcodes`. Only codes with a valid check digit (EAN-13, UPC-A, EAN-8) count.
3. Claude (default model `claude-opus-5-5`, set `HINV_MODEL` or `--model`) lists one line per product following [`identify/identify_spec.json`](identify/identify_spec.json): estimated counts, never an invented brand, date or barcode, never copied personal data, a confidence level and a box around each item.
4. The review table marks each line ticked or not. A line starts **unticked** with a warning when it is already in this box, already in another box, or a new name that looks like something stocked. Low-confidence lines say UNSURE and stay ticked until you decide.
5. Nothing is posted without `--yes` (in ERPNext: the Confirm button).

Photos of your home can show addresses, mail and people. Read the table, and do not send photos you would not want a third-party service to see.

## Guardrails

- **Dry run by default.** The plan is built from the current state and printed as the exact payloads; a test proves a dry run makes no write call.
- **Stock only in leaf locations;** a company check keeps it to your house.
- **Perpetual inventory off,** so nothing posts to a ledger. Zero valuation rate on purpose.
- **Expiry is enforced.** No grocery without a date, no expired batch, earliest date out first.
- **Unique box names,** so a QR points to one place.
- **A model never writes.** It proposes; a person confirms.
- **Secrets stay in the environment.** The ERPNext keys and the Anthropic key are read from variables; in ERPNext the Anthropic key lives in a Password field. CI scans for IPs, e-mails, tokens and card-like numbers.

## Run the tests

```bash
python -m unittest discover -s tests -v      # offline: fake ERPNext, recorded Claude reply
python examples/demo.py
python tools/privacy_scan.py --quiet .
node --check erpnext/home_inventory_page.js
```

The label tests skip themselves when `qrcode` and `reportlab` are not installed.

## Status

A reference template, not a drop-in product. The tests run against an in-memory fake that mimics the ERPNext rules this code relies on; `hinv/backend.py` shows the real REST calls, written for ERPNext v15. Try it on a test site before you point it at anything you care about.

## Use at your own risk

- This is sample code for learning and as a starting point. It comes with no warranty of any kind; see [LICENSE](LICENSE).
- It is not professional advice of any kind. The sample house, items and barcodes are made up.
- Back up your ERPNext site before you run anything that writes, and try it on a test site first.
- AI readings of photos can be wrong. Check every line before you confirm.
- These are my own views, not those of any employer or client.

## About

Built by a program and operations leader who designs AI automation for real businesses. [ginojohn.com](https://ginojohn.com) · [Get in touch](https://ginojohn.com/contact)

## License

Dual licensed:

- **Free** for personal use, study, research, hobby projects and noncommercial organizations, under the [PolyForm Noncommercial License 1.0.0](LICENSE).
- **Commercial use** (inside a business, as a paid or hosted service, in client work, or resold) needs a commercial license from me. See [COMMERCIAL-LICENSE.md](COMMERCIAL-LICENSE.md) or [get in touch](https://ginojohn.com/contact).
