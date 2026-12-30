"""Builds all made-up test data: SAP records, invoice PDFs, policy PDFs and expected results.

Run from the repository root:  python tools/build_test_data.py
All companies, VAT IDs and bank accounts are invented. The IBANs use the bank code 00000000.
"""
import csv
import io
import json
import random
from datetime import datetime, timezone
from pathlib import Path

import pymupdf
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

DATA = Path(__file__).resolve().parents[1] / "test_data"
BUYER = ["Musterwerk Maschinenbau GmbH", "Industriestrasse 12", "60311 Frankfurt am Main", "VAT ID DE999000001"]


def iban(country, bban):
    digits = "".join(str(int(c, 36)) for c in bban + country + "00")
    return f"{country}{98 - int(digits) % 97:02d}{bban}"


SUPPLIERS = {
    "0000100001": dict(name="Rheinland Elektronik GmbH", street="Domweg 4", city="50667 Köln", country="DE",
                       vat="DE910000001", iban=iban("DE", "000000000000100001")),
    "0000100002": dict(name="Hansa Bürobedarf GmbH", street="Hafenallee 21", city="20095 Hamburg", country="DE",
                       vat="DE910000002", iban=iban("DE", "000000000000100002")),
    "0000100003": dict(name="Noordzee Verpakking B.V.", street="Havenkade 8", city="3011 AA Rotterdam", country="NL",
                       vat="NL910000003B01", iban=iban("NL", "XXXX0000100003")),
    "0000100004": dict(name="Alpen Werkzeug GmbH", street="Bergstrasse 3", city="80331 München", country="DE",
                       vat="DE910000004", iban=iban("DE", "000000000000100004"), blocked=True),
}
# order: (supplier, date, [(item, text, quantity, unit, price, tax code)])
ORDERS = {
    "4500001001": ("0000100001", "2026-10-05", [("00010", "Power supply 24V 10A", 10, "ST", 89.50, "V1"),
                                                ("00020", "Inductive sensor M12", 25, "ST", 34.20, "V1")]),
    "4500001002": ("0000100002", "2026-10-07", [("00010", "Copy paper A4, box", 200, "KAR", 21.90, "V1")]),
    "4500001003": ("0000100003", "2026-10-08", [("00010", "Folding carton 400x300", 1000, "ST", 1.85, "V0")]),
    "4500001004": ("0000100001", "2026-10-12", [("00010", "Control cabinet 800x600", 4, "ST", 1250.00, "V1")]),
    "4500001005": ("0000100004", "2026-10-13", [("00010", "Torque wrench 40-200 Nm", 10, "ST", 75.00, "V1")]),
    "4500001006": ("0000100002", "2026-10-14", [("00010", "Office chair, black", 12, "ST", 219.00, "V1")]),
    "4500001007": ("0000100001", "2026-10-15", [("00010", "Cable LiYY 4x0.75, 50 m", 100, "ROL", 12.40, "V1")]),
}
# material document: (movement type, order, item, quantity)
MOVEMENTS = [
    ("5000002001", "101", "4500001001", "00010", 10), ("5000002001", "101", "4500001001", "00020", 25),
    ("5000002002", "101", "4500001002", "00010", 120),
    ("5000002003", "101", "4500001003", "00010", 1000),
    ("5000002004", "101", "4500001005", "00010", 10),
    ("5000002005", "101", "4500001006", "00010", 12),
    ("5000002006", "122", "4500001006", "00010", 2),   # two chairs went back to the supplier
    ("5000002007", "101", "4500001007", "00010", 100),
]
# posted invoices: (document, supplier, supplier's number, date, gross, reversed, order, item, quantity, amount)
POSTED = [
    ("5105700001", "0000100001", "RE-2026-2090", "2026-10-28", 885.36, False, "4500001007", "00010", 60, 744.00),
    ("5105700002", "0000100001", "RE-2026-2085", "2026-10-26", 885.36, True, "4500001007", "00010", 60, 744.00),
]


def case(no, name, order, lines, decision, findings, number, note, **changes):
    supplier = SUPPLIERS[changes.pop("supplier", ORDERS[order][0] if order in ORDERS else "0000100001")]
    return dict(file=f"INV_{no:02d}_{name}.pdf", order=order, lines=lines, decision=decision, findings=findings,
                number=number, note=note, supplier=supplier, **changes)


L1 = ("00010", "Power supply 24V 10A", 10, 89.50)
L2 = ("00020", "Inductive sensor M12", 25, 34.20)
CASES = [
    case(1, "full_match", "4500001001", [L1, L2], "READY_TO_POST", [], "RE-2026-2101", "Everything agrees"),
    case(2, "partial_delivery", "4500001002", [("00010", "Copy paper A4, box", 120, 21.90)], "READY_TO_POST", [],
         "HB-88120", "Invoice for the 120 boxes received so far"),
    case(3, "dutch_supplier", "4500001003", [("00010", "Folding carton 400x300", 1000, 1.85)], "READY_TO_POST", [],
         "2026-0457", "Supplier in another EU country, no VAT charged", tax_rate=0),
    case(4, "price_above_order", "4500001001", [("00010", "Power supply 24V 10A", 10, 93.98), L2], "NEEDS_REVIEW",
         ["PRICE_ABOVE_PO"], "RE-2026-2102", "Price is 5% above the order"),
    case(5, "price_in_tolerance", "4500001001", [("00010", "Power supply 24V 10A", 10, 90.40), L2], "READY_TO_POST",
         [], "RE-2026-2103", "Price is 1% above the order, 2% is allowed"),
    case(6, "more_than_received", "4500001002", [("00010", "Copy paper A4, box", 200, 21.90)], "NEEDS_REVIEW",
         ["QUANTITY_ABOVE_RECEIPT"], "HB-88121", "200 invoiced, 120 received"),
    case(7, "no_goods_receipt", "4500001004", [("00010", "Control cabinet 800x600", 4, 1250.00)], "NEEDS_REVIEW",
         ["NO_GOODS_RECEIPT"], "RE-2026-2104", "Goods have not arrived"),
    case(8, "duplicate_number", "4500001007", [("00010", "Cable LiYY 4x0.75, 50 m", 40, 12.40)], "BLOCKED",
         ["DUPLICATE_INVOICE"], "RE-2026-2090", "Same number is already posted in SAP"),
    case(9, "changed_bank_account", "4500001001", [L1, L2], "BLOCKED", ["BANK_ACCOUNT_CHANGED"], "RE-2026-2105",
         "Possible fraud: IBAN is not in the supplier master", iban=iban("DE", "000000000099999999")),
    case(10, "blocked_supplier", "4500001005", [("00010", "Torque wrench 40-200 Nm", 10, 75.00)], "BLOCKED",
         ["SUPPLIER_BLOCKED"], "AW-1190", "Supplier is blocked in SAP"),
    case(11, "wrong_total", "4500001001", [L1, L2], "NEEDS_REVIEW", ["TOTAL_WRONG"], "RE-2026-2106",
         "Printed total is 100 EUR too high", gross_error=100),
    case(12, "unknown_order", "4500009999", [L1], "NEEDS_REVIEW", ["PO_NOT_FOUND"], "RE-2026-2107",
         "Order number does not exist"),
    case(13, "missing_order", None, [L1], "NEEDS_REVIEW", ["PO_MISSING"], "RE-2026-2108",
         "No order number printed"),
    case(14, "scanned_after_return", "4500001006", [("00010", "Office chair, black", 10, 219.00)], "READY_TO_POST",
         [], "HB-88122", "Scan without text. 12 chairs received, 2 returned, 10 invoiced", scanned=True),
    case(15, "already_invoiced", "4500001007", [("00010", "Cable LiYY 4x0.75, 50 m", 100, 12.40)], "NEEDS_REVIEW",
         ["QUANTITY_ABOVE_RECEIPT"], "RE-2026-2109", "60 of 100 were invoiced before"),
]

POLICIES = {
    "POL-01_Invoice_approval.pdf": ("Invoice Approval Policy", [
        ("1 Purpose", "This policy says how supplier invoices are checked and who may approve them. It applies to company code DE01."),
        ("2 Three-way match", "Every invoice for goods is compared with the purchase order and the goods receipt. An invoice may only be posted when all three agree. Services without a goods receipt need a signed confirmation of performance."),
        ("3 Price differences", "A unit price up to 2 percent above the purchase order price is accepted without a review. A larger difference goes to the buyer, who either corrects the purchase order or asks the supplier for a credit note."),
        ("4 Approval limits", "An accounts payable clerk may approve invoices up to 1,000 EUR gross. A department manager may approve invoices up to 10,000 EUR gross. The finance director approves all higher amounts."),
        ("5 Four-eyes principle", "The person who enters or corrects an invoice must not approve the same invoice."),
        ("6 Duplicate invoices", "When an invoice number was already received from the same supplier, the invoice is blocked. The clerk asks the supplier in writing whether it is a copy or a new invoice."),
    ]),
    "POL-02_Supplier_bank_changes.pdf": ("Supplier Master Data and Bank Change Policy", [
        ("1 Purpose", "Changed bank details are a common way to commit payment fraud. This policy protects the company against it."),
        ("2 New bank details", "Bank details printed on an invoice or sent by email are never enough to change the supplier master. The master data team calls the supplier on the telephone number that is already stored in SAP, not on a number from the invoice or email."),
        ("3 Two people", "One person enters the new bank details and a second person confirms them. Payments to the new account start no earlier than five working days after the confirmation."),
        ("4 Blocked suppliers", "A supplier is blocked when tax documents are missing, when there is a legal dispute or when fraud is suspected. Only the head of accounting may remove a block."),
        ("5 Suspected fraud", "Suspected fraud is reported to the finance director and the information security team on the same day. Nobody contacts the sender of the suspicious invoice."),
    ]),
    "POL-03_Goods_receipt_and_payment.pdf": ("Goods Receipt and Payment Policy", [
        ("1 Goods receipt", "The warehouse posts the goods receipt in SAP on the day the goods arrive. Damaged goods are returned and the return is posted against the same purchase order."),
        ("2 Partial deliveries", "Partial deliveries are allowed. The supplier may only invoice the quantity that was delivered."),
        ("3 Missing goods receipt", "When an invoice arrives before the goods, it waits for up to ten working days. After that the clerk asks the buyer for a decision."),
        ("4 Payment terms", "The standard payment term is 30 days net from the invoice date. A discount of 2 percent is taken when payment is possible within 10 days and the supplier offers it."),
        ("5 Payment run", "Payments leave the company every Tuesday and Thursday. Urgent payments outside the payment run need the approval of the finance director."),
    ]),
}
QUESTIONS = [
    ("Who may approve an invoice of 4,500 EUR?", "A department manager (limit 10,000 EUR)", "POL-01", "4 Approval limits"),
    ("How much may the price be above the purchase order?", "Up to 2 percent without a review", "POL-01", "3 Price differences"),
    ("The IBAN on an invoice is new. What must I do?", "Master data team calls the supplier on the number stored in SAP; a second person confirms", "POL-02", "2 New bank details"),
    ("Who can unblock a supplier?", "Only the head of accounting", "POL-02", "4 Blocked suppliers"),
    ("The goods have not arrived. How long does the invoice wait?", "Up to ten working days, then the buyer decides", "POL-03", "3 Missing goods receipt"),
    ("On which days are suppliers paid?", "Tuesday and Thursday", "POL-03", "5 Payment run"),
    ("May I approve an invoice that I corrected myself?", "No, four-eyes principle", "POL-01", "5 Four-eyes principle"),
    ("How many vacation days do employees have?", "The assistant must say that the policies do not answer this", "none", "none"),
]


def odata_date(text):
    return f"/Date({int(datetime.fromisoformat(text).replace(tzinfo=timezone.utc).timestamp() * 1000)})/"


def build_sap():
    """The JSON has the field names and value formats of SAP OData V2: numbers and dates are strings."""
    out = {
        "API_BUSINESS_PARTNER/A_BusinessPartner": [dict(BusinessPartner=k, Supplier=k) for k in SUPPLIERS],
        "API_BUSINESS_PARTNER/A_Supplier": [
            dict(Supplier=k, SupplierName=s["name"], VATRegistration=s["vat"], PostingIsBlocked=s.get("blocked", False),
                 PaymentIsBlockedForSupplier=s.get("blocked", False)) for k, s in SUPPLIERS.items()],
        "API_BUSINESS_PARTNER/A_BusinessPartnerBank": [
            dict(BusinessPartner=k, BankIdentification="0001", IBAN=s["iban"], BankCountryKey=s["country"])
            for k, s in SUPPLIERS.items()],
        "API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrder": [
            dict(PurchaseOrder=k, CompanyCode="DE01", Supplier=o[0], DocumentCurrency="EUR",
                 PurchaseOrderDate=odata_date(o[1]), PaymentTerms="Z030") for k, o in ORDERS.items()],
        "API_PURCHASEORDER_PROCESS_SRV/A_PurchaseOrderItem": [
            dict(PurchaseOrder=k, PurchaseOrderItem=i[0], PurchaseOrderItemText=i[1], Plant="DE10", OrderQuantity=str(i[2]),
                 PurchaseOrderQuantityUnit=i[3], NetPriceAmount=f"{i[4]:.2f}", NetPriceQuantity="1", TaxCode=i[5],
                 GoodsReceiptIsExpected=True) for k, o in ORDERS.items() for i in o[2]],
        "API_MATERIAL_DOCUMENT_SRV/A_MaterialDocumentItem": [
            dict(MaterialDocument=m[0], MaterialDocumentYear="2026", MaterialDocumentItem=str(1 + sum(x[0] == m[0] for x in MOVEMENTS[:n])),
                 GoodsMovementType=m[1], PurchaseOrder=m[2], PurchaseOrderItem=m[3], QuantityInEntryUnit=str(m[4]),
                 EntryUnit=next(i[3] for i in ORDERS[m[2]][2] if i[0] == m[3])) for n, m in enumerate(MOVEMENTS)],
        "API_SUPPLIERINVOICE_PROCESS_SRV/A_SupplierInvoice": [
            dict(SupplierInvoice=p[0], FiscalYear="2026", CompanyCode="DE01", InvoicingParty=p[1],
                 SupplierInvoiceIDByInvcgParty=p[2], DocumentDate=odata_date(p[3]), DocumentCurrency="EUR",
                 InvoiceGrossAmount=f"{p[4]:.2f}", IsReversed=p[5]) for p in POSTED],
        "API_SUPPLIERINVOICE_PROCESS_SRV/A_SuplrInvcItemPurOrdRef": [
            dict(SupplierInvoice=p[0], FiscalYear="2026", SupplierInvoiceItem="1", PurchaseOrder=p[6], PurchaseOrderItem=p[7],
                 QuantityInPurchaseOrderUnit=str(p[8]), PurchaseOrderQuantityUnit="ROL", SupplierInvoiceItemAmount=f"{p[9]:.2f}")
            for p in POSTED],
    }
    (DATA / "sap/sap_odata.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")


def money(value):
    return f"{value:,.2f}"


def write_pdf(path, story):
    # invariant=1 keeps the file identical on every run
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                      bottomMargin=18 * mm, title=path.stem, invariant=1).build(story)


def build_invoices():
    base = getSampleStyleSheet()["Normal"]
    small = ParagraphStyle("small", parent=base, fontSize=8.5, leading=11)
    title = ParagraphStyle("title", parent=base, fontSize=18, leading=24, fontName="Helvetica-Bold")
    expected = []
    for n, c in enumerate(CASES):
        s, rate = c["supplier"], c.get("tax_rate", 19)
        date = f"2026-11-{3 + n:02d}"
        rows = [(i, text, q, p, round(q * p, 2)) for i, text, q, p in c["lines"]]
        net = round(sum(r[4] for r in rows), 2)
        tax = round(net * rate / 100, 2)
        gross = round(net + tax + c.get("gross_error", 0), 2)
        account = c.get("iban", s["iban"])
        head = [["Invoice number", c["number"]], ["Invoice date", datetime.fromisoformat(date).strftime("%d.%m.%Y")]]
        if c["order"]:
            head.append(["Your purchase order", c["order"]])
        items = Table([["PO item", "Description", "Quantity", "Unit price", "Amount EUR"]]
                      + [[r[0], r[1], str(r[2]), money(r[3]), money(r[4])] for r in rows],
                      colWidths=[20 * mm, 72 * mm, 22 * mm, 26 * mm, 30 * mm])
        items.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8EDF2")),
                                   ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                                   ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        totals = Table([["Net amount", money(net)], [f"VAT {rate}%", money(tax)], ["Total amount EUR", money(gross)]],
                       colWidths=[40 * mm, 30 * mm], hAlign="RIGHT")
        totals.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, 2), (-1, 2), "Helvetica-Bold"),
                                    ("LINEABOVE", (0, 2), (-1, 2), 0.8, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 9)]))
        story = [Paragraph(f"<b>{s['name']}</b><br/>{s['street']}, {s['city']}<br/>VAT ID {s['vat']}", small), Spacer(1, 10 * mm),
                 Paragraph("<br/>".join(BUYER), base), Spacer(1, 10 * mm), Paragraph("INVOICE", title),
                 Table(head, colWidths=[42 * mm, 60 * mm], hAlign="LEFT"), Spacer(1, 6 * mm), items, Spacer(1, 4 * mm), totals,
                 Spacer(1, 8 * mm)]
        if rate == 0:
            story.append(Paragraph("VAT-exempt intra-community supply. The buyer accounts for the VAT.", small))
        story += [Paragraph("Payment within 30 days net.", small), Paragraph(f"Bank: Testbank, IBAN {account}", small),
                  Spacer(1, 12 * mm), Paragraph("Made-up document for software tests. Not a real invoice.", small)]
        path = DATA / "invoices" / c["file"]
        write_pdf(path, story)
        if c.get("scanned"):
            scan(path)
        expected.append(dict(file=c["file"], note=c["note"], decision=c["decision"], findings=c["findings"], fields=dict(
            invoice_number=c["number"], invoice_date=date, supplier_name=s["name"], supplier_vat_id=s["vat"],
            supplier_iban=account, purchase_order=c["order"], currency="EUR", net_amount=net, tax_amount=tax, gross_amount=gross),
            lines=[dict(purchase_order_item=r[0], description=r[1], quantity=r[2], unit_price=r[3], line_amount=r[4]) for r in rows]))
    (DATA / "expected/invoices.json").write_text(json.dumps(expected, indent=1, ensure_ascii=False) + "\n")
    with open(DATA / "expected/decisions.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["file", "expected_decision", "expected_findings", "why"])
        w.writerows([e["file"], e["decision"], ", ".join(e["findings"]), e["note"]] for e in expected)


def scan(path):
    """Replaces the PDF with a slightly turned, noisy picture, so only OCR can read it."""
    random.seed(1)
    pix = pymupdf.open(path)[0].get_pixmap(dpi=150)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).convert("L")
    img = img.rotate(0.8, fillcolor=250, resample=Image.BICUBIC)
    px = img.load()
    for _ in range(9000):
        px[random.randrange(img.width), random.randrange(img.height)] = random.randrange(120, 220)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.save(path, no_new_id=True)


def build_policies():
    styles = getSampleStyleSheet()
    for file, (title, sections) in POLICIES.items():
        story = [Paragraph(title, styles["Title"]), Paragraph("Musterwerk Maschinenbau GmbH. Made-up policy for software tests.", styles["Italic"]), Spacer(1, 6 * mm)]
        for heading, text in sections:
            story += [Paragraph(heading, styles["Heading2"]), Paragraph(text, styles["BodyText"])]
        write_pdf(DATA / "policies" / file, story)
    with open(DATA / "expected/policy_questions.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["question", "expected_answer", "source_policy", "source_section"])
        w.writerows(QUESTIONS)


if __name__ == "__main__":
    for folder in ("sap", "invoices", "policies", "expected"):
        (DATA / folder).mkdir(parents=True, exist_ok=True)
    build_sap()
    build_invoices()
    build_policies()
    print(f"{len(CASES)} invoices, {len(POLICIES)} policies, {len(QUESTIONS)} questions")
