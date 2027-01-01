#!/usr/bin/env python3
"""Creates the agents in AI Foundry. Needs only Python and a signed-in Azure CLI (az login). Run from the repository root.

python3 agents/deploy.py check    starts a small test agent, asks it once and deletes it. Shows if your subscription allows hosted agents
python3 agents/deploy.py deploy   creates or updates the four sub-agents and the supervisor, then gives the supervisor its database user
python3 agents/deploy.py status   shows the agents and their versions
python3 agents/deploy.py delete   deletes the five agents (the runs stay in the database)

Options: --environment dev (default), --tag 1.1.0 (image version of the supervisor, default: image_tag from Terraform)
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from team import TEAM

ROOT = Path(__file__).resolve().parents[1]
PROMPT_AGENTS = [a for a in TEAM.values() if a.foundry_name]
SUPERVISOR, TEST_AGENT = "invoice-supervisor", "hosted-agent-check"
FOUNDRY_USER = "53ca6127-db72-4b80-b1b0-d745d6d5456d"


class CommandError(RuntimeError):
    pass


def run(*command, attempts=1):
    for left in range(attempts - 1, -1, -1):
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode == 0:
            return json.loads(done.stdout) if done.stdout.strip() else None
        if left:
            time.sleep(15)
    raise CommandError(done.stderr.strip())


class Foundry:
    def __init__(self, project):
        self.project = project

    def call(self, method, path, body=None, attempts=1, query=""):
        extra = ["--body", json.dumps(body)] if body is not None else []
        return run("az", "rest", "--method", method, "--resource", "https://ai.azure.com", "--only-show-errors", "--output", "json",
                   "--url", f"{self.project}/{path}?api-version=v1{query}", *extra, attempts=attempts)

    def find(self, name):
        try:
            return self.call("get", f"agents/{name}")
        except CommandError as error:
            if "not found" in str(error).lower() or "notfound" in str(error).lower().replace("_", ""):
                return None
            raise

    def save(self, name, definition):
        """Creates the agent, or a new version of it. Returns the version number."""
        if self.find(name):
            return str(self.call("post", f"agents/{name}/versions", {"definition": definition})["version"])
        return str(self.call("post", "agents", {"name": name, "definition": definition})["versions"]["latest"]["version"])

    def wait(self, name, version, minutes=20):
        print(f"  {name} version {version} is being prepared. This can take some minutes.", flush=True)
        until = time.monotonic() + minutes * 60
        while time.monotonic() < until:
            found = self.call("get", f"agents/{name}/versions/{version}", attempts=3)
            if found["status"] == "active":
                return
            if found["status"] == "failed":
                raise CommandError(f"AI Foundry could not start {name}: {json.dumps(found.get('error'))}")
            time.sleep(10)
        raise CommandError(f"{name} is not active after {minutes} minutes.")

    def ping(self, name):
        return self.call("post", f"agents/{name}/endpoint/protocols/invocations", {"ping": True}, attempts=4)


def hosted(settings, image):
    """The supervisor container. The key is a reference: AI Foundry fills it in when the container starts."""
    return {
        "kind": "hosted", "cpu": "0.5", "memory": "1Gi", "container_configuration": {"image": image},
        "protocol_versions": [{"protocol": "invocations", "version": "2.0.0"}],
        "session_configuration": {"idle_timeout_seconds": 120},          # the shortest time, idle minutes cost money
        "environment_variables": {
            "PYTHONNOUSERSITE": "1", "CHAT_MODEL": settings["model"],
            "PG_AUTH": "entra", "PGHOST": settings["database_host"], "PGDATABASE": settings["database_name"], "PGUSER": SUPERVISOR,
            "SAP_MCP_URL": settings["sap_mcp_url"], "INVOICE_MCP_URL": settings["invoice_mcp_url"],
            "MCP_API_KEY": "${{connections.agent-secrets.credentials.mcp_api_key}}",
            **({"GENIE_MCP_URL": settings["genie_mcp_url"], "DATABRICKS_CLIENT_ID": settings["genie_client_id"],
                "DATABRICKS_CLIENT_SECRET": "${{connections.genie-secrets.credentials.client_secret}}"} if settings.get("genie_mcp_url") else {}),
        }}


def prompt(settings, agent):
    tools = [{"type": "mcp", "server_label": agent.server, "server_url": settings[f"{agent.server}_mcp_url"], "allowed_tools": list(agent.tools),
              "require_approval": "never", "project_connection_id": f"{agent.server}-mcp"}] if agent.server else []   # "never": all tools only read
    return {"kind": "prompt", "model": settings["model"], "instructions": agent.instructions, "tools": tools}


def check(foundry, settings, image):
    print("Testing if AI Foundry can run a container of yours as a hosted agent...")
    try:
        foundry.wait(TEST_AGENT, foundry.save(TEST_AGENT, hosted(settings, image)))
        print(f"  Answer: {foundry.ping(TEST_AGENT)}")
        print("OK. Hosted agents work in this subscription. Next: python3 agents/deploy.py deploy")
    finally:
        if foundry.find(TEST_AGENT):
            foundry.call("delete", f"agents/{TEST_AGENT}", query="&force=true")
            print("  The test agent is deleted.")


def deploy(foundry, settings, image):
    for agent in PROMPT_AGENTS:
        print(f"{agent.title}: {agent.foundry_name} version {foundry.save(agent.foundry_name, prompt(settings, agent))}")
    if settings["supervisor_place"] == "container":
        return print("The supervisor runs in Container Apps (plan B), so nothing else is needed.")
    foundry.wait(SUPERVISOR, foundry.save(SUPERVISOR, hosted(settings, image)))
    identity = foundry.find(SUPERVISOR)["instance_identity"]["principal_id"]
    print("  Giving the supervisor the right to call the sub-agents...")
    # A new identity is not known everywhere at once, so this is repeated.
    run("az", "role", "assignment", "create", "--assignee-object-id", identity, "--assignee-principal-type", "ServicePrincipal",
        "--role", FOUNDRY_USER, "--scope", settings["project_id"], "--only-show-errors", attempts=6)
    print("  Creating its database user with the setup job...")
    job = ("--name", settings["setup_job"], "--resource-group", settings["resource_group"])
    execution = run("az", "containerapp", "job", "start", *job, "--output", "json")["name"]
    for _ in range(60):
        state = run("az", "containerapp", "job", "execution", "show", *job, "--job-execution-name", execution, "--query", "properties.status", "--output", "json")
        if state == "Succeeded":
            print(f"  Answer of the supervisor: {foundry.ping(SUPERVISOR)}")
            return print("Done. Open the app and choose Agent runs.")
        if state == "Failed":
            break
        time.sleep(10)
    raise CommandError(f"The job {settings['setup_job']} did not finish. Is the database started? Look at the log of the job.")


def status(foundry, *_):
    for name in [*(a.foundry_name for a in PROMPT_AGENTS), SUPERVISOR]:
        found = foundry.find(name)
        latest = found and found["versions"]["latest"]
        print(f"{name:24} {'version ' + str(latest['version']) + ' ' + latest.get('status', '') if latest else 'not created'}")


def delete(foundry, *_):
    names = [n for n in [*(a.foundry_name for a in PROMPT_AGENTS), SUPERVISOR] if foundry.find(n)]
    if not names or input(f"Delete {', '.join(names)} with all versions? This cannot be undone. Type yes: ") != "yes":
        return print("Nothing deleted.")
    for name in names:
        foundry.call("delete", f"agents/{name}", query="&force=true")
        print(f"{name} deleted")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = {"check": check, "deploy": deploy, "status": status, "delete": delete}
    parser.add_argument("command", choices=commands)
    parser.add_argument("--environment", default="dev")
    parser.add_argument("--tag")
    options = parser.parse_args()
    try:
        settings = run("terraform", f"-chdir={ROOT}/infra/environments/{options.environment}", "output", "-json", "agents")
        if not settings:
            sys.exit('The agents are switched off. Set agents = "foundry" in terraform.tfvars and run terraform apply.')
        image = settings["supervisor_image"]
        if options.tag:
            image = f"{image.rsplit(':', 1)[0]}:{options.tag}"
        commands[options.command](Foundry(settings["project_endpoint"]), settings, image)
    except CommandError as error:
        sys.exit(f"\nStopped: {error}")


if __name__ == "__main__":
    main()
