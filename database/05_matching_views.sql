-- The three-way match: invoice PDF <-> SAP purchase order <-> SAP goods receipt.
-- The rules are plain SQL. The AI model reads the document; it never decides about money.

CREATE OR REPLACE VIEW ap.v_po_item_status AS
SELECT i.purchase_order, i.purchase_order_item, i.item_text, i.quantity_unit, i.goods_receipt_expected,
       i.order_quantity,
       round(i.net_price_amount / NULLIF(i.net_price_quantity, 0), 4) AS unit_price,
       COALESCE(g.received, 0) AS received_quantity,
       COALESCE(v.invoiced, 0) AS invoiced_quantity
FROM sap.purchase_order_item i
LEFT JOIN LATERAL (
    SELECT sum(CASE WHEN m.movement_type = '101' THEN m.quantity
                    WHEN m.movement_type IN ('102', '122') THEN -m.quantity ELSE 0 END) AS received
    FROM sap.goods_movement m
    WHERE m.purchase_order = i.purchase_order AND m.purchase_order_item = i.purchase_order_item
) g ON true
LEFT JOIN LATERAL (
    SELECT sum(x.quantity) AS invoiced
    FROM sap.supplier_invoice_item x
    JOIN sap.supplier_invoice h USING (supplier_invoice, fiscal_year)
    WHERE x.purchase_order = i.purchase_order AND x.purchase_order_item = i.purchase_order_item
      AND NOT h.is_reversed
) v ON true;

CREATE OR REPLACE VIEW ap.v_invoice_finding AS
WITH setting AS (
    SELECT max(setting_value) FILTER (WHERE setting_name = 'price_tolerance_percent') AS price_pct,
           max(setting_value) FILTER (WHERE setting_name = 'total_tolerance_amount')  AS total_tol,
           max(setting_value) FILTER (WHERE setting_name = 'min_confidence')          AS min_conf
    FROM ap.control_setting
), inv AS (
    SELECT i.*, p.purchase_order AS sap_po, p.supplier AS po_supplier, p.document_currency AS po_currency,
           s.vat_registration, s.posting_is_blocked, s.payment_is_blocked
    FROM ap.invoice i
    LEFT JOIN sap.purchase_order p ON p.purchase_order = i.purchase_order
    LEFT JOIN sap.supplier s       ON s.supplier = p.supplier
    -- A posted invoice is finished. Without this it would look like a duplicate of its own SAP document.
    WHERE NOT EXISTS (SELECT 1 FROM ap.sap_posting x WHERE x.invoice_id = i.invoice_id)
), line_sum AS (       -- one PO item may be printed on several invoice lines
    SELECT invoice_id, purchase_order_item, sum(quantity) AS quantity
    FROM ap.invoice_line GROUP BY invoice_id, purchase_order_item
)
SELECT invoice_id, 'REQUIRED_FIELD_MISSING' AS code, 'REVIEW' AS severity,
       'Invoice number, date, VAT ID, IBAN, currency, totals or lines could not be read' AS message
FROM inv
WHERE invoice_number IS NULL OR invoice_date IS NULL OR supplier_vat_id IS NULL OR supplier_iban IS NULL
   OR currency IS NULL OR net_amount IS NULL OR tax_amount IS NULL OR gross_amount IS NULL
   OR NOT EXISTS (SELECT 1 FROM ap.invoice_line l WHERE l.invoice_id = inv.invoice_id)
   OR EXISTS (SELECT 1 FROM ap.invoice_line l WHERE l.invoice_id = inv.invoice_id
              AND (l.quantity IS NULL OR l.unit_price IS NULL OR l.line_amount IS NULL))
UNION ALL
SELECT invoice_id, 'PO_MISSING', 'REVIEW', 'No purchase order number on the invoice'
FROM inv WHERE purchase_order IS NULL
UNION ALL
SELECT invoice_id, 'PO_NOT_FOUND', 'REVIEW', 'Purchase order ' || purchase_order || ' does not exist in the SAP data'
FROM inv WHERE purchase_order IS NOT NULL AND sap_po IS NULL
UNION ALL
SELECT invoice_id, 'SUPPLIER_MISMATCH', 'BLOCK', 'VAT ID ' || supplier_vat_id || ' is not the supplier of the purchase order'
FROM inv WHERE sap_po IS NOT NULL AND supplier_vat_id IS NOT NULL
  AND replace(upper(supplier_vat_id), ' ', '') IS DISTINCT FROM vat_registration
UNION ALL
SELECT invoice_id, 'SUPPLIER_BLOCKED', 'BLOCK', 'Supplier ' || po_supplier || ' is blocked in SAP'
FROM inv WHERE posting_is_blocked OR payment_is_blocked
UNION ALL
SELECT invoice_id, 'BANK_ACCOUNT_CHANGED', 'BLOCK', 'The IBAN on the invoice is not in the SAP supplier master'
FROM inv WHERE sap_po IS NOT NULL AND supplier_iban IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM sap.business_partner bp JOIN sap.supplier_bank b USING (business_partner)
    WHERE bp.supplier = inv.po_supplier
      AND replace(b.iban, ' ', '') = replace(upper(inv.supplier_iban), ' ', ''))
UNION ALL
SELECT invoice_id, 'DUPLICATE_INVOICE', 'BLOCK', 'Invoice number ' || invoice_number || ' was already received from this supplier'
FROM inv WHERE EXISTS (
        SELECT 1 FROM sap.supplier_invoice h
        WHERE h.invoicing_party = inv.po_supplier AND NOT h.is_reversed
          AND upper(h.supplier_reference) = upper(inv.invoice_number))
    OR EXISTS (
        SELECT 1 FROM ap.invoice o
        WHERE o.supplier_vat_id = inv.supplier_vat_id AND o.invoice_id < inv.invoice_id
          AND upper(o.invoice_number) = upper(inv.invoice_number))
UNION ALL
SELECT invoice_id, 'CURRENCY_MISMATCH', 'REVIEW', 'Invoice is in ' || currency || ', purchase order in ' || po_currency
FROM inv WHERE sap_po IS NOT NULL AND currency <> po_currency
UNION ALL
SELECT inv.invoice_id, 'TOTAL_WRONG', 'REVIEW', 'Net, tax, lines and gross do not add up'
FROM inv, setting
WHERE abs(net_amount + tax_amount - gross_amount) > total_tol
   OR abs(net_amount - (SELECT sum(line_amount) FROM ap.invoice_line l WHERE l.invoice_id = inv.invoice_id)) > total_tol
   OR EXISTS (SELECT 1 FROM ap.invoice_line l WHERE l.invoice_id = inv.invoice_id
              AND abs(l.quantity * l.unit_price - l.line_amount) > total_tol)
UNION ALL
SELECT l.invoice_id, 'LINE_NOT_ON_PO', 'REVIEW', 'Line ' || l.line_no || ' has no matching purchase order item'
FROM ap.invoice_line l JOIN inv USING (invoice_id)
WHERE inv.sap_po IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM sap.purchase_order_item p
    WHERE p.purchase_order = inv.purchase_order AND p.purchase_order_item = l.purchase_order_item)
UNION ALL
SELECT l.invoice_id, 'PRICE_ABOVE_PO', 'REVIEW',
       'Line ' || l.line_no || ': price ' || round(l.unit_price, 2) || ' instead of ' || round(p.unit_price, 2)
FROM ap.invoice_line l
JOIN inv USING (invoice_id)
JOIN ap.v_po_item_status p ON p.purchase_order = inv.purchase_order AND p.purchase_order_item = l.purchase_order_item
CROSS JOIN setting
WHERE l.unit_price > p.unit_price * (1 + price_pct / 100)
UNION ALL
SELECT l.invoice_id,
       CASE WHEN p.received_quantity <= 0 THEN 'NO_GOODS_RECEIPT' ELSE 'QUANTITY_ABOVE_RECEIPT' END, 'REVIEW',
       'Item ' || l.purchase_order_item || ': invoiced now ' || trim_scale(l.quantity) || ', invoiced before '
           || trim_scale(p.invoiced_quantity) || ', received ' || trim_scale(p.received_quantity)
FROM line_sum l
JOIN inv USING (invoice_id)
JOIN ap.v_po_item_status p ON p.purchase_order = inv.purchase_order AND p.purchase_order_item = l.purchase_order_item
WHERE p.goods_receipt_expected AND l.quantity + p.invoiced_quantity > p.received_quantity
UNION ALL
SELECT c.invoice_id, 'LOW_CONFIDENCE', 'REVIEW', c.field_name || ' was read with confidence ' || round(c.confidence, 2)
FROM ap.field_confidence c JOIN inv USING (invoice_id) CROSS JOIN setting WHERE c.confidence < min_conf;

CREATE OR REPLACE VIEW ap.v_invoice_decision AS
SELECT i.invoice_id, d.file_name, i.invoice_number, i.supplier_name, i.purchase_order, i.gross_amount, i.currency,
       CASE WHEN EXISTS (SELECT 1 FROM ap.sap_posting x WHERE x.invoice_id = i.invoice_id) THEN 'POSTED'
            WHEN bool_or(f.severity = 'BLOCK')  THEN 'BLOCKED'
            WHEN bool_or(f.severity = 'REVIEW') THEN 'NEEDS_REVIEW'
            ELSE 'READY_TO_POST' END AS decision,
       COALESCE(string_agg(DISTINCT f.code, ', '), '') AS finding_codes,
       (SELECT a.approver_role FROM ap.approval_limit a
        WHERE a.max_gross IS NULL OR (i.currency = 'EUR' AND i.gross_amount <= a.max_gross)   -- the limits are in EUR
        ORDER BY a.max_gross NULLS LAST LIMIT 1) AS approver_role
FROM ap.invoice i
JOIN ap.invoice_document d USING (document_id)
LEFT JOIN ap.v_invoice_finding f USING (invoice_id)
GROUP BY i.invoice_id, d.file_name;
