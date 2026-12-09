# Security

This repository is a template. It contains no credentials, hostnames, account numbers or real inventory data. Every house, room, box, item and barcode in `sample_data/` is invented (the barcodes use the GS1 internal-use prefix 2).

- Keep real values in environment variables or a secrets manager, never in the repo (`hinv/backend.py` reads `ERPNEXT_URL`, `ERPNEXT_API_KEY`, `ERPNEXT_API_SECRET`; `hinv/identify.py` reads `ANTHROPIC_API_KEY`).
- Give the ERPNext API user only stock roles, and a key you can revoke. Every write in this template is a dry run unless you pass `--yes`.
- Photos of your home can show addresses, mail, documents and faces. Crop or avoid them before sending a photo to any AI service, and read the review table before you confirm.
- Never commit photos, backups or exports of your inventory. `tools/privacy_scan.py` runs in CI and fails on IPs, e-mail addresses, tokens, card-like numbers and account tails; pass `--denylist` with a private list of your own names to check those too.
- If you find something sensitive committed here, please open an issue without quoting the value, or contact the author through [ginojohn.com](https://ginojohn.com/contact).
