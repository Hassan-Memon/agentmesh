# Architecture Decision Records

Short records in [MADR](https://adr.github.io/madr/) format. One decision per file, numbered,
never edited after acceptance (supersede with a new ADR instead).

| ADR | Title |
| --- | --- |
| [0001](0001-grpc-between-gateway-and-agents.md) | gRPC between the gateway and the agent runtime |
| [0002](0002-rabbitmq-default-kafka-optional.md) | RabbitMQ as the default event bus, Kafka behind the same interface |
| [0003](0003-nest-gateway-python-agents.md) | Nest.js for the gateway, Python for the agents |
| [0004](0004-postgres-checkpoints-and-pgvector-first.md) | Postgres checkpoints and pgvector first; dedicated vector DB later |
| [0005](0005-human-in-the-loop-design.md) | Human-in-the-loop via LangGraph interrupt() and a resumable run |
| [0006](0006-cancel-budget-recovery.md) | Cancellation, token budgets and recovery after a runtime restart |
| [0007](0007-live-updates-independent-of-timing.md) | Live updates must not depend on startup order or join timing |
| [0008](0008-typed-tools-approval-and-exactly-once-effects.md) | Typed tools, approval before writes, and exactly-once effects |
| [0009](0009-knowledge-ingestion-and-measured-relevance.md) | Real embeddings, idempotent ingestion, and relevance that is measured |
| [0010](0010-lead-specialist-model-roles-and-safe-continue.md) | Lead and specialist agents, model roles, cost budgets and safe continue |
| [0011](0011-decision-routing-prepared-workflows-and-small-model-roles.md) | Decision routing: prepared workflows, a router model, and small-model roles |
| [0012](0012-admission-boundary-for-prepared-workflows.md) | Admission boundary for prepared workflows |

Template for new records:

```markdown
# ADR-NNNN: Title

- Status: proposed | accepted | superseded by ADR-MMMM
- Date: YYYY-MM-DD
- Deciders: ...

## Context and problem statement
## Decision drivers
## Considered options
## Decision outcome
### Consequences
```
