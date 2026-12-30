"""Tests the running app from outside, the way a user works: upload, match, review, post, assistant, MCP.

Uses the API at API_URL (default http://localhost:8010) and the key in MCP_API_KEY.
Start with an empty database (docker compose down -v), because every PDF can be uploaded only once.
Only Python's own library is needed.
"""
import csv
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "test_data"
URL = os.environ.get("API_URL", f"http://localhost:{os.environ.get('API_PORT', '8010')}")
failed = 0


def call(method, path, body=None, user="anna.clerk", headers=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(URL + path, data, {"X-Demo-User": user, "Content-Type": "application/json"} | (headers or {}), method=method)
    try:
        with urllib.request.urlopen(request, timeout=120) as answer:
            text = answer.read()
            return answer.status, json.loads(text) if "json" in answer.headers["Content-Type"] else text
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def upload(file):
    edge = uuid.uuid4().hex
    raw = (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{file.name}"\r\n'
           "Content-Type: application/pdf\r\n\r\n").encode() + file.read_bytes() + f"\r\n--{edge}--\r\n".encode()
    return call("POST", "/api/invoices", raw=raw, headers={"Content-Type": f"multipart/form-data; boundary={edge}"})


def check(name, ok, info=""):
    global failed
    failed += not ok
    print(f"{'OK  ' if ok else 'FAIL'} {name}{f'  {info}' if info and not ok else ''}")


def mcp(method, params=None, key=None):
    headers = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18",
               "Authorization": f"Bearer {key if key is not None else os.environ.get('MCP_API_KEY', '')}"}
    return call("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=headers)


def main():
    azure = call("GET", "/api/me")[1].get("reader") == "Content Understanding"
    print("1. Upload and three-way match")
    ids = {}
    for case in json.loads((DATA / "expected/invoices.json").read_text()):
        status, doc = upload(DATA / "invoices" / case["file"])
        if status != 201:
            sys.exit(f"Upload of {case['file']} failed ({status}): {doc}. Is the database empty?")
        ids[case["file"][:6]] = doc["invoice_id"]
        decision, codes = case["decision"], ", ".join(sorted(case["findings"]))
        if "scanned" in case["file"] and not azure:       # the local reader has no OCR, so a person must look at the scan
            decision, codes = "NEEDS_REVIEW", "PO_MISSING, REQUIRED_FIELD_MISSING"
        check(f"{case['file']}: {decision}", (doc["decision"], doc["finding_codes"]) == (decision, codes), f"got {doc['decision']} {doc['finding_codes']}")
    check("the same file twice is refused", upload(DATA / "invoices/INV_01_full_match.pdf")[0] == 409)

    print("2. Review rules")
    def act(name, action, user, comment=None):
        return call("POST", f"/api/invoices/{ids[name]}/actions", {"action": action, "comment": comment}, user)[0]
    check("uploader cannot approve", act("INV_01", "APPROVED", "anna.clerk") == 403)
    check("posting without approval is refused", call("POST", f"/api/invoices/{ids['INV_01']}/post", {})[0] == 409)
    check("manager approves 2,082.50 EUR", act("INV_01", "APPROVED", "max.manager") == 200)
    check("blocked invoice cannot be approved", act("INV_09", "APPROVED", "dora.director", "ok") == 409)
    check("review finding needs a comment", act("INV_04", "APPROVED", "max.manager") == 400)
    fix = call("PATCH", f"/api/invoices/{ids['INV_13']}", {"fields": {"purchase_order": "4500001001"}, "comment": "Number from the buyer"}, "max.manager")
    check("missing order number is corrected", fix[0] == 200 and "PO_MISSING" not in [f["code"] for f in fix[1]["findings"]], fix)
    check("corrector cannot approve", act("INV_13", "APPROVED", "max.manager", "ok") == 403)

    print("3. Posting to SAP and accounting")
    status, preview = call("GET", f"/api/invoices/{ids['INV_01']}/posting-preview")
    check("journal entry is balanced", status == 200 and abs(sum(float(j["amount"]) for j in preview["journal"])) < 0.005, preview)
    status, posted = call("POST", f"/api/invoices/{ids['INV_01']}/post", {}, "max.manager")
    check("invoice is posted in SAP", status == 200 and posted["invoice"]["decision"] == "POSTED", posted)
    check("second posting is refused", call("POST", f"/api/invoices/{ids['INV_01']}/post", {})[0] == 409)
    flow = call("GET", "/api/sap/orders/4500001001")[1]
    check("order shows the new SAP invoice", any(i["invoice_id"] == ids["INV_01"] for i in flow["sap_invoices"]))
    check("order is now fully invoiced", all(float(i["invoiced_quantity"]) == float(i["order_quantity"]) for i in flow["items"]), flow["items"])
    check("payables show the due date", any(p["invoice_id"] == ids["INV_01"] and p["due_date"] for p in call("GET", "/api/sap/payables")[1]))
    check("SAP data can be loaded again", call("POST", "/api/sap/refresh", {})[1].get("status") == "OK")

    print("4. Policy assistant")
    with open(DATA / "expected/policy_questions.csv", newline="") as file:
        for q in csv.DictReader(file):
            status, answer = call("POST", "/api/assistant", {"question": q["question"]})
            if q["source_policy"] == "none":
                check(f"{q['question']} (answered without an error)", status == 200)
                continue
            hit = any(q["source_policy"] in s["blob_path"] and s["heading"] == q["source_section"] for s in answer["sources"])
            if not hit and not azure and q["source_section"] == "5 Payment run":
                print(f"SKIP {q['question']} shares no keyword with the policy text. It needs the vectors from Azure.")
                continue
            check(f"{q['question']} finds {q['source_policy']}, {q['source_section']}", hit, [s["heading"] for s in answer["sources"]])

    print("5. MCP server")
    check("wrong key is refused", mcp("tools/list", key="wrong")[0] == 401)
    status, answer = mcp("tools/list")
    names = [t["name"] for t in answer.get("result", {}).get("tools", [])]
    check("tools are listed", status == 200 and "get_purchase_order_flow" in names, answer)
    status, answer = mcp("tools/call", {"name": "get_purchase_order_flow", "arguments": {"purchase_order": "4500001001"}})
    check("tool returns the order", "Rheinland" in json.dumps(answer), answer)
    answer = mcp("tools/call", {"name": "get_invoice", "arguments": {"invoice_id": 999999}})[1]
    check("unknown invoice gives a clear error", "Invoice not found" in json.dumps(answer), answer)

    print("\nAll checks passed" if not failed else f"\n{failed} checks failed")
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
