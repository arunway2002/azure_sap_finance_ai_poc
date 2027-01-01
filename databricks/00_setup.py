# Databricks notebook source
# MAGIC %md
# MAGIC # 00 Setup
# MAGIC Run it once, and again after a change. It creates the schemas bronze, silver and gold, the landing folder, the rights of the load job
# MAGIC and the Databricks job **invoice-lake**, which runs the notebooks 01 to 04.
# MAGIC
# MAGIC **loader_id**: application ID of the managed identity that copies the data (`terraform output databricks`, field `loader_id`).
# MAGIC Add this identity to the workspace first: Settings > Identity and access > Service principals.

# COMMAND ----------

dbutils.widgets.text("loader_id", "")
LOADER = dbutils.widgets.get("loader_id").strip()
assert LOADER.count("-") == 4, "Enter the loader_id at the top of the notebook first"

# COMMAND ----------

CATALOG = spark.sql("SELECT current_catalog()").first()[0]
for schema, text in {"bronze": "Data as SAP sent it, one copy for each load", "silver": "Newest load with real dates and numbers, one row for each key",
                     "gold": "Tables for questions, used by Genie"}.items():
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS {schema} COMMENT '{text}'")
spark.sql("CREATE VOLUME IF NOT EXISTS bronze.landing COMMENT 'Files of the load job, one folder for each load'")
for right in (f"USE CATALOG ON CATALOG `{CATALOG}`", "USE SCHEMA ON SCHEMA bronze", "READ VOLUME, WRITE VOLUME ON VOLUME bronze.landing"):
    spark.sql(f"GRANT {right} TO `{LOADER}`")
print(f"Landing folder: /Volumes/{CATALOG}/bronze/landing")

# COMMAND ----------

# MAGIC %md
# MAGIC ## The job
# MAGIC No cluster is named, so Databricks uses serverless compute. STANDARD starts slower and costs less. There is no schedule.

# COMMAND ----------

import os

from databricks.sdk import WorkspaceClient

api = WorkspaceClient().api_client
folder = os.getcwd().removeprefix("/Workspace")
steps = ["01_bronze", "02_silver", "03_gold", "04_checks"]
settings = {
    "name": "invoice-lake", "max_concurrent_runs": 1, "performance_target": "STANDARD", "timeout_seconds": 3600,
    "tasks": [{"task_key": name, "notebook_task": {"notebook_path": f"{folder}/{name}"}} |
              ({"depends_on": [{"task_key": steps[i - 1]}]} if i else {}) for i, name in enumerate(steps)]}
jobs = api.do("GET", "/api/2.2/jobs/list", query={"name": "invoice-lake"}).get("jobs", [])
if jobs:
    job_id = jobs[0]["job_id"]
    api.do("POST", "/api/2.2/jobs/reset", body={"job_id": job_id, "new_settings": settings})
else:
    job_id = api.do("POST", "/api/2.2/jobs/create", body=settings)["job_id"]
api.do("PATCH", f"/api/2.0/permissions/jobs/{job_id}",
       body={"access_control_list": [{"service_principal_name": LOADER, "permission_level": "CAN_MANAGE_RUN"}]})
print(f"Job invoice-lake is ready: {job_id}")
