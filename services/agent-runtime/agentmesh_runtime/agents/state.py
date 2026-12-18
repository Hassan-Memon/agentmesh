"""Shared graph state.

LangGraph state is a TypedDict; each node returns a partial dict that is merged into it.
Keys annotated with a reducer (`Annotated[type, fn]`) merge instead of overwrite:
`messages` appends, `usage` sums. Everything else is last-write-wins.

This state is the *short-term memory* of a run. Because every node result is written to a
checkpoint, the history of this state is also the run's *episodic memory*.
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

from .shared_state import apply_writes


def merge_usage(left: dict[str, int] | None, right: dict[str, int] | None) -> dict[str, int]:
    """Reducer: add token counts from each node into a running total."""
    left = left or {}
    right = right or {}
    keys = {"prompt_tokens", "completion_tokens", "total_tokens"}
    return {k: int(left.get(k, 0)) + int(right.get(k, 0)) for k in keys}


class AgentState(TypedDict, total=False):
    run_id: str
    # Registry name of the agent that owns this thread. Stored in the checkpoint so a
    # runtime that restarted can rebuild its run record from state alone (engine.recover).
    agent: str
    input: str
    metadata: dict[str, str]
    # Token cap for the run; persisted so a resume after restart still enforces it.
    max_total_tokens: int

    messages: Annotated[list[BaseMessage], add_messages]
    usage: Annotated[dict[str, int], merge_usage]

    # researcher
    context: list[dict[str, Any]]
    # writer
    outline: str
    draft: str
    # reviewer
    review: dict[str, Any]
    approval: dict[str, Any]

    # engineer: model/tool round trips used so far, and a record of every tool call
    tool_steps: int
    tool_log: Annotated[list[dict[str, Any]], operator.add]

    # Spend cap in USD for the run (0 = none); persisted like max_total_tokens.
    max_cost_usd: float
    # One record per model call (role, model actually served, tokens, cost, latency).
    spend: Annotated[list[dict[str, Any]], operator.add]

    # lead: the validated plan, the next task to run, one record per finished delegation,
    # the shared revisioned board (agents/shared_state.py) and the independent check.
    plan: dict[str, Any]
    # Who made the plan: script | script-router | model, or abstain when the admission gate
    # stopped a prepared workflow; and the workflow script used (if any).
    plan_route: str
    workflow: dict[str, Any]
    # The admission gate's final decision (agents/admission.py), and every decision made on
    # the way (the script route's, then the router's when it was asked).
    admission: dict[str, Any]
    admissions: list[dict[str, Any]]
    task_cursor: int
    delegations: Annotated[list[dict[str, Any]], operator.add]
    shared: Annotated[dict[str, Any], apply_writes]
    verification: dict[str, Any]

    # every agent ends by setting this
    output: dict[str, Any]
