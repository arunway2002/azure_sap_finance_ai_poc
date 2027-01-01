"""Tests the way to Genie with a small MCP server on this computer that answers like the one in Databricks."""
import base64
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "agents"), str(ROOT / "sap_connector")]
import genie  # noqa: E402
import graph  # noqa: E402
import team  # noqa: E402
import workers  # noqa: E402
from test_agents import model, pick, start, steps  # noqa: E402, F401

ANSWER = {"status": "COMPLETED", "content": "3 invoices", "query": "SELECT count(*) FROM gold.price_differences"}


@pytest.fixture
def server(monkeypatch):
    class Genie(BaseHTTPRequestHandler):
        stream, status, final, seen = False, 200, ANSWER, []

        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
            if self.path == "/oidc/v1/token":
                good = base64.b64encode(b"c1:s1").decode()
                allowed = self.headers["Authorization"] == f"Basic {good}" and raw == "grant_type=client_credentials&scope=genie"
                self.send_response(200 if allowed else 401)
                self.end_headers()
                self.wfile.write(b'{"access_token": "short"}' if allowed else b'{"error": "invalid_client"}')
                return
            body = json.loads(raw)
            self.seen.append((body, self.headers.get("Authorization"), self.headers.get("Mcp-Session-Id")))
            method, name = body["method"], body["params"].get("name", "")
            if method == "initialize":
                result = {"protocolVersion": "2025-06-18"}
            elif method == "tools/list":
                result = {"tools": [{"name": "query_space_1", "inputSchema": {"properties": {"query": {}, "conversation_id": {}}, "required": ["query"]}},
                                    {"name": "poll_response_1", "inputSchema": {"properties": {"conversation_id": {}, "message_id": {}}}}]}
            elif name.startswith("query"):
                result = {"content": [{"type": "text", "text": json.dumps({"conversationId": "c", "messageId": "m", "status": "EXECUTING_QUERY"})}]}
            else:
                result = {"content": [{"type": "text", "text": json.dumps(self.final)}]}
            text = json.dumps({"jsonrpc": "2.0", "id": 1, "result": result})
            text = (f"event: message\ndata: {text}\n\n" if self.stream else text) if self.status == 200 else "not allowed"
            self.send_response(self.status)
            self.send_header("Content-Type", "text/event-stream" if self.stream else "application/json")
            self.send_header("Mcp-Session-Id", "s1")
            self.end_headers()
            self.wfile.write(text.encode())

        def log_message(self, *_):
            pass
    Genie.seen = []
    http = HTTPServer(("127.0.0.1", 0), Genie)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    monkeypatch.setattr(genie, "URL", f"http://127.0.0.1:{http.server_port}/mcp")
    monkeypatch.setattr(genie.time, "sleep", lambda _: None)
    monkeypatch.setenv("DATABRICKS_TOKEN", "test")
    yield Genie
    http.shutdown()
    http.server_close()


@pytest.mark.parametrize("stream", [False, True])
def test_question_and_answer(server, stream):
    server.stream = stream
    assert json.loads(genie.ask("How often?")) == ANSWER
    calls = [(b["params"]["name"], b["params"]["arguments"]) for b, *_ in server.seen if b["method"] == "tools/call"]
    assert calls == [("query_space_1", {"query": "How often?"}), ("poll_response_1", {"conversation_id": "c", "message_id": "m"})]
    assert {a for _, a, _ in server.seen} == {"Bearer test"} and server.seen[-1][2] == "s1"


def test_sign_in_with_the_secret(server, steps, monkeypatch):  # noqa: F811
    monkeypatch.delenv("DATABRICKS_TOKEN")
    monkeypatch.setenv("DATABRICKS_CLIENT_ID", "c1")
    monkeypatch.setenv("DATABRICKS_CLIENT_SECRET", "s1")
    assert json.loads(genie.ask("How often?")) == ANSWER and {a for _, a, _ in server.seen} == {"Bearer short"}
    monkeypatch.setenv("DATABRICKS_CLIENT_SECRET", "expired")
    text = workers.ask_genie(1, "How often?")
    assert "no sign-in to Databricks, it answered 401" in text and "expired" not in text


def test_genie_answers_the_supervisor(server, steps, monkeypatch):  # noqa: F811
    real = workers.work
    asked = model(monkeypatch, [pick("analytics"), pick("analytics"), pick("answer")])
    fake = workers.work
    monkeypatch.setattr(workers, "work", lambda run_id, key, *rest: (real if key == "analytics" else fake)(run_id, key, *rest))
    monkeypatch.setattr(graph, "CHOICES", (*graph.ORDER, "analytics"))
    facts = graph.build().invoke(start())["facts"]
    assert facts[0]["agent"] == "analytics" and "3 invoices" in facts[0]["text"] and "3 invoices" in asked[1]
    assert [f["agent"] for f in facts].count("analytics") == 1                 # the second wish is refused: one paid question for each run
    sent = [b["params"]["arguments"] for b, *_ in server.seen if b["params"].get("name") == "query_space_1"]
    assert sent == [{"query": "ask analytics"}]                                # only the question leaves, not the facts of the invoice


@pytest.mark.parametrize("problem", ["forbidden", "failed", "slow", "away"])
def test_the_team_goes_on_without_genie(server, steps, monkeypatch, problem):  # noqa: F811
    if problem == "forbidden":
        server.status = 403
    if problem == "failed":
        server.final = {"status": "FAILED"}
    if problem == "slow":
        server.final = {"status": "EXECUTING_QUERY"}
        monkeypatch.setattr(genie, "MAX_SECONDS", 0)
    if problem == "away":
        monkeypatch.setattr(genie, "URL", "http://127.0.0.1:1/mcp")
    assert workers.ask_genie(1, "How often?").startswith("Genie cannot answer")
    assert steps[0][:2] == ("analytics", "tool") and steps[0][2].error


def test_genie_is_off_without_an_address():
    assert team.CHOICES == graph.ORDER and "analytics" not in team.DECIDE
    assert '"policy" | "analytics" | "answer"' in team.decide((*team.CHOICES, "analytics"))
