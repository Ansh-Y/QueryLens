import { Gauge, Play, Plus } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { EmptyState } from "../components/common/EmptyState";
import { StatusBadge } from "../components/common/StatusBadge";
import { useBenchmarks, useConnections, useCreateBenchmark } from "../hooks/useQueryAnalysis";
import { ApiError } from "../services/apiClient";
import {
  canWriteWorkspaceContent,
  resolveActiveWorkspaceRole,
  useAuthStore,
} from "../stores/authStore";
import type { BenchmarkRunItem } from "../types/query";

function extractBenchmarkError(err: unknown): string {
  if (err instanceof ApiError) {
    return err.message;
  }
  return err instanceof Error ? err.message : "Failed to run benchmark comparison";
}

function BenchmarkComparisonCard({ item }: { item: BenchmarkRunItem }) {
  const base = item.baseline_metrics;
  const opt = item.optimized_metrics;
  const delta = item.delta_summary;

  const isMeasured = delta?.metric_basis === "measured_runtime";
  const chartData =
    base && opt
      ? [
          {
            metric: "Est. Cost",
            Baseline: base.total_cost ?? 0,
            Optimized: opt.total_cost ?? 0,
          },
          ...(isMeasured
            ? [
                {
                  metric: "Exec (ms)",
                  Baseline: base.execution_time_ms ?? 0,
                  Optimized: opt.execution_time_ms ?? 0,
                },
              ]
            : []),
        ]
      : [];

  return (
    <div className="space-y-4 rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--ql-border)] pb-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-[var(--ql-text)]">{item.name}</h2>
            <StatusBadge tone={isMeasured ? "success" : "warning"}>
              {isMeasured ? "Measured Runtime" : "Planner Estimate Only"}
            </StatusBadge>
          </div>
          {delta && (
            <div className="mt-1 text-xs text-[var(--ql-text-muted)]">
              Optimization: <span className="text-[var(--ql-text)]">{delta.optimization_label}</span>
            </div>
          )}
        </div>
        <div className="text-right font-mono text-[11px] text-[var(--ql-text-muted)]">
          {new Date(item.created_at).toLocaleString()}
        </div>
      </div>

      {delta && (
        <div className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] p-3 text-xs text-[var(--ql-text)]">
          {delta.comparison_summary}
        </div>
      )}

      {base && opt && (
        <div className="grid gap-4 lg:grid-cols-[1fr_240px]">
          <div className="overflow-x-auto">
            <table className="w-full text-left font-mono text-xs">
              <thead className="border-b border-[var(--ql-border)] text-[11px] text-[var(--ql-text-muted)]">
                <tr>
                  <th className="py-1.5">Metric</th>
                  <th className="py-1.5">Baseline</th>
                  <th className="py-1.5">Optimized</th>
                  <th className="py-1.5">Delta</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--ql-border)]">
                <tr>
                  <td className="py-1.5 text-[var(--ql-text-muted)]">Planner Est. Cost</td>
                  <td className="py-1.5">{base.total_cost?.toFixed(2) ?? "—"}</td>
                  <td className="py-1.5">{opt.total_cost?.toFixed(2) ?? "—"}</td>
                  <td className="py-1.5">
                    {delta?.estimated_cost_delta !== null &&
                    delta?.estimated_cost_delta !== undefined
                      ? `${delta.estimated_cost_delta.toFixed(2)} (${delta.estimated_cost_change_pct ?? 0}%)`
                      : "—"}
                  </td>
                </tr>
                <tr>
                  <td className="py-1.5 text-[var(--ql-text-muted)]">Planning Time (ms)</td>
                  <td className="py-1.5">{base.planning_time_ms?.toFixed(3) ?? "—"}</td>
                  <td className="py-1.5">{opt.planning_time_ms?.toFixed(3) ?? "—"}</td>
                  <td className="py-1.5">
                    {delta?.planning_time_delta_ms !== null &&
                    delta?.planning_time_delta_ms !== undefined
                      ? `${delta.planning_time_delta_ms.toFixed(3)} ms`
                      : "—"}
                  </td>
                </tr>
                <tr>
                  <td className="py-1.5 text-[var(--ql-text-muted)]">Execution Time (ms)</td>
                  <td className="py-1.5">
                    {base.execution_time_ms !== null ? base.execution_time_ms.toFixed(3) : "Not run"}
                  </td>
                  <td className="py-1.5">
                    {opt.execution_time_ms !== null ? opt.execution_time_ms.toFixed(3) : "Not run"}
                  </td>
                  <td className="py-1.5">
                    {delta?.execution_time_delta_ms !== null &&
                    delta?.execution_time_delta_ms !== undefined
                      ? `${delta.execution_time_delta_ms.toFixed(3)} ms`
                      : "Planner-only"}
                  </td>
                </tr>
                <tr>
                  <td className="py-1.5 text-[var(--ql-text-muted)]">Seq Scan / Index Scan</td>
                  <td className="py-1.5">
                    {base.has_seq_scan ? "Seq" : "NoSeq"} / {base.has_index_scan ? "Idx" : "NoIdx"}
                  </td>
                  <td className="py-1.5">
                    {opt.has_seq_scan ? "Seq" : "NoSeq"} / {opt.has_index_scan ? "Idx" : "NoIdx"}
                  </td>
                  <td className="py-1.5">
                    {base.node_count ?? 0} → {opt.node_count ?? 0} nodes
                  </td>
                </tr>
              </tbody>
            </table>
          </div>

          {chartData.length > 0 && (
            <div className="h-36 rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] p-2">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <XAxis dataKey="metric" tick={{ fontSize: 10, fill: "#94a3b8" }} />
                  <YAxis tick={{ fontSize: 10, fill: "#94a3b8" }} />
                  <Tooltip />
                  <Bar dataKey="Baseline" fill="#f59e0b" radius={[3, 3, 0, 0]} />
                  <Bar dataKey="Optimized" fill="#38bdf8" radius={[3, 3, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function BenchmarksPage() {
  const { user, activeWorkspaceId } = useAuthStore();
  const canWrite = canWriteWorkspaceContent(resolveActiveWorkspaceRole(user, activeWorkspaceId));
  const [showForm, setShowForm] = useState(false);
  const [name, setName] = useState("Subquery vs Keyed Lookup Comparison");
  const [optimizationLabel, setOptimizationLabel] = useState("Narrow projection + indexed filter");
  const [baselineSql, setBaselineSql] = useState(
    "SELECT * FROM orders WHERE status = 'paid' ORDER BY total_cents DESC LIMIT 25;",
  );
  const [optimizedSql, setOptimizedSql] = useState(
    "SELECT id, customer_id, total_cents FROM orders WHERE customer_id = 42 ORDER BY ordered_at DESC LIMIT 25;",
  );

  const listQuery = useBenchmarks({ page: 1, page_size: 10 });
  const connectionsQuery = useConnections();
  const createMut = useCreateBenchmark();

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    createMut.mutate(
      {
        name,
        optimization_label: optimizationLabel,
        connection_id: connectionsQuery.data?.[0]?.id ?? null,
        execution_mode: "explain",
        baseline_sql: baselineSql,
        optimized_sql: optimizedSql,
      },
      {
        onSuccess: () => setShowForm(false),
      },
    );
  };

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-[var(--ql-text)]">Benchmark Comparison</h1>
          <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
            Side-by-side comparison separating PostgreSQL planner cost estimates from actual
            controlled EXPLAIN ANALYZE execution runtime.
          </p>
        </div>

        <button
          type="button"
          disabled={!canWrite}
          title={!canWrite ? "Viewer role is read-only" : undefined}
          onClick={() => setShowForm((prev) => !prev)}
          className="inline-flex items-center gap-1.5 rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" />
          <span>New Benchmark</span>
        </button>
      </div>

      {showForm && (
        <form
          onSubmit={handleSubmit}
          className="space-y-3 rounded-lg border border-sky-500/30 bg-[var(--ql-surface)] p-4"
        >
          <div className="grid gap-3 md:grid-cols-2">
            <input
              required
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Benchmark name"
              className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
            />
            <input
              required
              type="text"
              value={optimizationLabel}
              onChange={(e) => setOptimizationLabel(e.target.value)}
              placeholder="Optimization evaluated"
              className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
            />
          </div>

          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <div className="mb-1 text-[11px] font-medium text-[var(--ql-text-muted)]">
                Baseline SQL
              </div>
              <textarea
                required
                rows={4}
                value={baselineSql}
                onChange={(e) => setBaselineSql(e.target.value)}
                className="w-full rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] p-2 font-mono text-xs text-[var(--ql-text)]"
              />
            </div>
            <div>
              <div className="mb-1 text-[11px] font-medium text-[var(--ql-text-muted)]">
                Optimized SQL
              </div>
              <textarea
                required
                rows={4}
                value={optimizedSql}
                onChange={(e) => setOptimizedSql(e.target.value)}
                className="w-full rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] p-2 font-mono text-xs text-[var(--ql-text)]"
              />
            </div>
          </div>

          {createMut.isError && (
            <div className="rounded border border-rose-500/40 bg-rose-500/10 p-2 text-xs text-rose-300">
              {extractBenchmarkError(createMut.error)}
            </div>
          )}

          <div className="flex items-center justify-between text-[11px] text-[var(--ql-text-muted)]">
            <span>Default mode: safe planner-only EXPLAIN (read-only, zero index DDL auto-apply).</span>
            <button
              type="submit"
              disabled={createMut.isPending}
              className="inline-flex items-center gap-1.5 rounded bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              <span>{createMut.isPending ? "Running..." : "Compare Plans"}</span>
            </button>
          </div>
        </form>
      )}

      {listQuery.isLoading ? (
        <div className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-8 text-center text-xs text-[var(--ql-text-muted)]">
          Loading benchmarks...
        </div>
      ) : !listQuery.data || listQuery.data.items.length === 0 ? (
        <EmptyState
          icon={Gauge}
          title="No Benchmark Runs Found"
          description="Pair a baseline query with an optimized rewrite to inspect genuine PostgreSQL planner and timing deltas."
          phaseLabel="Benchmarks"
        />
      ) : (
        <div className="space-y-4">
          {listQuery.data.items.map((item) => (
            <BenchmarkComparisonCard key={item.id} item={item} />
          ))}
        </div>
      )}
    </div>
  );
}
