# Retrieval evaluation report

Generated 2026-11-29 15:01 UTC by `uv run python -m scripts.eval_retrieval` (services/agent-runtime). Do not edit by hand; re-run the script.

**Corpus:** 19 documents from `docs/` (175 chunks after chunking). **Golden set:** 34 questions with their relevant documents, plus off-topic questions for calibrating the relevance floor (`agentmesh_runtime/evals/golden_retrieval.json`). Every backend goes through the same ingestion path as production: same chunker, same title-prefixed chunks.

## Results

| Embedding model | dim | hit@1 | hit@5 | recall@5 | MRR | nDCG@5 | query p50 | ingest |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `stub:hash-128` | 128 | 0.265 | 0.676 | 0.583 | 0.423 | 0.406 | 3.0 ms | 0.03 s |
| `fastembed:BAAI/bge-small-en-v1.5` | 384 | 0.765 | 0.941 | 0.887 | 0.854 | 0.827 | 35.7 ms | 30.0 s |
| `gemini:gemini-embedding-001:768` | 768 | 0.941 | 1.000 | 0.976 | 0.971 | 0.945 | 406.2 ms | 121.17 s |

Metrics are at document level: the chunk ranking is collapsed to one entry per source document, at its best chunk's position. hit@1 is whether the top document is relevant; hit@5 whether any of the top 5 is; recall@5 the share of relevant documents found; MRR and nDCG reward ranking them early. Latency is embedding the query plus an exact in-memory scan, on this machine.

## Relevance floor

Similarity scores are not comparable across models, so each model needs its own floor. The table shows, per model, the highest top-1 score an off-topic question reached, the lowest top-1 score among correctly answered questions, and the floor that best separates them.

| Embedding model | off-topic max | correct min | best floor | off-topic rejected | correct kept | configured default |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `stub:hash-128` | 0.500 | 0.348 | 0.336 | 50% | 100% | 0.05 |
| `fastembed:BAAI/bge-small-en-v1.5` | 0.500 | 0.611 | 0.526 | 100% | 100% | 0.55 |
| `gemini:gemini-embedding-001:768` | 0.466 | 0.594 | 0.489 | 100% | 100% | 0.55 |

## Misses

**`stub:hash-128`**: 11 of 34 questions had no relevant document in the top 5.

- "Why did we pick a binary RPC protocol instead of JSON over HTTP for calls between services?" returned `prisma.md`, `websockets-vs-sse-vs-webrtc.md`, `langgraph-interrupts-and-checkpoints.md`
- "How does the TypeScript service call the Python one without a code generation step?" returned `0003-nest-gateway-python-agents.md`, `context-window-budgeting.md`, `0005-human-in-the-loop-design.md`
- "Which message queue is used out of the box, and can it be swapped for another?" returned `positioning.md`, `grpc-and-protobuf.md`, `websockets-vs-sse-vs-webrtc.md`
- "At what point should I move to a log-based streaming platform?" returned `0005-human-in-the-loop-design.md`, `0007-live-updates-independent-of-timing.md`, `positioning.md`
- "Why are the API layer and the agents written in two different programming languages?" returned `0001-grpc-between-gateway-and-agents.md`, `0007-live-updates-independent-of-timing.md`, `context-window-budgeting.md`
- "What does a service do if the broker is not up yet when it boots?" returned `positioning.md`, `grpc-and-protobuf.md`, `0005-human-in-the-loop-design.md`
- "Which SQL operator measures the angle between two embeddings?" returned `0003-nest-gateway-python-agents.md`, `0001-grpc-between-gateway-and-agents.md`, `langgraph-interrupts-and-checkpoints.md`
- "How are services wired together in the gateway framework, for someone used to FastAPI?" returned `prisma.md`, `0003-nest-gateway-python-agents.md`, `0001-grpc-between-gateway-and-agents.md`
- "How does dark mode avoid a flash when the page loads?" returned `0006-cancel-budget-recovery.md`, `context-window-budgeting.md`, `websockets-vs-sse-vs-webrtc.md`
- "How do I check that a deployment actually works?" returned `langgraph-interrupts-and-checkpoints.md`, `message-brokers-and-delivery-guarantees.md`, `positioning.md`
- "How does the frontend learn the backend address at build time versus at run time?" returned `0007-live-updates-independent-of-timing.md`, `websockets-vs-sse-vs-webrtc.md`, `0005-human-in-the-loop-design.md`

**`fastembed:BAAI/bge-small-en-v1.5`**: 2 of 34 questions had no relevant document in the top 5.

- "At what point should I move to a log-based streaming platform?" returned `websockets-vs-sse-vs-webrtc.md`, `0007-live-updates-independent-of-timing.md`, `positioning.md`
- "How are services wired together in the gateway framework, for someone used to FastAPI?" returned `0001-grpc-between-gateway-and-agents.md`, `deploy.md`, `nextjs-app-router.md`

**`gemini:gemini-embedding-001:768`**: 0 of 34 questions had no relevant document in the top 5.

## How to read this

- The hash baseline only matches shared words. The questions are paraphrased on purpose, so it is the floor any real model has to clear, and the gap is the value of real embeddings.
- A miss list is the work queue: each line is a question the system would answer without the right document in front of the model.
- `tests/test_evals.py` fails the build if the baseline drops below its recorded scores, so a change to chunking or ingestion that hurts retrieval is caught before it ships.
