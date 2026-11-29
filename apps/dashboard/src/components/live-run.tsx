'use client';

// The live part of the run detail page. Receives the server-rendered snapshot (run + persisted
// events) and then keeps itself current over Socket.IO: join the run's room, merge incoming
// events by seq (idempotent, so at-least-once delivery is fine), and refetch the run record
// when a status-changing event arrives.
//
// Catch-up: a run can finish between the server snapshot and the moment the socket joins the
// room (a real model answers a researcher in about a second). Those events were broadcast to a
// room nobody had joined yet, so they never arrive. After every join is acknowledged we refetch
// the run and its persisted events and merge them by seq; anything later arrives live. While the
// run is not terminal a slow poll does the same, as a net for a dropped socket or bus hiccup.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '@/lib/api';
import { getRunsSocket } from '@/lib/socket';
import { TERMINAL_STATUSES, type Run, type RunEvent } from '@/lib/types';
import { ApprovalCard } from './approval-card';
import { CancelButton } from './cancel-button';
import { Markdown } from './markdown';
import { Timeline } from './timeline';

const STATUS_EVENTS = new Set(['RUN_STARTED', 'INTERRUPT', 'RESUMED', 'DONE', 'FAILED', 'CANCELLED', 'BUDGET_EXCEEDED']);
const POLL_MS = 4_000;

/**
 * Apply a status-changing event to the run record directly. Over the bus the browser can see an
 * event before the gateway has written it to Postgres, so a refetch right after DONE may still
 * say RUNNING with no output. The events carry everything needed; mirrors RunsService.applyStatus.
 */
function applyEvent(run: Run, ev: RunEvent): Run {
  const p = ev.payload;
  switch (ev.type) {
    case 'RUN_STARTED':
    case 'RESUMED':
      return { ...run, status: 'RUNNING' };
    case 'INTERRUPT':
      return { ...run, status: 'WAITING_APPROVAL', interrupt: p };
    case 'DONE': {
      const output = (p.output as Record<string, unknown> | undefined) ?? {};
      const rejected = p.status === 'REJECTED' || output.status === 'rejected';
      return { ...run, status: rejected ? 'REJECTED' : 'COMPLETED', output, interrupt: null, usage: ev.usage ?? run.usage };
    }
    case 'FAILED':
    case 'BUDGET_EXCEEDED':
      return { ...run, status: 'FAILED', error: String(p.error ?? 'unknown error'), usage: ev.usage ?? run.usage };
    case 'CANCELLED':
      return {
        ...run,
        status: 'CANCELLED',
        interrupt: null,
        error: typeof p.reason === 'string' && p.reason ? p.reason : run.error,
        usage: ev.usage ?? run.usage,
      };
    default:
      return run;
  }
}

/** Never let a stale refetch move a run backwards from a terminal status. */
function newer(current: Run, fetched: Run): Run {
  if (TERMINAL_STATUSES.has(current.status) && !TERMINAL_STATUSES.has(fetched.status)) return current;
  return fetched;
}

function mergeBySeq(prev: RunEvent[], incoming: RunEvent[]): RunEvent[] {
  if (incoming.length === 0) return prev;
  const bySeq = new Map(prev.map((e) => [e.seq, e]));
  let changed = false;
  for (const e of incoming) {
    if (!bySeq.has(e.seq)) {
      bySeq.set(e.seq, e);
      changed = true;
    }
  }
  return changed ? [...bySeq.values()].sort((a, b) => a.seq - b.seq) : prev;
}

export function LiveRun({ initialRun, initialEvents }: { initialRun: Run; initialEvents: RunEvent[] }) {
  const [run, setRun] = useState<Run>(initialRun);
  const [events, setEvents] = useState<RunEvent[]>(initialEvents);
  const [connected, setConnected] = useState(false);

  const terminalRef = useRef(TERMINAL_STATUSES.has(initialRun.status));

  const refresh = useCallback(async () => {
    try {
      const fetched = await api.run(initialRun.id);
      setRun((current) => {
        const next = newer(current, fetched);
        terminalRef.current = TERMINAL_STATUSES.has(next.status);
        return next;
      });
    } catch {
      // transient; the next event or poll will try again
    }
  }, [initialRun.id]);

  /** Refetch run + persisted events and merge: covers events emitted before we joined the room. */
  const catchUp = useCallback(async () => {
    try {
      const persisted = await api.runEvents(initialRun.id);
      setEvents((prev) => mergeBySeq(prev, persisted));
    } catch {
      // transient
    }
    await refresh();
  }, [initialRun.id, refresh]);

  useEffect(() => {
    const socket = getRunsSocket();
    const onConnect = () => {
      setConnected(true);
      // The ack fires once the gateway has put us in the room: from here on events arrive live,
      // and everything before is in the persisted log, so one fetch closes the gap.
      socket.emit('join', initialRun.id, () => void catchUp());
    };
    const onDisconnect = () => setConnected(false);
    const onEvent = (ev: RunEvent) => {
      if (ev.runId !== initialRun.id) return;
      setEvents((prev) => mergeBySeq(prev, [ev]));
      if (STATUS_EVENTS.has(ev.type)) {
        setRun((current) => {
          const next = applyEvent(current, ev);
          terminalRef.current = TERMINAL_STATUSES.has(next.status);
          return next;
        });
        // Still refetch for fields events do not carry (updatedAt); `newer` keeps it from regressing.
        void refresh();
      }
    };

    socket.on('connect', onConnect);
    socket.on('disconnect', onDisconnect);
    socket.on('run.event', onEvent);
    if (socket.connected) onConnect();

    const poll = setInterval(() => {
      if (!terminalRef.current) void catchUp();
    }, POLL_MS);

    return () => {
      clearInterval(poll);
      socket.emit('leave', initialRun.id);
      socket.off('connect', onConnect);
      socket.off('disconnect', onDisconnect);
      socket.off('run.event', onEvent);
    };
  }, [initialRun.id, refresh, catchUp]);

  const totalTokens = useMemo(() => run.usage?.total_tokens ?? events.filter((e) => e.type === 'TOKEN_USAGE').reduce((n, e) => n + (e.usage?.total_tokens ?? 0), 0), [run.usage, events]);
  const isTerminal = TERMINAL_STATUSES.has(run.status);

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
      <div className="min-w-0 space-y-6">
        {run.status === 'WAITING_APPROVAL' && run.interrupt ? (
          <ApprovalCard runId={run.id} interrupt={run.interrupt} onDecided={refresh} />
        ) : null}

        <section className="card p-5">
          <div className="mb-4 flex items-center justify-between gap-3">
            <h2 className="text-base font-semibold">Timeline</h2>
            <div className="flex items-center gap-3">
              {!isTerminal ? <CancelButton runId={run.id} onCancelled={refresh} /> : null}
              <span className="flex items-center gap-1.5 text-xs text-muted">
                <span className={`inline-block h-1.5 w-1.5 rounded-full ${connected ? 'bg-ok' : 'bg-danger'}`} aria-hidden />
                {connected ? 'live' : 'reconnecting'}
              </span>
            </div>
          </div>
          <Timeline events={events} live={!isTerminal} />
        </section>

        {run.output ? (
          <section className="card p-5">
            <h2 className="mb-3 text-base font-semibold">Output</h2>
            <Output output={run.output} />
          </section>
        ) : null}

        {run.error ? (
          <section className="card border-danger/60 p-5">
            <h2 className="mb-2 text-base font-semibold text-danger">Error</h2>
            <pre className="whitespace-pre-wrap font-mono text-sm">{run.error}</pre>
          </section>
        ) : null}
      </div>

      <aside className="space-y-4">
        <section className="card p-5 text-sm">
          <h2 className="mb-3 text-base font-semibold">Input</h2>
          <p className="whitespace-pre-wrap text-muted">{run.input}</p>
        </section>
        <section className="card p-5 text-sm">
          <h2 className="mb-3 text-base font-semibold">Stats</h2>
          <dl className="grid grid-cols-2 gap-y-2">
            <dt className="text-muted">Events</dt>
            <dd className="text-right font-mono">{events.length}</dd>
            <dt className="text-muted">Tokens</dt>
            <dd className="text-right font-mono">
              {totalTokens}
              {typeof run.metadata?.max_total_tokens === 'string' ? <span className="text-muted"> / {run.metadata.max_total_tokens}</span> : null}
            </dd>
            <dt className="text-muted">Nodes run</dt>
            <dd className="text-right font-mono">{events.filter((e) => e.type === 'NODE_FINISHED').length}</dd>
            <dt className="text-muted">Tool calls</dt>
            <dd className="text-right font-mono">{events.filter((e) => e.type === 'TOOL_CALL').length}</dd>
            <dt className="text-muted">Updated</dt>
            <dd className="text-right font-mono text-xs">{new Date(run.updatedAt).toLocaleTimeString()}</dd>
          </dl>
        </section>
      </aside>
    </div>
  );
}

function Output({ output }: { output: Record<string, unknown> }) {
  // Show the long text fields as prose and everything else as JSON.
  const prose = ['answer', 'draft', 'outline'].filter((k) => typeof output[k] === 'string');
  const toolCalls = Array.isArray(output.tool_calls) ? (output.tool_calls as Record<string, unknown>[]) : [];
  const sources = Array.isArray(output.sources) ? (output.sources as Record<string, unknown>[]) : [];
  const steps = typeof output.tool_steps === 'number' && typeof output.tool_steps_limit === 'number' ? { used: output.tool_steps, limit: output.tool_steps_limit } : null;
  const shown = new Set([
    ...prose,
    'budget',
    ...(toolCalls.length ? ['tool_calls'] : []),
    ...(sources.length ? ['sources'] : []),
    ...(steps ? ['tool_steps', 'tool_steps_limit'] : []),
    'final_answer_by_model',
  ]);
  const summaryByModel = output.final_answer_by_model !== false;
  const rest = Object.fromEntries(Object.entries(output).filter(([k]) => !shown.has(k)));
  return (
    <div className="space-y-4 text-sm">
      {prose.map((k) => (
        <div key={k}>
          <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">{k}</p>
          <Markdown text={String(output[k])} />
          {k === 'answer' && !summaryByModel ? (
            <p className="mt-2 text-xs text-warn">The model did not write this summary: the provider refused the final call. The tool results above are real.</p>
          ) : null}
        </div>
      ))}
      {toolCalls.length > 0 ? (
        <div>
          <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">
            Tool calls (evidence){steps ? <span className="ml-2 font-normal normal-case tracking-normal">{steps.used} of {steps.limit} tool rounds used</span> : null}
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-muted">
                <tr>
                  <th className="py-1 pr-3 font-medium">Tool</th>
                  <th className="py-1 pr-3 font-medium">Result</th>
                  <th className="py-1 pr-3 text-right font-medium">Time</th>
                  <th className="py-1 font-medium">Detail</th>
                </tr>
              </thead>
              <tbody>
                {toolCalls.map((c, i) => (
                  <tr key={String(c.call_id ?? i)} className="border-t border-line align-top">
                    <td className="py-1.5 pr-3 font-mono">{String(c.tool)}</td>
                    <td className={`py-1.5 pr-3 ${c.ok ? 'text-ok' : 'text-danger'}`}>{c.ok ? (c.deduplicated ? 'already applied' : 'ok') : 'not run'}</td>
                    <td className="py-1.5 pr-3 text-right font-mono">{typeof c.duration_ms === 'number' ? `${c.duration_ms} ms` : ''}</td>
                    <td className="max-w-0 truncate py-1.5 font-mono text-muted" title={String(c.ok ? c.preview : c.error)}>
                      {String(c.ok ? c.preview : c.error)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
      {sources.length > 0 ? (
        <div>
          <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Sources</p>
          <ul className="space-y-1">
            {sources.map((s, i) => (
              <li key={i} className="flex items-baseline justify-between gap-3">
                <span className="min-w-0">
                  {String(s.title ?? 'untitled')}
                  <span className="ml-2 break-all font-mono text-xs text-muted">{String(s.source ?? '')}</span>
                </span>
                {typeof s.score === 'number' ? <span className="shrink-0 font-mono text-xs text-muted">{s.score.toFixed(3)}</span> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {Object.keys(rest).length > 0 ? (
        <pre className="max-h-72 overflow-auto rounded-md bg-surface-2 p-3 font-mono text-xs">{JSON.stringify(rest, null, 2)}</pre>
      ) : null}
    </div>
  );
}
