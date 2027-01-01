"""Asks the Genie Agent in Azure Databricks over MCP. Genie writes the SQL itself, runs it and only reads.

GENIE_MCP_URL              https://<workspace>/api/2.0/mcp/genie/<Genie Agent ID>. Empty = the team works without Genie
DATABRICKS_CLIENT_ID       service principal of the supervisor in Databricks. Databricks does not accept its identity from AI Foundry
DATABRICKS_CLIENT_SECRET   secret of this service principal. In Azure it comes from Key Vault
DATABRICKS_TOKEN           instead of the two lines above, only for tests on your computer
"""
import json
import os
import time
from urllib.parse import urljoin

import requests

URL = os.environ.get("GENIE_MCP_URL", "")
MAX_SECONDS, MAX_TEXT = 120, 5000


def token():
    if os.environ.get("DATABRICKS_TOKEN"):
        return os.environ["DATABRICKS_TOKEN"]
    sent = requests.post(urljoin(URL, "/oidc/v1/token"), data={"grant_type": "client_credentials", "scope": "genie"}, timeout=30,
                         auth=(os.environ.get("DATABRICKS_CLIENT_ID", ""), os.environ.get("DATABRICKS_CLIENT_SECRET", "")))
    if not sent.ok:
        raise RuntimeError(f"no sign-in to Databricks, it answered {sent.status_code}: {sent.text[:300]}")
    return sent.json()["access_token"]


def find(data, key):
    """The first value with this name, anywhere in the answer."""
    if isinstance(data, dict):
        if data.get(key):
            return data[key]
        data = list(data.values())
    return next((v for v in (find(x, key) for x in data) if v), None) if isinstance(data, list) else None


class Session:
    def __init__(self):
        self.http = requests.Session()
        self.http.headers.update({"Authorization": f"Bearer {token()}", "Accept": "application/json, text/event-stream"})
        start = self.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "invoice-supervisor", "version": "1"}})
        self.http.headers["MCP-Protocol-Version"] = start["protocolVersion"]
        self.call("notifications/initialized", answer=False)

    def call(self, method, params=None, answer=True):
        """The server may answer with JSON or with an event stream."""
        sent = self.http.post(URL, json={"jsonrpc": "2.0", "method": method, "params": params or {}} | ({"id": 1} if answer else {}), timeout=90)
        if not sent.ok:
            raise RuntimeError(f"Databricks answered {sent.status_code}: {sent.text[:300]}")
        if sent.headers.get("Mcp-Session-Id"):
            self.http.headers["Mcp-Session-Id"] = sent.headers["Mcp-Session-Id"]
        if not answer:
            return None
        sent.encoding = "utf-8"
        if "event-stream" in sent.headers.get("Content-Type", ""):
            events = (json.loads(line[5:]) for line in sent.text.splitlines() if line.startswith("data:"))
            data = next((e for e in events if e.get("id") == 1), {"error": "the stream ended without an answer"})
        else:
            data = sent.json()
        if "error" in data:
            raise RuntimeError(f"Genie MCP: {data['error']}")
        return data["result"]

    def tool(self, name, arguments):
        result = self.call("tools/call", {"name": name, "arguments": arguments})
        text = "\n".join(c.get("text", "") for c in result["content"])
        if result.get("isError"):
            raise RuntimeError(text)
        try:
            return text, result.get("structuredContent") or json.loads(text)
        except ValueError:
            return text, {}


def ask(question):
    """Sends one question and waits until Genie is ready. Every problem is a RuntimeError or a RequestException."""
    until, session = time.monotonic() + MAX_SECONDS, Session()
    tools = {t["name"]: t["inputSchema"] for t in session.call("tools/list")["tools"]}
    query = next((n for n in tools if n.startswith("query_space")), None)
    poll = next((n for n in tools if n.startswith("poll")), None)
    if not query:
        raise RuntimeError(f"the server has no tool for questions, only {', '.join(tools) or 'none'}")
    field = (tools[query].get("required") or list(tools[query]["properties"]))[0]
    text, data = session.tool(query, {field: question})
    ids = {k: find(data, k) or find(data, k.replace("_id", "Id")) for k in ("conversation_id", "message_id")}
    state = str(find(data, "status") or "COMPLETED").upper()
    while poll and state not in ("COMPLETED", "FAILED", "CANCELLED"):
        if time.monotonic() > until:
            raise RuntimeError(f"no answer after {MAX_SECONDS} seconds")
        time.sleep(3)
        text, data = session.tool(poll, {k: v for k, v in ids.items() if k in tools[poll].get("properties", {})})
        state = str(find(data, "status") or "COMPLETED").upper()
    if state in ("FAILED", "CANCELLED"):
        raise RuntimeError(f"the question ended with {state}: {text[:300]}")
    return text if len(text) <= MAX_TEXT else f"{text[:MAX_TEXT]}\n... shortened"
