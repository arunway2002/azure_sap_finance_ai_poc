"""The supervisor container. In Azure it runs as a hosted agent in AI Foundry, on your computer in Docker.

POST /invocations {"run_id": 12}     works on the run that the API has written to agent.run
POST /invocations {"ping": true}     only answers, to test that Foundry can start the container
"""
import asyncio
import logging
import os

import requests
from azure.ai.agentserver.invocations import InvocationAgentServerHost
from langgraph.checkpoint.postgres import PostgresSaver
from opentelemetry import trace
from psycopg.rows import dict_row
from starlette.requests import Request
from starlette.responses import JSONResponse

import store
import workers
from graph import build
from pg import connect

log = logging.getLogger("supervisor")
app = InvocationAgentServerHost()


def wake_servers():
    """The MCP servers stop when nobody uses them. A first request starts them before an agent waits for a tool."""
    for url in filter(None, workers.SERVERS.values()):
        try:
            requests.get(url, timeout=60)           # any answer is fine, also 401
        except requests.RequestException as error:
            log.warning("%s does not answer yet: %s", url, error)


def work(run_id):
    run = store.claim(run_id)
    if not run:
        return {"run_id": run_id, "status": "skipped", "detail": "The run does not exist, is finished or is already going."}
    try:
        wake_servers()
        with trace.get_tracer("supervisor").start_as_current_span("agent run", attributes={"app.run_id": run_id}), \
                connect(autocommit=True, prepare_threshold=0, row_factory=dict_row, options="-c search_path=agent") as db:
            graph = build(PostgresSaver(db))
            thread = {"configurable": {"thread_id": str(run_id)}, "recursion_limit": 40}
            saved = graph.get_state(thread)
            if saved.values and not saved.next:      # everything was done, only the last write was missing
                result = saved.values
            else:                                    # None = go on from the saved state
                result = graph.invoke(None if saved.next else {
                    "run_id": run_id, "question": run["question"], "invoice_id": run["invoice_id"], "facts": []}, thread)
        store.finish(run_id, workers.MODEL, answer=result["draft"])
        return {"run_id": run_id, "status": "done"}
    except Exception as error:
        log.exception("Run %s failed", run_id)
        store.finish(run_id, workers.MODEL, error=f"{type(error).__name__}: {error}")
        return {"run_id": run_id, "status": "failed"}


@app.invoke_handler
async def invoke(request: Request):
    body = await request.json()
    if isinstance(body, dict) and body.get("ping"):
        return JSONResponse({"answer": "pong", "model": workers.MODEL, "agent": os.environ.get("FOUNDRY_AGENT_NAME", "local")})
    if not isinstance(body, dict) or not isinstance(body.get("run_id"), int):
        return JSONResponse({"detail": 'Send {"run_id": <number>}'}, 400)
    return JSONResponse(await asyncio.to_thread(work, body["run_id"]))


if __name__ == "__main__":
    app.run()
