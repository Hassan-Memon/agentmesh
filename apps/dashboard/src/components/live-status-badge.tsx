'use client';

// The status badge in the run header. The header is rendered from a snapshot (often taken while
// the run is still QUEUED), so follow the run's events to keep the badge current.
import { useEffect, useState } from 'react';
import { api } from '@/lib/api';
import { getRunsSocket } from '@/lib/socket';
import { TERMINAL_STATUSES, type RunEvent, type RunStatus } from '@/lib/types';
import { StatusBadge } from './status-badge';

function statusAfter(ev: RunEvent): RunStatus | null {
  switch (ev.type) {
    case 'RUN_STARTED':
    case 'RESUMED':
      return 'RUNNING';
    case 'INTERRUPT':
      return 'WAITING_APPROVAL';
    case 'DONE':
      return ev.payload.status === 'REJECTED' ? 'REJECTED' : 'COMPLETED';
    case 'FAILED':
    case 'BUDGET_EXCEEDED':
      return 'FAILED';
    case 'CANCELLED':
      return 'CANCELLED';
    default:
      return null;
  }
}

export function LiveStatusBadge({ runId, initial }: { runId: string; initial: RunStatus }) {
  const [status, setStatus] = useState<RunStatus>(initial);

  useEffect(() => {
    let alive = true;
    let terminal = TERMINAL_STATUSES.has(initial);
    // Events emitted before LiveRun joined the room are never replayed over the socket, so
    // catch up from the API now and keep a slow poll until the run reaches a terminal status.
    const check = () => {
      if (terminal) return;
      api.run(runId).then(
        (run) => {
          if (!alive) return;
          if (terminal) return; // a live event already moved us to a final status
          terminal = TERMINAL_STATUSES.has(run.status);
          setStatus(run.status);
        },
        () => undefined,
      );
    };
    check();
    const poll = setInterval(check, 4_000);
    const socket = getRunsSocket();
    const onEvent = (ev: RunEvent) => {
      if (ev.runId !== runId) return;
      const next = statusAfter(ev);
      if (next) {
        terminal = TERMINAL_STATUSES.has(next);
        setStatus(next);
      }
    };
    socket.on('run.event', onEvent);
    return () => {
      alive = false;
      clearInterval(poll);
      socket.off('run.event', onEvent);
    };
  }, [runId, initial]);

  return <StatusBadge status={status} />;
}
