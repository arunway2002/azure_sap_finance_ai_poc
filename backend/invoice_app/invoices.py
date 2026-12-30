"""Everything that happens to an invoice: upload, read, check, correct, approve, post."""
import hashlib
import json
import logging
from datetime import date
from decimal import Decimal

from psycopg import sql

from . import config, reading, storage
from .config import AppError
from .db import open_db, row, rows

log = logging.getLogger(__name__)


# ---- Upload and read -------------------------------------------------------------------------------------------------

def upload(file_name, data, user):
    reading.check_pdf(data)
    digest = hashlib.sha256(data).hexdigest()
    path = f"invoices/{digest}.pdf"                    # the name comes from the content, never from the user
    storage.save(path, data)
    with open_db() as db:
        new = db.execute("INSERT INTO ap.invoice_document (file_name, blob_path, sha256, uploaded_by) VALUES (%s, %s, %s, %s) "
                         "ON CONFLICT (sha256) DO NOTHING RETURNING document_id", (file_name[:200], path, digest, user)).fetchone()
    if not new:
        raise AppError("This file was already uploaded.", 409)
    start_reading(new["document_id"])
    return document(new["document_id"])


def start_reading(document_id):
    """In Azure a queue message starts the document job. Locally the file is read at once."""
    if config.STORAGE_ACCOUNT:
        storage.send_to_queue(document_id)
    else:
        read_document(document_id)


def retry(document_id):
    with open_db() as db:
        found = db.execute("UPDATE ap.invoice_document SET status = 'UPLOADED', error_message = NULL "
                           "WHERE document_id = %s AND status = 'FAILED' RETURNING document_id", (document_id,)).fetchone()
    if not found:
        raise AppError("Only a failed document can be read again.", 409)
    start_reading(document_id)
    return document(document_id)


def read_document(document_id, last_try=True):
    """Reads one PDF and stores its fields. Safe to repeat: a document that was already read is left alone."""
    doc = row("SELECT * FROM ap.invoice_document WHERE document_id = %s", (document_id,))
    if not doc or doc["status"] != "UPLOADED":
        return
    try:
        result = reading.read_invoice(storage.load(doc["blob_path"]))
        with open_db() as db:
            if db.execute("SELECT status FROM ap.invoice_document WHERE document_id = %s FOR UPDATE",
                          (document_id,)).fetchone()["status"] != "UPLOADED":
                return                                 # another worker was faster
            fields = result["fields"]
            invoice_id = db.execute(
                f"INSERT INTO ap.invoice (document_id, {', '.join(reading.HEADER)}, analyzer_id, raw_result) "
                f"VALUES (%s{', %s' * len(reading.HEADER)}, %s, %s) RETURNING invoice_id",
                (document_id, *(fields.get(n) for n in reading.HEADER), result["analyzer"], json.dumps(result["raw"]))
            ).fetchone()["invoice_id"]
            save_lines(db, invoice_id, result["lines"])
            for name, (value, page) in result["confidence"].items():
                db.execute("INSERT INTO ap.field_confidence VALUES (%s, %s, %s, %s)", (invoice_id, name, value, page))
            db.execute("UPDATE ap.invoice_document SET status = 'CHECKED' WHERE document_id = %s", (document_id,))
    except Exception as error:
        log.exception("Document %s could not be read", document_id)
        if not last_try:
            raise
        with open_db() as db:
            db.execute("UPDATE ap.invoice_document SET status = 'FAILED', error_message = %s WHERE document_id = %s "
                       "AND status = 'UPLOADED'", (str(error)[:500], document_id))


def save_lines(db, invoice_id, lines):
    db.execute("DELETE FROM ap.invoice_line WHERE invoice_id = %s", (invoice_id,))
    for n, line in enumerate(lines, 1):
        db.execute("INSERT INTO ap.invoice_line VALUES (%s, %s, %s, %s, %s, %s, %s)",
                   (invoice_id, n, *(line.get(c) for c in reading.LINE)))


# ---- Read for the screen ---------------------------------------------------------------------------------------------

LIST = """
SELECT d.document_id, d.file_name, d.status AS document_status, d.error_message, d.uploaded_by, d.uploaded_at,
       v.invoice_id, v.invoice_number, v.supplier_name, v.purchase_order, v.gross_amount, v.currency,
       v.decision, v.finding_codes, v.approver_role,
       (SELECT a.action FROM ap.review_action a WHERE a.invoice_id = v.invoice_id AND a.action <> 'COMMENT'
        ORDER BY a.action_id DESC LIMIT 1) AS last_action
FROM ap.invoice_document d
LEFT JOIN ap.invoice i USING (document_id)
LEFT JOIN ap.v_invoice_decision v USING (invoice_id)
"""


def document(document_id):
    return row(LIST + "WHERE d.document_id = %s", (document_id,))


def listing(decision=None):
    return rows(LIST + "WHERE %(d)s::text IS NULL OR v.decision = %(d)s ORDER BY d.document_id DESC LIMIT 500", {"d": decision})


def detail(invoice_id):
    head = row("SELECT i.*, d.file_name, d.uploaded_by, d.uploaded_at, v.decision, v.approver_role, p.company_code, "
               "p.supplier, p.payment_terms, p.purchase_order_date, s.supplier_name AS sap_supplier_name "
               "FROM ap.invoice i JOIN ap.invoice_document d USING (document_id) JOIN ap.v_invoice_decision v USING (invoice_id) "
               "LEFT JOIN sap.purchase_order p ON p.purchase_order = i.purchase_order "
               "LEFT JOIN sap.supplier s ON s.supplier = p.supplier WHERE i.invoice_id = %s", (invoice_id,))
    if not head:
        raise AppError("Invoice not found.", 404)
    head.pop("raw_result")
    key = (invoice_id,)
    return {
        "invoice": head,
        "lines": rows("SELECT * FROM ap.invoice_line WHERE invoice_id = %s ORDER BY line_no", key),
        "findings": rows("SELECT code, severity, message FROM ap.v_invoice_finding WHERE invoice_id = %s ORDER BY severity, code", key),
        "confidence": {r["field_name"]: r["confidence"] for r in rows("SELECT * FROM ap.field_confidence WHERE invoice_id = %s", key)},
        "match": rows("SELECT l.*, p.item_text, p.order_quantity, p.quantity_unit, p.unit_price AS order_price, "
                      "p.received_quantity, p.invoiced_quantity FROM (SELECT purchase_order_item, sum(quantity) AS quantity, "
                      "max(unit_price) AS unit_price FROM ap.invoice_line WHERE invoice_id = %s GROUP BY 1) l "
                      "LEFT JOIN ap.v_po_item_status p ON p.purchase_order = %s AND p.purchase_order_item = l.purchase_order_item "
                      "ORDER BY 1", (invoice_id, head["purchase_order"])),
        "actions": rows("SELECT * FROM ap.review_action WHERE invoice_id = %s ORDER BY action_id DESC", key),
        "posting": row("SELECT * FROM ap.sap_posting WHERE invoice_id = %s", key),
    }


def pdf(invoice_id):
    doc = row("SELECT d.blob_path FROM ap.invoice_document d JOIN ap.invoice USING (document_id) WHERE invoice_id = %s", (invoice_id,))
    if not doc:
        raise AppError("Invoice not found.", 404)
    return storage.load(doc["blob_path"])


# ---- Review ----------------------------------------------------------------------------------------------------------

def lock(db, invoice_id):
    """Locks the invoice, so two people cannot act on it at the same time."""
    if not db.execute("SELECT 1 FROM ap.invoice WHERE invoice_id = %s FOR UPDATE", (invoice_id,)).fetchone():
        raise AppError("Invoice not found.", 404)
    if db.execute("SELECT 1 FROM ap.sap_posting WHERE invoice_id = %s", (invoice_id,)).fetchone():
        raise AppError("The invoice is already posted in SAP.", 409)
    return db.execute("SELECT i.gross_amount, d.uploaded_by, v.decision, v.finding_codes, v.approver_role FROM ap.invoice i "
                      "JOIN ap.invoice_document d USING (document_id) JOIN ap.v_invoice_decision v USING (invoice_id) "
                      "WHERE i.invoice_id = %s", (invoice_id,)).fetchone()


def last_action(db, invoice_id):
    return db.execute("SELECT * FROM ap.review_action WHERE invoice_id = %s AND action <> 'COMMENT' "
                      "ORDER BY action_id DESC LIMIT 1", (invoice_id,)).fetchone()


def add_action(db, invoice_id, action, comment, user, codes, changes=None):
    db.execute("INSERT INTO ap.review_action (invoice_id, action, comment, acted_by, finding_codes, changes) "
               "VALUES (%s, %s, %s, %s, %s, %s)",
               (invoice_id, action, comment, user, codes, json.dumps(changes, default=str) if changes else None))


def review(invoice_id, action, comment, user):
    comment = (comment or "").strip() or None
    with open_db() as db:
        now = lock(db, invoice_id)
        if action == "APPROVED":
            if now["decision"] == "BLOCKED":
                raise AppError("A blocked invoice cannot be approved. Solve the reason first, or reject it.", 409)
            if now["gross_amount"] is None:
                raise AppError("The total amount is missing. Correct the invoice first.", 409)
            if now["decision"] == "NEEDS_REVIEW" and not comment:
                raise AppError("Please write why you accept the findings.")
            touched = db.execute("SELECT 1 FROM ap.review_action WHERE invoice_id = %s AND action = 'CORRECTED' AND acted_by = %s",
                                 (invoice_id, user)).fetchone()
            if touched or now["uploaded_by"] == user:
                raise AppError("Four-eyes principle: the person who entered or corrected an invoice cannot approve it.", 403)
            allowed = db.execute(
                "SELECT mine.max_gross IS NULL OR mine.max_gross >= need.max_gross AS ok FROM ap.approval_limit need, "
                "ap.approval_limit mine WHERE need.approver_role = %s AND mine.approver_role = COALESCE("
                "(SELECT approver_role FROM ap.app_user WHERE user_name = %s), 'Accounts payable clerk')",
                (now["approver_role"], user)).fetchone()["ok"]
            if not allowed:
                raise AppError(f"This amount needs the approval of: {now['approver_role']}.", 403)
        elif action == "REJECTED" and not comment:
            raise AppError("Please write why the invoice is rejected.")
        elif action == "COMMENT" and not comment:
            raise AppError("The comment is empty.")
        add_action(db, invoice_id, action, comment, user, now["finding_codes"])
    return detail(invoice_id)


def correct(invoice_id, fields, lines, comment, user):
    """Changes fields that were read wrongly. An earlier approval no longer counts afterwards."""
    with open_db() as db:
        now = lock(db, invoice_id)
        old = db.execute(f"SELECT {', '.join(reading.HEADER)} FROM ap.invoice WHERE invoice_id = %s", (invoice_id,)).fetchone()
        old_lines = db.execute(f"SELECT {', '.join(reading.LINE)} FROM ap.invoice_line WHERE invoice_id = %s ORDER BY line_no",
                               (invoice_id,)).fetchall()
        tidied = reading.tidy({"fields": old | fields, "lines": lines if lines is not None else old_lines})
        changes = {k: {"old": old[k], "new": tidied["fields"][k]} for k in fields if old[k] != tidied["fields"][k]}
        for name in changes:
            db.execute(sql.SQL("UPDATE ap.invoice SET {} = %s WHERE invoice_id = %s").format(sql.Identifier(name)),
                       (tidied["fields"][name], invoice_id))
        # A person looked at these fields, so the reading confidence no longer matters.
        db.execute("DELETE FROM ap.field_confidence WHERE invoice_id = %s AND field_name = ANY(%s)", (invoice_id, list(fields)))
        if lines is not None and tidied["lines"] != old_lines:
            changes["lines"] = {"old": old_lines, "new": tidied["lines"]}
            save_lines(db, invoice_id, tidied["lines"])
        if lines is not None:
            db.execute("DELETE FROM ap.field_confidence WHERE invoice_id = %s AND field_name LIKE 'line %%'", (invoice_id,))
        add_action(db, invoice_id, "CORRECTED", comment, user, now["finding_codes"], changes)
    return detail(invoice_id)


# ---- Reports ---------------------------------------------------------------------------------------------------------

def summary():
    return {
        "decisions": rows("SELECT decision, count(*) AS invoices, sum(gross_amount) FILTER (WHERE currency = 'EUR') AS gross_eur "
                          "FROM ap.v_invoice_decision GROUP BY decision ORDER BY decision"),
        "findings": rows("SELECT code, count(DISTINCT invoice_id) AS invoices FROM ap.v_invoice_finding GROUP BY code ORDER BY 2 DESC, 1"),
        "suppliers": rows("SELECT supplier_name, count(*) AS invoices, sum(gross_amount) AS gross, currency FROM ap.invoice "
                          "WHERE supplier_name IS NOT NULL GROUP BY supplier_name, currency ORDER BY 3 DESC NULLS LAST LIMIT 10"),
        "failed_documents": row("SELECT count(*) AS n FROM ap.invoice_document WHERE status = 'FAILED'")["n"],
    }


# ---- Posting ---------------------------------------------------------------------------------------------------------

def money(value):
    return Decimal(value or 0).quantize(Decimal("0.01"))


def journal(invoice, lines, match):
    """The accounting document MIRO would create. Accounts are examples from SAP's classic training chart of accounts."""
    price = {m["purchase_order_item"]: m["order_price"] for m in match}
    at_order_price = sum(money(line["quantity"] * (price.get(line["purchase_order_item"]) or line["unit_price"])) for line in lines)
    entries = [("40", "191100", "GR/IR clearing", at_order_price, "Closes the entry the goods receipt (MIGO, 101) opened")]
    if difference := money(invoice["net_amount"]) - at_order_price:
        entries.append(("86", "281500", "Price difference", difference, "Invoice price is not the order price"))
    if money(invoice["tax_amount"]):
        entries.append(("40", "154000", "Input VAT", money(invoice["tax_amount"]), "Claimed back from the tax office"))
    entries.append(("31", "160000", f"Payable to supplier {invoice['supplier']}", -money(invoice["gross_amount"]),
                    "Open item until the payment run (F110)"))
    return [dict(zip(("posting_key", "account", "name", "amount", "why"), e)) for e in entries]


def sap_date(day):
    from datetime import datetime, timezone
    return f"/Date({int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()) * 1000})/"


def posting_preview(invoice_id):
    """The request for API_SUPPLIERINVOICE_PROCESS_SRV and the journal entry behind it. Sends nothing."""
    d = detail(invoice_id)
    head = d["invoice"]
    needed = ("supplier", "invoice_number", "invoice_date", "gross_amount", "net_amount", "tax_amount")
    if not d["lines"] or any(head[n] is None for n in needed) or any(None in line.values() for line in d["lines"]):
        raise AppError("The invoice is not complete, or its purchase order is unknown. There is nothing to post yet.", 409)
    units = {m["purchase_order_item"]: m["quantity_unit"] for m in d["match"]}
    body = {
        "CompanyCode": head["company_code"], "DocumentDate": sap_date(head["invoice_date"]), "PostingDate": sap_date(date.today()),
        "SupplierInvoiceIDByInvcgParty": head["invoice_number"][:16], "InvoicingParty": head["supplier"],
        "DocumentCurrency": head["currency"], "InvoiceGrossAmount": str(money(head["gross_amount"])),
        "PaymentTerms": head["payment_terms"], "TaxIsCalculatedAutomatically": True,
        "to_SuplrInvcItemPurOrdRef": {"results": [
            {"SupplierInvoiceItem": str(n), "PurchaseOrder": head["purchase_order"], "PurchaseOrderItem": line["purchase_order_item"],
             "DocumentCurrency": head["currency"], "SupplierInvoiceItemAmount": str(money(line["line_amount"])),
             "PurchaseOrderQuantityUnit": units.get(line["purchase_order_item"]), "QuantityInPurchaseOrderUnit": str(line["quantity"])}
            for n, line in enumerate(d["lines"], 1)]},
    }
    return {"transaction": "MIRO", "entity": "API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice", "request": body,
            "journal": journal(head, d["lines"], d["match"])}


def post_to_sap(invoice_id, user):
    from extract import IV, MAP, load
    from sap_client import SapClient
    body = posting_preview(invoice_id)["request"]
    with open_db() as db:
        now = lock(db, invoice_id)
        last = last_action(db, invoice_id)
        if not last or last["action"] != "APPROVED":
            raise AppError("The invoice must be approved first.", 409)
        new = set(filter(None, now["finding_codes"].split(", "))) - set((last["finding_codes"] or "").split(", "))
        if new or now["decision"] == "BLOCKED":
            raise AppError(f"The SAP data changed after the approval ({', '.join(sorted(new)) or 'blocked'}). Review the invoice again.", 409)
        # If saving fails after this call, SAP refuses a second posting because the supplier's number already exists there.
        sap = SapClient()
        created = sap.create(f"{IV}/A_SupplierInvoice", body)
        number, year = created["SupplierInvoice"], created["FiscalYear"]
        db.execute("INSERT INTO ap.sap_posting (invoice_id, supplier_invoice, fiscal_year, sap_mode, request_body, posted_by) "
                   "VALUES (%s, %s, %s, %s, %s, %s)", (invoice_id, number, year, sap.mode, json.dumps(body), user))
        for table in ("supplier_invoice", "supplier_invoice_item"):      # read back what SAP stored
            entity, _, columns = MAP[table]
            load(db, table, sap.read(entity, columns.values(), f"SupplierInvoice eq '{number}' and FiscalYear eq '{year}'"))
    return detail(invoice_id)
