"""Exercise the real gRPC surface over loopback with an in-process server."""

import json

import grpc
import pytest

from agentmesh_runtime.bootstrap import Runtime
from agentmesh_runtime.proto_gen import agent_pb2, agent_pb2_grpc
from agentmesh_runtime.server import create_server


@pytest.fixture
async def stub(runtime: Runtime):
    server, port = await create_server(runtime.engine, "127.0.0.1:0")
    await server.start()
    async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
        yield agent_pb2_grpc.AgentServiceStub(channel)
    await server.stop(grace=None)


async def test_list_agents(stub) -> None:
    resp = await stub.ListAgents(agent_pb2.ListAgentsRequest())
    names = {a.name: a for a in resp.agents}
    assert set(names) == {"researcher", "writer", "reviewer", "engineer", "lead"}
    assert names["reviewer"].requires_approval is True
    assert "rag" in names["researcher"].capabilities


async def test_start_run_streams_events_and_get_run_reports_completion(stub) -> None:
    req = agent_pb2.StartRunRequest(run_id="g1", agent="writer", input="hello", metadata={"tenant": "t1"})
    events = [e async for e in stub.StartRun(req)]
    assert events[0].type == agent_pb2.RUN_STARTED
    assert events[-1].type == agent_pb2.DONE
    assert events[-1].metadata["tenant"] == "t1"
    assert json.loads(events[-1].payload_json)["output"]["draft"]
    assert events[-1].usage.total_tokens > 0

    run = await stub.GetRun(agent_pb2.GetRunRequest(run_id="g1"))
    assert run.status == agent_pb2.RUN_STATUS_COMPLETED
    assert json.loads(run.output_json)["outline"]


async def test_hitl_round_trip_over_grpc(stub) -> None:
    start = [
        e async for e in stub.StartRun(agent_pb2.StartRunRequest(run_id="g2", agent="reviewer", input="txt"))
    ]
    assert start[-1].type == agent_pb2.INTERRUPT
    waiting = await stub.GetRun(agent_pb2.GetRunRequest(run_id="g2"))
    assert waiting.status == agent_pb2.RUN_STATUS_WAITING_APPROVAL
    assert json.loads(waiting.interrupt_json)["question"]

    resumed = [
        e
        async for e in stub.ResumeRun(
            agent_pb2.ResumeRunRequest(
                run_id="g2", approved=True, resume_payload_json='{"approved_by": "qa"}'
            )
        )
    ]
    assert resumed[-1].type == agent_pb2.DONE
    out = json.loads(resumed[-1].payload_json)["output"]
    assert out["status"] == "approved" and out["approved_by"] == "qa"


async def test_error_status_codes(stub) -> None:
    with pytest.raises(grpc.aio.AioRpcError) as exc:
        [e async for e in stub.StartRun(agent_pb2.StartRunRequest(run_id="g3", agent="missing", input="x"))]
    assert exc.value.code() == grpc.StatusCode.NOT_FOUND

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.GetRun(agent_pb2.GetRunRequest(run_id="never"))
    assert exc.value.code() == grpc.StatusCode.NOT_FOUND

    [e async for e in stub.StartRun(agent_pb2.StartRunRequest(run_id="g4", agent="writer", input="x"))]
    with pytest.raises(grpc.aio.AioRpcError) as exc:
        [e async for e in stub.ResumeRun(agent_pb2.ResumeRunRequest(run_id="g4", approved=True))]
    assert exc.value.code() == grpc.StatusCode.FAILED_PRECONDITION


async def test_cancel_run_over_grpc(stub) -> None:
    start = [
        e async for e in stub.StartRun(agent_pb2.StartRunRequest(run_id="g5", agent="reviewer", input="txt"))
    ]
    assert start[-1].type == agent_pb2.INTERRUPT
    cancelled = await stub.CancelRun(agent_pb2.CancelRunRequest(run_id="g5", reason="changed my mind"))
    assert cancelled.status == agent_pb2.RUN_STATUS_CANCELLED
    # idempotent
    again = await stub.CancelRun(agent_pb2.CancelRunRequest(run_id="g5"))
    assert again.status == agent_pb2.RUN_STATUS_CANCELLED
    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.CancelRun(agent_pb2.CancelRunRequest(run_id="missing"))
    assert exc.value.code() == grpc.StatusCode.NOT_FOUND


async def test_budget_over_grpc(stub) -> None:
    events = [
        e
        async for e in stub.StartRun(
            agent_pb2.StartRunRequest(run_id="g6", agent="writer", input="x", max_total_tokens=1)
        )
    ]
    assert events[-1].type == agent_pb2.BUDGET_EXCEEDED
    run = await stub.GetRun(agent_pb2.GetRunRequest(run_id="g6"))
    assert run.status == agent_pb2.RUN_STATUS_FAILED
    assert "budget" in run.error


async def test_list_tools_declares_side_effects_and_schemas(stub) -> None:
    resp = await stub.ListTools(agent_pb2.ListToolsRequest())
    tools = {t.name: t for t in resp.tools}
    assert set(tools) == {"knowledge_search", "calculator", "record_note"}
    assert tools["record_note"].side_effect and tools["record_note"].requires_approval
    assert not tools["calculator"].side_effect
    assert "expression" in json.loads(tools["calculator"].parameters_json)["properties"]


async def test_ingest_search_and_stats_over_grpc(stub) -> None:
    doc = agent_pb2.IngestDocumentRequest(
        title="Deploy guide",
        source="docs/deploy.md",
        text="# Deploy\n\n## Database\n\nPostgres with pgvector runs on the Neon free tier.",
    )
    first = await stub.IngestDocument(doc)
    assert (first.outcome, first.chunks, first.source) == ("inserted", 1, "docs/deploy.md")
    assert (await stub.IngestDocument(doc)).outcome == "unchanged"

    query = "Postgres with pgvector on the Neon free tier"
    found = await stub.SearchKnowledge(agent_pb2.SearchKnowledgeRequest(query=query, k=2))
    assert found.hits[0].source == "docs/deploy.md" and found.hits[0].heading == "Deploy > Database"
    assert found.hits[0].score > found.min_score > 0
    assert found.embedding_model == "stub:hash-128" and found.duration_ms >= 0

    strict = await stub.SearchKnowledge(
        agent_pb2.SearchKnowledgeRequest(query=query, min_score=0.999, has_min_score=True)
    )
    assert len(strict.hits) == 0

    stats = await stub.GetKnowledgeStats(agent_pb2.GetKnowledgeStatsRequest())
    assert stats.documents == 7 and stats.chunks == 7  # six seeds plus this one
    assert stats.embedding_dim == 128 and stats.store == "InMemorySemanticMemory"
    limits = json.loads(stats.limits_json)
    assert limits["max_document_chars"] == 50_000 and limits["run_max_input_chars"] == 8000


async def test_limits_map_to_grpc_status_codes(stub) -> None:
    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.IngestDocument(agent_pb2.IngestDocumentRequest(title="Big", text="x" * 50_001))
    assert exc.value.code() == grpc.StatusCode.RESOURCE_EXHAUSTED
    assert "limit is 50000" in exc.value.details()

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.IngestDocument(agent_pb2.IngestDocumentRequest(title="", text="x"))
    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await stub.SearchKnowledge(agent_pb2.SearchKnowledgeRequest(query="q" * 501))
    assert exc.value.code() == grpc.StatusCode.RESOURCE_EXHAUSTED

    with pytest.raises(grpc.aio.AioRpcError) as exc:
        too_long = agent_pb2.StartRunRequest(run_id="g7", agent="writer", input="x" * 8001)
        [e async for e in stub.StartRun(too_long)]
    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT


async def test_tool_events_and_tool_approval_over_grpc(stub) -> None:
    task = "Compute 6 * 7. How does the event bus work? Save a note."
    request = agent_pb2.StartRunRequest(run_id="g8", agent="engineer", input=task)
    start = [e async for e in stub.StartRun(request)]
    kinds = [e.type for e in start]
    assert agent_pb2.TOOL_CALL in kinds and agent_pb2.TOOL_RESULT in kinds
    assert start[-1].type == agent_pb2.INTERRUPT and start[-1].node == "act"
    assert json.loads(start[-1].payload_json)["tool_calls"][0]["name"] == "record_note"

    resumed = [e async for e in stub.ResumeRun(agent_pb2.ResumeRunRequest(run_id="g8", approved=True))]
    assert resumed[-1].type == agent_pb2.DONE
    output = json.loads(resumed[-1].payload_json)["output"]
    assert "42" in output["answer"]
    assert [c["tool"] for c in output["tool_calls"]] == ["knowledge_search", "calculator", "record_note"]
