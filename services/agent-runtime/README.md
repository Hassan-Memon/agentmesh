# agent-runtime

Python gRPC server that hosts LangGraph agents for AgentMesh.

```bash
uv sync                                  # creates .venv, installs agentmesh-bus from ../../packages/bus
DEMO_MODE=1 uv run pytest                # 94 offline tests: stub LLM, in-memory bus and checkpointer
uv run python -m agentmesh_runtime       # gRPC server on :50051
uv run python -m scripts.gen_proto       # regenerate stubs after editing proto/agentmesh/v1/agent.proto
uv run python -m scripts.eval_retrieval  # retrieval metrics per embedding model -> docs/evals/
RUN_EMBEDDING_EVAL=1 uv run pytest tests/test_evals.py   # also gate on the local embedding model
```

Layout:

```
agentmesh_runtime/
  config.py          env settings (pydantic-settings), including every fixed limit
  llm.py             provider abstraction: stub | openinfer | ollama | groq | gemini | openrouter;
                     the stub can make tool calls, so the tool loop runs offline
  context.py         context-window budgeting (trim messages by token count)
  agents/            registry + researcher / writer / reviewer / engineer graphs, traced nodes;
                     engineer.py is the bounded think/act tool loop with approval before writes
  tools/             ToolSpec + ToolExecutor (validation, timeout, retry policy, idempotency keys,
                     output cap); knowledge_search, calculator, record_note; the notes store
  memory/            embeddings (stub, fastembed, gemini, OpenAI-compatible, sentence-transformers),
                     chunking, pgvector store (one table per model), KnowledgeService
  evals/             golden retrieval set and the hit@k / MRR / nDCG harness
  runs/              run engine: streams RunEvents, recovers runs from the checkpoint after a
                     restart, cancels, enforces token budgets; run store (a cache); checkpointer
  server.py          grpc.aio AgentService implementation
  proto_gen/         generated stubs (committed)
```

RPCs: `ListAgents`, `StartRun` (stream, optional `max_total_tokens`), `ResumeRun` (stream,
`last_seq`), `GetRun`, `CancelRun`, `ListTools`, `IngestDocument`, `SearchKnowledge`,
`GetKnowledgeStats`.

Settings worth knowing: `DEMO_MODE`, `LLM_PROVIDER`, `LLM_MODEL`, `EMBEDDINGS_PROVIDER`
(`fastembed` local by default, `gemini` free tier), `DATABASE_URL` (Postgres checkpointer,
pgvector and the notes table; without it runs cannot survive a restart), `BUS_URL`,
`CONTEXT_BUDGET_TOKENS`, `RUN_MAX_TOTAL_TOKENS`, and the limits listed in `.env.example`.
See ADR-0006 (cancel, budget, recovery), ADR-0008 (tools) and ADR-0009 (retrieval).
