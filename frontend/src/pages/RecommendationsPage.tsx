import { Lightbulb } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";

export function RecommendationsPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold text-[var(--ql-text)]">Recommendations</h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Deterministic optimization rules backed by AST and PostgreSQL execution plan evidence.
        </p>
      </div>
      <EmptyState
        icon={Lightbulb}
        title="No Recommendations Generated"
        description="Rule findings (R1–R10) including evidence nodes, trade-offs, and confidence levels will appear here after analyzing queries."
        phaseLabel="Phase 3–4: Rule Engine"
      />
    </div>
  );
}
