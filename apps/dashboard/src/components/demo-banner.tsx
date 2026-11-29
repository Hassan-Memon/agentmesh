// Shown on every page when NEXT_PUBLIC_DEMO_MODE=1 so nobody mistakes the simulation for a
// real deployment, and so a visitor knows the real stack exists, is tested, and how to run it.
export const REPO_URL = 'https://github.com/Hassan-Memon/agentmesh';
// GitHub's anchor for the README heading "## Quickstart (no API keys needed)".
export const QUICKSTART_URL = `${REPO_URL}#quickstart-no-api-keys-needed`;
// Keep in step with the scenarios in infra/smoke.sh.
const SMOKE_SCENARIOS = 8;

export function DemoBanner() {
  return (
    <div role="note" className="border-b border-warn/40 bg-warn/10 text-fg">
      <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center gap-x-3 gap-y-1 px-4 py-1.5 text-xs sm:px-6">
        <span className="inline-block h-1.5 w-1.5 shrink-0 rounded-full bg-warn" aria-hidden />
        <p className="min-w-0 flex-1">
          <span className="sm:hidden">Simulated demo.</span>
          <span className="hidden sm:inline">
            Live demo: simulated in your browser, no model or database. The real stack runs with one{' '}
            <code className="font-mono">docker compose up</code> and passes {SMOKE_SCENARIOS} end-to-end tests.
          </span>
        </p>
        <a href={QUICKSTART_URL} target="_blank" rel="noreferrer" className="shrink-0 font-medium text-accent underline underline-offset-2">
          <span className="sm:hidden">Run the real stack →</span>
          <span className="hidden sm:inline">Run it →</span>
        </a>
      </div>
    </div>
  );
}
