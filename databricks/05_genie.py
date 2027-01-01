# Databricks notebook source
# MAGIC %md
# MAGIC # 05 Genie
# MAGIC Creates the Genie Agent **Invoice analytics** on the gold tables, or updates it, gives the supervisor the right to use it, and asks 8 test questions over MCP.
# MAGIC
# MAGIC Run it by hand after the job invoice-lake. **supervisor_id**: client ID of the service principal `invoice-supervisor-genie`.
# MAGIC
# MAGIC The questions use the same code as the supervisor (`agents/genie.py`), so open this notebook in a Git folder with the whole repository.

# COMMAND ----------

dbutils.widgets.text("supervisor_id", "")
SUPERVISOR = dbutils.widgets.get("supervisor_id").strip()
assert SUPERVISOR.count("-") == 4, "Enter the supervisor_id at the top of the notebook first"
TITLE, WAREHOUSE_NAME = "Invoice analytics", "wh-genie-small"
CATALOG = spark.sql("SELECT current_catalog()").first()[0]
TABLES = ["invoice_results", "monthly_spend", "open_deliveries", "price_differences", "supplier_scorecard"]      # sorted, Genie needs it

RULES = [
    "These tables hold supplier invoices, purchase orders and deliveries from SAP. The data is a copy. Say from data_as_of how old it is. ",
    "Too expensive means more than 2 percent above the order price: use is_too_expensive. ",
    "Count invoices with count(DISTINCT invoice_number), because an invoice can have several items. ",
    "Never add amounts of different currencies. Spend means invoiced_amount. ",
    "Use supplier_scorecard for totals over the whole time, monthly_spend for a period, and price_differences for single items or a period with prices. ",
    "invoice_results are the PDFs that the app checked. Do not add them to the SAP invoices in the other tables."]
EXAMPLES = {
    "Which supplier had the highest extra cost in 2026?": """SELECT supplier_name, currency, sum(difference_amount) AS extra_cost FROM {gold}.price_differences
WHERE is_too_expensive AND year(invoice_date) = 2026 GROUP BY ALL ORDER BY extra_cost DESC LIMIT 1""",
    "How did our spend change from month to month?": "SELECT month, currency, sum(invoiced_amount) AS invoiced_amount FROM {gold}.monthly_spend GROUP BY ALL ORDER BY month",
}
QUESTIONS = {       # question: fixed SQL with one number as the right answer
    "How many invoices of Rheinland Elektronik GmbH were too expensive?": "SELECT too_expensive_invoice_count FROM gold.supplier_scorecard WHERE supplier_name = 'Rheinland Elektronik GmbH'",
    "What is our total spend with Noordzee Verpakking B.V. in EUR?": "SELECT invoiced_amount FROM gold.supplier_scorecard WHERE supplier_name = 'Noordzee Verpakking B.V.'",
    "What was the invoiced amount over all suppliers in March 2026?": "SELECT sum(invoiced_amount) FROM gold.monthly_spend WHERE month = '2026-03-01'",
    "Which supplier has the highest extra cost, and how much is it?": "SELECT max(extra_cost) FROM gold.supplier_scorecard",
    "How many suppliers do we have orders from?": "SELECT count(*) FROM gold.supplier_scorecard WHERE order_count > 0",
    "How many purchase order items are not completely delivered?": "SELECT count(*) FROM gold.open_deliveries",
    "What is the net value of all open deliveries of Hansa Bürobedarf GmbH?": "SELECT sum(open_amount) FROM gold.open_deliveries WHERE supplier_name = 'Hansa Bürobedarf GmbH'",
    "How many invoices did the app check?": "SELECT count(*) FROM gold.invoice_results",
}

# COMMAND ----------

import hashlib
import json

from databricks.sdk import WorkspaceClient

w = WorkspaceClient()
api = w.api_client
warehouse = next((x["id"] for x in api.do("GET", "/api/2.0/sql/warehouses").get("warehouses", []) if x["name"] == WAREHOUSE_NAME), None)
assert warehouse, f"There is no SQL warehouse with the name {WAREHOUSE_NAME}"


def with_ids(rows):
    """Genie wants an ID of 32 characters for each entry, sorted. The same text always gets the same ID."""
    return sorted(({"id": hashlib.md5(json.dumps(r).encode()).hexdigest()} | r for r in rows), key=lambda r: r["id"])


space = {
    "version": 2,
    "config": {"sample_questions": with_ids([{"question": [q]} for q in list(QUESTIONS)[:4]])},
    "data_sources": {"tables": [{"identifier": f"{CATALOG}.gold.{t}"} for t in TABLES]},
    "instructions": {"text_instructions": with_ids([{"content": RULES}]),
                     "example_question_sqls": with_ids([{"question": [q], "sql": [sql.format(gold=f"{CATALOG}.gold")]} for q, sql in EXAMPLES.items()])}}
body = {"title": TITLE, "description": "History of orders, invoices, prices and deliveries", "warehouse_id": warehouse, "serialized_space": json.dumps(space)}
known, page = None, {}
while known is None:
    answer = api.do("GET", "/api/2.0/genie/spaces", query=page)
    known = next((s["space_id"] for s in answer.get("spaces", []) if s["title"] == TITLE), None)
    if not answer.get("next_page_token"):
        break
    page = {"page_token": answer["next_page_token"]}
AGENT = api.do("PATCH", f"/api/2.0/genie/spaces/{known}", body=body)["space_id"] if known else api.do("POST", "/api/2.0/genie/spaces", body=body)["space_id"]

# COMMAND ----------

# MAGIC %md
# MAGIC ## Rights of the supervisor: only read gold and ask this agent

# COMMAND ----------

spark.sql(f"GRANT USE CATALOG ON CATALOG `{CATALOG}` TO `{SUPERVISOR}`")
spark.sql(f"GRANT USE SCHEMA, SELECT ON SCHEMA gold TO `{SUPERVISOR}`")
for thing, level in {f"genie/{AGENT}": "CAN_RUN", f"warehouses/{warehouse}": "CAN_USE"}.items():
    api.do("PATCH", f"/api/2.0/permissions/{thing}", body={"access_control_list": [{"service_principal_name": SUPERVISOR, "permission_level": level}]})
print(f'For infra/environments/dev/terraform.tfvars:\ngenie_agent_id  = "{AGENT}"')

# COMMAND ----------

# MAGIC %md
# MAGIC ## 8 test questions over MCP
# MAGIC Genie uses an AI model, so one wrong answer can happen. At least 7 should be right.

# COMMAND ----------

import os
import re
import sys

sys.path.insert(0, os.path.abspath("../agents"))
import genie

genie.URL = f"{w.config.host.rstrip('/')}/api/2.0/mcp/genie/{AGENT}"
genie.MAX_TEXT = 100000


def has_number(text, number):
    """Looks in the texts and in the result rows. Decimals may be rounded to whole numbers."""
    found = [float(x.replace(",", "")) for x in re.findall(r"-?\d[\d,]*(?:\.\d+)?", text)]
    return any(abs(x - number) < 0.01 or (number > 1000 and x == round(number)) for x in found)


good = 0
for question, sql in QUESTIONS.items():
    expected = float(spark.sql(sql).first()[0] or 0)
    os.environ["DATABRICKS_TOKEN"] = w.config.authenticate()["Authorization"].removeprefix("Bearer ")
    try:
        answer = genie.ask(question)
        right = has_number(re.sub(r'"(query|statement_id|conversationId|messageId)":\s*"(?:[^"\\]|\\.)*"', "", answer), expected)
    except Exception as error:
        answer, right = str(error), False
    good += right
    print("OK   " if right else "WRONG", question, "| right answer:", expected, "" if right else f"| Genie: {answer[:600]}")
print(f"{good} of {len(QUESTIONS)} answers are right")
