"""Run engine: executes a graph for a run and turns what happens into RunEvents.

One function (`_stream`) handles both StartRun and ResumeRun. The only difference is the
input: a fresh state dict, or `Command(resume=...)` which tells LangGraph to continue the
thread from its last checkpoint.

Three guarantees live here and nowhere else (see docs/adr/0006-cancel-budget-recovery.md):

* Recovery. The in-memory RunStore is a cache. When it misses (the runtime restarted),
  `lookup()` rebuilds the record from the LangGraph checkpoint, so ResumeRun and GetRun keep
  working across restarts as long as the checkpointer is Postgres.
* Cancellation. `cancel_run()` flags the record and cancels the asyncio task driving the
  graph. The stream ends with a CANCELLED event; the checkpoint is left for inspection.
* Budget. Every TOKEN_USAGE report is summed; passing `max_total_tokens` raises inside the
  stream, the graph is closed (no further node runs) and a BUDGET_EXCEEDED event ends the run.

Event dicts produced here have the same field names as the proto RunEvent (snake_case) so
the gRPC server can map them 1:1 and the bus consumer in the gateway can read them as JSON.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Any

from agentmesh_bus import EventBus
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from ..agents.registry import AgentDeps, AgentSpec, get_agent, list_agents
from .store import (
    STATUS_CANCELLED,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_REJECTED,
    STATUS_RUNNING,
    STATUS_WAITING_APPROVAL,
    RunRecord,
    RunStore,
)

log = logging.getLogger(__name__)

CUSTOM_TYPE_MAP = {
    "node_started": "NODE_STARTED",
    "node_finished": "NODE_FINISHED",
    "node_failed": "LOG",
    "token_usage": "TOKEN_USAGE",
    "tool_call": "TOOL_CALL",
    "tool_result": "TOOL_RESULT",
    "log": "LOG",
}

# Without a `last_seq` from the caller, a recovered run continues numbering from a gap so
# new events never collide with ones the gateway already stored. One graph step emits at
# most four events (start, finish, usage, plus a run-level one), so this is generous.
_RECOVERY_SEQ_GAP_PER_STEP = 16


class BudgetExceeded(Exception):
    """Raised inside the stream when cumulative usage passes the run's cap."""


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


class RunEngine:
    def __init__(
        self,
        deps: AgentDeps,
        checkpointer: BaseCheckpointSaver[Any],
        bus: EventBus,
        store: RunStore,
    ) -> None:
        self.deps = deps
        self.checkpointer = checkpointer
        self.bus = bus
        self.store = store
        self._graphs: dict[str, CompiledStateGraph] = {}

    # ----------------------------------------------------------------- public API

    async def start_run(
        self,
        run_id: str,
        agent: str,
        input_text: str,
        metadata: dict[str, str] | None = None,
        max_total_tokens: int = 0,
    ) -> AsyncIterator[dict[str, Any]]:
        spec = get_agent(agent)  # raises KeyError for unknown agents
        limit = self.deps.settings.run_max_input_chars
        if len(input_text) > limit:
            raise ValueError(f"input is {len(input_text)} characters; the limit is {limit}")
        record = self.store.create(run_id, agent, metadata)
        record.max_total_tokens = int(max_total_tokens or self.deps.settings.run_max_total_tokens or 0)
        initial_state = {
            "run_id": run_id,
            "agent": agent,
            "input": input_text,
            "metadata": dict(metadata or {}),
            "max_total_tokens": record.max_total_tokens,
        }
        async for event in self._stream(spec, record, initial_state, started_type="RUN_STARTED"):
            yield event

    async def resume_run(
        self,
        run_id: str,
        approved: bool,
        feedback: str = "",
        resume_payload: dict[str, Any] | None = None,
        last_seq: int = 0,
    ) -> AsyncIterator[dict[str, Any]]:
        record = await self.lookup(run_id, last_seq=last_seq)
        if record is None:
            raise KeyError(f"unknown run {run_id!r}")
        if record.status != STATUS_WAITING_APPROVAL:
            raise ValueError(f"run {run_id} is {record.status}, not waiting for approval")
        spec = get_agent(record.agent)
        decision = {"approved": approved, "feedback": feedback, **(resume_payload or {})}
        async for event in self._stream(
            spec, record, Command(resume=decision), started_type="RESUMED", started_payload=decision
        ):
            yield event

    async def cancel_run(self, run_id: str, reason: str = "") -> RunRecord:
        """Request cancellation. Returns the record; status is CANCELLED once the run has stopped.

        RUNNING: the driving task is cancelled; `_stream` emits CANCELLED on its way out.
        WAITING_APPROVAL: nothing is running, so the record is finalised here and the event
        goes to the bus only (there is no open gRPC stream to carry it).
        Terminal: no-op, so retries and double clicks are harmless.
        """
        record = await self.lookup(run_id)
        if record is None:
            raise KeyError(f"unknown run {run_id!r}")
        if record.is_terminal:
            return record
        record.cancel_requested = True
        record.cancel_reason = reason
        task = record.task
        if task is not None and not task.done():
            task.cancel()
            return record
        record.status = STATUS_CANCELLED
        record.interrupt = None
        await self._emit(record, "CANCELLED", payload={"reason": reason, "while": "waiting_approval"})
        return record

    async def lookup(self, run_id: str, *, last_seq: int = 0) -> RunRecord | None:
        """The store's view of a run, rebuilt from the checkpoint if this process never saw it."""
        record = self.store.get(run_id)
        if record is not None:
            return record
        return await self.recover(run_id, last_seq=last_seq)

    async def recover(self, run_id: str, *, last_seq: int = 0) -> RunRecord | None:
        """Rebuild a RunRecord from the LangGraph checkpoint for `run_id` (thread_id == run_id).

        Returns None when the checkpointer has never seen the thread. The agent name is read
        from state, so the checkpoint must have been written by this version or later.
        """
        config = {"configurable": {"thread_id": run_id}}
        specs = list_agents()
        if not specs:
            return None
        # Any graph can read the thread: every agent shares AgentState, and the checkpoint is
        # keyed by thread id alone. Use the first one to discover which agent owns the run.
        probe = await self.graph_for(specs[0]).aget_state(config)
        values = probe.values if probe is not None else {}
        agent = values.get("agent") if isinstance(values, dict) else None
        if not agent:
            return None
        try:
            spec = get_agent(agent)
        except KeyError:
            log.warning("run %s belongs to unknown agent %r; cannot recover", run_id, agent)
            return None
        graph = self.graph_for(spec)
        snapshot = await graph.aget_state(config)
        values = snapshot.values or {}

        record = self.store.create(run_id, agent, values.get("metadata") or {})
        record.recovered = True
        record.max_total_tokens = int(values.get("max_total_tokens") or 0)
        record.add_usage(values.get("usage") or {})
        step = int((snapshot.metadata or {}).get("step", 0) or 0)
        record.seq = int(last_seq) if last_seq > 0 else (step + 1) * _RECOVERY_SEQ_GAP_PER_STEP

        interrupts = [i for t in (snapshot.tasks or ()) for i in (getattr(t, "interrupts", None) or ())]
        output = values.get("output") or {}
        if interrupts:
            value = interrupts[0].value
            record.interrupt = value if isinstance(value, dict) else {"value": value}
            record.status = STATUS_WAITING_APPROVAL
        elif snapshot.next:
            # Checkpoint exists but the graph was mid-flight when the process died.
            record.status = STATUS_FAILED
            record.error = "runtime restarted while the run was in progress"
        elif output:
            record.output = output
            record.status = STATUS_REJECTED if output.get("status") == "rejected" else STATUS_COMPLETED
        else:
            record.status = STATUS_FAILED
            record.error = "checkpoint has no pending step and no output"
        log.info("recovered run %s (%s) from checkpoint: %s", run_id, agent, record.status)
        return record

    def graph_for(self, spec: AgentSpec) -> CompiledStateGraph:
        if spec.name not in self._graphs:
            self._graphs[spec.name] = spec.build_graph(self.deps).compile(checkpointer=self.checkpointer)
        return self._graphs[spec.name]

    # ----------------------------------------------------------------- internals

    async def _stream(
        self,
        spec: AgentSpec,
        record: RunRecord,
        graph_input: Any,
        *,
        started_type: str,
        started_payload: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        graph = self.graph_for(spec)
        # thread_id == run_id: the checkpointer keys state by thread, so a run can be resumed later.
        config = {"configurable": {"thread_id": record.run_id}}

        record.status = STATUS_RUNNING
        record.interrupt = None
        record.task = asyncio.current_task()
        yield await self._emit(
            record, started_type, payload=started_payload or {"input": _preview(graph_input)}
        )

        try:
            interrupted = False
            # aclosing(): leaving the loop early (budget, cancel, error) closes the LangGraph
            # stream right away, which cancels its in-flight node instead of leaking it.
            async with aclosing(
                graph.astream(graph_input, config=config, stream_mode=["custom", "updates"])
            ) as stream:
                async for mode, chunk in stream:
                    if mode == "custom":
                        event = await self._from_custom(record, chunk)
                        if event:
                            yield event
                        if event and event["usage"] and record.over_budget():
                            raise BudgetExceeded(
                                f"token budget exceeded: {record.usage['total_tokens']} "
                                f"> {record.max_total_tokens}"
                            )
                    elif mode == "updates" and isinstance(chunk, dict) and "__interrupt__" in chunk:
                        interrupted = True
                        interrupts = chunk["__interrupt__"]
                        value = interrupts[0].value if interrupts else {}
                        record.interrupt = value if isinstance(value, dict) else {"value": value}
                        record.status = STATUS_WAITING_APPROVAL
                        node = str(record.interrupt.get("node") or "human_approval")
                        yield await self._emit(record, "INTERRUPT", node=node, payload=record.interrupt)

            if interrupted:
                return

            snapshot = await graph.aget_state(config)
            output = snapshot.values.get("output") or {}
            record.output = output
            record.status = STATUS_REJECTED if output.get("status") == "rejected" else STATUS_COMPLETED
            yield await self._emit(
                record, "DONE", payload={"output": output, "status": record.status}, usage=record.usage
            )
        except BudgetExceeded as exc:
            record.status = STATUS_FAILED
            record.error = str(exc)
            yield await self._emit(
                record,
                "BUDGET_EXCEEDED",
                payload={
                    "error": str(exc),
                    "max_total_tokens": record.max_total_tokens,
                    "total_tokens": record.usage["total_tokens"],
                },
                usage=record.usage,
            )
        except asyncio.CancelledError:
            if not record.cancel_requested:
                # The gRPC client went away (or the server is shutting down). Not a user
                # cancel: leave the status alone so a resume/recover can decide later.
                raise
            task = asyncio.current_task()
            if task is not None:
                task.uncancel()
            record.status = STATUS_CANCELLED
            record.interrupt = None
            yield await self._emit(
                record,
                "CANCELLED",
                payload={"reason": record.cancel_reason, "while": "running"},
                usage=record.usage,
            )
        except Exception as exc:  # noqa: BLE001 - surface every failure as an event
            log.exception("run %s failed", record.run_id)
            record.status = STATUS_FAILED
            record.error = str(exc)
            yield await self._emit(record, "FAILED", payload={"error": str(exc)})
        finally:
            record.task = None

    async def _from_custom(self, record: RunRecord, chunk: Any) -> dict[str, Any] | None:
        if not isinstance(chunk, dict) or "type" not in chunk:
            return None
        kind = CUSTOM_TYPE_MAP.get(chunk["type"])
        if kind is None:
            return None
        payload = {k: v for k, v in chunk.items() if k not in {"type", "node", "usage"}}
        usage = chunk.get("usage")
        if usage:
            record.add_usage(usage)
        return await self._emit(record, kind, node=chunk.get("node", ""), payload=payload, usage=usage)

    async def _emit(
        self,
        record: RunRecord,
        kind: str,
        *,
        node: str = "",
        payload: dict[str, Any] | None = None,
        usage: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        event = {
            "run_id": record.run_id,
            "agent": record.agent,
            "type": kind,
            "node": node,
            "seq": record.next_seq(),
            "timestamp": _now(),
            "payload": payload or {},
            "usage": usage,
            "metadata": record.metadata,
            "status": record.status,
        }
        self.store.append_event(record, event)
        try:
            await self.bus.publish(f"run.{record.run_id}.{kind.lower()}", event)
        except Exception:  # noqa: BLE001 - the bus is observability, never the critical path
            log.warning("bus publish failed for run %s (%s)", record.run_id, kind, exc_info=True)
        return event


def _preview(graph_input: Any) -> str:
    if isinstance(graph_input, dict):
        text = str(graph_input.get("input", ""))
    else:
        text = str(graph_input)
    return text if len(text) <= 200 else text[:197] + "..."
