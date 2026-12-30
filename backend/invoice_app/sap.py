"""SAP from the finance side: document flow of an order, payables, and a live look at SAP itself."""
import extract
from sap_client import SANDBOX_URL, SapClient, SapError

from .config import AppError
from .db import row, rows

JOURNAL = "API_JOURNALENTRYITEMBASIC_SRV"
# name: (entity, transaction, classic table, what it is, extra fields to show)
CATALOG = {
    "purchase-orders": (extract.MAP["purchase_order"][0], "ME23N", "EKKO", "Purchase order, header", None),
    "purchase-order-items": (extract.MAP["purchase_order_item"][0], "ME23N", "EKPO", "Purchase order, items", None),
    "goods-movements": (extract.MAP["goods_movement"][0], "MB51 / MIGO", "MATDOC (MSEG)", "Goods receipts and returns", None),
    "supplier-invoices": (extract.MAP["supplier_invoice"][0], "MIR4 / MIRO", "RBKP", "Supplier invoice, header", None),
    "supplier-invoice-items": (extract.MAP["supplier_invoice_item"][0], "MIR4", "RSEG", "Supplier invoice, items", None),
    "suppliers": (extract.MAP["supplier"][0], "BP / FK03", "LFA1", "Supplier with VAT ID and block flags", None),
    "business-partners": (extract.MAP["business_partner"][0], "BP", "BUT000", "Business partner behind the supplier", None),
    "supplier-banks": (extract.MAP["supplier_bank"][0], "BP", "BUT0BK", "Bank accounts of the business partner", None),
    "journal-items": (f"{JOURNAL}/A_JournalEntryItemBasic", "FB03 / FAGLL03H", "ACDOCA", "Items of the Universal Journal",
                      ["CompanyCode", "Ledger", "LedgerFiscalYear", "FiscalPeriod", "GLAccount", "GLAccountName",
                       "AmountInCompanyCodeCurrency", "CompanyCodeCurrency"]),
    "gl-accounts": (f"{JOURNAL}/A_GLAccountInChartOfAccounts", "FS00", "SKA1", "G/L accounts of the chart of accounts",
                    ["ChartOfAccounts", "GLAccount", "GLAccountGroup", "GLAccountType", "IsBalanceSheetAccount"]),
    "cost-centers": (f"{JOURNAL}/A_CostCenter", "KS03", "CSKS", "Cost centers",
                     ["ControllingArea", "CostCenter", "CompanyCode", "ValidityStartDate", "ValidityEndDate"]),
}


def catalog():
    return [{"name": n, "entity": e, "transaction": t, "table": s, "description": d, "simulator": f is None}
            for n, (e, t, s, d, f) in CATALOG.items()]


def live(name, source, top):
    """Reads a few rows straight from SAP. Nothing is stored."""
    if name not in CATALOG:
        raise AppError("Unknown SAP entity.", 404)
    entity, _, _, _, fields = CATALOG[name]
    fields = fields or next(list(c.values()) for e, _, c in extract.MAP.values() if e == entity)
    try:
        client = SapClient("sandbox", SANDBOX_URL) if source == "sandbox" else SapClient()
        return {"entity": entity, "address": client.base_url, "fields": fields, "rows": client.read(entity, fields, max_rows=top)}
    except (SapError, OSError) as error:
        raise AppError(str(error), 502) from error


def orders():
    return rows("SELECT p.purchase_order, p.purchase_order_date, p.company_code, p.document_currency, s.supplier, s.supplier_name, "
                "sum(i.order_quantity * i.net_price_amount / i.net_price_quantity) AS net_value, "
                "bool_and(v.received_quantity >= v.order_quantity) AS fully_received, "
                "bool_and(v.invoiced_quantity >= v.order_quantity) AS fully_invoiced "
                "FROM sap.purchase_order p LEFT JOIN sap.supplier s USING (supplier) "
                "LEFT JOIN sap.purchase_order_item i USING (purchase_order) "
                "LEFT JOIN ap.v_po_item_status v USING (purchase_order, purchase_order_item) "
                "GROUP BY p.purchase_order, s.supplier ORDER BY 1")


def order_flow(purchase_order):
    """The purchase-to-pay flow of one order, like the purchase order history in ME23N."""
    head = row("SELECT p.*, s.supplier_name, s.vat_registration, s.posting_is_blocked, s.payment_is_blocked "
               "FROM sap.purchase_order p LEFT JOIN sap.supplier s USING (supplier) WHERE purchase_order = %s", (purchase_order,))
    if not head:
        raise AppError(f"Purchase order {purchase_order} is not in the SAP data.", 404)
    key = (purchase_order,)
    return {
        "order": head,
        "items": rows("SELECT * FROM ap.v_po_item_status WHERE purchase_order = %s ORDER BY purchase_order_item", key),
        "goods_movements": rows("SELECT * FROM sap.goods_movement WHERE purchase_order = %s ORDER BY material_document", key),
        "sap_invoices": rows("SELECT h.supplier_invoice, h.fiscal_year, h.supplier_reference, h.document_date, h.is_reversed, "
                             "x.purchase_order_item, x.quantity, x.item_amount, a.invoice_id FROM sap.supplier_invoice_item x "
                             "JOIN sap.supplier_invoice h USING (supplier_invoice, fiscal_year) "
                             "LEFT JOIN ap.sap_posting a USING (supplier_invoice, fiscal_year) "
                             "WHERE x.purchase_order = %s ORDER BY 1, x.purchase_order_item", key),
        "app_invoices": rows("SELECT v.invoice_id, v.invoice_number, v.gross_amount, v.currency, v.decision "
                             "FROM ap.v_invoice_decision v WHERE v.purchase_order = %s ORDER BY 1", key),
    }


def payables():
    """Invoices posted in SAP with their due date. The POC does not read payments, so it cannot say what is already paid."""
    return rows("SELECT h.supplier_invoice, h.fiscal_year, h.invoicing_party, s.supplier_name, h.supplier_reference, h.document_date, "
                "h.gross_amount, h.document_currency, h.document_date + t.days AS due_date, h.document_date + t.days - current_date AS days_left, "
                "s.payment_is_blocked, a.invoice_id FROM sap.supplier_invoice h LEFT JOIN sap.supplier s ON s.supplier = h.invoicing_party "
                "LEFT JOIN ap.sap_posting a USING (supplier_invoice, fiscal_year) "
                "CROSS JOIN LATERAL (SELECT COALESCE((SELECT substring(p.payment_terms FROM '^Z(\\d{3})$')::int FROM sap.purchase_order p "
                "JOIN sap.supplier_invoice_item x USING (purchase_order) WHERE x.supplier_invoice = h.supplier_invoice "
                "AND x.fiscal_year = h.fiscal_year LIMIT 1), 30) AS days) t WHERE NOT h.is_reversed ORDER BY due_date")


def refresh():
    if extract.main():
        raise AppError("The SAP extract failed: " + row("SELECT error_message FROM sap.extract_run ORDER BY run_id DESC LIMIT 1")["error_message"], 502)
    return runs()[0]


def runs():
    return rows("SELECT * FROM sap.extract_run ORDER BY run_id DESC LIMIT 10")
