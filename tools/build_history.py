"""Makes made-up SAP history for Databricks, so that there is enough data for trends: python3 tools/build_history.py

1,500 orders from July 2025 to December 2026 for 40 suppliers, in the same shape as test_data/sap/sap_odata.json.
Only sap_connector/lake.py reads the file. PostgreSQL, the rules and the test invoices never see it.
"""
import gzip
import json
import random
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "test_data/lake/sap_history.json.gz"
FIRST, LAST, ORDERS = date(2025, 7, 1), date(2026, 12, 20), 1500
PO, GR, IV = "API_PURCHASEORDER_2", "API_MATERIAL_DOCUMENT_SRV", "API_SUPPLIERINVOICE_PROCESS_SRV"
TOWNS = ("Aachen", "Bremen", "Chemnitz", "Dresden", "Erfurt", "Fulda", "Goslar", "Hanau", "Ingolstadt", "Jena", "Kassel", "Lindau")
TRADES = ("Metallbau", "Elektrotechnik", "Verpackung")
GOODS = (("Power supply 24V", 89.5, 1), ("Cable tie box", 12.4, 1), ("Steel screw M8", 7.9, 100), ("Copy paper A4", 4.2, 1), ("Safety gloves", 3.6, 1),
         ("Hydraulic hose", 46, 1), ("LED panel", 58.3, 1), ("Shipping carton", 88, 100), ("Torque wrench", 142, 1), ("Sensor module", 219, 1))
# How often a supplier invoices more than the order price. All others: 2 percent of the items.
TOO_EXPENSIVE = {"0000100001": 0.12, "0000100003": 0.25, "0000200007": 0.18}


def money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), ROUND_HALF_UP)


def sap_v2(day):
    return f"/Date({int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()) * 1000})/"


def build(known_suppliers):
    rnd = random.Random(2027)
    new = [{"Supplier": f"00002000{i:02d}", "SupplierName": f"{TRADES[i % 3]} {TOWNS[i // 3]} GmbH", "VATRegistration": f"DE9200000{i:02d}",
            "PostingIsBlocked": False, "PaymentIsBlockedForSupplier": False} for i in range(40 - len(known_suppliers))]
    suppliers = [s["Supplier"] for s in known_suppliers + new]
    weights = [6 if s < "0000200000" else rnd.randint(1, 4) for s in suppliers]
    orders, items, movements, invoices, invoice_items = [], [], [], [], []
    days = sorted(FIRST + timedelta(rnd.randrange((LAST - FIRST).days + 1)) for _ in range(ORDERS))
    for n, day in enumerate(days):
        supplier, order = rnd.choices(suppliers, weights)[0], f"46{n + 1:08d}"
        orders.append({"PurchaseOrder": order, "CompanyCode": "DE01", "Supplier": supplier, "DocumentCurrency": "EUR",
                       "PurchaseOrderDate": day.isoformat(), "PaymentTerms": "Z030"})
        age, lines = (LAST - day).days, []
        for position in range(1, rnd.choice((1, 1, 2, 2, 3)) + 1):
            text, base, per = rnd.choice(GOODS)
            quantity, price = rnd.randint(1, 40) * (100 if per == 100 else 1), money(base * rnd.uniform(0.9, 1.15))
            key = {"PurchaseOrder": order, "PurchaseOrderItem": f"{position * 10:05d}"}
            items.append(key | {"PurchaseOrderItemText": text, "Plant": "DE10", "OrderQuantity": quantity, "PurchaseOrderQuantityUnit": "ST",
                                "NetPriceAmount": price, "NetPriceQuantity": per, "TaxCode": "V1", "GoodsReceiptIsExpected": True})
            share = rnd.choices((1, 0.5, 0), (90, 6, 4) if age > 40 else (45, 20, 35))[0]
            received = int(quantity * share)
            if received:
                movement = {"MaterialDocument": f"49{len(movements) + 1:08d}", "MaterialDocumentYear": str(day.year), "MaterialDocumentItem": "1",
                            "GoodsMovementType": "101"} | key | {"QuantityInEntryUnit": str(received), "EntryUnit": "ST"}
                movements.append(movement)
                if received > 5 and rnd.random() < 0.02:                         # a part goes back to the supplier
                    movements.append(movement | {"MaterialDocument": f"49{len(movements) + 1:08d}", "GoodsMovementType": "122", "QuantityInEntryUnit": "2"})
                    received -= 2
                factor = Decimal(str(round(1 + rnd.uniform(0.03, 0.09), 4))) if rnd.random() < TOO_EXPENSIVE.get(supplier, 0.02) else 1
                lines.append(key | {"QuantityInPurchaseOrderUnit": str(received), "PurchaseOrderQuantityUnit": "ST",
                                    "SupplierInvoiceItemAmount": str(money(received * price / per * factor))})
        if lines and (age > 40 or rnd.random() < 0.5):
            document_day = min(day + timedelta(rnd.randint(7, 30)), LAST)
            head = {"SupplierInvoice": f"51{len(invoices) + 1:08d}", "FiscalYear": str(document_day.year)}
            net = sum(Decimal(x["SupplierInvoiceItemAmount"]) for x in lines)
            invoices.append(head | {"CompanyCode": "DE01", "InvoicingParty": supplier, "SupplierInvoiceIDByInvcgParty": f"H-{document_day.year}-{n + 1:05d}",
                                    "DocumentDate": sap_v2(document_day), "DocumentCurrency": "EUR", "InvoiceGrossAmount": str(money(net * Decimal("1.19"))),
                                    "IsReversed": rnd.random() < 0.01})
            invoice_items += [head | {"SupplierInvoiceItem": str(i)} | x for i, x in enumerate(lines, 1)]
    return {"API_BUSINESS_PARTNER/A_Supplier": new, f"{PO}/PurchaseOrder": orders, f"{PO}/PurchaseOrderItem": items,
            f"{GR}/A_MaterialDocumentItem": movements, f"{IV}/A_SupplierInvoice": invoices, f"{IV}/A_SuplrInvcItemPurOrdRef": invoice_items}


if __name__ == "__main__":
    data = build(json.loads((ROOT / "test_data/sap/sap_odata.json").read_text())["API_BUSINESS_PARTNER/A_Supplier"])
    TARGET.parent.mkdir(exist_ok=True)
    TARGET.write_bytes(gzip.compress(json.dumps(data, default=str).encode(), mtime=0))       # mtime=0: the same data gives the same file
    print({k.split("/")[1]: len(v) for k, v in data.items()}, f"{TARGET.stat().st_size // 1024} KB")
