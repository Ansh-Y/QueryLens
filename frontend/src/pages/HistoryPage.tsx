import { AlertTriangle, ChevronLeft, ChevronRight, Flame, History, Search } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { EmptyState } from "../components/common/EmptyState";
import { StatusBadge } from "../components/common/StatusBadge";
import { useQueryHistory } from "../hooks/useQueryAnalysis";
import { useWorkspaceStore } from "../stores/workspaceStore";

function getStatusTone(status: string): "success" | "warning" | "danger" | "neutral" {
  if (status === "completed") return "success";
  if (status === "failed" || status === "timed_out") return "danger";
  if (status === "running" || status === "queued" || status === "pending") return "warning";
  return "neutral";
}

export function HistoryPage() {
  const navigate = useNavigate();
  const { setActiveJobId, setSql } = useWorkspaceStore();

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [fingerprintFilter, setFingerprintFilter] = useState("");
  const [sortBy, setSortBy] = useState<
    "created_at" | "execution_time_ms" | "total_cost" | "planning_time_ms"
  >("created_at");
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);

  const historyQuery = useQueryHistory({
    page,
    page_size: 15,
    status: statusFilter || undefined,
    fingerprint: fingerprintFilter || undefined,
    search: search || undefined,
    sort_by: sortBy,
    sort_order: sortOrder,
  });

  const data = historyQuery.data;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div>
        <h1 className="text-lg font-semibold text-[var(--ql-text)]">Query History</h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Workspace-isolated execution runs grouped by structural SHA-256 fingerprints with
          Top-K ranking and sliding-window latency spike detection.
        </p>
      </div>

      {/* Filters & Sorting Toolbar */}
      <div className="grid gap-3 rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-3 md:grid-cols-5">
        <label className="relative md:col-span-2">
          <span className="sr-only">Search SQL history</span>
          <Search className="pointer-events-none absolute top-2.5 left-2.5 h-3.5 w-3.5 text-[var(--ql-text-muted)]" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search SQL or fingerprint..."
            className="w-full rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] py-1.5 pr-2 pl-8 text-xs text-[var(--ql-text)] placeholder:text-[var(--ql-text-muted)] focus:border-sky-500 focus:outline-none"
          />
        </label>

        <input
          type="text"
          value={fingerprintFilter}
          onChange={(e) => {
            setFingerprintFilter(e.target.value);
            setPage(1);
          }}
          placeholder="Fingerprint prefix..."
          aria-label="Filter by fingerprint"
          className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 font-mono text-xs text-[var(--ql-text)] placeholder:text-[var(--ql-text-muted)] focus:border-sky-500 focus:outline-none"
        />

        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => {
            setStatusFilter(e.target.value);
            setPage(1);
          }}
          className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1.5 text-xs text-[var(--ql-text)]"
        >
          <option value="">All Statuses</option>
          <option value="completed">completed</option>
          <option value="queued">queued</option>
          <option value="running">running</option>
          <option value="failed">failed</option>
          <option value="timed_out">timed_out</option>
        </select>

        <div className="flex gap-1.5">
          <select
            aria-label="Sort field"
            value={sortBy}
            onChange={(e) =>
              setSortBy(
                e.target.value as
                  | "created_at"
                  | "execution_time_ms"
                  | "total_cost"
                  | "planning_time_ms",
              )
            }
            className="flex-1 rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2 py-1.5 text-xs text-[var(--ql-text)]"
          >
            <option value="created_at">Created Time</option>
            <option value="total_cost">Est. Total Cost</option>
            <option value="planning_time_ms">Planning Time</option>
            <option value="execution_time_ms">Execution Time</option>
          </select>
          <button
            type="button"
            onClick={() => setSortOrder((prev) => (prev === "desc" ? "asc" : "desc"))}
            className="rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2 py-1.5 font-mono text-xs text-[var(--ql-text)] hover:border-sky-500/50"
          >
            {sortOrder.toUpperCase()}
          </button>
        </div>
      </div>

      {/* Telemetry Highlights: Top-K & Sliding Window Alerts */}
      {data && (data.top_slow_queries.length > 0 || data.latency_spikes.length > 0) && (
        <div className="grid gap-4 md:grid-cols-2">
          {data.top_slow_queries.length > 0 && (
            <div className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-[var(--ql-text)]">
                <Flame className="h-4 w-4 text-amber-400" />
                <span>Top-K Most Expensive Fingerprints (Min-Heap)</span>
              </div>
              <div className="mt-3 space-y-2">
                {data.top_slow_queries.map((entry) => (
                  <div
                    key={entry.sql_fingerprint}
                    className="flex items-center justify-between gap-2 rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-2 text-xs"
                  >
                    <div className="min-w-0 flex-1">
                      <button
                        type="button"
                        onClick={() => {
                          setFingerprintFilter(entry.sql_fingerprint);
                          setPage(1);
                        }}
                        className="font-mono text-[11px] text-sky-400 hover:underline"
                      >
                        {entry.sql_fingerprint.slice(0, 14)}... ({entry.occurrence_count} runs)
                      </button>
                      {entry.sample_sql_preview && (
                        <div className="truncate font-mono text-[11px] text-[var(--ql-text-muted)]">
                          {entry.sample_sql_preview}
                        </div>
                      )}
                    </div>
                    <div className="shrink-0 text-right font-mono text-[11px] text-amber-400">
                      {entry.metric_name === "execution_time_ms"
                        ? `${entry.score.toFixed(1)} ms`
                        : `cost ${entry.score.toFixed(1)}`}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {data.latency_spikes.length > 0 && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-500/5 p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-rose-300">
                <AlertTriangle className="h-4 w-4 text-rose-400" />
                <span>Sliding-Window Latency Spikes</span>
              </div>
              <div className="mt-3 space-y-2">
                {data.latency_spikes.map((spike) => (
                  <div
                    key={spike.sql_fingerprint}
                    className="rounded border border-rose-500/30 bg-[var(--ql-bg)] px-2.5 py-2 text-xs"
                  >
                    <div className="flex items-center justify-between font-mono text-[11px]">
                      <span className="text-sky-400">{spike.sql_fingerprint.slice(0, 14)}...</span>
                      <span className="text-rose-400">
                        {spike.observed_latency_ms.toFixed(2)} ms
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-[var(--ql-text-muted)]">{spike.reason}</p>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Main History Table */}
      {historyQuery.isLoading ? (
        <div className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-8 text-center text-xs text-[var(--ql-text-muted)]">
          Loading query execution history...
        </div>
      ) : historyQuery.isError ? (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 text-xs text-rose-300">
          Failed to load query history.
        </div>
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          icon={History}
          title="No Matching Query Runs Found"
          description="Executed query runs, fingerprints, and telemetry appear here once queries are submitted in SQL Workspace."
          phaseLabel="Query History & Telemetry"
        />
      ) : (
        <div className="overflow-hidden rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)]">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-[var(--ql-border)] bg-[var(--ql-bg)] text-[11px] uppercase tracking-wide text-[var(--ql-text-muted)]">
                <tr>
                  <th className="px-3 py-2.5">SQL / Fingerprint</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="px-3 py-2.5">Est. Cost</th>
                  <th className="px-3 py-2.5">Timing (ms)</th>
                  <th className="px-3 py-2.5">Recs</th>
                  <th className="px-3 py-2.5">Created</th>
                  <th className="px-3 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--ql-border)]">
                {data.items.map((item) => (
                  <tr key={item.query_run_id} className="hover:bg-[var(--ql-bg)]/60">
                    <td className="max-w-md px-3 py-2.5">
                      <div className="truncate font-mono text-[11px] text-[var(--ql-text)]">
                        {item.sql_preview}
                      </div>
                      <div className="mt-0.5 flex items-center gap-2 font-mono text-[10px] text-[var(--ql-text-muted)]">
                        <span>{item.connection_name}</span>
                        {item.sql_fingerprint && (
                          <span>· fp {item.sql_fingerprint.slice(0, 12)}</span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-2.5">
                      <StatusBadge tone={getStatusTone(item.status)}>{item.status}</StatusBadge>
                    </td>
                    <td className="px-3 py-2.5 font-mono">
                      {item.total_cost !== null ? item.total_cost.toFixed(2) : "—"}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px]">
                      {item.execution_time_ms !== null
                        ? `${item.execution_time_ms.toFixed(2)} exec`
                        : item.planning_time_ms !== null
                          ? `${item.planning_time_ms.toFixed(2)} plan`
                          : "—"}
                    </td>
                    <td className="px-3 py-2.5 font-mono">{item.recommendation_count}</td>
                    <td className="px-3 py-2.5 text-[11px] text-[var(--ql-text-muted)]">
                      {new Date(item.created_at).toLocaleString()}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            setSql(item.normalized_sql || item.sql_preview);
                            setActiveJobId(item.query_run_id);
                            navigate("/workspace");
                          }}
                          className="rounded border border-[var(--ql-border)] px-2 py-1 text-[11px] hover:border-sky-500/50"
                        >
                          Edit
                        </button>
                        {item.has_plan && (
                          <button
                            type="button"
                            onClick={() => {
                              setActiveJobId(item.query_run_id);
                              navigate("/plans");
                            }}
                            className="rounded border border-sky-500/40 bg-sky-500/10 px-2 py-1 text-[11px] text-sky-400 hover:bg-sky-500/20"
                          >
                            Plan
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex items-center justify-between border-t border-[var(--ql-border)] px-3 py-2.5 text-xs text-[var(--ql-text-muted)]">
            <span>
              Page {data.page} of {data.total_pages} · {data.total_count} total runs
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={data.page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="inline-flex items-center gap-1 rounded border border-[var(--ql-border)] px-2 py-1 disabled:opacity-40"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
                Prev
              </button>
              <button
                type="button"
                disabled={data.page >= data.total_pages}
                onClick={() => setPage((p) => p + 1)}
                className="inline-flex items-center gap-1 rounded border border-[var(--ql-border)] px-2 py-1 disabled:opacity-40"
              >
                Next
                <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
