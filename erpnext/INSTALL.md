# Installing the screen and the Identify button in ERPNext

_Last checked end to end on an ERPNext v15 test site on 2026-12-09: report, screen, Expiring, Confirm, Identify with a real Claude call, labels; no GL entries for the sample company._

> **Adapted from a working setup. Try everything here on a test site first, and take a site backup before you touch a live one.** The `hinv` command line works without any of this; these pieces only add the in-ERPNext screen (works on a phone) and the Identify button.

What you install, and what it needs:

| Piece | File | Needs |
|---|---|---|
| Stock report the screen reads | `home_stock_detail.sql` | a Query Report (System Manager) |
| The screen | `home_inventory_page.js` | a Custom HTML Block and a Workspace |
| Settings form for the AI key | `home_inventory_settings.json` | a single DocType (System Manager) |
| Identify method | `server_script_identify.py` | **server scripts enabled on the bench** (read step 3) |

Set up the company, item groups, warehouse tree and API user first (README, "Set up ERPNext").

## 1. The stock report

1. Open `/app/report/new`. Name: `Home Stock Detail`. Report type: **Query Report**. Reference doctype: `Bin`. Is standard: No.
2. Paste `home_stock_detail.sql` into the query box. Replace both `'Sample Home'` with your company name. The file has no comment lines on purpose: Frappe only runs a report query that starts with `SELECT`, so do not add a comment above it. It returns one row per box, item and batch; batch items are summed from submitted Serial and Batch Bundles (so expired batches still show), everything else comes from Bin.
3. Roles: System Manager, Stock Manager, Stock User. Save, then run it once to check it lists your stock.

## 2. The screen

1. Open `/app/custom-html-block/new`. Name: `Home Inventory`. Leave Private off.
2. Paste `home_inventory_page.js` into the **Script** field. Edit the three constants at the top: `CO` (company), `ABBR` (its abbreviation) and, if you named it differently, the root group `House`.
3. Roles: System Manager, Stock Manager, Stock User. Save.
4. Open `/app/workspace/new`. Title: `Home Inventory`, module Stock, public. In the content, add a **Custom Block** and pick `Home Inventory`. Save.
5. Open `/app/home-inventory`. On a phone, use the browser menu, Add to Home screen.

Needs the roles System Manager, Stock Manager or Stock User to use it, and Item Manager to create new items.

## 3. Switch on server scripts (only for the Identify button) - a site-admin decision

The Identify button calls a **Server Script**, and Frappe keeps server scripts off by default. Turning them on is a bench-wide setting:

```bash
bench set-config -g server_script_enabled true     # then restart the bench
```

What this switches on, so you can decide:

- Anyone with the System Manager role (the role that can create Server Script documents) can write Python that runs on your server, in Frappe's restricted sandbox: API methods, document events and scheduled jobs.
- The setting is **bench-wide**: every site on that bench gets it, not only the one you are working on.
- The sandbox limits what a script can do, but it is still code execution by an administrator. If other people have System Manager on your site, or the bench hosts other sites you do not control, do not turn it on.

If you leave it off, the screen still works. Use `python -m hinv identify <photo> --box <box>` for photo put-away instead; it does the same job from your own computer.

## 4. The settings form and the Identify method

1. Create the single DocType from `home_inventory_settings.json`. On the bench server, in `bench --site <site> console`:

   ```python
   import json
   frappe.get_doc(json.load(open("/path/to/home_inventory_settings.json"))).insert(ignore_permissions=True)
   frappe.db.commit()
   ```

   (or create the DocType by hand in the UI with the same four fields: Check `enabled`, Data `model`, Select `effort`, Password `anthropic_api_key`; System Manager only).
2. Open `/app/server-script/new`. Name: `Home Inventory Identify`. Script type: **API**. API method: `home_inv_identify`. Allow guest: **off**. Paste `server_script_identify.py`. Save.
3. Open `/app/home-inventory-settings`, tick **Photo identify on**, pick the model, and paste your Anthropic API key into the Password field. It is stored encrypted and never shown again. Do not put the key in a URL, a script or a chat.

To change the rules the model follows, edit `identify/identify_spec.json`, run `python tools/build_server_script.py`, and paste the new `server_script_identify.py` into the Server Script again. A test fails if the two drift apart.

## 5. Check it

On the test site, in this order:

1. The screen opens, the box list shows your warehouses, and **Locations** lists them with the same paths as `python -m hinv locations`.
2. Scan or pick a box, **Add item**, press Review, read the summary, press Confirm: one Material Receipt appears in Stock Entry, and no GL Entry exists for your company.
3. **Expiring** shows a grocery you added with a date. Adding a grocery without a date is refused.
4. Upload a photo to a box and press **Identify**. You should see a review table with pictures cropped from the photo, duplicate warnings in yellow, and nothing posted until Confirm.

## What the screen never does

It never posts without a Confirm dialog, never writes a ledger entry (Stock Entry and Stock Reconciliation only), and never touches warehouses outside the company set in `CO`.
