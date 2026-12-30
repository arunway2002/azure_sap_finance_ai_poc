"""Tests without a database and without Azure."""
import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from invoice_app import invoices, policies, reading
from invoice_app.config import AppError

DATA = Path(__file__).resolve().parents[2] / "test_data"
CASES = json.loads((DATA / "expected/invoices.json").read_text())


@pytest.mark.parametrize("case", [c for c in CASES if "scanned" not in c["file"]], ids=lambda c: c["file"])
def test_local_reader_reads_every_field(case):
    result = reading.read_invoice((DATA / "invoices" / case["file"]).read_bytes())
    assert result["fields"] == {n: case["fields"].get(n) for n in reading.HEADER}
    assert result["lines"] == case["lines"]


def test_a_scan_gives_no_fields_and_no_error():
    result = reading.read_invoice((DATA / "invoices/INV_14_scanned_after_return.pdf").read_bytes())
    assert not any(result["fields"].values()) and result["lines"] == []


def test_content_understanding_answer():
    def text(value, confidence=0.95):
        return {"type": "string", "valueString": value, "confidence": confidence, "source": "D(2,1,1,2,1,2,2,1,2)"}
    result = reading.tidy(reading.map_result({"analyzerId": "supplier_invoice_v1", "contents": [{"fields": {
        "invoice_number": text("RE-1", 0.55), "supplier_iban": text("DE04 0000 0000 0000 1000 01"), "currency": text("€"),
        "invoice_date": {"type": "date", "valueDate": "2026-11-03", "confidence": 0.9},
        "tax_amount": {"type": "number", "valueNumber": 0, "confidence": 0.9},
        "gross_amount": {"type": "number", "confidence": 0.1},
        "lines": {"type": "array", "valueArray": [{"type": "object", "valueObject": {
            "purchase_order_item": text("10"), "quantity": {"type": "number", "valueNumber": 5, "confidence": 0.7}}}]}}}]}))
    assert result["fields"]["supplier_iban"] == "DE04000000000000100001"
    assert result["fields"]["currency"] == "EUR"
    assert result["fields"]["tax_amount"] == 0 and result["fields"]["gross_amount"] is None
    assert result["lines"][0]["purchase_order_item"] == "00010"
    assert result["confidence"]["invoice_number"] == (0.55, 2)
    assert result["confidence"]["line 1 quantity"] == (0.7, None)
    assert "gross_amount" not in result["confidence"]


@pytest.mark.parametrize("data", [b"hello", b"%PDF-1.7 broken"])
def test_wrong_files_are_refused(data):
    with pytest.raises(AppError):
        reading.check_pdf(data)


def test_policy_sections():
    title, chunks = policies.split((DATA / "policies/POL-01_Invoice_approval.pdf").read_bytes())
    assert title == "Invoice Approval Policy"
    assert [c["heading"] for c in chunks][3] == "4 Approval limits"
    assert "10,000 EUR" in chunks[3]["content"]


def test_journal_entry_is_balanced():
    line = {"purchase_order_item": "00010", "quantity": Decimal(10), "unit_price": Decimal("101"), "line_amount": Decimal("1010")}
    entries = invoices.journal({"net_amount": Decimal("1010"), "tax_amount": Decimal("191.90"), "gross_amount": Decimal("1201.90"),
                                "supplier": "1"}, [line], [{"purchase_order_item": "00010", "order_price": Decimal("100")}])
    assert sum(e["amount"] for e in entries) == 0
    assert [e["amount"] for e in entries][:2] == [Decimal("1000.00"), Decimal("10.00")]


def test_sap_date():
    assert invoices.sap_date(date(2026, 10, 1)) == "/Date(1790812800000)/"
