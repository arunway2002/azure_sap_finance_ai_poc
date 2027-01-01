# Databricks notebook source
# MAGIC %md
# MAGIC # 02 Silver
# MAGIC Takes the newest load, gives the columns clear names, and makes real dates, numbers and yes/no values.
# MAGIC Rows without a key, with a wrong value or with a repeated key go to `silver.rejected_row`, with the reason.

# COMMAND ----------

QUANTITY, MONEY = "DECIMAL(15,3)", "DECIMAL(15,2)"
# table: (number of key columns, {silver column: (bronze column, type)})
SPEC = {
    "supplier": (1, {"supplier": ("Supplier", "STRING"), "supplier_name": ("SupplierName", "STRING"),
                     "posting_is_blocked": ("PostingIsBlocked", "BOOLEAN"), "payment_is_blocked": ("PaymentIsBlockedForSupplier", "BOOLEAN")}),
    "purchase_order": (1, {"purchase_order": ("PurchaseOrder", "STRING"), "company_code": ("CompanyCode", "STRING"), "supplier": ("Supplier", "STRING"),
                           "currency": ("DocumentCurrency", "STRING"), "order_date": ("PurchaseOrderDate", "DATE"), "payment_terms": ("PaymentTerms", "STRING")}),
    "purchase_order_item": (2, {"purchase_order": ("PurchaseOrder", "STRING"), "purchase_order_item": ("PurchaseOrderItem", "STRING"),
                                "item_text": ("PurchaseOrderItemText", "STRING"), "plant": ("Plant", "STRING"), "order_quantity": ("OrderQuantity", QUANTITY),
                                "quantity_unit": ("PurchaseOrderQuantityUnit", "STRING"), "net_price_amount": ("NetPriceAmount", MONEY),
                                "net_price_quantity": ("NetPriceQuantity", QUANTITY), "goods_receipt_expected": ("GoodsReceiptIsExpected", "BOOLEAN")}),
    "goods_movement": (3, {"material_document": ("MaterialDocument", "STRING"), "material_document_year": ("MaterialDocumentYear", "STRING"),
                           "material_document_item": ("MaterialDocumentItem", "STRING"), "movement_type": ("GoodsMovementType", "STRING"),
                           "purchase_order": ("PurchaseOrder", "STRING"), "purchase_order_item": ("PurchaseOrderItem", "STRING"),
                           "quantity": ("QuantityInEntryUnit", QUANTITY)}),
    "supplier_invoice": (2, {"supplier_invoice": ("SupplierInvoice", "STRING"), "fiscal_year": ("FiscalYear", "STRING"), "supplier": ("InvoicingParty", "STRING"),
                             "invoice_number": ("SupplierInvoiceIDByInvcgParty", "STRING"), "document_date": ("DocumentDate", "DATE"),
                             "currency": ("DocumentCurrency", "STRING"), "gross_amount": ("InvoiceGrossAmount", MONEY), "is_reversed": ("IsReversed", "BOOLEAN")}),
    "supplier_invoice_item": (3, {"supplier_invoice": ("SupplierInvoice", "STRING"), "fiscal_year": ("FiscalYear", "STRING"),
                                  "supplier_invoice_item": ("SupplierInvoiceItem", "STRING"), "purchase_order": ("PurchaseOrder", "STRING"),
                                  "purchase_order_item": ("PurchaseOrderItem", "STRING"), "quantity": ("QuantityInPurchaseOrderUnit", QUANTITY),
                                  "item_amount": ("SupplierInvoiceItemAmount", MONEY)}),
    "invoice_result": (1, {"invoice_id": ("invoice_id", "BIGINT"), "file_name": ("file_name", "STRING"), "invoice_number": ("invoice_number", "STRING"),
                           "invoice_date": ("invoice_date", "DATE"), "supplier_name": ("supplier_name", "STRING"), "purchase_order": ("purchase_order", "STRING"),
                           "gross_amount": ("gross_amount", MONEY), "currency": ("currency", "STRING"), "decision": ("decision", "STRING"),
                           "finding_codes": ("finding_codes", "STRING")}),
}


def convert(column, kind):
    text = f"nullif(trim(`{column}`), '')"
    if kind == "STRING":
        return text
    if kind == "DATE":            # OData V2 sends /Date(milliseconds)/, V4 and PostgreSQL send 2026-10-05
        return rf"CASE WHEN {text} LIKE '/Date(%' THEN to_date(timestamp_millis(try_cast(regexp_extract({text}, '(-?[0-9]+)', 1) AS BIGINT))) ELSE try_cast({text} AS DATE) END"
    return f"try_cast({text} AS {kind})"

# COMMAND ----------

spark.conf.set("spark.sql.session.timeZone", "UTC")
LOAD = spark.sql("SELECT max(load_id) FROM bronze.load_log").first()[0]
assert LOAD, "Bronze is empty. Run the load job first."
rejected = []
for table, (key_count, columns) in SPEC.items():
    keys = list(columns)[:key_count]
    problems = [f"CASE WHEN {convert(*columns[k])} IS NULL THEN '{k} is empty' END" for k in keys]
    problems += [f"CASE WHEN nullif(trim(`{c}`), '') IS NOT NULL AND {convert(c, kind)} IS NULL THEN '{name}: wrong value' END"
                 for name, (c, kind) in columns.items() if kind != "STRING"]
    checked = f"""
        SELECT *, CASE WHEN problem <> '' THEN problem WHEN row_number() OVER (PARTITION BY {', '.join(keys)}, problem ORDER BY original) > 1 THEN 'the key is there twice' END AS reason
        FROM (SELECT {', '.join(f'{convert(c, kind)} AS {name}' for name, (c, kind) in columns.items())},
                     concat_ws(', ', {', '.join(problems)}) AS problem, to_json(struct(*)) AS original
              FROM bronze.{table} WHERE load_id = '{LOAD}')"""
    spark.sql(f"CREATE OR REPLACE TABLE silver.{table} USING DELTA COMMENT 'Load {LOAD}' AS SELECT {', '.join(columns)} FROM ({checked}) WHERE reason IS NULL")
    rejected.append(f"SELECT '{table}' AS table_name, '{LOAD}' AS load_id, reason, original FROM ({checked}) WHERE reason IS NOT NULL")
    print(f"silver.{table}: {spark.table(f'silver.{table}').count()} rows")
spark.sql("CREATE OR REPLACE TABLE silver.rejected_row USING DELTA COMMENT 'Rows of the newest load that are not in silver, and why' AS " + " UNION ALL ".join(rejected))
spark.sql("SELECT table_name, reason, count(*) AS row_count FROM silver.rejected_row GROUP BY ALL").show(truncate=False)
