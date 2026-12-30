"""Reads an invoice PDF into fields with a confidence.

In Azure: Content Understanding with the analyzer in analyzer.json. It also reads scans.
Locally:  a small text reader for the layout of the test invoices. It cannot read scans.
"""
import io
import json
import re
import time
from datetime import datetime
from pathlib import Path

import requests
from pypdf import PdfReader

from . import ai, config

API = "api-version=2025-11-01"
HEADER = ("invoice_number", "invoice_date", "supplier_name", "supplier_vat_id", "supplier_iban", "purchase_order",
          "currency", "net_amount", "tax_amount", "gross_amount")
LINE = ("purchase_order_item", "description", "quantity", "unit_price", "line_amount")


def check_pdf(data):
    if not data.startswith(b"%PDF-"):
        raise config.AppError("Only PDF files are accepted.", 415)
    if len(data) > config.MAX_FILE_BYTES:
        raise config.AppError("The file is larger than 10 MB.", 413)
    try:
        pages = len(PdfReader(io.BytesIO(data)).pages)
    except Exception as error:
        raise config.AppError("The PDF is damaged or protected with a password.") from error
    if not 1 <= pages <= config.MAX_PAGES:
        raise config.AppError(f"The PDF has {pages} pages. Allowed are 1 to {config.MAX_PAGES}.")


def read_invoice(data):
    """Returns {"fields", "lines", "confidence": {name: (value, page)}, "analyzer", "raw"}."""
    return tidy(read_with_azure(data) if config.FOUNDRY_ENDPOINT else read_locally(data))


def tidy(result):
    """SAP numbers have leading zeros and no spaces, so small reading differences must not break the match."""
    fields = result["fields"]
    for name in ("supplier_vat_id", "supplier_iban", "purchase_order"):
        fields[name] = re.sub(r"[\s-]", "", str(fields.get(name) or "")).upper() or None
    fields["currency"] = {"€": "EUR"}.get(fields.get("currency"), (fields.get("currency") or "").upper()) or None
    if len(fields["purchase_order"] or "") > 10 or len(fields["currency"] or "") > 5:
        raise config.AppError("The order number or currency on the invoice has an unexpected format.", 422)
    for line in result["lines"]:
        item = re.sub(r"\D", "", str(line.get("purchase_order_item") or ""))
        line["purchase_order_item"] = item.zfill(5)[-5:] if item else None
    return result


# ---- Azure Content Understanding -------------------------------------------------------------------------------------

def call(method, path, **options):
    headers = {"Authorization": f"Bearer {ai.token()}"} | options.pop("headers", {})
    url = path if path.startswith("https://") else f"{config.FOUNDRY_ENDPOINT}/contentunderstanding/{path}"
    answer = requests.request(method, url, headers=headers, timeout=120, **options)
    if not answer.ok:
        raise RuntimeError(f"Content Understanding answered {answer.status_code}: {answer.text[:500]}")
    return answer


def create_analyzer():
    """Tells the service which model deployments to use and creates the analyzer. Safe to repeat."""
    models = {config.CHAT_MODEL: config.CHAT_MODEL, config.EMBEDDING_MODEL: config.EMBEDDING_MODEL}
    # prebuilt-document, the base of our analyzer, asks for models by these aliases
    models |= {"prebuilt-analyzer-completion": config.CHAT_MODEL, "prebuilt-analyzer-completion-mini": config.CHAT_MODEL,
               "prebuilt-analyzer-embedding": config.EMBEDDING_MODEL}
    call("PATCH", f"defaults?{API}", data=json.dumps({"modelDeployments": models}),
         headers={"Content-Type": "application/merge-patch+json"})
    body = json.loads(Path(__file__).with_name("analyzer.json").read_text()) | {"models": {"completion": config.CHAT_MODEL, "embedding": config.EMBEDDING_MODEL}}
    call("PUT", f"analyzers/{config.ANALYZER_ID}?{API}&allowReplace=true", json=body)
    for _ in range(60):
        status = call("GET", f"analyzers/{config.ANALYZER_ID}?{API}").json().get("status")
        if status == "ready":
            return
        if status == "failed":
            raise RuntimeError("Content Understanding could not create the analyzer")
        time.sleep(2)
    raise RuntimeError("The analyzer was not ready after 2 minutes")


def read_with_azure(data):
    started = call("POST", f"analyzers/{config.ANALYZER_ID}:analyzeBinary?{API}", data=data,
                   headers={"Content-Type": "application/pdf"})
    for _ in range(120):
        time.sleep(2)
        answer = call("GET", started.headers["Operation-Location"]).json()
        if answer["status"] == "Succeeded":
            return map_result(answer["result"])
        if answer["status"] not in ("Running", "NotStarted"):
            raise RuntimeError(f"Reading the PDF ended with {answer['status']}: {json.dumps(answer.get('error'))}")
    raise RuntimeError("Reading the PDF took longer than 4 minutes")


def map_result(result):
    """Turns {"type": "number", "valueNumber": 5, "confidence": 0.9, "source": "D(1,...)"} into plain values."""
    found = result["contents"][0].get("fields", {})
    confidence = {}

    def value(name, field):
        content = next((v for k, v in (field or {}).items() if k.startswith("value")), None)
        if content is not None and field.get("confidence") is not None:
            page = re.match(r"D\((\d+)", field.get("source") or "")
            confidence[name] = (field["confidence"], int(page[1]) if page else None)
        return content

    fields = {name: value(name, found.get(name)) for name in HEADER}
    lines = [{name: value(f"line {n} {name}", item.get("valueObject", {}).get(name)) for name in LINE}
             for n, item in enumerate((found.get("lines") or {}).get("valueArray", []), 1)]
    return {"fields": fields, "lines": lines, "confidence": confidence, "analyzer": result["analyzerId"], "raw": result}


# ---- Local reader for the test invoices ------------------------------------------------------------------------------

def read_locally(data):
    text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)

    def find(pattern):
        match = re.search(pattern, text)
        return match[1].strip() if match else None

    def number(text_value):
        return float(text_value.replace(",", "")) if text_value else None

    day = find(r"Invoice\s+date\s+(\d\d\.\d\d\.\d{4})")
    fields = {
        "invoice_number": find(r"Invoice\s+number\s+(\S+)"),
        "invoice_date": datetime.strptime(day, "%d.%m.%Y").date().isoformat() if day else None,
        "supplier_name": text.split("\n")[0].strip() or None,
        "supplier_vat_id": find(r"VAT\s+ID\s+(\S+)"),                        # the supplier is printed first
        "supplier_iban": find(r"IBAN\s+([A-Z]{2}[\dA-Z ]+)"),
        "purchase_order": find(r"purchase\s+order\s+(\d{10})"),
        "currency": find(r"Total\s+amount\s+([A-Z]{3})"),
        "net_amount": number(find(r"Net\s+amount\s+([\d,.]+)")),
        "tax_amount": number(find(r"VAT\s+\d+%\s+([\d,.]+)")),
        "gross_amount": number(find(r"Total\s+amount\s+[A-Z]{3}\s+([\d,.]+)")),
    }
    table = text[text.find("PO item"):] if "PO item" in text else ""
    lines = [dict(zip(LINE, (m[1], m[2], number(m[3]), number(m[4]), number(m[5]))))
             for m in re.finditer(r"\b(\d{5})\s+(.+?)\s+([\d,.]+)\s+([\d,]+\.\d\d)\s+([\d,]+\.\d\d)\n", table)]
    confidence = {name: (1.0, 1) for name, v in fields.items() if v is not None}
    return {"fields": fields, "lines": lines, "confidence": confidence, "analyzer": "local-text-reader", "raw": {"text": text}}
