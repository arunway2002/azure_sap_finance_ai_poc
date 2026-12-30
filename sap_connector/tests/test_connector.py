import os
import sys
from pathlib import Path

import pytest

os.environ["SAP_API_KEY"] = "test-key"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient  # noqa: E402

import extract  # noqa: E402
import simulator  # noqa: E402
from sap_client import SapClient, SapError, any_of, sap_date  # noqa: E402


@pytest.fixture
def sap():
    client = SapClient("simulator", "http://testserver")
    web = TestClient(simulator.app, headers={"APIKey": "test-key"})
    client.http = type("Http", (), {
        "get": lambda self, url, params=None, headers=None, timeout=None: Answer(web.get(url, params=params, headers=headers)),
        "post": lambda self, url, json=None, headers=None, timeout=None: Answer(web.post(url, json=json, headers=headers))})()
    return client


class Answer:
    def __init__(self, r):
        self.status_code, self.text, self.ok, self.json = r.status_code, r.text, r.status_code < 400, r.json
        self.headers = r.headers


def test_reads_all_pages(sap):
    rows = sap.read("API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentItem", ["MaterialDocument", "GoodsMovementType"])
    assert len(rows) == 8 > simulator.PAGE_SIZE


def test_row_limit(sap):
    assert len(sap.read("API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentItem", ["MaterialDocument"], max_rows=6)) == 6


def test_reads_v4_pages(sap):
    rows = sap.read("API_PURCHASEORDER_2/PurchaseOrderItem", ["PurchaseOrder", "NetPriceAmount"])
    assert len(rows) == 8 > simulator.PAGE_SIZE
    assert str(rows[0]["NetPriceAmount"]) == "89.5"


def test_filter(sap):
    rows = sap.read("API_BUSINESS_PARTNER/A_Supplier", ["Supplier"], any_of("Supplier", ["0000100001", "0000100003"]))
    assert [r["Supplier"] for r in rows] == ["0000100001", "0000100003"]


def test_wrong_key_is_refused():
    assert TestClient(simulator.app).get("/sap/opu/odata/sap/API_BUSINESS_PARTNER/A_Supplier").status_code == 401


def test_unknown_entity(sap):
    with pytest.raises(SapError, match="404"):
        sap.read("API_BUSINESS_PARTNER/A_Nothing", ["X"])


def test_next_page_on_other_host_is_refused(sap):
    page = {"d": {"results": [{}], "__next": "https://example.org/steal"}}
    sap.http = type("Http", (), {"get": lambda self, *a, **k: type("R", (), {"status_code": 200, "ok": True, "json": lambda s, **k: page})()})()
    with pytest.raises(SapError, match="different host"):
        sap.read("API_X/Y", ["Z"])


def test_real_system_needs_https():
    with pytest.raises(SapError, match="https"):
        SapClient("s4", "http://sap.example.com")


def test_quotes_in_filter_values():
    assert any_of("Name", ["O'Neil"]) == "(Name eq 'O''Neil')"


def test_values():
    assert str(sap_date("/Date(1790812800000)/")) == "2026-10-01"
    assert str(sap_date("2026-10-01")) == "2026-10-01"
    assert sap_date(None) is None
    assert extract.clean("tax_code", "") is None and extract.clean("is_reversed", "") is False


def test_posting_creates_an_invoice_once(sap):
    body = {"CompanyCode": "DE01", "DocumentDate": "/Date(1793664000000)/", "PostingDate": "/Date(1793664000000)/",
            "SupplierInvoiceIDByInvcgParty": "TEST-1", "InvoicingParty": "0000100001", "DocumentCurrency": "EUR",
            "InvoiceGrossAmount": "10.00", "to_SuplrInvcItemPurOrdRef": {"results": [
                {"SupplierInvoiceItem": "1", "PurchaseOrder": "4500001001", "PurchaseOrderItem": "00010",
                 "QuantityInPurchaseOrderUnit": "1", "PurchaseOrderQuantityUnit": "ST", "SupplierInvoiceItemAmount": "10.00"}]}}
    entity = "API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice"
    created = sap.create(entity, body)
    assert created["FiscalYear"] == "2026" and len(created["SupplierInvoice"]) == 10
    with pytest.raises(SapError, match="already entered"):
        sap.create(entity, body)


def test_posting_to_a_real_system_is_refused(monkeypatch):
    with pytest.raises(SapError, match="only to the simulator"):
        SapClient("sandbox", "https://example.invalid").create("API_X/Y", {})
