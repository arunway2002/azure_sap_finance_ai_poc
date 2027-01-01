"""The supervisor as a LangGraph graph.

    rules -> supervisor -> one sub-agent -> supervisor -> next sub-agent -> ... -> write -> review -> write (only if needed) -> end

After every step LangGraph saves the state in PostgreSQL. A run that stopped goes on with the step that was missing.
"""
import json
import operator
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

import store
import workers
from team import CHOICES, DECIDE, TEAM, WRITE

MAX_CALLS = 8                                # sub-agent calls in one run, the review included
ORDER = ("invoice", "sap", "policy")         # the route when no model decides


class State(TypedDict):
    run_id: int
    question: str
    invoice_id: int | None
    rules: str                                     # decision and findings from the app, read by code
    facts: Annotated[list[dict], operator.add]     # {"agent", "text"}: every answer that came back
    next: str
    task: str
    draft: str
    review: str
    rewritten: bool


def briefing(state):
    about = f"\nThe question is about the invoice with invoice_id {state['invoice_id']}." if state["invoice_id"] else ""
    if state["rules"]:
        about += f"\nDecision of the app. It is always right, never contradict it:\n{state['rules']}"
    facts = "\n\n".join(f"[{TEAM[f['agent']].title}]\n{f['text']}" for f in state["facts"])
    return f"Question: {state['question']}{about}\n\nFacts so far:\n{facts or 'none'}"


def rules(state):
    """The rules in the database decide about an invoice, not a model. So their result is read first and given to every agent."""
    return {"rules": workers.invoice_result(state["run_id"], state["invoice_id"]) if state["invoice_id"] else ""}


def supervisor(state):
    """Decides which sub-agent works next. The code, not the model, holds the limits."""
    visits = [f["agent"] for f in state["facts"]]
    missing = [a for a in ORDER if a not in visits]
    if len(visits) >= MAX_CALLS - 1:
        return {"next": "write"}
    plan = {"next": missing[0] if missing else "answer", "task": state["question"]}
    with store.step(state["run_id"], "supervisor", "decision", "Choose the next agent", briefing(state)) as step:
        if workers.MODEL != "none":
            text = workers.think(DECIDE, briefing(state), step)
            try:
                choice = json.loads(text[text.index("{"):text.rindex("}") + 1])
                # At most two visits per agent, one for Genie because each question costs money, and no answer before the first fact.
                if (choice["next"] in CHOICES and visits.count(choice["next"]) < (1 if choice["next"] == "analytics" else 2)) or (choice["next"] == "answer" and visits):
                    plan = {"next": choice["next"], "task": str(choice.get("task") or state["question"])}
            except (ValueError, KeyError, TypeError):
                pass                                # no usable JSON: keep the fixed route
        step.output = plan
    return {"next": "write" if plan["next"] == "answer" else plan["next"], "task": plan["task"]}


def sub_agent(key):
    def run(state):
        task = f"Task: {state['task']}\n\n{briefing(state)}"
        return {"facts": [{"agent": key, "text": workers.work(state["run_id"], key, task, state)}]}
    return run


def write(state):
    again = bool(state.get("review"))
    with store.step(state["run_id"], "supervisor", "answer", "Correct the answer" if again else "Write the answer", briefing(state)) as step:
        if workers.MODEL == "none":
            step.output = ("No language model is connected, so these are the collected facts and not a written answer.\n\n"
                           + "\n\n".join(f"{TEAM[f['agent']].title}: {f['text']}" for f in state["facts"]))
        else:
            notes = f"\n\nYour draft:\n{state['draft']}\n\nThe review found:\n{state['review']}\nCorrect the draft." if again else ""
            workers.think(WRITE, briefing(state) + notes, step)
        return {"draft": step.output, "rewritten": again}


def review(state):
    task = f"{briefing(state)}\n\nDraft:\n{state['draft']}"
    return {"review": workers.work(state["run_id"], "review", task, state)}


def build(checkpointer=None):
    graph = StateGraph(State)
    graph.add_node("rules", rules)
    graph.add_node("supervisor", supervisor)
    for key in CHOICES:
        graph.add_node(key, sub_agent(key))
        graph.add_edge(key, "supervisor")
    graph.add_node("write", write)
    graph.add_node("check", review)
    graph.add_edge(START, "rules")
    graph.add_edge("rules", "supervisor")
    graph.add_conditional_edges("supervisor", lambda s: s["next"], [*CHOICES, "write"])
    # Without a model there is no text to review. A corrected answer is not reviewed a second time.
    graph.add_conditional_edges("write", lambda s: END if s["rewritten"] or workers.MODEL == "none" else "check", ["check", END])
    graph.add_conditional_edges("check", lambda s: END if s["review"].lstrip(" *#").upper().startswith("OK") else "write", ["write", END])
    return graph.compile(checkpointer=checkpointer)
