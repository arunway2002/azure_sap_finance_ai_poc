"""Tests the supervisor without database, network and model: every outside call is replaced."""
import json
import re
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "agents"), str(ROOT / "sap_connector")]
from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from langgraph.checkpoint.postgres.base import MIGRATIONS  # noqa: E402

import graph  # noqa: E402
import store  # noqa: E402
import workers  # noqa: E402
from team import TEAM  # noqa: E402


@pytest.fixture
def steps(monkeypatch):
    log = []

    @contextmanager
    def step(run_id, agent, kind, name, given=None):
        entry = store.Step()
        log.append((agent, kind, entry))
        yield entry
    monkeypatch.setattr(store, "step", step)
    monkeypatch.setattr(workers, "invoice_result", lambda run_id, invoice_id: "Decision: BLOCKED")
    return log


def start(question="Why?", invoice_id=1):
    return {"run_id": 1, "question": question, "invoice_id": invoice_id, "facts": []}


def model(monkeypatch, choices, review="OK"):
    """The supervisor gives these choices one after the other, the sub-agents only say their name."""
    choices, asked = iter(choices), []

    def think(instructions, text, step, **options):
        asked.append(text)
        step.output = next(choices) if instructions is graph.DECIDE else f"draft {len(asked)}"
        return step.output
    monkeypatch.setattr(workers, "MODEL", "test")
    monkeypatch.setattr(workers, "think", think)
    monkeypatch.setattr(workers, "work", lambda run_id, key, task, state: review if key == "review" else f"facts from {key}")
    return asked


def pick(name):
    return json.dumps({"next": name, "task": f"ask {name}"})


def test_each_answer_goes_back_to_the_supervisor(steps, monkeypatch):
    asked = model(monkeypatch, [pick("sap"), "Sure! " + pick("policy"), pick("answer")])
    result = graph.build().invoke(start())
    assert [f["agent"] for f in result["facts"]] == ["sap", "policy"]
    assert "facts from sap" in asked[1] and "facts from policy" in asked[2]
    assert all("Decision: BLOCKED" in text for text in asked)      # the rules reach every step


def test_review_with_a_problem_leads_to_one_correction(steps, monkeypatch):
    model(monkeypatch, [pick("sap"), pick("answer")], review="PROBLEM wrong amount")
    result = graph.build().invoke(start())
    assert result["rewritten"] and [k for _, k, _ in steps].count("answer") == 2


def test_a_model_that_never_stops_is_stopped(steps, monkeypatch):
    model(monkeypatch, [pick("sap")] * 20)
    visits = [f["agent"] for f in graph.build().invoke(start())["facts"]]
    assert len(visits) < graph.MAX_CALLS and visits.count("sap") == 2


@pytest.mark.parametrize("nonsense", ["", "no idea", '{"next": "post_invoice"}', '{"next": ["sap"]}', "[]{}"])
def test_nonsense_falls_back_to_the_fixed_route(steps, monkeypatch, nonsense):
    model(monkeypatch, [nonsense] * 20)
    assert [f["agent"] for f in graph.build().invoke(start())["facts"]] == list(graph.ORDER)


def test_a_stopped_run_goes_on_without_repeating_steps(steps, monkeypatch):
    model(monkeypatch, [pick("invoice"), pick("sap"), pick("answer")])
    calls = []

    def work(run_id, key, task, state):
        calls.append(key)
        if calls == ["invoice", "sap"]:
            raise ConnectionError("SAP is away")
        return "OK" if key == "review" else f"facts from {key}"
    monkeypatch.setattr(workers, "work", work)
    team, thread = graph.build(MemorySaver()), {"configurable": {"thread_id": "1"}}
    with pytest.raises(ConnectionError):
        team.invoke(start(), thread)
    result = team.invoke(None, thread)
    assert calls == ["invoice", "sap", "sap", "review"] and [f["agent"] for f in result["facts"]] == ["invoice", "sap"]


def test_an_agent_can_use_only_its_own_tools(steps, monkeypatch):
    monkeypatch.setattr(workers, "mcp", lambda *a: pytest.fail("must not be called"))
    assert "not a tool" in workers.call_tool(1, "policy", "get_supplier", {})


def test_all_tools_exist_and_only_read():
    code = (ROOT / "sap_mcp/server.py").read_text() + (ROOT / "backend/invoice_app/mcp_server.py").read_text()
    known = set(re.findall(r"@tool\ndef (\w+)", code))
    assert {t for a in TEAM.values() for t in a.tools} <= known


def test_bank_accounts_are_masked():
    assert store.mask("IBAN DE89 3704 0044 0532 0130 00.") == "IBAN DE89****."
    assert store.mask('"DE89370400440532013000"') == '"DE89****"'
    assert store.mask("Order 4500001001, invoice RE-2026-2109") == "Order 4500001001, invoice RE-2026-2109"


def test_checkpoint_tables_match_the_library():
    script = (ROOT / "database/06_agent_tables.sql").read_text()
    assert f"generate_series(0, {len(MIGRATIONS) - 1})" in script


def test_tool_calls_made_by_foundry_are_logged(steps, monkeypatch):
    from types import SimpleNamespace as N
    answer = N(status="completed", output_text="Order found", usage=N(input_tokens=900, output_tokens=60), error=None, incomplete_details=None, output=[
        N(type="mcp_list_tools"), N(type="mcp_call", name="get_purchase_order", arguments='{"purchase_order": "4500001001"}', output="{}", error=None),
        N(type="mcp_call", name="get_supplier", arguments="{}", output=None, error="no access"), N(type="message")])
    asked = []

    def client(path):
        asked.append(path)
        return N(responses=N(create=lambda input: answer))
    monkeypatch.setattr(workers, "client", client)
    monkeypatch.setattr(workers, "PROJECT", "https://x.example/api/projects/p")
    assert workers.work(1, "sap", "Read the order", start()) == "Order found"
    assert asked == ["/agents/invoice-sap-agent/endpoint/protocols/openai"]
    assert [(k, e.error) for _, k, e in steps] == [("agent", None), ("tool", None), ("tool", "no access")] and steps[0][2].tokens == (900, 60)
