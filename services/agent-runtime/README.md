# agent-runtime

Python gRPC server that hosts LangGraph agents for AgentMesh.

```bash
uv sync                                  # creates .venv, installs agentmesh-bus from ../../packages/bus
DEMO_MODE=1 uv run pytest                # 39 offline tests: stub LLM, in-memory bus and checkpointer
uv run python -m agentmesh_runtime       # gRPC server on :50051
uv run python -m scripts.gen_proto       # regenerate stubs after editing proto/agentmesh/v1/agent.proto
```

Layout:

```
agentmesh_runtime/
  config.py          env settings (pydantic-settings)
  llm.py             provider abstraction: stub | openinfer | ollama | groq | gemini | openrouter
  context.py         context-window budgeting (trim messages by token count)
  agents/            registry + researcher / writer / reviewer graphs, traced nodes
  memory/            embeddings (stub, OpenAI-compatible, sentence-transformers) + pgvector store
  runs/              run engine: streams RunEvents, recovers runs from the checkpoint after a
                     restart, cancels, enforces token budgets; run store (a cache); checkpointer
  server.py          grpc.aio AgentService implementation
  proto_gen/         generated stubs (committed)
```

RPCs: `ListAgents`, `StartRun` (stream, optional `max_total_tokens`), `ResumeRun` (stream,
`last_seq`), `GetRun`, `CancelRun`. Settings worth knowing: `DEMO_MODE`, `LLM_PROVIDER`,
`LLM_MODEL`, `DATABASE_URL` (Postgres checkpointer; without it runs cannot survive a restart),
`BUS_URL`, `CONTEXT_BUDGET_TOKENS`, `RUN_MAX_TOTAL_TOKENS`. See ADR-0006 and ADR-0007.
