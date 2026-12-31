"""Runs the MCP server against the SAP simulator, all in one process."""
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "sap_mcp"), str(ROOT / "sap_connector")]
os.environ |= {"SAP_API_KEY": "test-key", "MCP_API_KEY": "mcp-test", "SAP_MODE": "simulator", "SAP_BASE_URL": "http://testserver"}
from fastapi.testclient import TestClient  # noqa: E402

import server  # noqa: E402
import simulator  # noqa: E402


class Http:
    web = TestClient(simulator.app, headers={"APIKey": "test-key"})

    def get(self, url, params=None, headers=None, timeout=None):
        answer = self.web.get(url, params=params)
        answer.ok = answer.status_code < 400
        return answer


@pytest.fixture(scope="module")
def web():
    make = server.SapClient

    def client():
        sap = make()
        sap.http = Http()
        return sap
    server.SapClient = client
    with TestClient(server.app) as c:
        yield c


def call(web, name, key="mcp-test", **arguments):
    answer = web.post("/mcp", headers={"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"},
                      json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
    return answer.json()["result"] if answer.status_code == 200 else answer.status_code


def test_health_needs_no_key_but_tools_do(web):
    assert web.get("/health").status_code == 200
    assert call(web, "list_purchase_orders", key="wrong") == 401


def test_reads_an_order_with_items(web):
    order = json.loads(call(web, "get_purchase_order", purchase_order="4500001001")["content"][0]["text"])
    assert order["order"]["supplier"] and order["items"]
    assert order["order"]["purchase_order_date"].startswith("20")


def test_supplier_shows_no_full_iban(web):
    order = json.loads(call(web, "get_purchase_order", purchase_order="4500001001")["content"][0]["text"])
    supplier = json.loads(call(web, "get_supplier", supplier=order["order"]["supplier"])["content"][0]["text"])
    assert supplier["bank_accounts"] and all(len(b["iban_ends_with"]) == 4 for b in supplier["bank_accounts"])


def test_unknown_order_and_a_quote_in_the_number(web):
    for number in ("4599999999", "1' or '1' eq '1"):
        assert call(web, "get_purchase_order", purchase_order=number)["isError"]
