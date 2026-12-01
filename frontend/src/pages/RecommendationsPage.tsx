import { AlertCircle, Lightbulb, Loader2 } from "lucide-react";
import { Link } from "react-router-dom";
import { EmptyState } from "../components/common/EmptyState";
import { RecommendationsList } from "../components/recommendations/RecommendationsList";
import { useJobStatus, useRecommendations } from "../hooks/useQueryAnalysis";
import { useWorkspaceStore } from "../stores/workspaceStore";

export function RecommendationsPage() {
  const activeJobId = useWorkspaceStore((state) => state.activeJobId);
  const jobQuery = useJobStatus(activeJobId);
  const isCompleted = jobQuery.data?.status === "completed";
  const recsQuery = useRecommendations(activeJobId, isCompleted);

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold text-[var(--ql-text)]">Recommendations</h1>
          <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
            Deterministic evidence-backed optimization rules (R1–R5) persisted from PostgreSQL
            execution plans and SQL AST metadata.
          </p>
        </div>
        <Link
          to="/workspace"
          className="rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-3 py-1.5 text-xs font-medium text-[var(--ql-text)] hover:border-sky-500/50"
        >
          Open SQL Workspace
        </Link>
      </div>

      {recsQuery.isLoading ? (
        <div className="flex items-center justify-center rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] py-16 text-xs text-[var(--ql-text-muted)]">
          <Loader2 className="mr-2 h-4 w-4 animate-spin text-sky-400" />
          Loading optimization recommendations...
        </div>
      ) : recsQuery.isError ? (
        <div className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Failed to load recommendations for this query run.</span>
        </div>
      ) : recsQuery.data ? (
        <RecommendationsList data={recsQuery.data} />
      ) : (
        <EmptyState
          icon={Lightbulb}
          title="No Query Analyzed Yet"
          description="Analyze a SQL SELECT query in the SQL Workspace to inspect deterministic optimization findings, supporting execution-plan evidence, and trade-offs."
        />
      )}
    </div>
  );
}
