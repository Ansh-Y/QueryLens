import { GitBranch, Loader2 } from "lucide-react";
import { lazy, Suspense } from "react";
import { Link } from "react-router-dom";
import { EmptyState } from "../components/common/EmptyState";
import { useExecutionPlan, useJobStatus } from "../hooks/useQueryAnalysis";
import { useWorkspaceStore } from "../stores/workspaceStore";

const ExecutionPlanTreeViewer = lazy(() =>
  import("../components/execution-plan/ExecutionPlanTreeViewer").then((m) => ({
    default: m.ExecutionPlanTreeViewer,
  })),
);

export function ExecutionPlanPage() {
  const { activeJobId, selectedPlanNodeId, setSelectedPlanNodeId } = useWorkspaceStore();
  const jobQuery = useJobStatus(activeJobId);
  const isCompleted = jobQuery.data?.status === "completed";
  const planQuery = useExecutionPlan(activeJobId, isCompleted);

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold text-[var(--ql-text)]">Execution Plan Explorer</h1>
          <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
            Interactive React Flow operator graph for PostgreSQL EXPLAIN (FORMAT JSON) trees.
          </p>
        </div>
        <Link
          to="/workspace"
          className="rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-3 py-1.5 text-xs font-medium text-[var(--ql-text)] hover:border-sky-500/50"
        >
          Open SQL Workspace
        </Link>
      </div>

      {planQuery.isLoading ? (
        <div className="flex items-center justify-center rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] py-16 text-xs text-[var(--ql-text-muted)]">
          <Loader2 className="mr-2 h-4 w-4 animate-spin text-sky-400" />
          Loading execution plan...
        </div>
      ) : planQuery.data ? (
        <Suspense
          fallback={
            <div className="flex h-[520px] items-center justify-center rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] text-xs text-[var(--ql-text-muted)]">
              Loading execution plan visualizer...
            </div>
          }
        >
          <ExecutionPlanTreeViewer
            plan={planQuery.data}
            selectedNodeId={selectedPlanNodeId}
            onSelectNode={setSelectedPlanNodeId}
          />
        </Suspense>
      ) : (
        <EmptyState
          icon={GitBranch}
          title="No Execution Plan Selected"
          description="Analyze a SELECT query in the SQL Workspace to inspect Seq Scan, Index Scan, Join, Sort, and Aggregate operator nodes."
        />
      )}
    </div>
  );
}
