'use client';

import { useState } from 'react';
import { api } from '@/lib/api';

/** Stops a RUNNING or WAITING_APPROVAL run. The runtime confirms with a CANCELLED event. */
export function CancelButton({ runId, onCancelled }: { runId: string; onCancelled?: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const cancel = async () => {
    if (!window.confirm('Stop this run? The checkpoint is kept, but it cannot be resumed.')) return;
    setBusy(true);
    setError(null);
    try {
      await api.cancel(runId, { reason: 'cancelled from dashboard' });
      onCancelled?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <span className="flex items-center gap-2">
      {error ? <span className="text-xs text-danger">{error}</span> : null}
      <button type="button" className="btn btn-danger text-xs" disabled={busy} onClick={cancel}>
        {busy ? 'Stopping...' : 'Cancel run'}
      </button>
    </span>
  );
}
