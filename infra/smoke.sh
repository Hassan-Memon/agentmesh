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

echo
echo "ALL PASSED against $GW with real Postgres and RabbitMQ"
