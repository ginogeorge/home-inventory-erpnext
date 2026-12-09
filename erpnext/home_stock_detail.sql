-- Query Report "Home Stock Detail" (Report type: Query Report, reference doctype: Bin).
-- One row per box, item and batch with the quantity in stock. The screen reads it with frappe.desk.query_report.run.
-- Replace 'Sample Home' with your company name. Batch items are summed from submitted Serial and Batch Bundles
-- (so expired batches still show); everything else comes from Bin.
SELECT sbe.warehouse AS "Box:Link/Warehouse:220", b.item AS "Item:Link/Item:160", i.item_name AS "Name::220",
       b.name AS "Batch:Link/Batch:200", b.expiry_date AS "Expiry:Date:100", SUM(sbe.qty) AS "Qty:Float:80",
       i.image AS "Image::60"
FROM `tabSerial and Batch Entry` sbe
JOIN `tabSerial and Batch Bundle` sbb ON sbb.name = sbe.parent
JOIN `tabBatch` b ON b.name = sbe.batch_no
JOIN `tabItem` i ON i.name = b.item
WHERE sbb.docstatus = 1 AND sbb.is_cancelled = 0 AND sbb.company = 'Sample Home'
GROUP BY sbe.warehouse, b.name, b.item, i.item_name, b.expiry_date, i.image
HAVING SUM(sbe.qty) > 0
UNION ALL
SELECT bin.warehouse, bin.item_code, i.item_name, NULL, NULL, bin.actual_qty, i.image
FROM `tabBin` bin
JOIN `tabItem` i ON i.name = bin.item_code
JOIN `tabWarehouse` w ON w.name = bin.warehouse
WHERE w.company = 'Sample Home' AND i.has_batch_no = 0 AND bin.actual_qty > 0
ORDER BY 1, 3
