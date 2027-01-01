# Databricks notebook source
# MAGIC %md
# MAGIC # 04 Checks
# MAGIC Compares the layers of the newest load. One wrong result stops the job with an error, so wrong numbers do not stay unseen.

# COMMAND ----------

LOAD = spark.sql("SELECT max(load_id) FROM bronze.load_log").first()[0]


def value(query):
    return spark.sql(query).first()[0] or 0


results = []
for row in spark.sql(f"SELECT * FROM bronze.load_log WHERE load_id = '{LOAD}'").collect():
    silver, rejected = value(f"SELECT count(*) FROM silver.{row.table_name}"), value(f"SELECT count(*) FROM silver.rejected_row WHERE table_name = '{row.table_name}'")
    results += [(f"{row.table_name}: rows sent = rows in bronze", row.rows_sent, row.rows_loaded), (f"{row.table_name}: bronze = silver + rejected", row.rows_loaded, silver + rejected)]

posted = value("SELECT sum(i.item_amount) FROM silver.supplier_invoice_item i JOIN silver.supplier_invoice h USING (supplier_invoice, fiscal_year) WHERE NOT h.is_reversed")
for table, column in {"price_differences": "invoice_amount", "monthly_spend": "invoiced_amount", "supplier_scorecard": "invoiced_amount"}.items():
    results.append((f"gold.{table}: invoiced amount = silver", posted, value(f"SELECT sum({column}) FROM gold.{table}")))
results.append(("gold.invoice_results: rows = silver", value("SELECT count(*) FROM silver.invoice_result"), value("SELECT count(*) FROM gold.invoice_results")))

# COMMAND ----------

for name, expected, found in results:
    print("OK   " if expected == found else "WRONG", name, expected, found)
rejected = value("SELECT count(*) FROM silver.rejected_row")
print(f"Load {LOAD}: {rejected} rows are rejected. See silver.rejected_row." if rejected else f"Load {LOAD}: no row is rejected.")
wrong = [name for name, expected, found in results if expected != found]
assert not wrong, f"These checks are wrong: {wrong}"
