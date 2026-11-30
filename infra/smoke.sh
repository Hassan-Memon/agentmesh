#!/usr/bin/env bash
# End-to-end smoke test against the running Compose stack (infra/docker-compose.yml).
#
#   docker compose -f infra/docker-compose.yml up --build -d
#   bash infra/smoke.sh
#
# It proves, through the gateway's public HTTP API and the real Postgres + RabbitMQ:
#   1. restart recovery : pause a reviewer run, restart the agent-runtime container, approve, done
#   2. cancellation     : cancel a waiting run; it ends CANCELLED and refuses approval
#   3. token budget     : a writer run with a 1-token cap ends FAILED with BUDGET_EXCEEDED
#   4. idempotency      : the same Idempotency-Key twice returns the same run id
#   5. knowledge API    : ingest is idempotent per source, search returns scored hits with
#                         provenance, an off-topic question returns nothing, limits return 400
#   6. tools + recovery : the engineer agent calculates and searches, pauses before a write,
#                         survives a runtime restart, and the note is written exactly once
#   7. tools + cancel   : cancelling while a write waits for approval writes nothing
#   8. tools + budget   : a 1-token cap stops the agent before any tool runs
#   9. lead + workflow  : a known operation runs from a prepared workflow: verified, zero model calls
#  10. lead + continue  : a budget stop, a runtime restart, then POST /runs/:id/continue finishes the
#                         run from its checkpoint without planning again
# Needs: bash, curl, docker, python3 (for JSON). No jq dependency.
set -euo pipefail

GW="${GATEWAY_URL:-http://localhost:4000}"
COMPOSE="${COMPOSE:-docker compose -f infra/docker-compose.yml}"
PY="${PYTHON:-python}"

# json 'EXPR'  : print a Python expression over the parsed body `d`
# pyjson 'CODE' : run multi-line Python over `d`
json() { "$PY" -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1]))" "$1"; }
pyjson() { "$PY" -c "import sys,json; d=json.load(sys.stdin); exec(sys.argv[1])" "$1"; }
post() { curl -sS -X POST "$GW$1" -H 'content-type: application/json' "${@:2}"; }
get() { curl -sS "$GW$1"; }

wait_status() { # run_id expected_status [timeout_s]
  local id="$1" want="$2" t="${3:-60}" s=""
  for ((i = 0; i < t * 2; i++)); do
    s=$(get "/runs/$id" | json 'd["status"]')
    [[ "$s" == "$want" ]] && return 0
    sleep 0.5
  done
  echo "  expected $want, got $s" >&2
  get "/runs/$id" >&2
  return 1
}

events() { get "/runs/$1/events" | json '" ".join(str(e["seq"]) + ":" + e["type"] for e in d)'; }

ok() { echo "  PASS $*"; }

echo "== gateway health"
# Right after `up` or a runtime restart the gateway's gRPC channel needs a few seconds to connect.
for ((i = 0; i < 90; i++)); do get /health 2>/dev/null | grep -q '"runtimeReachable":true' && break; sleep 1; done
get /health; echo

echo "== 1. restart recovery (reviewer: pause -> restart runtime -> approve)"
id=$(post /runs -d '{"agent":"reviewer","input":"Smoke test paragraph for the reviewer."}' | json 'd["id"]')
wait_status "$id" WAITING_APPROVAL
before=$(get "/runs/$id/events" | json 'len(d)')
echo "  run $id is WAITING_APPROVAL with $before events; restarting agent-runtime..."
$COMPOSE restart agent-runtime >/dev/null
for ((i = 0; i < 60; i++)); do
  if get /health | grep -q '"runtimeReachable":true'; then break; fi; sleep 1
done
sleep 2
post "/runs/$id/approve" -d '{"approved":true,"feedback":"approved after restart"}' >/dev/null
wait_status "$id" COMPLETED 90
echo "  events: $(events "$id")"
get "/runs/$id/events" | pyjson '
seqs=[e["seq"] for e in d]
assert seqs==sorted(seqs) and len(set(seqs))==len(seqs), seqs
assert seqs==list(range(1,len(seqs)+1)), ("gap or duplicate in seq", seqs)
types=[e["type"] for e in d]
assert "INTERRUPT" in types and "RESUMED" in types and types[-1]=="DONE", types
print("  seq 1..%d contiguous across the restart" % len(seqs))'
ok "resumed after restart; output.status = $(get "/runs/$id" | json 'd["output"]["status"]')"

echo "== 2. cancellation (reviewer waiting -> cancel)"
id=$(post /runs -d '{"agent":"reviewer","input":"To be cancelled."}' | json 'd["id"]')
wait_status "$id" WAITING_APPROVAL
post "/runs/$id/cancel" -d '{"reason":"smoke test"}' >/dev/null
wait_status "$id" CANCELLED 10
code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$GW/runs/$id/approve" -H 'content-type: application/json' -d '{"approved":true}')
[[ "$code" == "409" ]] || { echo "  approve after cancel returned $code, want 409" >&2; exit 1; }
# idempotent
post "/runs/$id/cancel" -d '{}' | json 'd["status"]' | grep -q CANCELLED
ok "cancelled; approve now 409; second cancel is a no-op"

echo "== 3. token budget (writer with maxTotalTokens=1)"
id=$(post /runs -d '{"agent":"writer","input":"Explain gRPC.","maxTotalTokens":1}' | json 'd["id"]')
wait_status "$id" FAILED 60
events "$id" | grep -q BUDGET_EXCEEDED || { echo "  no BUDGET_EXCEEDED event" >&2; events "$id" >&2; exit 1; }
ok "ended FAILED with BUDGET_EXCEEDED: $(get "/runs/$id" | json 'd["error"]')"

echo "== 4. idempotency (same Idempotency-Key twice)"
key="smoke-$(date +%s)-$RANDOM"
a=$(post /runs -H "idempotency-key: $key" -d '{"agent":"writer","input":"once"}' | json 'd["id"]')
b=$(post /runs -H "idempotency-key: $key" -d '{"agent":"writer","input":"once"}' | json 'd["id"]')
[[ "$a" == "$b" ]] || { echo "  got two runs: $a $b" >&2; exit 1; }
wait_status "$a" COMPLETED 60
ok "both requests returned run $a"

psql() { $COMPOSE exec -T postgres psql -U agentmesh -d agentmesh -tA -c "$1" | tr -d '[:space:]'; }
# The body goes through stdin: a 50,000-character argument is over the command-line limit on Windows.
http_code() { printf '%s' "$2" | curl -s -o /dev/null -w '%{http_code}' -X POST "$GW$1" -H 'content-type: application/json' --data-binary @-; }
wait_runtime() {
  for ((i = 0; i < 90; i++)); do
    if get /health | grep -q '"runtimeReachable":true' && get /knowledge/stats 2>/dev/null | grep -q embeddingModel; then return 0; fi
    sleep 1
  done
  echo "  runtime did not come back" >&2; return 1
}

# Smoke documents live in the real knowledge base; remove earlier runs' copies (they would compete
# with this run's in search) and, at the end, this run's (so the base only holds real documents).
clean_smoke_docs() {
  $COMPOSE exec -T postgres psql -U agentmesh -d agentmesh -q -c "DO \$\$DECLARE t text; BEGIN
    FOR t IN SELECT tablename FROM pg_tables WHERE tablename LIKE 'kb\\_%' LOOP
      EXECUTE format('DELETE FROM %I WHERE source LIKE %L', t, 'smoke://%');
    END LOOP; END\$\$;" >/dev/null
}

echo "== 5. knowledge API (real embeddings, idempotent ingestion, relevance floor, limits)"
wait_runtime
clean_smoke_docs
get /knowledge/stats | pyjson '
print("  model %s (%d dims), %d documents / %d chunks, floor %.2f, store %s" % (
  d["embeddingModel"], d["embeddingDim"], d["documents"], d["chunks"], d["minScore"], d["store"]))
assert d["store"]=="PgVectorMemory", d["store"]'
stamp="$(date +%s)-$RANDOM"
doc="{\"title\":\"Smoke test pump spec $stamp\",\"source\":\"smoke://pump-$stamp\",\"text\":\"# Pump P-101\\n\\nThe coolant pump P-101 is rated for 42 litres per minute at 3 bar. Marker $stamp.\"}"
o1=$(post /knowledge/documents -d "$doc" | json 'd["outcome"]')
o2=$(post /knowledge/documents -d "$doc" | json 'd["outcome"]')
[[ "$o1" == "inserted" && "$o2" == "unchanged" ]] || { echo "  ingest outcomes: $o1 then $o2" >&2; exit 1; }
doc2="${doc/42 litres/55 litres}"
o3=$(post /knowledge/documents -d "$doc2" | json 'd["outcome"]')
[[ "$o3" == "replaced" ]] || { echo "  edited document gave $o3, want replaced" >&2; exit 1; }
ok "ingest: inserted, then unchanged, then replaced"
post /knowledge/search -d '{"query":"what flow rate is the coolant pump rated for?","k":3}' | STAMP="$stamp" pyjson '
import os
top=d["hits"][0]
assert top["source"]=="smoke://pump-"+os.environ["STAMP"], top["source"]
assert top["score"]>=d["minScore"], (top["score"], d["minScore"])
assert "55 litres" in top["content"] and "42 litres" not in top["content"], top["content"]
print("  PASS search: top hit %s score %.3f (floor %.2f) in %s ms" % (top["source"], top["score"], d["minScore"], d["durationMs"]))'
hits=$(post /knowledge/search -d '{"query":"how do I bake sourdough bread at home?"}' | json 'len(d["hits"])')
[[ "$hits" == "0" ]] || { echo "  off-topic question returned $hits hits, want 0" >&2; exit 1; }
ok "off-topic question returned 0 hits (dropped by the relevance floor)"
big=$("$PY" -c "import json; print(json.dumps({'title':'big','text':'x'*50001}))")
code=$(http_code /knowledge/documents "$big")
[[ "$code" == "400" ]] || { echo "  50001-character document returned $code, want 400" >&2; exit 1; }
long=$("$PY" -c "import json; print(json.dumps({'agent':'writer','input':'x'*8001}))")
code=$(http_code /runs "$long")
[[ "$code" == "400" ]] || { echo "  8001-character run input returned $code, want 400" >&2; exit 1; }
ok "limits: 50001-character document and 8001-character run input both rejected with 400"

TASK='Use the calculator to compute 5 * 12.5 * 4000^4 / (384 * 200000 * 8.33e6). Then you MUST call the record_note tool to record a note titled Beam deflection with the result in the body.'
echo "== 6. tools + restart recovery (engineer: tools -> approval -> restart runtime -> approve)"
id=$(post /runs -d "{\"agent\":\"engineer\",\"input\":\"$TASK\"}" | json 'd["id"]')
wait_status "$id" WAITING_APPROVAL 120
get "/runs/$id" | pyjson '
i=d["interrupt"]; assert i["kind"]=="tool_approval", i
names=[c["name"] for c in i["tool_calls"]]; assert names==["record_note"], names
print("  waiting for approval of: record_note(%s)" % ", ".join(sorted(i["tool_calls"][0]["args"])))'
[[ "$(psql "SELECT count(*) FROM agent_notes WHERE run_id = '$id'")" == "0" ]] || { echo "  a note was written before approval" >&2; exit 1; }
echo "  restarting agent-runtime while the write waits for approval..."
$COMPOSE restart agent-runtime >/dev/null
wait_runtime; sleep 2
post "/runs/$id/approve" -d '{"approved":true,"feedback":"approved after restart"}' >/dev/null
wait_status "$id" COMPLETED 120
get "/runs/$id/events" | pyjson '
seqs=[e["seq"] for e in d]
assert seqs==list(range(1,len(seqs)+1)), ("gap or duplicate in seq", seqs)
calls=[e["payload"]["tool"] for e in d if e["type"]=="TOOL_CALL"]
assert "calculator" in calls and "record_note" in calls, calls
calc=[e["payload"] for e in d if e["type"]=="TOOL_RESULT" and e["payload"]["tool"]=="calculator"][0]
assert calc["ok"] and "25.0" in calc["preview"], calc
print("  PASS tools ran: %s; calculator result %s; seq 1..%d contiguous across the restart" % (", ".join(calls), calc["preview"][-60:], len(seqs)))'
notes=$(psql "SELECT count(*) FROM agent_notes WHERE run_id = '$id'")
[[ "$notes" == "1" ]] || { echo "  expected exactly 1 note for the run, found $notes" >&2; exit 1; }
ok "exactly one note in Postgres for run $id after approval + restart"

echo "== 7. tools + cancellation (engineer waiting on a write -> cancel)"
id=$(post /runs -d "{\"agent\":\"engineer\",\"input\":\"$TASK\"}" | json 'd["id"]')
wait_status "$id" WAITING_APPROVAL 120
post "/runs/$id/cancel" -d '{"reason":"smoke test"}' >/dev/null
wait_status "$id" CANCELLED 10
code=$(http_code "/runs/$id/approve" '{"approved":true}')
notes=$(psql "SELECT count(*) FROM agent_notes WHERE run_id = '$id'")
[[ "$code" == "409" && "$notes" == "0" ]] || { echo "  approve returned $code (want 409), notes $notes (want 0)" >&2; exit 1; }
ok "cancelled; approve now 409; no note was written"

echo "== 8. tools + token budget (engineer with maxTotalTokens=1)"
id=$(post /runs -d "{\"agent\":\"engineer\",\"input\":\"$TASK\",\"maxTotalTokens\":1}" | json 'd["id"]')
wait_status "$id" FAILED 60
ev=$(events "$id")
echo "$ev" | grep -q BUDGET_EXCEEDED || { echo "  no BUDGET_EXCEEDED event: $ev" >&2; exit 1; }
if echo "$ev" | grep -q TOOL_CALL; then echo "  a tool ran after the budget was exceeded: $ev" >&2; exit 1; fi
ok "ended FAILED with BUDGET_EXCEEDED before any tool ran"

echo "== 9. lead agent, known operation (prepared workflow, no model call)"
BEAM='Check a simply supported steel beam in bending: span 6 m, uniform load 12 kN/m, section modulus 300000 mm^3, allowable stress 165 MPa. Does the beam pass?'
id=$(post /runs -d "{\"agent\":\"lead\",\"input\":\"$BEAM\"}" | json 'd["id"]')
wait_status "$id" COMPLETED 60
get "/runs/$id" | pyjson '
o=d["output"]; e=o["shared"]["entries"]
assert o["plan_route"]=="script" and o["report_by"]=="template" and o["model_calls"]==0, (o["plan_route"], o["report_by"], o["model_calls"])
assert o["workflow"]["name"]=="beam_bending_check", o["workflow"]
assert abs(e["stress_mpa"]["value"]["value"]-180.0)<1e-6 and e["stress_mpa"]["rev"]==2, e["stress_mpa"]
assert o["verification"]["ok"] and o["verification"]["pass"]==3, o["verification"]
assert "FAILS in bending" in o["answer"], o["answer"]
print("  stress %.1f MPa [rev %d], utilization %.3f, 3 formulas re-verified" % (e["stress_mpa"]["value"]["value"], e["stress_mpa"]["rev"], e["utilization"]["value"]["value"]))'
if events "$id" | grep -q TOKEN_USAGE; then echo "  a model was called: $(events "$id")" >&2; exit 1; fi
ok "prepared workflow beam_bending_check: planned, computed, verified and reported with 0 model calls"

echo "== 10. lead agent: budget stop -> restart runtime -> continue from the checkpoint"
GOAL='A 5 m cantilever carries a 10 kN point load at its free end. What is the maximum bending moment at the support, in kN*m?'
id=$(post /runs -d "{\"agent\":\"lead\",\"input\":\"$GOAL\",\"maxTotalTokens\":1}" | json 'd["id"]')
wait_status "$id" FAILED 90
events "$id" | grep -q BUDGET_EXCEEDED || { echo "  no BUDGET_EXCEEDED event: $(events "$id")" >&2; exit 1; }
if events "$id" | grep -q TOOL_CALL; then echo "  a task ran after the budget was exceeded" >&2; exit 1; fi
echo "  stopped after the plan: $(events "$id")"
$COMPOSE restart agent-runtime >/dev/null
for ((i = 0; i < 60; i++)); do
  if get /health | grep -q '"runtimeReachable":true'; then break; fi; sleep 1
done
sleep 2
post "/runs/$id/continue" -d '{"maxTotalTokens":100000}' >/dev/null
wait_status "$id" COMPLETED 120
get "/runs/$id/events" | pyjson '
seqs=[e["seq"] for e in d]
assert seqs==list(range(1,len(seqs)+1)), ("gap or duplicate in seq", seqs)
types=[e["type"] for e in d]
assert "BUDGET_EXCEEDED" in types and "RESUMED" in types and types[-1]=="DONE", types
plans=[e for e in d if e["type"]=="NODE_FINISHED" and e["node"]=="plan"]
assert len(plans)==1, "the plan step ran %d times" % len(plans)
resumed=next(e for e in d if e["type"]=="RESUMED")
assert resumed["payload"]["mode"]=="continue" and resumed["payload"]["from"]==["delegate"], resumed["payload"]
print("  seq 1..%d contiguous; plan ran once; continued from %s" % (len(seqs), resumed["payload"]["from"]))'
get "/runs/$id" | pyjson '
o=d["output"]
assert o["verification"]["ok"], o["verification"]
nums=[v["value"].get("value") for v in o["shared"]["entries"].values()]
print("  board values after continue:", [n for n in nums if n is not None])'
code=$(curl -s -o /dev/null -w '%{http_code}' -X POST "$GW/runs/$id/continue" -H 'content-type: application/json' -d '{}')
[[ "$code" == "409" ]] || { echo "  continue on a COMPLETED run returned $code, want 409" >&2; exit 1; }
ok "continued after a restart without planning again; continue on a finished run is 409"

clean_smoke_docs
echo
echo "ALL PASSED against $GW with real Postgres and RabbitMQ"
