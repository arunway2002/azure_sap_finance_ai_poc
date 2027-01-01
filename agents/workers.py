"""Calls the sub-agents and the model. Three ways, chosen by the settings:

FOUNDRY     the sub-agents are prompt agents in AI Foundry. Foundry calls the MCP tools (used in Azure)
LOCAL       a model with an OpenAI-compatible address, for example Ollama. The tool calls run here
NO MODEL    fixed tool calls and no written text, to test everything else on a computer without a model
"""
import json
import os
import re
from functools import lru_cache

import requests

import genie
import store
from team import TEAM

PROJECT = os.environ.get("FOUNDRY_PROJECT_ENDPOINT", os.environ.get("AGENT_PROJECT_ENDPOINT", "")).rstrip("/")
LOCAL_MODEL = os.environ.get("LLM_BASE_URL", "")
MODEL = os.environ.get("CHAT_MODEL", "gpt-4.1-mini") if PROJECT or LOCAL_MODEL else "none"
SERVERS = {"sap": os.environ.get("SAP_MCP_URL", ""), "invoice": os.environ.get("INVOICE_MCP_URL", "")}
MAX_TOOL_ROUNDS = 5


@lru_cache
def client(path="/openai/v1"):
    from openai import OpenAI
    # The model allows only some thousand tokens per minute. The client waits and repeats when the limit is reached.
    options = {"max_retries": 6, "timeout": 180}
    if not PROJECT:
        return OpenAI(base_url=LOCAL_MODEL, api_key="local", **options)
    from azure.identity import DefaultAzureCredential, get_bearer_token_provider
    token = get_bearer_token_provider(DefaultAzureCredential(), "https://ai.azure.com/.default")
    return OpenAI(base_url=PROJECT + path, api_key=token, default_query={} if path == "/openai/v1" else {"api-version": "v1"}, **options)


def used(answer):
    return (answer.usage.input_tokens, answer.usage.output_tokens) if answer.usage else (0, 0)


def think(instructions, text, step, **options):
    """One call of the model without tools, for the supervisor and the review."""
    answer = client().responses.create(model=MODEL, instructions=instructions, input=text, **options)
    step.output, step.tokens = answer.output_text, used(answer)
    return answer.output_text


def mcp(server, method, params=None):
    """Calls an MCP server that runs without sessions and answers with JSON, like both servers of this project."""
    answer = requests.post(SERVERS[server], json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, timeout=90, headers={
        "Authorization": f"Bearer {os.environ.get('MCP_API_KEY', '')}", "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18"})
    answer.raise_for_status()
    data = answer.json()
    if "error" in data:
        raise RuntimeError(data["error"]["message"])
    return data["result"]


def call_tool(run_id, key, name, arguments, caller=None):
    """An error goes back to the agent as text, so it can try something else."""
    with store.step(run_id, caller or key, "tool", name, arguments) as step:
        if name not in TEAM[key].tools:
            step.error = step.output = f"{name} is not a tool of this agent."
            return step.output
        try:
            result = mcp(TEAM[key].server, "tools/call", {"name": name, "arguments": arguments})
        except (requests.RequestException, RuntimeError) as error:
            step.error = step.output = f"The tool failed: {error}"
            return step.output
        data = result.get("structuredContent")               # lists arrive as {"result": [...]}
        data = data["result"] if isinstance(data, dict) and list(data) == ["result"] else data
        step.output = "\n".join(c.get("text", "") for c in result["content"]) if data is None else json.dumps(data, ensure_ascii=False)
        if result.get("isError"):
            step.error = step.output
        return step.output


def call_json(run_id, key, name, caller=None, **arguments):
    text = call_tool(run_id, key, name, arguments, caller)
    try:
        return json.loads(text)
    except ValueError:
        return {"problem": text}


def invoice_result(run_id, invoice_id):
    """Decision and findings of the three-way match in a few lines."""
    found = call_json(run_id, "invoice", "get_invoice", caller="supervisor", invoice_id=invoice_id)
    if "problem" in found:
        raise RuntimeError(f"The invoice cannot be read: {found['problem']}")
    head = found["invoice"]
    lines = [f"Invoice {head['invoice_number']} from {head['supplier_name']} (supplier {head['supplier']}), {head['gross_amount']} {head['currency']}, "
             f"purchase order {head['purchase_order']}. Decision: {head['decision']}. Approval needed from: {head['approver_role']}."]
    return store.mask("\n".join(lines + [f"- {f['severity']} {f['code']}: {f['message']}" for f in found["findings"]]))


def work(run_id, key, task, state):
    """Lets one sub-agent do its task and returns its answer."""
    agent = TEAM[key]
    with store.step(run_id, key, "agent", agent.title, task) as step:
        if key == "analytics":
            text = ask_genie(run_id, state["task"])
        elif PROJECT:
            text = ask_foundry(run_id, key, task, step)
        elif LOCAL_MODEL:
            text = ask_local(run_id, key, task, step)
        else:
            text = without_model(run_id, key, state)
        step.output = store.mask(text)
        return step.output


def ask_genie(run_id, question):
    """Genie is an agent itself, so no other model is between. If it fails, the team goes on without it and says so."""
    with store.step(run_id, "analytics", "tool", "Genie Agent in Databricks", question) as step:
        try:
            step.output = genie.ask(question)
        except (requests.RequestException, RuntimeError) as error:
            step.error = step.output = f"Genie cannot answer: {error}"
        return step.output


def ask_foundry(run_id, key, task, step):
    answer = client(f"/agents/{TEAM[key].foundry_name}/endpoint/protocols/openai").responses.create(input=task)
    step.tokens = used(answer)
    for item in answer.output:                      # the tool calls that Foundry made for the agent
        if item.type == "mcp_call":
            with store.step(run_id, key, "tool", item.name, item.arguments) as call:
                call.output, call.error = item.output, item.error and str(item.error)
    if answer.status != "completed":
        raise RuntimeError(f"{TEAM[key].title} stopped with status {answer.status}: {answer.error or answer.incomplete_details}")
    return answer.output_text


def ask_local(run_id, key, task, step):
    agent = TEAM[key]
    if not agent.tools:
        return think(agent.instructions, task, step)
    tools = [{"type": "function", "name": t["name"], "description": t.get("description", ""), "parameters": t["inputSchema"], "strict": False}
             for t in mcp(agent.server, "tools/list")["tools"] if t["name"] in agent.tools]
    talk, tokens = [{"role": "user", "content": task}], [0, 0]
    for turn in range(MAX_TOOL_ROUNDS + 1):
        last = {"tool_choice": "none"} if turn == MAX_TOOL_ROUNDS else {}
        answer = client().responses.create(model=MODEL, instructions=agent.instructions, input=talk, tools=tools, **last)
        tokens = [a + b for a, b in zip(tokens, used(answer), strict=True)]
        step.tokens = tuple(tokens)
        calls = [i for i in answer.output if i.type == "function_call"]
        if not calls or last:
            return answer.output_text
        for c in calls:
            try:
                arguments = json.loads(c.arguments or "{}")
            except ValueError:
                arguments = {}
            talk.append({"type": "function_call", "call_id": c.call_id, "name": c.name, "arguments": json.dumps(arguments)})
            talk.append({"type": "function_call_output", "call_id": c.call_id, "output": call_tool(run_id, key, c.name, arguments)})


# ---- Without a model ----

def order_in(state):
    """The first purchase order number in the question or in the facts."""
    found = re.search(r"\b45\d{8}\b", " ".join([state["question"], state["rules"], *(f["text"] for f in state["facts"])]))
    return found and found[0]


def without_model(run_id, key, state):
    def tool(name, **arguments):
        return call_json(run_id, key, name, **arguments)

    if key == "invoice":
        if not state["invoice_id"]:
            totals = tool("finance_summary")
            return f"Totals of all invoices: {json.dumps(totals, default=str)[:1500]}"
        return state["rules"]
    if key == "sap":
        number = order_in(state)
        if not number:
            return "No purchase order number is known, so SAP was not asked."
        order = tool("get_purchase_order", purchase_order=number)
        if "problem" in order:
            return order["problem"]
        moves, posted = (tool(n, purchase_order=number) for n in ("get_goods_movements", "get_supplier_invoices"))
        items = "; ".join(f"item {i['purchase_order_item']} {i['item_text']}: {i['order_quantity']} {i['quantity_unit']} at {i['net_price_amount']}"
                          for i in order["items"])
        return (f"SAP order {number} of supplier {order['order']['supplier']}: {items}. "
                f"Goods movements in SAP: {len(moves)}. Invoice items already posted in SAP: {len(posted)}.")
    sections = tool("search_policy", question=f"{state['question']} {state['rules']}"[:1000])
    if not isinstance(sections, list) or not sections:
        return "No policy section fits."
    return "Policy sections that fit: " + "; ".join(f"{s['title']}, {s['heading']}" for s in sections) + "."
