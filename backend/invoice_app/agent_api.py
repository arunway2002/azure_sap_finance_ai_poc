"""Agent runs: starts the supervisor agent and shows what it did. Everything here is new and beside the existing routes."""
import logging
from typing import Annotated

import requests
from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel, Field

from . import ai, config
from .config import AppError
from .db import open_db, row, rows
from .users import current_user

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/agent", tags=["agents"])
User = Annotated[str, Depends(current_user)]
MAX_RUNNING = 2                 # the model allows only some thousand tokens per minute
WAITING = "The agent stopped answering. Choose Continue to go on from the last saved step."


class NewRun(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    invoice_id: int | None = None


def switched_on():
    if not config.AGENTS_ENABLED:
        raise AppError("The agents are switched off. Set AGENTS_ENABLED=true to use them.", 404)


ON = [Depends(switched_on)]


def close_stopped_runs():
    """A run without a new step for 10 minutes has stopped, for example because its container ended."""
    with open_db() as db:
        db.execute("UPDATE agent.run SET status = 'failed', error = %s, finished_at = now() "
                   "WHERE status IN ('queued', 'running') AND updated_at < now() - interval '10 minutes'", (WAITING,))


def call_supervisor(run_id):
    """Runs in the background. The supervisor writes its steps to the database, so the answer here matters only if it cannot start."""
    try:
        headers = {"Authorization": f"Bearer {ai.project_token()}"} if config.AGENT_URL.startswith(f"{config.AGENT_PROJECT_ENDPOINT or '-'}/") else {}
        answer = requests.post(config.AGENT_URL, json={"run_id": run_id}, headers=headers, timeout=(30, 900))
        problem = None if answer.ok else f"The supervisor answered {answer.status_code}: {answer.text[:500]}"
    except Exception as error:                          # also sign-in errors: the user must see why nothing happens
        problem = f"The supervisor cannot be reached: {error}"
    if problem:
        log.error("Run %s: %s", run_id, problem)
        with open_db() as db:                           # a run that is already going reports its own errors
            db.execute("UPDATE agent.run SET status = 'failed', error = %s, finished_at = now() WHERE run_id = %s AND status = 'queued'",
                       (problem, run_id))


@router.get("/info")
def info(user: User):
    return {"enabled": config.AGENTS_ENABLED, "in_foundry": bool(config.AGENT_PROJECT_ENDPOINT)}


@router.get("/runs", dependencies=ON)
def list_runs(user: User):
    close_stopped_runs()
    return rows("SELECT r.*, i.invoice_number, count(s.step_id) AS steps, COALESCE(sum(s.input_tokens + s.output_tokens), 0) AS tokens "
                "FROM agent.run r LEFT JOIN agent.step s USING (run_id) LEFT JOIN ap.invoice i ON i.invoice_id = r.invoice_id "
                "GROUP BY r.run_id, i.invoice_number ORDER BY r.run_id DESC LIMIT 50")


@router.get("/runs/{run_id}", dependencies=ON)
def show_run(run_id: int, user: User):
    close_stopped_runs()
    run = row("SELECT r.*, i.invoice_number, v.decision FROM agent.run r LEFT JOIN ap.invoice i ON i.invoice_id = r.invoice_id "
              "LEFT JOIN ap.v_invoice_decision v ON v.invoice_id = r.invoice_id WHERE run_id = %s", (run_id,))
    if not run:
        raise AppError("Agent run not found.", 404)
    return {"run": run, "steps": rows("SELECT * FROM agent.step WHERE run_id = %s ORDER BY step_id", (run_id,)),
            "saved_states": row("SELECT count(*) AS n FROM agent.checkpoints WHERE thread_id = %s", (str(run_id),))["n"]}


def queue(db):
    """Counts under a lock, so two people cannot start more runs than allowed at the same moment."""
    db.execute("LOCK TABLE agent.run IN SHARE ROW EXCLUSIVE MODE")
    if db.execute("SELECT count(*) AS n FROM agent.run WHERE status IN ('queued', 'running')").fetchone()["n"] >= MAX_RUNNING:
        raise AppError(f"{MAX_RUNNING} agent runs are going already. Wait until one is finished.", 429)


@router.post("/runs", status_code=202, dependencies=ON)
def start_run(body: NewRun, user: User, background: BackgroundTasks):
    close_stopped_runs()
    if body.invoice_id and not row("SELECT 1 FROM ap.invoice WHERE invoice_id = %s", (body.invoice_id,)):
        raise AppError("Invoice not found.", 404)
    with open_db() as db:
        queue(db)
        run_id = db.execute("INSERT INTO agent.run (question, invoice_id, asked_by) VALUES (%s, %s, %s) RETURNING run_id",
                            (body.question, body.invoice_id, user)).fetchone()["run_id"]
    background.add_task(call_supervisor, run_id)
    return {"run_id": run_id, "status": "queued"}


@router.post("/runs/{run_id}/continue", status_code=202, dependencies=ON)
def continue_run(run_id: int, user: User, background: BackgroundTasks):
    """A failed run goes on with the step that was missing. Finished steps are not paid for again."""
    with open_db() as db:
        queue(db)
        if not db.execute("UPDATE agent.run SET status = 'queued', error = NULL, finished_at = NULL, updated_at = now() "
                          "WHERE run_id = %s AND status = 'failed' RETURNING run_id", (run_id,)).fetchone():
            raise AppError("Only a failed run can continue.", 409)
    background.add_task(call_supervisor, run_id)
    return {"run_id": run_id, "status": "queued"}
