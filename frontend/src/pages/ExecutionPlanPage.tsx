import { GitBranch } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";

export function ExecutionPlanPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold text-[var(--ql-text)]">Execution Plan Explorer</h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Interactive React Flow operator graph for PostgreSQL EXPLAIN (FORMAT JSON) trees.
        </p>
      </div>
      <EmptyState
        icon={GitBranch}
        title="No Execution Plan Selected"
        description="Run a SQL query in the SQL Workspace to inspect Seq Scan, Index Scan, Join, Sort, and Aggregate operator nodes."
        phaseLabel="Phase 2–3: Plan Tree Visualizer"
      />
    </div>
  );
}
