"""Copies SAP data and the results of the invoice check to Azure Databricks: the landing folder before the bronze layer.

Each run is a full copy in a new folder: one file with JSON lines for each table, and at the end _manifest.json with the row counts.
Then it starts the Databricks job that fills bronze, silver and gold. Runs as an Azure Container Apps job, or on your computer:

    python lake.py                     to Databricks: needs DATABRICKS_HOST and DATABRICKS_CATALOG, signs in with the managed identity
    python lake.py --folder /tmp/lake  only writes the files to a folder

Not copied on purpose: bank accounts, VAT IDs, PDFs, user names and policies.
"""
import argparse
import gzip
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

from extract import MAP
from pg import connect
from sap_client import SapClient

TABLES = ("supplier", "purchase_order", "purchase_order_item", "goods_movement", "supplier_invoice", "supplier_invoice_item")
PRIVATE = {"VATRegistration"}
RESULT = """SELECT d.invoice_id, d.file_name, d.invoice_number, i.invoice_date, d.supplier_name, d.purchase_order, d.gross_amount, d.currency,
                   d.decision, d.finding_codes
            FROM ap.v_invoice_decision d JOIN ap.invoice i USING (invoice_id) ORDER BY d.invoice_id"""
MAX_ROWS = 20000
JOB = "invoice-lake"                                                     # made by databricks/00_setup
DATABRICKS = "2ff814a6-3304-4ab8-85cb-cd0e6f879c1d/.default"             # the same ID for every Azure Databricks workspace


def read_sap(sap, history):
    """All rows of each table. Every row says where it comes from: sap or history (made up, see tools/build_history.py)."""
    if sap.mode != "simulator":
        raise RuntimeError("Only the simulator may be copied. The SAP API policy does not allow large copies of a real system over these APIs.")
    tables = {}
    for name in TABLES:
        entity, _, columns = MAP[name]
        fields = [f for f in columns.values() if f not in PRIVATE]
        rows = sap.read(entity, fields, None, MAX_ROWS)
        if len(rows) == MAX_ROWS:
            raise RuntimeError(f"{name}: {MAX_ROWS} rows or more, the copy would be incomplete")
        tables[name] = (fields, [r | {"_origin": "sap"} for r in rows] +
                        [{f: r.get(f) for f in fields} | {"_origin": "history"} for r in history.get(entity, [])])
    return tables


def read_results():
    with connect() as db:
        cursor = db.execute(RESULT)
        fields = [c.name for c in cursor.description]
        return fields, [dict(zip(fields, row)) | {"_origin": "app"} for row in cursor]


class Folder:
    def __init__(self, path):
        self.path = Path(path)

    def write(self, name, text):
        target = self.path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def start(self):
        return f"Files are in {self.path}"


class Databricks:
    def __init__(self):
        self.host, self.volume = os.environ["DATABRICKS_HOST"].rstrip("/"), f"/Volumes/{os.environ['DATABRICKS_CATALOG']}/bronze/landing"
        from azure.identity import DefaultAzureCredential
        self.http = requests.Session()
        self.http.headers["Authorization"] = f"Bearer {DefaultAzureCredential().get_token(DATABRICKS).token}"

    def call(self, method, path, **options):
        answer = self.http.request(method, self.host + path, timeout=120, **options)
        if not answer.ok:
            raise RuntimeError(f"Databricks answered {answer.status_code} for {path}: {answer.text[:300]}")
        return answer

    def write(self, name, text):
        self.call("PUT", f"/api/2.0/fs/files{self.volume}/{name}", params={"overwrite": "true"}, data=text.encode())

    def start(self):
        jobs = self.call("GET", "/api/2.2/jobs/list", params={"name": JOB}).json().get("jobs", [])
        if not jobs:
            raise RuntimeError(f"The files are copied, but there is no Databricks job {JOB} that I may start. Run the notebook 00_setup first.")
        run = self.call("POST", "/api/2.2/jobs/run-now", json={"job_id": jobs[0]["job_id"]}).json()["run_id"]
        return f"Databricks job {JOB} is started, run {run}"


def main(target, sap=None):
    now = datetime.now(timezone.utc)
    load_id = now.strftime("%Y%m%dT%H%M%SZ")
    path = Path(os.environ.get("LAKE_HISTORY", ""))
    history = json.loads(gzip.decompress(path.read_bytes())) if path.is_file() else {}
    tables = read_sap(sap or SapClient(), history) | {"invoice_result": read_results()}
    for name, (_, rows) in tables.items():
        target.write(f"{load_id}/{name}.json", "".join(json.dumps(r, default=str, ensure_ascii=False) + "\n" for r in rows))
    # Written last: bronze takes only folders with this file, so it never reads half a copy.
    target.write(f"{load_id}/_manifest.json", json.dumps({
        "created_at": now.isoformat(), "tables": {n: {"rows": len(rows), "fields": [*fields, "_origin"]} for n, (fields, rows) in tables.items()}}))
    print(json.dumps({"load_id": load_id, "rows": {n: len(rows) for n, (_, rows) in tables.items()}}))
    print(target.start())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder")
    folder = parser.parse_args().folder
    try:
        main(Folder(folder) if folder else Databricks())
    except Exception as error:
        sys.exit(f"The copy to Databricks failed: {error}")
