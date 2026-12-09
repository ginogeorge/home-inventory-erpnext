# Sample data (invented)

Every room, box, item and barcode here is made up for the demo and the tests. Nothing comes from a real house.

| File | What |
|---|---|
| `sample_house.json` | Company "Sample Home" (abbreviation `SH`): 3 rooms, 8 places (6 numbered boxes, 1 named box, 1 Open spot) and 12 items, 4 of them groceries with best-before dates |
| `../examples/sample_identify_reply.json` | A recorded Claude reply for a pantry photo, so the demo needs no API key |

The barcodes use the GS1 internal-use prefix 2 and carry valid check digits, so they exercise the check-digit code without matching any real product.

`hinv/sample.py` loads the file through the same code paths the CLI uses (`add_location`, then `apply add`), so loading it is also a test.
