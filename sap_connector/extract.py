"""Copies a small, connected set of records from SAP into PostgreSQL.

Order: purchase orders -> their items, goods movements and invoice items -> suppliers, banks, invoices.
Runs as an Azure Container Apps job, or locally:  python extract.py
"""
import json
import os
import sys

import psycopg
from psycopg import sql

from sap_client import SapClient, any_of, sap_date

PO, GR = "API_PURCHASEORDER_PROCESS_SRV", "API_MATERIAL_DOCUMENT_SRV"
BP, IV = "API_BUSINESS_PARTNER", "API_SUPPLIERINVOICE_PROCESS_SRV"

# target table: (SAP entity, key columns, {database column: SAP field})
MAP = {
    "purchase_order": (f"{PO}/A_PurchaseOrder", 1, {
        "purchase_order": "PurchaseOrder", "company_code": "CompanyCode", "supplier": "Supplier",
        "document_currency": "DocumentCurrency", "purchase_order_date": "PurchaseOrderDate", "payment_terms": "PaymentTerms"}),
    "purchase_order_item": (f"{PO}/A_PurchaseOrderItem", 2, {
        "purchase_order": "PurchaseOrder", "purchase_order_item": "PurchaseOrderItem", "item_text": "PurchaseOrderItemText",
        "plant": "Plant", "order_quantity": "OrderQuantity", "quantity_unit": "PurchaseOrderQuantityUnit",
        "net_price_amount": "NetPriceAmount", "net_price_quantity": "NetPriceQuantity", "tax_code": "TaxCode",
        "goods_receipt_expected": "GoodsReceiptIsExpected"}),
    "goods_movement": (f"{GR}/A_MaterialDocumentItem", 3, {
        "material_document": "MaterialDocument", "material_document_year": "MaterialDocumentYear",
        "material_document_item": "MaterialDocumentItem", "movement_type": "GoodsMovementType", "purchase_order": "PurchaseOrder",
        "purchase_order_item": "PurchaseOrderItem", "quantity": "QuantityInEntryUnit", "quantity_unit": "EntryUnit"}),
    "supplier_invoice_item": (f"{IV}/A_SuplrInvcItemPurOrdRef", 3, {
        "supplier_invoice": "SupplierInvoice", "fiscal_year": "FiscalYear", "supplier_invoice_item": "SupplierInvoiceItem",
        "purchase_order": "PurchaseOrder", "purchase_order_item": "PurchaseOrderItem", "quantity": "QuantityInPurchaseOrderUnit",
        "quantity_unit": "PurchaseOrderQuantityUnit", "item_amount": "SupplierInvoiceItemAmount"}),
    "supplier_invoice": (f"{IV}/A_SupplierInvoice", 2, {
        "supplier_invoice": "SupplierInvoice", "fiscal_year": "FiscalYear", "company_code": "CompanyCode",
        "invoicing_party": "InvoicingParty", "supplier_reference": "SupplierInvoiceIDByInvcgParty", "document_date": "DocumentDate",
        "document_currency": "DocumentCurrency", "gross_amount": "InvoiceGrossAmount", "is_reversed": "IsReversed"}),
    "supplier": (f"{BP}/A_Supplier", 1, {
        "supplier": "Supplier", "supplier_name": "SupplierName", "vat_registration": "VATRegistration",
        "posting_is_blocked": "PostingIsBlocked", "payment_is_blocked": "PaymentIsBlockedForSupplier"}),
    "business_partner": (f"{BP}/A_BusinessPartner", 1, {"business_partner": "BusinessPartner", "supplier": "Supplier"}),
    "supplier_bank": (f"{BP}/A_BusinessPartnerBank", 2, {
        "business_partner": "BusinessPartner", "bank_identification": "BankIdentification", "iban": "IBAN",
        "bank_country": "BankCountryKey"}),
}


def clean(column, value):
    if column.endswith("_date"):
        return sap_date(value)
    if column == "net_price_quantity":
        return value or "1"
    if column.startswith(("is_", "posting_is", "payment_is")):
        return bool(value)
    return None if value == "" else value


def load(db, table, rows):
    """Inserts new rows and updates known ones, so a repeated run gives the same result."""
    _, key_count, columns = MAP[table]
    names = list(columns)
    keys, rest = names[:key_count], names[key_count:]
    statement = sql.SQL("INSERT INTO sap.{t} ({c}) VALUES ({v}) ON CONFLICT ({k}) DO UPDATE SET {s}, loaded_at = now()").format(
        t=sql.Identifier(table), c=sql.SQL(", ").join(map(sql.Identifier, names)),
        v=sql.SQL(", ").join(sql.Placeholder() * len(names)), k=sql.SQL(", ").join(map(sql.Identifier, keys)),
        s=sql.SQL(", ").join(sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(c)) for c in rest))
    if rows:
        with db.cursor() as cur:
            cur.executemany(statement, [[clean(c, r.get(f)) for c, f in columns.items()] for r in rows])


def extract(sap, db, company_code, max_orders):
    counts = {}

    def fetch(table, field=None, values=None, where=None):
        entity, _, columns = MAP[table]
        values = sorted(set(values or []))
        filters = [any_of(field, values[i:i + 15]) for i in range(0, len(values), 15)] if field else [where]
        rows = []
        for f in filters:
            limit = max_orders if table == "purchase_order" else 5000
            part = sap.read(entity, columns.values(), f, limit)
            if table != "purchase_order" and len(part) == limit:
                raise RuntimeError(f"{table}: more than {limit} rows, the extract would be incomplete")
            rows += part
        load(db, table, rows)
        counts[table] = len(rows)
        return rows

    orders = fetch("purchase_order", where=f"CompanyCode eq '{company_code}'" if company_code else None)
    numbers = [o["PurchaseOrder"] for o in orders]
    suppliers = [o["Supplier"] for o in orders if o.get("Supplier")]
    for table in ("purchase_order_item", "goods_movement", "supplier_invoice_item"):
        fetch(table, "PurchaseOrder", numbers)
    fetch("supplier", "Supplier", suppliers)
    partners = fetch("business_partner", "Supplier", suppliers)
    fetch("supplier_bank", "BusinessPartner", [p["BusinessPartner"] for p in partners])
    fetch("supplier_invoice", "InvoicingParty", suppliers)
    return counts


def main():
    sap = SapClient()
    with psycopg.connect(autocommit=True) as log:   # PGHOST, PGUSER, PGPASSWORD ... come from the environment
        run = log.execute("INSERT INTO sap.extract_run (sap_mode) VALUES (%s) RETURNING run_id", (sap.mode,)).fetchone()[0]
        try:
            with psycopg.connect() as db:           # all tables or none
                counts = extract(sap, db, os.environ.get("SAP_COMPANY_CODE", ""), int(os.environ.get("SAP_MAX_ORDERS", "20")))
        except Exception as error:
            log.execute("UPDATE sap.extract_run SET status = 'FAILED', finished_at = now(), error_message = %s WHERE run_id = %s",
                        (str(error)[:1000], run))
            print(f"Extract failed: {error}", file=sys.stderr)
            return 1
        log.execute("UPDATE sap.extract_run SET status = 'OK', finished_at = now(), rows_loaded = %s WHERE run_id = %s",
                    (json.dumps(counts), run))
    print(json.dumps({"run_id": run, "sap_mode": sap.mode, "rows": counts}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
