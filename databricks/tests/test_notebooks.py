"""Runs the load job and the notebooks 01 to 04 with a real Spark and Delta Lake on this computer. The simulator and the history file are the source.

    pip install pyspark==3.5.3 delta-spark==3.3.2 pytest requests fastapi httpx "psycopg[binary]"       (Spark needs Java 17)
    pytest databricks/tests
"""
import gzip
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
os.environ["PYSPARK_PYTHON"] = sys.executable
sys.path[:0] = [str(ROOT / "sap_connector/tests"), str(ROOT / "sap_connector"), str(ROOT / "tools")]
pytest.importorskip("delta")
import build_history  # noqa: E402
import lake  # noqa: E402
from delta import configure_spark_with_delta_pip  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402
from test_connector import sap  # noqa: E402, F401

RESULT = (["invoice_id", "file_name", "invoice_number", "invoice_date", "supplier_name", "purchase_order", "gross_amount", "currency", "decision", "finding_codes"],
          [{"invoice_id": 1, "file_name": "INV_04.pdf", "invoice_number": "RE-1", "invoice_date": "2026-11-02", "supplier_name": "Rheinland Elektronik GmbH",
            "purchase_order": "4500001001", "gross_amount": "1,1", "currency": "EUR", "decision": "NEEDS_REVIEW", "finding_codes": "PRICE_ABOVE_PO", "_origin": "app"}])


@pytest.fixture(scope="module")
def spark(tmp_path_factory):
    home = tmp_path_factory.mktemp("spark")
    builder = (SparkSession.builder.master("local[2]").config("spark.sql.shuffle.partitions", 2).config("spark.ui.enabled", False)
               .config("spark.sql.warehouse.dir", str(home / "tables")).config("spark.driver.extraJavaOptions", f"-Dderby.system.home={home}")
               .config("spark.sql.sources.default", "delta").config("spark.sql.legacy.createHiveTableByDefault", False).config("spark.databricks.delta.snapshotPartitions", 1)
               .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
               .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog"))
    session = configure_spark_with_delta_pip(builder).getOrCreate()
    for schema in ("bronze", "silver", "gold"):
        session.sql(f"CREATE SCHEMA {schema}")
    yield session
    session.stop()


def run(spark, landing, *names):
    widgets = type("Widgets", (), {"text": lambda *_: None, "get": lambda *_: str(landing)})()
    for name in names:
        exec(compile((ROOT / f"databricks/{name}.py").read_text(), name, "exec"), {"spark": spark, "dbutils": type("Utils", (), {"widgets": widgets})()})


def test_from_sap_to_gold(spark, sap, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("LAKE_HISTORY", str(ROOT / "test_data/lake/sap_history.json.gz"))
    monkeypatch.setattr(lake, "read_results", lambda: RESULT)
    lake.main(lake.Folder(tmp_path), sap)
    text = "".join(p.read_text() for p in tmp_path.rglob("*.json"))
    assert "VATRegistration" not in text and "DE04000000000000100001" not in text and "IBAN" not in text

    run(spark, tmp_path, "01_bronze", "02_silver", "03_gold", "04_checks")
    history = json.loads(gzip.decompress((ROOT / "test_data/lake/sap_history.json.gz").read_bytes()))
    source = {k.split("/")[1]: len(v) for k, v in history.items()}
    assert spark.table("silver.purchase_order").count() == source["PurchaseOrder"] + 7
    assert spark.table("silver.supplier").count() == 40

    # The same numbers, calculated in Python from the source instead of SQL.
    sap_rows = json.loads((ROOT / "test_data/sap/sap_odata.json").read_text())
    rows = {k: history[k] + sap_rows[k] for k in history}
    price = {(i["PurchaseOrder"], i["PurchaseOrderItem"]): float(i["NetPriceAmount"]) / float(i["NetPriceQuantity"]) for i in rows["API_PURCHASEORDER_2/PurchaseOrderItem"]}
    heads = {(h["SupplierInvoice"], h["FiscalYear"]): h for h in rows["API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice"] if not h["IsReversed"]}
    spend, expensive = 0, set()
    for i in rows["API_SUPPLIERINVOICE_PROCESS_SRV/A_SuplrInvcItemPurOrdRef"]:
        head = heads.get((i["SupplierInvoice"], i["FiscalYear"]))
        if head and head["InvoicingParty"] == "0000100001":
            amount, normal = float(i["SupplierInvoiceItemAmount"]), float(i["QuantityInPurchaseOrderUnit"]) * price[i["PurchaseOrder"], i["PurchaseOrderItem"]]
            spend += amount
            if round(100 * (amount / normal - 1), 2) > 2:
                expensive.add(i["SupplierInvoice"])
    card = spark.sql("SELECT * FROM gold.supplier_scorecard WHERE supplier = '0000100001'").first()
    assert float(card.invoiced_amount) == pytest.approx(spend, abs=0.01) and card.too_expensive_invoice_count == len(expensive) > 5

    # A date of SAP (milliseconds) is a real date, and the wrong number "1,1" is rejected with its reason.
    assert str(spark.sql("SELECT document_date FROM silver.supplier_invoice WHERE invoice_number = 'RE-2026-2090'").first()[0]) == "2026-10-28"
    assert [r.reason for r in spark.sql("SELECT reason FROM silver.rejected_row").collect()] == ["gross_amount: wrong value"]
    for table in ("price_differences", "supplier_scorecard", "monthly_spend", "open_deliveries", "invoice_results"):
        assert all(f.metadata.get("comment") for f in spark.table(f"gold.{table}").schema), table

    # The second run finds nothing new, and a second load does not double anything.
    before = spark.table("bronze.purchase_order").count()
    run(spark, tmp_path, "01_bronze")
    assert spark.table("bronze.purchase_order").count() == before
    first = next(p for p in tmp_path.iterdir())
    first.rename(tmp_path / "x")
    (tmp_path / "x").rename(tmp_path / "20990101T000000Z")
    (tmp_path / "half").mkdir()                                       # a folder without a manifest is not ready
    run(spark, tmp_path, "01_bronze", "02_silver", "03_gold", "04_checks")
    assert spark.table("bronze.purchase_order").count() == 2 * before
    assert spark.sql("SELECT invoiced_amount FROM gold.supplier_scorecard WHERE supplier = '0000100001'").first()[0] == card.invoiced_amount

    # The checks find a loss.
    spark.sql("DELETE FROM silver.supplier WHERE supplier = '0000100001'")
    with pytest.raises(AssertionError, match="supplier: bronze = silver"):
        run(spark, tmp_path, "04_checks")


def test_the_history_file_is_up_to_date():
    known = json.loads((ROOT / "test_data/sap/sap_odata.json").read_text())["API_BUSINESS_PARTNER/A_Supplier"]
    assert json.loads(json.dumps(build_history.build(known), default=str)) == json.loads(gzip.decompress(build_history.TARGET.read_bytes()))


def test_only_the_simulator_may_be_copied(sap):  # noqa: F811
    sap.mode = "sandbox"
    with pytest.raises(RuntimeError, match="Only the simulator"):
        lake.read_sap(sap, {})


def test_files_first_then_the_job(monkeypatch):
    calls = []

    class Http:
        def request(self, method, url, timeout, **options):
            calls.append((method, url, options))
            answer = {"jobs": [{"job_id": 7}]} if "list" in url else {"run_id": 9}
            return type("Answer", (), {"ok": True, "json": lambda self: answer})()
    target = lake.Databricks.__new__(lake.Databricks)
    target.host, target.volume, target.http = "https://x", "/Volumes/c/bronze/landing", Http()
    target.write("1/supplier.json", "ü\n")
    assert "run 9" in target.start()
    assert calls[0] == ("PUT", "https://x/api/2.0/fs/files/Volumes/c/bronze/landing/1/supplier.json", {"params": {"overwrite": "true"}, "data": "ü\n".encode()})
    assert calls[-1][2] == {"json": {"job_id": 7}}


@pytest.fixture
def workspace(monkeypatch):
    """Stands in for the Databricks workspace: remembers the calls and the SQL."""
    class Api:
        calls = []

        def do(self, method, path, query=None, body=None):
            self.calls.append((method, path, body))
            return {"/api/2.0/sql/warehouses": {"warehouses": [{"id": "w1", "name": "wh-genie-small"}]}, "/api/2.0/genie/spaces": {"space_id": "s1"},
                    "/api/2.2/jobs/create": {"job_id": 5}}.get(path, {})

    class Spark:
        asked = []

        def sql(self, text):
            self.asked.append(text)
            return type("Rows", (), {"first": lambda self: ["cat" if "current_catalog" in text else 1234.5]})()
    api, config = Api(), type("Config", (), {"host": "https://x", "authenticate": lambda self: {"Authorization": "Bearer t"}})()
    client = type("Client", (), {"api_client": api, "config": config})
    monkeypatch.setitem(sys.modules, "databricks", type(sys)("databricks"))
    monkeypatch.setitem(sys.modules, "databricks.sdk", type(sys)("databricks.sdk"))
    sys.modules["databricks.sdk"].WorkspaceClient = client
    monkeypatch.chdir(ROOT / "databricks")
    monkeypatch.setenv("DATABRICKS_TOKEN", "")
    Api.calls, Spark.asked = [], []
    return api, Spark()


ID = "01234567-89ab-cdef-0123-456789abcdef"


def test_setup_makes_the_job_in_the_right_order(workspace):
    api, spark = workspace
    run(spark, ID, "00_setup")
    job = next(body for _, path, body in api.calls if path.endswith("jobs/create"))
    assert [(t["task_key"], t.get("depends_on", [{}])[0].get("task_key")) for t in job["tasks"]] == [
        ("01_bronze", None), ("02_silver", "01_bronze"), ("03_gold", "02_silver"), ("04_checks", "03_gold")]
    assert all((ROOT / "databricks" / f"{t['task_key']}.py").exists() for t in job["tasks"]) and "schedule" not in job
    assert f"GRANT READ VOLUME, WRITE VOLUME ON VOLUME bronze.landing TO `{ID}`" in spark.asked
    assert api.calls[-1][1] == "/api/2.0/permissions/jobs/5"


def test_genie_agent_on_gold(workspace, monkeypatch, capsys):
    api, spark = workspace
    sys.path.insert(0, str(ROOT / "agents"))
    import genie
    monkeypatch.setattr(genie, "ask", lambda question: json.dumps({"query": "SELECT 1234.5", "textAttachments": ["It is 1,234.50 EUR" if "Rheinland" in question else "It is 7"]}))
    run(spark, ID, "05_genie")
    space = json.loads(next(body for method, path, body in api.calls if method == "POST" and path.endswith("spaces"))["serialized_space"])
    lists = [space["config"]["sample_questions"], *space["instructions"].values()]
    assert all(len(row["id"]) == 32 for rows in lists for row in rows) and all(rows == sorted(rows, key=lambda r: r["id"]) for rows in lists)
    tables = [t["identifier"] for t in space["data_sources"]["tables"]]
    assert tables == sorted(tables) and len(tables) == 5 and tables[0] == "cat.gold.invoice_results"
    assert [path for method, path, _ in api.calls if method == "PATCH"] == ["/api/2.0/permissions/genie/s1", "/api/2.0/permissions/warehouses/w1"]
    assert "1 of 8 answers are right" in capsys.readouterr().out      # the number in the SQL of Genie does not count as an answer
