import { Activity, Clock, Gauge, Lightbulb } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";
import { HealthStatusPanel } from "../components/dashboard/HealthStatusPanel";

export function DashboardPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-lg font-semibold tracking-tight text-[var(--ql-text)]">
          Overview Dashboard
        </h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Control-plane observability, execution metrics, and optimization opportunities.
        </p>
      </div>

      <HealthStatusPanel />

      <div className="grid gap-4 md:grid-cols-2">
        <EmptyState
          icon={Activity}
          title="No Query Execution Telemetry Yet"
          description="Analyzed query counts, average execution latency, and execution trends will appear here once queries are submitted to PostgreSQL EXPLAIN."
          phaseLabel="Phase 2: SQL Analysis Pipeline"
        />
        <EmptyState
          icon={Clock}
          title="Slowest Queries (Top-K) Empty"
          description="Top-K slowest queries ranked by actual execution time and buffer reads will populate from query_runs."
          phaseLabel="Phase 4: Min-Heap Top-K Ranking"
        />
        <EmptyState
          icon={Lightbulb}
          title="No Optimization Recommendations Yet"
          description="Evidence-backed recommendations (R1–R10) from parsed execution plans will populate once analysis jobs complete."
          phaseLabel="Phase 3–4: Rule Engine"
        />
        <EmptyState
          icon={Gauge}
          title="No Benchmarks Recorded"
          description="Before/after planning time, execution time, and buffer delta comparisons will appear when benchmark runs are created."
          phaseLabel="Phase 4: Benchmarking"
        />
      </div>
    </div>
  );
}
