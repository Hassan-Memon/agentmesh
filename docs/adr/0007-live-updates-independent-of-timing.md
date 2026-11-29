# ADR-0007: Live updates must not depend on startup order or join timing

- Status: accepted
- Date: 2026-11-29
- Deciders: Hassan Memon

## Context and problem statement

The first run of the full Compose stack with a real model showed runs stuck at "Running" in
the dashboard while the runtime had finished them in about a second. Three separate causes
combined:

1. The runtime connected to RabbitMQ once at startup. After a restart of all containers it
   started two seconds before the broker, the connect failed, and it fell back to an
   in-process bus for the rest of its life. The gateway was connected to RabbitMQ, so it had
   switched off its direct WebSocket relay (ADR-0002) and waited for broker events that were
   never published.
2. A Socket.IO room delivers only what is emitted after you join. A fast run could finish
   before the run page had joined, so it never received `DONE`. The page fetched the run
   once on connect and never again.
3. Over the bus the browser can receive `DONE` before the gateway has written the output to
   Postgres. The page's refetch then returned `RUNNING` with no output.

Unit tests passed throughout; each bug needed the real topology to show.

## Decision drivers

- No component may need a particular startup order to work correctly.
- The dashboard must reach the true final state of a run however late it connects.
- Keep ADR-0002's single relay path (no duplicate WebSocket emission from the gateway).
- No new services.

## Considered options

For the bus: (a) fail the runtime when the broker is down and let Docker restart it;
(b) retry a fixed number of times at startup; (c) publish in-process while retrying in the
background, then switch over.

For the page: (a) poll only; (b) have the gateway replay the event log on `join`;
(c) after the join is acknowledged, fetch the event log once and merge by `seq`, plus a slow
poll until the run is terminal, and apply status from events.

## Decision outcome

**Bus: option (c).** `ReconnectingBus` in `packages/bus` wraps the RabbitMQ (or Kafka) bus.
`connect()` never raises; on failure it publishes to an in-process fallback and retries with
backoff from 1 s to 15 s. Option (a) turns a cosmetic outage into a crash loop and loses the
gRPC path that still works; option (b) only moves the race.

**Page: option (c).** `live-run.tsx` emits `join` with an ack callback; on ack it fetches the
persisted events and the run, merging by `seq`. Ordering makes this complete: everything
emitted after the join arrives live, everything before is in the log. A 4 s poll while the run
is not terminal covers dropped sockets. Status, output and errors are applied directly from
`DONE`, `FAILED`, `BUDGET_EXCEEDED` and `CANCELLED` events, and a refetch can never move a
terminal run back to a non-terminal status. Option (b) would put replay logic in the gateway
for every client; option (a) alone makes every update up to 4 s late.

### Consequences

Good:

- Restarting everything in any order works; verified by starting the runtime with RabbitMQ
  stopped and then starting RabbitMQ.
- The run page shows the final state within about 0.3 s of the event, measured in a headless
  browser, and is correct even if it opens after the run finished.
- The Cloudflare demo gained the ack behaviour in its simulated socket, so both paths share
  the logic.

Bad:

- Events published while the broker is unreachable never reach the bus (they still reach the
  gateway over gRPC and are persisted). Consumers other than the gateway miss them.
- The poll adds one small request every 4 s per open, unfinished run page.

## Verification

`packages/bus/tests/test_reconnecting_bus.py` (3 tests), the full Compose stack with RabbitMQ
stopped then started, and browser checks of researcher, reviewer approval, budget and cancel
against both the real stack and the demo build. See the 29 November entries in CHANGELOG.md.
