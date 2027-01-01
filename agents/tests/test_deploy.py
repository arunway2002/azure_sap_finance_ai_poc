"""Tests the deployment script with an invented AI Foundry."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import deploy  # noqa: E402

SETTINGS = {"project_endpoint": "https://x.example/api/projects/p", "project_id": "/p", "supervisor_place": "foundry", "supervisor_image": "r.azurecr.io/invoice-supervisor:1.0",
            "model": "gpt-4.1-mini", "sap_mcp_url": "https://sap/mcp", "invoice_mcp_url": "https://app/mcp", "database_host": "h", "database_name": "d",
            "setup_job": "job-setup", "resource_group": "rg", "traces": "appi"}


@pytest.fixture
def azure(monkeypatch):
    """Remembers the agents, answers like the REST API and lists every command."""
    agents, log = {}, []

    def run(*c, attempts=1):
        log.append(c)
        if c[1] != "rest":
            return {"name": "run-1"} if "start" in c else "Succeeded"
        method, url = c[c.index("--method") + 1], c[c.index("--url") + 1].split("?")[0]
        body = json.loads(c[c.index("--body") + 1]) if "--body" in c else {}
        name = body.get("name") or url.split("/agents/")[1].split("/")[0]
        if url.endswith("/invocations"):
            return {"answer": "pong"}
        if method == "delete":
            return agents.pop(name) and None
        if method == "post":
            agents.setdefault(name, []).append(body["definition"])
            return {"version": str(len(agents[name])), "versions": {"latest": {"version": str(len(agents[name]))}}}
        if name not in agents:
            raise deploy.CommandError("(not_found) Agent not found")
        return {"status": "active", "instance_identity": {"principal_id": "oid"}, "versions": {"latest": {"version": "1", "status": "active"}}}
    monkeypatch.setattr(deploy, "run", run)
    run.agents, run.log = agents, log
    return run


def test_deploy_creates_the_team_and_then_new_versions(azure):
    for _ in range(2):
        deploy.deploy(deploy.Foundry(SETTINGS["project_endpoint"]), SETTINGS, SETTINGS["supervisor_image"])
    assert len(azure.agents) == 5 and all(len(v) == 2 for v in azure.agents.values())
    sap = azure.agents["invoice-sap-agent"][0]["tools"][0]
    assert sap["server_url"] == "https://sap/mcp" and sap["project_connection_id"] == "sap-mcp" and len(sap["allowed_tools"]) == 5
    assert azure.agents["invoice-review-agent"][0]["tools"] == []
    assert "oid" in next(c for c in azure.log if "assignment" in c)


def test_no_secret_in_the_definition():
    assert deploy.hosted(SETTINGS, "i")["environment_variables"]["MCP_API_KEY"].startswith("${{connections.")


def test_check_always_deletes_the_test_agent(azure, monkeypatch):
    foundry = deploy.Foundry(SETTINGS["project_endpoint"])
    deploy.check(foundry, SETTINGS, "i")
    assert not azure.agents
    monkeypatch.setattr(foundry, "wait", lambda *a: (_ for _ in ()).throw(deploy.CommandError("not allowed")))
    with pytest.raises(deploy.CommandError):
        deploy.check(foundry, SETTINGS, "i")
    assert not azure.agents


def test_plan_b_creates_no_hosted_agent(azure):
    deploy.deploy(deploy.Foundry(SETTINGS["project_endpoint"]), SETTINGS | {"supervisor_place": "container"}, "i")
    assert deploy.SUPERVISOR not in azure.agents and len(azure.agents) == 4


def test_genie_reaches_only_the_supervisor(azure):
    url = "https://adb-1.azuredatabricks.net/api/2.0/mcp/genie/0123"
    assert "GENIE_MCP_URL" not in deploy.hosted(SETTINGS, "i")["environment_variables"]
    deploy.deploy(deploy.Foundry(SETTINGS["project_endpoint"]), SETTINGS | {"genie_mcp_url": url, "genie_client_id": "c1"}, "i")
    values = azure.agents[deploy.SUPERVISOR][0]["environment_variables"]
    assert len(azure.agents) == 5 and values["GENIE_MCP_URL"] == url and values["DATABRICKS_CLIENT_ID"] == "c1"
    assert values["DATABRICKS_CLIENT_SECRET"].startswith("${{connections.genie-secrets.")      # only a reference, never the secret
