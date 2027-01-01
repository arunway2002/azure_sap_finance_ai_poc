# Databricks notebook source
# MAGIC %md
# MAGIC # 01 Bronze
# MAGIC Reads each new folder from landing once. All values stay text, as SAP sent them. Load number, file and time are added.

# COMMAND ----------

import json
from pathlib import Path

from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

dbutils.widgets.text("landing", "")
LANDING = dbutils.widgets.get("landing") or f"/Volumes/{spark.sql('SELECT current_catalog()').first()[0]}/bronze/landing"
spark.sql("""CREATE TABLE IF NOT EXISTS bronze.load_log
             (load_id STRING, table_name STRING, rows_sent BIGINT, rows_loaded BIGINT, created_at TIMESTAMP, loaded_at TIMESTAMP)""")
done = {r.load_id for r in spark.sql("SELECT DISTINCT load_id FROM bronze.load_log").collect()}
new = sorted(p for p in Path(LANDING).iterdir() if p.name not in done and (p / "_manifest.json").exists())
print(f"{len(new)} new loads, {len(done)} are already in bronze")

# COMMAND ----------

for folder in new:
    load_id, manifest, log = folder.name, json.loads((folder / "_manifest.json").read_text()), []
    for table, info in manifest["tables"].items():
        file = f"{folder}/{table}.json"
        schema = StructType([StructField(field, StringType()) for field in info["fields"]])
        rows = (spark.read.schema(schema).option("mode", "FAILFAST").json(file)
                .withColumns({"load_id": F.lit(load_id), "source_file": F.lit(file), "loaded_at": F.current_timestamp()}))
        # replaceWhere: if a run stops in the middle, the next one replaces the rows of this load and does not double them.
        (rows.write.mode("overwrite").option("replaceWhere", f"load_id = '{load_id}'").option("mergeSchema", "true").saveAsTable(f"bronze.{table}")
         if spark.catalog.tableExists(f"bronze.{table}") else rows.write.saveAsTable(f"bronze.{table}"))
        log.append((load_id, table, info["rows"], spark.table(f"bronze.{table}").where(F.col("load_id") == load_id).count(), manifest["created_at"]))
    (spark.createDataFrame(log, "load_id STRING, table_name STRING, rows_sent BIGINT, rows_loaded BIGINT, created_at STRING")
     .withColumns({"created_at": F.to_timestamp("created_at"), "loaded_at": F.current_timestamp()})
     .write.mode("append").saveAsTable("bronze.load_log"))
spark.sql("SELECT * FROM bronze.load_log ORDER BY load_id DESC, table_name LIMIT 20").show(truncate=False)
