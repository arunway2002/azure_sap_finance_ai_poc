"""Tests the agent route of the running app: SAP MCP server, a run from start to end, its log and its saved state.

Needs AGENTS_ENABLED=true, COMPOSE_PROFILES=agents and the invoices from tools/smoke_test.py. Uses API_PORT, SAP_MCP_PORT and
MCP_API_KEY from the environment. Only Python's own library is needed.
"""
import json
import os
import sys
import time

import smoke_test
from smoke_test import call, check

MCP = f"http://localhost:{os.environ.get('SAP_MCP_PORT', '8030')}"


def sap_mcp(method, params=None, key=None):
    app, smoke_test.URL = smoke_test.URL, MCP
    try:
        return smoke_test.mcp(method, params, key)
    finally:
        smoke_test.URL = app


def run(question, invoice_id=None, wait=600):
    status, started = call("POST", "/api/agent/runs", {"question": question, "invoice_id": invoice_id})
    if status != 202:
        return started
    until = time.monotonic() + wait
    while time.monotonic() < until:
        found = call("GET", f"/api/agent/runs/{started['run_id']}")[1]
        if found["run"]["status"] in ("done", "failed"):
            return found
        time.sleep(1)
    return found


def main():
    if not call("GET", "/api/agent/info")[1].get("enabled"):
        sys.exit("The agents are switched off. Set AGENTS_ENABLED=true and COMPOSE_PROFILES=agents in .env and start again.")
    print("1. SAP MCP server")
    check("wrong key is refused", sap_mcp("tools/list", key="wrong")[0] == 401)
    tools = sap_mcp("tools/list")[1]["result"]["tools"]
    check("five tools, all read only", len(tools) == 5 and all(t["annotations"]["readOnlyHint"] for t in tools), [t["name"] for t in tools])
    answer = sap_mcp("tools/call", {"name": "get_purchase_order", "arguments": {"purchase_order": "4500001001"}})[1]
    check("order comes live from SAP", '"4500001001"' in answer["result"]["content"][0]["text"], answer)

    print("2. One run about a blocked invoice")
    blocked = [i for i in call("GET", "/api/invoices?decision=BLOCKED")[1] if i["purchase_order"]]
    if not blocked:
        sys.exit("No blocked invoice found. Run tools/smoke_test.py first, it uploads the test invoices.")
    before = call("GET", f"/api/invoices/{blocked[0]['invoice_id']}")[1]
    result = run("Why did this invoice get its decision, and what must I do next?", blocked[0]["invoice_id"])
    steps, done = result.get("steps", []), result.get("run", {}).get("status") == "done"
    check("run is done with an answer", done and result["run"]["answer"], result.get("run", result))
    agents = [s["agent"] for s in steps if s["kind"] == "agent"]
    check("the supervisor called at least one sub-agent", bool(agents), agents)
    first = [s["agent"] for s in steps if s["kind"] != "tool"][:3]
    check("the answer goes back to the supervisor after a sub-agent", len(first) == 3 and first[0] == first[2] == "supervisor", first)
    check("MCP tool calls are in the log", any(s["kind"] == "tool" for s in steps), steps)
    check("no step is left open", all(s["status"] != "running" for s in steps))
    check("state is saved in PostgreSQL", result.get("saved_states", 0) > 2, result.get("saved_states"))
    check("no full IBAN in the log", not any(iban in json.dumps(steps) for iban in [before["invoice"]["supplier_iban"]] if iban))
    check("the run changed nothing", call("GET", f"/api/invoices/{blocked[0]['invoice_id']}")[1] == before)

    print("3. Limits")
    check("unknown invoice is refused", call("POST", "/api/agent/runs", {"question": "What is this?", "invoice_id": 999999})[0] == 404)
    check("a finished run cannot continue", call("POST", f"/api/agent/runs/{result['run']['run_id']}/continue", {})[0] == 409)
    print("\nThe run is at", f"http://localhost:{os.environ.get('UI_PORT', '3010')}/#/agents/{result['run']['run_id']}")
    print("Route:", " > ".join(["supervisor", *agents, "answer"]))
    print("All checks passed" if not smoke_test.failed else f"{smoke_test.failed} checks failed")
    sys.exit(bool(smoke_test.failed))


if __name__ == "__main__":
    main()
