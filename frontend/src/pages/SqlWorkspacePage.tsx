import { AlertCircle, CheckCircle2, Code2, Loader2, Play, ShieldCheck } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { EmptyState } from "../components/common/EmptyState";
import { StatusBadge } from "../components/common/StatusBadge";
import { RecommendationsList } from "../components/recommendations/RecommendationsList";

const SqlMonacoEditor = lazy(() =>
  import("../components/editor/SqlMonacoEditor").then((m) => ({ default: m.SqlMonacoEditor })),
);
const ExecutionPlanTreeViewer = lazy(() =>
  import("../components/execution-plan/ExecutionPlanTreeViewer").then((m) => ({
    default: m.ExecutionPlanTreeViewer,
  })),
);
import {
  useAnalyzeQuery,
  useConnections,
  useExecutionPlan,
  useJobStatus,
  useRecommendations,
  useValidateQuery,
} from "../hooks/useQueryAnalysis";
import { ApiError } from "../services/apiClient";
import {
  canWriteWorkspaceContent,
  resolveActiveWorkspaceRole,
  useAuthStore,
} from "../stores/authStore";
import { useWorkspaceStore } from "../stores/workspaceStore";

const SAMPLE_PRESETS: Array<{ label: string; sql: string }> = [
  {
    label: "Seq Scan + Sort",
    sql: `SELECT id, customer_id, total_cents, ordered_at
FROM orders
WHERE status = 'paid'
ORDER BY total_cents DESC
LIMIT 25;`,
  },
  {
    label: "Index Scan",
    sql: `SELECT id, email, full_name, tier
FROM customers
WHERE email = 'customer_42@example.com';`,
  },
  {
    label: "Nested Loop Join",
    sql: `SELECT o.id, o.total_cents, oi.product_id, oi.quantity
FROM orders o
JOIN order_items oi ON oi.order_id = o.id
WHERE o.customer_id = 42;`,
  },
  {
    label: "Hash Join + Agg",
    sql: `SELECT c.country_code, COUNT(o.id) AS order_count, SUM(o.total_cents) AS revenue_cents
FROM customers c
JOIN orders o ON o.customer_id = c.id
WHERE c.tier = 'enterprise'
GROUP BY c.country_code
ORDER BY revenue_cents DESC;`,
  },
  {
    label: "CTE + Subquery",
    sql: `WITH top_customers AS (
    SELECT customer_id, SUM(total_cents) AS spend
    FROM orders
    GROUP BY customer_id
    HAVING SUM(total_cents) > 500000
)
SELECT c.email, t.spend
FROM customers c
JOIN top_customers t ON t.customer_id = c.id
ORDER BY t.spend DESC
LIMIT 20;`,
  },
];

function extractApiErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    try {
      const parsed = JSON.parse(error.message) as {
        detail?: string | { message?: string; errors?: Array<{ code: string; message: string }> };
      };
      if (typeof parsed.detail === "string") {
        return parsed.detail;
      }
      if (parsed.detail?.errors?.length) {
        return parsed.detail.errors.map((e) => `[${e.code}] ${e.message}`).join(" | ");
      }
      if (parsed.detail?.message) {
        return parsed.detail.message;
      }
    } catch {
      return error.message;
    }
  }
  return error instanceof Error ? error.message : "Unexpected request error";
}

function getJobTone(status: string): "success" | "warning" | "danger" | "neutral" {
  if (status === "completed") return "success";
  if (status === "failed" || status === "timed_out") return "danger";
  if (status === "running" || status === "queued" || status === "pending") return "warning";
  return "neutral";
}

export function SqlWorkspacePage() {
  const {
    sql,
    selectedConnectionId,
    activeJobId,
    selectedPlanNodeId,
    setSql,
    setSelectedConnectionId,
    setActiveJobId,
    setSelectedPlanNodeId,
  } = useWorkspaceStore();

  const [activeTab, setActiveTab] = useState<"tree" | "recommendations" | "json">("tree");
  const { user, activeWorkspaceId } = useAuthStore();
  const canAnalyze = canWriteWorkspaceContent(resolveActiveWorkspaceRole(user, activeWorkspaceId));

  const connectionsQuery = useConnections();
  const effectiveConnectionId = selectedConnectionId ?? connectionsQuery.data?.[0]?.id ?? null;
  const validateMutation = useValidateQuery();
  const analyzeMutation = useAnalyzeQuery();
  const jobQuery = useJobStatus(activeJobId);
  const isCompleted = jobQuery.data?.status === "completed";
  const planQuery = useExecutionPlan(activeJobId, isCompleted);
  const recsQuery = useRecommendations(activeJobId, isCompleted);

  const handleValidate = () => {
    validateMutation.mutate(sql);
  };

  const handleAnalyze = () => {
    validateMutation.reset();
    analyzeMutation.mutate(
      {
        sql,
        connection_id: effectiveConnectionId,
      },
      {
        onSuccess: (response) => {
          setActiveJobId(response.job_id);
        },
      },
    );
  };

  const isJobInFlight =
    Boolean(activeJobId) &&
    (!jobQuery.data ||
      jobQuery.data.status === "pending" ||
      jobQuery.data.status === "queued" ||
      jobQuery.data.status === "running");

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold text-[var(--ql-text)]">SQL Workspace</h1>
          <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
            Validate read-only PostgreSQL SELECT queries via pglast and inspect live execution
            plans and optimization findings.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex items-center gap-2 text-xs text-[var(--ql-text-muted)]">
            <span>Target DB</span>
            <select
              aria-label="Target Database Connection"
              value={effectiveConnectionId ?? ""}
              onChange={(e) => setSelectedConnectionId(e.target.value || null)}
              className="rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface)] px-2.5 py-1.5 text-xs text-[var(--ql-text)] focus:border-sky-500 focus:outline-none"
            >
              {connectionsQuery.isLoading && <option value="">Loading connections...</option>}
              {connectionsQuery.isError && <option value="">Failed to load connections</option>}
              {connectionsQuery.data?.map((conn) => (
                <option key={conn.id} value={conn.id}>
                  {conn.name} ({conn.database_name})
                </option>
              ))}
            </select>
          </label>

          <button
            type="button"
            onClick={handleValidate}
            disabled={validateMutation.isPending || !sql.trim()}
            className="inline-flex items-center gap-1.5 rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-3 py-1.5 text-xs font-medium text-[var(--ql-text)] hover:border-sky-500/50 disabled:opacity-50"
          >
            {validateMutation.isPending ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <ShieldCheck className="h-3.5 w-3.5 text-sky-400" />
            )}
            <span>Validate</span>
          </button>

          <button
            type="button"
            onClick={handleAnalyze}
            disabled={!canAnalyze || analyzeMutation.isPending || isJobInFlight || !sql.trim()}
            title={!canAnalyze ? "Viewer role cannot submit analysis jobs" : undefined}
            className="inline-flex items-center gap-1.5 rounded-md bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {analyzeMutation.isPending || isJobInFlight ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            <span>Analyze</span>
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] font-medium text-[var(--ql-text-muted)]">Presets:</span>
        {SAMPLE_PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            onClick={() => setSql(preset.sql)}
            className="rounded border border-[var(--ql-border)] bg-[var(--ql-surface)] px-2 py-1 text-[11px] text-[var(--ql-text-muted)] hover:border-sky-500/50 hover:text-[var(--ql-text)]"
          >
            {preset.label}
          </button>
        ))}
      </div>

      <Suspense
        fallback={
          <div className="flex h-[260px] items-center justify-center rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] font-mono text-xs text-[var(--ql-text-muted)]">
            Loading SQL editor...
          </div>
        }
      >
        <SqlMonacoEditor
          value={sql}
          onChange={setSql}
          onRunShortcut={handleAnalyze}
          connectionId={effectiveConnectionId}
        />
      </Suspense>

      {validateMutation.isError && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>{extractApiErrorMessage(validateMutation.error)}</div>
        </div>
      )}

      {validateMutation.data && (
        <div
          className={`rounded-lg border p-3 text-xs ${
            validateMutation.data.is_valid
              ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-200"
              : "border-rose-500/40 bg-rose-500/10 text-rose-200"
          }`}
        >
          {validateMutation.data.is_valid ? (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-medium">
                <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                <span>Valid PostgreSQL SELECT statement</span>
              </div>
              {validateMutation.data.metadata && (
                <div className="flex flex-wrap gap-3 font-mono text-[11px] text-[var(--ql-text-muted)]">
                  <span>
                    Tables: {validateMutation.data.metadata.tables.join(", ") || "none"}
                  </span>
                  {validateMutation.data.sql_fingerprint && (
                    <span>FP: {validateMutation.data.sql_fingerprint.slice(0, 12)}</span>
                  )}
                  {validateMutation.data.metadata.cte_names.length > 0 && (
                    <span>CTEs: {validateMutation.data.metadata.cte_names.join(", ")}</span>
                  )}
                  {validateMutation.data.metadata.has_joins && (
                    <span>Joins: {validateMutation.data.metadata.joins.join(", ")}</span>
                  )}
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-1">
              <div className="flex items-center gap-2 font-semibold">
                <AlertCircle className="h-4 w-4 text-rose-400" />
                <span>SQL Validation Rejected</span>
              </div>
              {validateMutation.data.errors.map((err, idx) => (
                <div key={`${err.code}-${idx}`} className="font-mono text-[11px]">
                  [{err.code}] {err.message}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {analyzeMutation.isError && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>{extractApiErrorMessage(analyzeMutation.error)}</div>
        </div>
      )}

      {activeJobId && jobQuery.data && (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] px-4 py-3 text-xs">
          <div className="flex items-center gap-3">
            <span className="font-mono text-[11px] text-[var(--ql-text-muted)]">
              Job {jobQuery.data.job_id.slice(0, 8)}
            </span>
            <StatusBadge tone={getJobTone(jobQuery.data.status)}>
              {isJobInFlight && <Loader2 className="h-3 w-3 animate-spin" />}
              <span className="uppercase">{jobQuery.data.status}</span>
            </StatusBadge>
            {jobQuery.data.sql_fingerprint && (
              <span className="rounded border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2 py-0.5 font-mono text-[11px] text-[var(--ql-text-muted)]">
                FP {jobQuery.data.sql_fingerprint.slice(0, 12)}
              </span>
            )}
            {jobQuery.data.error_message && (
              <span className="text-rose-400">{jobQuery.data.error_message}</span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-4 font-mono text-[11px] text-[var(--ql-text-muted)]">
            <span>
              Planning:{" "}
              <strong className="text-[var(--ql-text)]">
                {jobQuery.data.planning_time_ms !== null
                  ? `${jobQuery.data.planning_time_ms.toFixed(2)} ms`
                  : "—"}
              </strong>
            </span>
            <span>
              Total Cost:{" "}
              <strong className="text-[var(--ql-text)]">
                {jobQuery.data.total_cost !== null ? jobQuery.data.total_cost.toFixed(2) : "—"}
              </strong>
            </span>
          </div>
        </div>
      )}

      {planQuery.isLoading && (
        <div className="flex items-center justify-center rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] py-16 text-xs text-[var(--ql-text-muted)]">
          <Loader2 className="mr-2 h-4 w-4 animate-spin text-sky-400" />
          Loading PostgreSQL execution plan...
        </div>
      )}

      {planQuery.isError && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>{extractApiErrorMessage(planQuery.error)}</div>
        </div>
      )}

      {planQuery.data ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge tone="neutral">{planQuery.data.node_count} nodes</StatusBadge>
              <StatusBadge tone="neutral">Depth {planQuery.data.max_depth}</StatusBadge>
              {planQuery.data.has_seq_scan && <StatusBadge tone="warning">Seq Scan</StatusBadge>}
              {planQuery.data.has_index_scan && (
                <StatusBadge tone="success">Index Scan</StatusBadge>
              )}
              {planQuery.data.has_nested_loop && (
                <StatusBadge tone="neutral">Nested Loop</StatusBadge>
              )}
              {planQuery.data.has_sort && <StatusBadge tone="neutral">Sort</StatusBadge>}
            </div>

            <div className="inline-flex rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface)] p-0.5 text-xs">
              <button
                type="button"
                onClick={() => setActiveTab("tree")}
                className={`rounded px-3 py-1 font-medium ${
                  activeTab === "tree"
                    ? "bg-sky-500/20 text-sky-400"
                    : "text-[var(--ql-text-muted)] hover:text-[var(--ql-text)]"
                }`}
              >
                Plan Tree
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("recommendations")}
                className={`rounded px-3 py-1 font-medium ${
                  activeTab === "recommendations"
                    ? "bg-sky-500/20 text-sky-400"
                    : "text-[var(--ql-text-muted)] hover:text-[var(--ql-text)]"
                }`}
              >
                Recommendations ({recsQuery.data?.total_count ?? 0})
              </button>
              <button
                type="button"
                onClick={() => setActiveTab("json")}
                className={`rounded px-3 py-1 font-medium ${
                  activeTab === "json"
                    ? "bg-sky-500/20 text-sky-400"
                    : "text-[var(--ql-text-muted)] hover:text-[var(--ql-text)]"
                }`}
              >
                Raw EXPLAIN JSON
              </button>
            </div>
          </div>

          {activeTab === "tree" ? (
            <Suspense
              fallback={
                <div className="flex h-[520px] items-center justify-center rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] font-mono text-xs text-[var(--ql-text-muted)]">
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
          ) : activeTab === "recommendations" ? (
            recsQuery.isLoading ? (
              <div className="flex items-center justify-center rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] py-12 text-xs text-[var(--ql-text-muted)]">
                <Loader2 className="mr-2 h-4 w-4 animate-spin text-sky-400" />
                Loading recommendations...
              </div>
            ) : recsQuery.data ? (
              <RecommendationsList data={recsQuery.data} />
            ) : (
              <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
                Unable to load persisted recommendations for this query run.
              </div>
            )
          ) : (
            <pre className="max-h-[520px] overflow-auto rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4 font-mono text-xs text-[var(--ql-text)]">
              {JSON.stringify(planQuery.data.raw_plan_json, null, 2)}
            </pre>
          )}
        </div>
      ) : (
        !activeJobId && (
          <EmptyState
            icon={Code2}
            title="Ready to Analyze PostgreSQL Queries"
            description="Edit or pick a preset SELECT query above, validate its AST with pglast, and run Analyze to execute PostgreSQL EXPLAIN (SUMMARY, FORMAT JSON) via Celery."
          />
        )
      )}
    </div>
  );
}
