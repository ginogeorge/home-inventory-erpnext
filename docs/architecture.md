# Architecture

```mermaid
flowchart LR
    P[Photo] --> D[Barcode decoder<br/>software, check digit]
    P --> C[Claude<br/>structured JSON lines]
    D --> R[Review table<br/>duplicate warnings]
    C --> R
    R --> Y{A person confirms}
    Y --> S[hinv.stock<br/>plan, dry run by default]
    S --> E[(ERPNext<br/>Stock Entry / Reconciliation)]
    L[hinv.locations<br/>Room > Storage > Level > Box] --> S
    L --> Q[QR labels]
    E --> X[Find, balance, expiring]
```

## Pieces

| Module | Job |
|---|---|
| `hinv/backend.py` | The only code that talks to ERPNext (REST, urllib, API key and secret from the environment). Five calls: read warehouses, items, batches, stock; insert and submit |
| `hinv/fake.py` | An in-memory ERPNext for tests and the demo. It refuses expired batches and negative stock, so those rules are tested without a server |
| `hinv/locations.py` | The warehouse tree, naming, uniqueness, `auto` box numbers, Open spots. Plans what is missing; creates nothing |
| `hinv/stock.py` | `set`, `add`, `remove`; item matching; batch and expiry rules; first-expiry-first-out; reports. Returns a plan; only `dry_run=False` posts |
| `hinv/identify.py` | Claude call (Messages API, structured JSON), check digits, box conversion, duplicate warnings, review table |
| `hinv/labels.py` | Label data (no dependencies) and the optional PDF writer (`qrcode`, `reportlab`) |
| `hinv/cli.py` | `python -m hinv ...` |
| `erpnext/` | The same ideas inside ERPNext: a screen (Custom HTML Block), a server script for Identify, a settings DocType, a stock report |

## The location model

One company, one tree of Warehouses. Room, storage, level and box are all warehouses; a box is a **leaf** and the only place stock lives. Group warehouses (room, storage, level) hold nothing, which keeps counts honest: a level's contents is the sum of its boxes.

```
House - SH
  Garage - SH
    Garage Rack 1 - SH
      Garage Rack 1 L3 - SH
        B001 - SH                   <- stock lives here
        Garage Rack 1 L3 Open - SH  <- optional spot for things with no box
```

- The company abbreviation (`SH`) is added by ERPNext to every warehouse name. `Config.wh()` and `Config.base()` convert both ways.
- The display path drops repeated words: `Garage > Rack 1 > L3 > B001`.
- A box name is 1-40 characters from `A-Za-z0-9 #._-` and is unique across the whole house, so a QR code points to one place. A clash is refused and the message says where the name is already used.
- `auto` takes the next free `B001`, `B002`, ...

## Why every write is a dry run first

`Stock.apply()` always builds a `Plan` (new items, new batches, one stock document) by reading the current state. With `dry_run=True`, the default, that plan is returned as the exact payloads that would be sent, and the backend's `insert` and `submit` are never called; a test counts writes to prove it. The CLI turns the flag off only with `--yes`.

## Items and groceries

- Match order: item code, barcode, exact name in a home group; otherwise a new `HOME-<NAME>` item.
- The groceries group is batch and expiry tracked. One batch per best-before date, id `<item code>-YYYYMMDD`, so one item can sit in a box with two dates.
- `add` refuses a grocery with no best-before date (unless `shelf_life_days` is given) and refuses a date that has already passed. `remove` without a date takes the earliest date first.
- Loose small parts are one bag line, quantity 1, with the rough count in the note (`bag_line()`).

## Why perpetual inventory is off

With perpetual inventory on, every stock movement posts a General Ledger entry against stock and expense accounts, and ERPNext wants a valuation rate for each item. A household has no use for that: you want to know where things are, not to value a shelf of screws. Leave **Enable Perpetual Inventory** unticked on the company, give items a rate of 0 (the template sets `allow_zero_valuation_rate`), and nothing here touches a ledger. Do not point this at a company that holds real books.

## The photo flow

1. **Barcodes** are read by software. A model can misread digits; a decoder cannot. Only codes with a valid GS1 check digit (EAN-13, UPC-A, EAN-8) are accepted, and the model may only copy a code from that list.
2. **Claude** gets the photo (as JPEG or PNG), the names already in the box, the decoded codes and the rules in `identify/identify_spec.json`, and must answer in the JSON shape of that spec.
3. Its boxes are in pixels of the photo; they are converted to 0-1000 units and clamped, so a crop can be cut anywhere.
4. **Duplicate warnings** start a line unticked: already in this box; already in another box; or a new name that looks like something stocked (shared words with plurals and filler ignored; different sizes or model numbers count as different).
5. **Review table.** Low-confidence lines are marked UNSURE and stay ticked until a person decides. Nothing is posted without an explicit confirm.

The same rules and the same conversion run in two places, on your computer (`hinv/identify.py`) and inside ERPNext (`erpnext/server_script_identify.py`, built from the same spec); a test runs the server script against a stub and compares the results.
