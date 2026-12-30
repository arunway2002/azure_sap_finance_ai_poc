"""Checks the matching rules without Azure.

Loads the expected field values of all test invoices, as if Content Understanding had read the PDFs
perfectly, and compares the decision of each invoice with the expected one.
Everything runs in one transaction that is rolled back, so the database stays unchanged.
Load the SAP test data first (see README).
"""
import hashlib
import json
import sys
from pathlib import Path

import psycopg

DATA = Path(__file__).resolve().parents[1] / "test_data"


def main():
    failed = 0
    cases = json.loads((DATA / "expected/invoices.json").read_text())
    with psycopg.connect() as db:   # connection values come from the PG* environment variables
        if not db.execute("SELECT count(*) FROM sap.purchase_order").fetchone()[0]:
            sys.exit("No SAP data found. Run the SAP connector first.")
        for table in ("supplier_invoice_item", "supplier_invoice"):   # invoices this app posted itself
            db.execute(f"DELETE FROM sap.{table} WHERE (supplier_invoice, fiscal_year) IN (SELECT supplier_invoice, fiscal_year FROM ap.sap_posting)")
        db.execute("DELETE FROM ap.sap_posting")
        db.execute("DELETE FROM ap.review_action")
        db.execute("DELETE FROM ap.invoice_document")
        for c in cases:
            digest = hashlib.sha256((DATA / "invoices" / c["file"]).read_bytes()).hexdigest()
            doc = db.execute("INSERT INTO ap.invoice_document (file_name, blob_path, sha256, status) "
                             "VALUES (%s, %s, %s, 'EXTRACTED') RETURNING document_id",
                             (c["file"], "invoices/" + c["file"], digest)).fetchone()[0]
            names = list(c["fields"])
            inv = db.execute(f"INSERT INTO ap.invoice (document_id, {', '.join(names)}) "
                             f"VALUES (%s{', %s' * len(names)}) RETURNING invoice_id",
                             (doc, *c["fields"].values())).fetchone()[0]
            for n, line in enumerate(c["lines"], 1):
                db.execute("INSERT INTO ap.invoice_line VALUES (%s, %s, %s, %s, %s, %s, %s)", (inv, n, *line.values()))
        rows = {r[0]: r[1:] for r in db.execute(
            "SELECT file_name, decision, finding_codes, approver_role FROM ap.v_invoice_decision")}
        db.rollback()
    for c in cases:
        decision, codes, role = rows[c["file"]]
        ok = (decision, codes) == (c["decision"], ", ".join(sorted(c["findings"])))
        failed += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {c['file']:36} {decision:14} {codes:24} {role}")
    print(f"{len(cases) - failed} of {len(cases)} as expected")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
