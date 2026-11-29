'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';
import { api } from '@/lib/api';
import { MAX_RUN_INPUT_CHARS, type Agent } from '@/lib/types';

const examples: Record<string, string> = {
  researcher: 'How does AgentMesh keep a human in the loop, and where is run state stored?',
  writer: 'Write a short explainer on why a gateway should talk to agent services over gRPC rather than REST.',
  reviewer:
    'Draft for review: AgentMesh runs each agent as a service and streams every step to the dashboard. Humans approve risky steps before anything is published.',
  engineer:
    'A simply supported steel beam spans 4000 mm with a uniform load of 12.5 N/mm. With E = 200000 MPa and I = 8.33e6 mm^4, the midspan deflection is 5 * 12.5 * 4000^4 / (384 * 200000 * 8.33e6) mm. Calculate it. Also, what happens to a run waiting for approval if the runtime restarts? Record a note with the result.',
};

export function RunForm({ agents }: { agents: Agent[] }) {
  const router = useRouter();
  const [agent, setAgent] = useState(agents[0]?.name ?? 'researcher');
  const [input, setInput] = useState(examples[agents[0]?.name ?? 'researcher'] ?? '');
  const [budget, setBudget] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const selected = agents.find((a) => a.name === agent);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const maxTotalTokens = budget.trim() ? Number(budget) : undefined;
      const metadata: Record<string, string> = { source: 'dashboard' };
      if (maxTotalTokens) metadata.max_total_tokens = String(maxTotalTokens);
      // A fresh key per submit: a retried request (double click, flaky network) returns the same run.
      const run = await api.startRun({ agent, input, metadata, maxTotalTokens }, crypto.randomUUID());
      router.push(`/runs/${run.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className="card space-y-5 p-6">
      <div>
        <label className="block text-sm font-medium" htmlFor="agent">
          Agent
        </label>
        <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {agents.map((a) => (
            <button
              type="button"
              key={a.name}
              onClick={() => {
                setAgent(a.name);
                setInput(examples[a.name] ?? '');
              }}
              className={`rounded-lg border p-3 text-left text-sm transition ${
                a.name === agent ? 'border-accent bg-surface-2' : 'border-line hover:bg-surface-2'
              }`}
            >
              <div className="font-medium">{a.name}</div>
              <div className="mt-1 text-xs text-muted">{a.requiresApproval ? 'Pauses for approval' : 'Runs to completion'}</div>
            </button>
          ))}
        </div>
        {selected ? <p className="mt-2 text-sm text-muted">{selected.description}</p> : null}
      </div>

      <div>
        <div className="flex items-baseline justify-between">
          <label className="block text-sm font-medium" htmlFor="input">
            Task
          </label>
          <span className={`font-mono text-xs ${input.length > MAX_RUN_INPUT_CHARS ? 'text-danger' : 'text-muted'}`}>
            {input.length.toLocaleString()} / {MAX_RUN_INPUT_CHARS.toLocaleString()} characters
          </span>
        </div>
        <textarea
          id="input"
          className="input mt-2 min-h-36"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          maxLength={MAX_RUN_INPUT_CHARS}
          required
        />
      </div>

      <div>
        <label className="block text-sm font-medium" htmlFor="budget">
          Token budget <span className="font-normal text-muted">(optional)</span>
        </label>
        <input
          id="budget"
          type="number"
          min={1}
          step={1}
          className="input mt-2 w-48"
          value={budget}
          onChange={(e) => setBudget(e.target.value)}
          placeholder="e.g. 2000"
        />
        <p className="mt-1 text-xs text-muted">Hard cap on prompt + completion tokens for the whole run. The run stops with BUDGET_EXCEEDED when passed.</p>
      </div>

      {error ? <p className="text-sm text-danger">{error}</p> : null}

      <div className="flex items-center justify-end gap-2">
        <button type="submit" className="btn btn-primary" disabled={busy || !input.trim() || input.length > MAX_RUN_INPUT_CHARS}>
          {busy ? 'Starting...' : 'Start run'}
        </button>
      </div>
    </form>
  );
}
