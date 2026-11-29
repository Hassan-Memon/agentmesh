'use client';

// Knowledge base console: what is indexed and with which model, a search box that shows the
// similarity score and source of every hit against the relevance floor, an ingest form, and the
// tool catalogue. Every input shows its fixed limit, taken from GET /knowledge/stats.
import { useCallback, useEffect, useState } from 'react';
import { api } from '@/lib/api';
import type { IngestResult, KnowledgeStats, SearchResult, Tool } from '@/lib/types';
import { Notice } from './notice';

const SAMPLE_QUERIES = [
  'What happens to a waiting run if the runtime restarts?',
  'Why not start with a dedicated vector database?',
  'How is the spend of a single run capped?',
  'How do I bake sourdough bread?',
];

function Counter({ value, max }: { value: number; max: number }) {
  const over = value > max;
  return (
    <span className={`font-mono text-xs ${over ? 'text-danger' : 'text-muted'}`}>
      {value.toLocaleString()} / {max.toLocaleString()}
    </span>
  );
}

/**
 * Chunks are stored (and embedded) as "title | heading path" + newline + text, so a passage keeps
 * its context in the vector. The card already shows title and heading, so drop that first line here.
 */
function passageText(content: string, title: string): string {
  const newline = content.indexOf('\n');
  return newline > 0 && content.startsWith(title) ? content.slice(newline + 1) : content;
}

function ScoreBar({ score, floor }: { score: number; floor: number }) {
  const pct = Math.max(0, Math.min(1, score)) * 100;
  const floorPct = Math.max(0, Math.min(1, floor)) * 100;
  return (
    <div className="relative h-1.5 w-full rounded-full bg-surface-2" title={`similarity ${score.toFixed(3)}, floor ${floor.toFixed(2)}`}>
      <div className="h-1.5 rounded-full bg-accent" style={{ width: `${pct}%` }} />
      <div className="absolute -top-0.5 h-2.5 w-px bg-warn" style={{ left: `${floorPct}%` }} aria-hidden />
    </div>
  );
}

export function KnowledgePanel() {
  const [stats, setStats] = useState<KnowledgeStats | null>(null);
  const [tools, setTools] = useState<Tool[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [query, setQuery] = useState(SAMPLE_QUERIES[0]!);
  const [useFloor, setUseFloor] = useState(true);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const [title, setTitle] = useState('');
  const [source, setSource] = useState('');
  const [text, setText] = useState('');
  const [ingesting, setIngesting] = useState(false);
  const [ingested, setIngested] = useState<IngestResult | null>(null);
  const [ingestError, setIngestError] = useState<string | null>(null);

  const loadStats = useCallback(async () => {
    try {
      setStats(await api.knowledgeStats());
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  useEffect(() => {
    void loadStats();
    api.tools().then(setTools, () => undefined);
  }, [loadStats]);

  const maxQuery = stats?.limits.max_query_chars ?? 500;
  const maxDoc = stats?.limits.max_document_chars ?? 50_000;
  const maxTitle = stats?.limits.max_title_chars ?? 200;

  const search = async (q: string) => {
    setSearching(true);
    setSearchError(null);
    try {
      setResult(await api.searchKnowledge({ query: q, k: 5, ...(useFloor ? {} : { minScore: -1 }) }));
    } catch (err) {
      setResult(null);
      setSearchError(err instanceof Error ? err.message : String(err));
    } finally {
      setSearching(false);
    }
  };

  const ingest = async (e: React.FormEvent) => {
    e.preventDefault();
    setIngesting(true);
    setIngestError(null);
    setIngested(null);
    try {
      setIngested(await api.ingestDocument({ title, text, ...(source.trim() ? { source: source.trim() } : {}) }));
      await loadStats();
    } catch (err) {
      setIngestError(err instanceof Error ? err.message : String(err));
    } finally {
      setIngesting(false);
    }
  };

  return (
    <div className="space-y-6">
      {loadError ? <Notice title="Could not load the knowledge base" tone="danger">{loadError}</Notice> : null}

      {stats ? (
        <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div className="card p-4">
            <p className="text-xs uppercase tracking-wide text-muted">Documents</p>
            <p className="mt-1 text-2xl font-semibold">{stats.documents}</p>
            <p className="mt-1 text-xs text-muted">{stats.chunks} chunks</p>
          </div>
          <div className="card p-4">
            <p className="text-xs uppercase tracking-wide text-muted">Embedding model</p>
            {/* "fastembed:BAAI/bge-small-en-v1.5" -> provider on its own line so the model id does not break mid-word */}
            <p className="mt-1 font-mono text-sm">
              {stats.embeddingModel.includes(':') ? (
                <>
                  <span className="text-muted">{stats.embeddingModel.split(':')[0]}</span>
                  <br />
                  <span className="break-all">{stats.embeddingModel.split(':').slice(1).join(':')}</span>
                </>
              ) : (
                stats.embeddingModel
              )}
            </p>
            <p className="mt-1 text-xs text-muted">{stats.embeddingDim} dimensions</p>
          </div>
          <div className="card p-4">
            <p className="text-xs uppercase tracking-wide text-muted">Relevance floor</p>
            <p className="mt-1 text-2xl font-semibold">{stats.minScore.toFixed(2)}</p>
            <p className="mt-1 text-xs text-muted">Hits below this similarity are dropped</p>
          </div>
          <div className="card p-4">
            <p className="text-xs uppercase tracking-wide text-muted">Store</p>
            <p className="mt-1 font-mono text-sm">{stats.store === 'PgVectorMemory' ? 'pgvector (HNSW, cosine)' : 'in-memory'}</p>
            <p className="mt-1 text-xs text-muted">
              {stats.chunks.toLocaleString()} of {(stats.limits.max_chunks_total ?? 0).toLocaleString()} chunks used
            </p>
          </div>
        </section>
      ) : null}

      <section className="card p-5">
        <h2 className="text-base font-semibold">Search</h2>
        <p className="mt-1 text-sm text-muted">Every hit shows where it came from and how similar it is. The marker on the bar is the relevance floor.</p>
        <form
          className="mt-4 space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            void search(query);
          }}
        >
          <div className="flex flex-wrap gap-2">
            <input
              className="input min-w-0 flex-1"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              maxLength={maxQuery}
              placeholder="Ask the knowledge base"
              aria-label="Search query"
            />
            <button type="submit" className="btn btn-primary" disabled={searching || !query.trim()}>
              {searching ? 'Searching...' : 'Search'}
            </button>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-sm text-muted">
              <input type="checkbox" checked={useFloor} onChange={(e) => setUseFloor(e.target.checked)} />
              Apply the relevance floor
            </label>
            <Counter value={query.length} max={maxQuery} />
          </div>
          <div className="flex flex-wrap gap-1.5">
            {SAMPLE_QUERIES.map((q) => (
              <button
                type="button"
                key={q}
                className="rounded-full border border-line px-2.5 py-1 text-xs text-muted hover:bg-surface-2 hover:text-fg"
                onClick={() => {
                  setQuery(q);
                  void search(q);
                }}
              >
                {q}
              </button>
            ))}
          </div>
        </form>

        {searchError ? <p className="mt-3 text-sm text-danger">{searchError}</p> : null}

        {result ? (
          <div className="mt-5 space-y-3">
            <p className="font-mono text-xs text-muted">
              {result.hits.length} hit(s) in {result.durationMs} ms, floor {result.minScore.toFixed(2)}, {result.embeddingModel}
            </p>
            {result.hits.length === 0 ? (
              <Notice title="Nothing above the relevance floor" tone="info">
                The knowledge base does not cover this question, so an agent is told that instead of being handed unrelated text. Untick the floor to see what
                was rejected.
              </Notice>
            ) : null}
            {result.hits.map((h, i) => (
              <article key={h.id} className="rounded-lg border border-line p-3">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                  <h3 className="text-sm font-medium">
                    <span className="mr-2 font-mono text-xs text-muted">#{i + 1}</span>
                    {h.title}
                    {h.heading ? <span className="font-normal text-muted"> / {h.heading.split(' > ').slice(1).join(' / ') || h.heading}</span> : null}
                  </h3>
                  <span className={`font-mono text-xs ${h.score >= result.minScore ? 'text-ok' : 'text-warn'}`}>{h.score.toFixed(3)}</span>
                </div>
                <div className="mt-2">
                  <ScoreBar score={h.score} floor={result.minScore} />
                </div>
                <p className="mt-2 break-all font-mono text-xs text-muted">
                  {h.source} · chunk {h.chunkIndex}
                </p>
                <p className="mt-2 line-clamp-4 whitespace-pre-wrap text-sm text-muted">{passageText(h.content, h.title)}</p>
              </article>
            ))}
          </div>
        ) : null}
      </section>

      <section className="card p-5">
        <h2 className="text-base font-semibold">Add a document</h2>
        <p className="mt-1 text-sm text-muted">
          Text or Markdown. It is chunked, embedded and stored. Sending the same source again replaces it; identical content is skipped.
        </p>
        <form className="mt-4 space-y-3" onSubmit={ingest}>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-sm">
              <span className="flex items-center justify-between text-muted">
                Title <Counter value={title.length} max={maxTitle} />
              </span>
              <input className="input mt-1" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={maxTitle} required />
            </label>
            <label className="block text-sm">
              <span className="text-muted">Source (optional path or URL)</span>
              <input className="input mt-1" value={source} onChange={(e) => setSource(e.target.value)} maxLength={300} placeholder="docs/my-note.md" />
            </label>
          </div>
          <label className="block text-sm">
            <span className="flex items-center justify-between text-muted">
              Text <Counter value={text.length} max={maxDoc} />
            </span>
            <textarea className="input mt-1 min-h-40 font-mono text-xs" value={text} onChange={(e) => setText(e.target.value)} required />
          </label>
          {ingestError ? <p className="text-sm text-danger">{ingestError}</p> : null}
          {ingested ? (
            <p className="text-sm text-ok">
              {ingested.outcome === 'unchanged'
                ? `Unchanged: "${ingested.title}" is already indexed with this exact content. Nothing was embedded.`
                : `${ingested.outcome === 'replaced' ? 'Replaced' : 'Indexed'} "${ingested.title}" as ${ingested.chunks} chunk(s) from ${ingested.chars.toLocaleString()} characters (${ingested.source}).`}
            </p>
          ) : null}
          <div className="flex justify-end">
            <button type="submit" className="btn btn-primary" disabled={ingesting || !title.trim() || !text.trim() || text.length > maxDoc}>
              {ingesting ? 'Indexing...' : 'Index document'}
            </button>
          </div>
        </form>
      </section>

      {tools.length > 0 ? (
        <section className="card p-5">
          <h2 className="text-base font-semibold">Tools</h2>
          <p className="mt-1 text-sm text-muted">What the engineer agent may call. Tools that write are declared, need approval, and run exactly once.</p>
          <div className="mt-4 grid gap-3 md:grid-cols-3">
            {tools.map((t) => (
              <article key={t.name} className="rounded-lg border border-line p-3">
                <h3 className="font-mono text-sm font-medium">{t.name}</h3>
                <p className="mt-1 text-sm text-muted">{t.description}</p>
                <div className="mt-3 flex flex-wrap gap-1.5 text-xs">
                  <span className={`rounded-full border px-2 py-0.5 ${t.sideEffect ? 'border-warn/50 text-warn' : 'border-line text-muted'}`}>
                    {t.sideEffect ? 'writes data' : 'read-only'}
                  </span>
                  {t.requiresApproval ? <span className="rounded-full border border-warn/50 px-2 py-0.5 text-warn">human approval</span> : null}
                  {t.sideEffect ? <span className="rounded-full border border-line px-2 py-0.5 text-muted">idempotent</span> : null}
                </div>
              </article>
            ))}
          </div>
        </section>
      ) : null}

      {stats ? (
        <section className="card p-5">
          <h2 className="text-base font-semibold">Fixed limits</h2>
          <p className="mt-1 text-sm text-muted">Every input that costs tokens, embeddings or storage is bounded. Requests over a limit are refused before any work is done.</p>
          <dl className="mt-4 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
            {Object.entries(stats.limits).map(([k, v]) => (
              <div key={k} className="flex items-baseline justify-between gap-3 border-b border-line/60 pb-1">
                <dt className="text-muted">{k.replace(/_/g, ' ')}</dt>
                <dd className="font-mono">{Number(v).toLocaleString()}</dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}
    </div>
  );
}
