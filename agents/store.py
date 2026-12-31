"""Writes the run and its steps to PostgreSQL, so the app can show them while the run is going."""
import json
import re
import time
from contextlib import contextmanager

from psycopg.rows import dict_row

from pg import connect

LIMIT = 6000         # characters of input and output kept per step
# EUR per 1,000 input and output tokens. Other models: the run shows its tokens but no price.
PRICES = {"gpt-4.1-mini": (0.0004, 0.0015)}
IBAN = re.compile(r"\b([A-Z]{2}\d{2})(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")


def mask(text):
    """Hides bank accounts: DE89 3704 0044 0532 0130 00 becomes DE89****."""
    return IBAN.sub(r"\1****", text)


def text_of(value):
    if value is None:
        return None
    text = mask(value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False))
    return text if len(text) <= LIMIT else f"{text[:LIMIT]}\n... {len(text) - LIMIT} more characters"


def execute(query, params=()):
    with connect(row_factory=dict_row) as db:
        cursor = db.execute(query, params)
        return cursor.fetchone() if cursor.description else None


def claim(run_id):
    """Takes the run, so two calls cannot work on it at the same time. Returns None if it is finished or already going."""
    run = execute("UPDATE agent.run SET status = 'running', error = NULL, updated_at = now() "
                  "WHERE run_id = %s AND status IN ('queued', 'failed') RETURNING *", (run_id,))
    if run:
        execute("UPDATE agent.step SET status = 'error', error = 'Interrupted' WHERE run_id = %s AND status = 'running'", (run_id,))
    return run


def finish(run_id, model, answer=None, error=None):
    price = PRICES.get(model)
    execute("UPDATE agent.run r SET status = %s, answer = COALESCE(%s, answer), error = %s, model = %s, finished_at = now(), updated_at = now(), "
            "cost_eur = (SELECT sum(input_tokens) * %s::numeric / 1000 + sum(output_tokens) * %s::numeric / 1000 FROM agent.step s "
            "WHERE s.run_id = r.run_id) WHERE run_id = %s",
            ("failed" if error else "done", answer and mask(answer), error and text_of(error), model, *(price or (None, None)), run_id))


class Step:
    output, error, tokens = None, None, (0, 0)


@contextmanager
def step(run_id, agent, kind, name, given=None):
    """Logs one step: a row when it starts, the result when it ends."""
    now, result = time.monotonic(), Step()
    number = execute("INSERT INTO agent.step (run_id, agent, kind, name, input) VALUES (%s, %s, %s, %s, %s) RETURNING step_id",
                     (run_id, agent, kind, name, text_of(given)))["step_id"]
    try:
        yield result
    except Exception as error:
        result.error = f"{type(error).__name__}: {error}"
        raise
    finally:
        execute("WITH s AS (UPDATE agent.step SET status = %s, output = %s, error = %s, input_tokens = %s, output_tokens = %s, duration_ms = %s "
                "WHERE step_id = %s RETURNING run_id) UPDATE agent.run SET updated_at = now() WHERE run_id = (SELECT run_id FROM s)",
                ("error" if result.error else "ok", text_of(result.output), text_of(result.error), *result.tokens,
                 round((time.monotonic() - now) * 1000), number))
