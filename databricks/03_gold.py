# Databricks notebook source
# MAGIC %md
# MAGIC # 03 Gold
# MAGIC Five tables for questions. Every table and every column has a description, because Genie reads them to write its SQL.
# MAGIC Amounts are net, without tax, if the description does not say something else. Reversed invoices do not count.

# COMMAND ----------

AS_OF = "(SELECT max(created_at) FROM bronze.load_log) AS data_as_of"
LINE = """
    SELECT h.invoice_number, s.supplier, s.supplier_name, h.document_date, h.currency, i.supplier_invoice, i.fiscal_year, i.purchase_order, i.purchase_order_item,
           p.item_text, i.quantity, i.item_amount, CAST(p.net_price_amount / p.net_price_quantity AS DECIMAL(15,4)) AS order_price,
           CAST(i.item_amount / i.quantity AS DECIMAL(15,4)) AS invoice_price,
           CAST(100 * (i.item_amount / (i.quantity * p.net_price_amount / p.net_price_quantity) - 1) AS DECIMAL(9,2)) AS difference_percent,
           CAST(i.item_amount - i.quantity * p.net_price_amount / p.net_price_quantity AS DECIMAL(15,2)) AS difference_amount
    FROM silver.supplier_invoice_item i
    JOIN silver.supplier_invoice h USING (supplier_invoice, fiscal_year)
    JOIN silver.supplier s ON s.supplier = h.supplier
    JOIN silver.purchase_order_item p USING (purchase_order, purchase_order_item)
    WHERE NOT h.is_reversed AND i.quantity > 0 AND p.net_price_amount > 0 AND p.net_price_quantity > 0"""
SUPPLIER = {"supplier": "Supplier number in SAP", "supplier_name": "Name of the supplier", "currency": "Currency of all amounts in this row"}
END = {"data_as_of": "When the data was copied from SAP. Newer changes are not in this table."}

GOLD = {
    "price_differences": ("One row for each item of a posted SAP invoice: the invoice price compared with the price in the SAP purchase order", f"""
        SELECT invoice_number, supplier, supplier_name, document_date AS invoice_date, purchase_order, purchase_order_item, item_text, quantity, currency, order_price, invoice_price,
               difference_percent, difference_amount, item_amount AS invoice_amount, difference_percent > 2 AS is_too_expensive, {AS_OF} FROM ({LINE})""",
        SUPPLIER | END | {
            "invoice_number": "Invoice number of the supplier. One invoice can have several rows: use count(DISTINCT invoice_number) to count invoices.",
            "invoice_date": "Date on the invoice", "purchase_order": "SAP purchase order number", "purchase_order_item": "Item number in the purchase order",
            "item_text": "Name of the material or service", "quantity": "Invoiced quantity", "order_price": "Price for one piece in the purchase order",
            "invoice_price": "Price for one piece on the invoice", "difference_percent": "How many percent the invoice price is above the order price. Negative = cheaper.",
            "difference_amount": "How much more this item cost than ordered, for the whole quantity", "invoice_amount": "Invoiced net amount of this item",
            "is_too_expensive": "True if the invoice price is more than 2 percent above the order price, the tolerance of the company"}),
    "supplier_scorecard": ("One row for each supplier and currency with orders, spend and price discipline over the whole time", f"""
        WITH o AS (SELECT p.supplier, p.currency, count(DISTINCT p.purchase_order) AS order_count, min(p.order_date) AS first_order_date, max(p.order_date) AS last_order_date,
                          CAST(sum(i.order_quantity * i.net_price_amount / i.net_price_quantity) AS DECIMAL(15,2)) AS ordered_amount
                   FROM silver.purchase_order p JOIN silver.purchase_order_item i USING (purchase_order) GROUP BY p.supplier, p.currency),
             v AS (SELECT supplier, currency, count(DISTINCT supplier_invoice, fiscal_year) AS invoice_count, sum(item_amount) AS invoiced_amount,
                          count(DISTINCT CASE WHEN difference_percent > 2 THEN concat(supplier_invoice, fiscal_year) END) AS too_expensive_invoice_count,
                          sum(CASE WHEN difference_percent > 2 THEN difference_amount ELSE 0 END) AS extra_cost
                   FROM ({LINE}) GROUP BY supplier, currency)
        SELECT supplier, s.supplier_name, currency, coalesce(order_count, 0) AS order_count, coalesce(ordered_amount, 0) AS ordered_amount, first_order_date, last_order_date,
               coalesce(invoice_count, 0) AS invoice_count, coalesce(invoiced_amount, 0) AS invoiced_amount, coalesce(too_expensive_invoice_count, 0) AS too_expensive_invoice_count,
               CAST(100 * too_expensive_invoice_count / invoice_count AS DECIMAL(9,2)) AS too_expensive_percent, coalesce(extra_cost, 0) AS extra_cost,
               s.posting_is_blocked OR s.payment_is_blocked AS is_blocked, {AS_OF}
        FROM o FULL JOIN v USING (supplier, currency) JOIN silver.supplier s USING (supplier)""",
        SUPPLIER | END | {
            "order_count": "Number of purchase orders", "ordered_amount": "Net value of all purchase orders", "first_order_date": "Date of the first order", "last_order_date": "Date of the newest order",
            "invoice_count": "Number of posted invoices", "invoiced_amount": "Net amount of all posted invoices: the spend with this supplier",
            "too_expensive_invoice_count": "Number of invoices with at least one item more than 2 percent above the order price",
            "too_expensive_percent": "Share of the invoices that were too expensive, in percent of invoice_count", "extra_cost": "What the items that were too expensive cost more than ordered",
            "is_blocked": "True if the supplier is blocked for posting or payment in SAP"}),
    "monthly_spend": ("One row for each supplier, month and currency with the invoiced net amount. For trends and totals over time.", f"""
        SELECT to_date(date_trunc('MONTH', document_date)) AS month, supplier, supplier_name, currency, count(DISTINCT supplier_invoice, fiscal_year) AS invoice_count,
               sum(item_amount) AS invoiced_amount, {AS_OF} FROM ({LINE}) GROUP BY 1, supplier, supplier_name, currency""",
        SUPPLIER | END | {"month": "First day of the month of the invoice date", "invoice_count": "Number of posted invoices in this month", "invoiced_amount": "Net amount of the invoices in this month"}),
    "open_deliveries": ("One row for each purchase order item that is not completely delivered. Complete items are not in this table.", f"""
        WITH g AS (SELECT purchase_order, purchase_order_item, sum(CASE WHEN movement_type = '101' THEN quantity WHEN movement_type IN ('102', '122') THEN -quantity ELSE 0 END) AS received
                   FROM silver.goods_movement GROUP BY purchase_order, purchase_order_item)
        SELECT p.purchase_order, i.purchase_order_item, p.supplier, s.supplier_name, p.order_date, i.item_text, i.order_quantity, coalesce(g.received, 0) AS received_quantity,
               i.order_quantity - coalesce(g.received, 0) AS open_quantity, p.currency,
               CAST((i.order_quantity - coalesce(g.received, 0)) * i.net_price_amount / i.net_price_quantity AS DECIMAL(15,2)) AS open_amount, {AS_OF}
        FROM silver.purchase_order_item i JOIN silver.purchase_order p USING (purchase_order) JOIN silver.supplier s ON s.supplier = p.supplier
        LEFT JOIN g ON g.purchase_order = i.purchase_order AND g.purchase_order_item = i.purchase_order_item
        WHERE i.goods_receipt_expected AND i.order_quantity > coalesce(g.received, 0)""",
        SUPPLIER | END | {
            "purchase_order": "SAP purchase order number", "purchase_order_item": "Item number in the purchase order", "order_date": "Date of the purchase order", "item_text": "Name of the material or service",
            "order_quantity": "Ordered quantity", "received_quantity": "Received quantity, without returns", "open_quantity": "Quantity that is still missing", "open_amount": "Net value of the missing quantity"}),
    "invoice_results": ("One row for each invoice PDF that the invoice app checked, with the result of the rules. These invoices may not be posted in SAP yet.", f"""
        SELECT invoice_id, file_name, invoice_number, invoice_date, supplier_name, purchase_order, gross_amount, currency, decision, coalesce(finding_codes, '') AS finding_codes, {AS_OF}
        FROM silver.invoice_result""",
        END | {
            "invoice_id": "Number of the invoice in the app", "file_name": "Name of the PDF", "invoice_number": "Invoice number of the supplier", "invoice_date": "Date on the invoice", "supplier_name": "Name of the supplier on the PDF",
            "purchase_order": "SAP purchase order number on the PDF", "gross_amount": "Total amount with tax", "currency": "Currency of the invoice",
            "decision": "Result of the rules: READY_TO_POST, NEEDS_REVIEW, BLOCKED or POSTED", "finding_codes": "Why the rules stopped the invoice, separated by commas, for example PRICE_ABOVE_PO. Empty = no problem."}),
}

# COMMAND ----------

for table, (text, query, comments) in GOLD.items():
    rows = spark.sql(query)
    assert set(rows.columns) == set(comments), f"{table}: no description or no column for {set(rows.columns) ^ set(comments)}"
    spark.sql(f"CREATE OR REPLACE TABLE gold.{table} USING DELTA COMMENT '{text}' AS {query}")
    for column, comment in comments.items():
        spark.sql(f"ALTER TABLE gold.{table} ALTER COLUMN {column} COMMENT '{comment}'")
    print(f"gold.{table}: {spark.table(f'gold.{table}').count()} rows")
