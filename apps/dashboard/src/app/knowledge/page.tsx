import { KnowledgePanel } from '@/components/knowledge-panel';

export const dynamic = 'force-dynamic';

export default function KnowledgePage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Knowledge</h1>
        <p className="mt-1 text-sm text-muted">
          The semantic memory agents search: real embeddings in pgvector, idempotent ingestion, and a measured relevance floor.
        </p>
      </div>
      <KnowledgePanel />
    </div>
  );
}
