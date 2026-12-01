import { Gauge } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";

export function BenchmarksPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold text-[var(--ql-text)]">Benchmark Comparison</h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Side-by-side comparison of planning time, execution time, costs, and buffer reads.
        </p>
      </div>
      <EmptyState
        icon={Gauge}
        title="No Benchmark Runs Found"
        description="Pair a baseline query run with an optimized revision to inspect genuine PostgreSQL timing and buffer deltas."
        phaseLabel="Phase 4: Benchmarks"
      />
    </div>
  );
}
