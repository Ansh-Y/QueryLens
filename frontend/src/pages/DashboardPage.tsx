import { Activity, Bookmark, Database, Gauge } from "lucide-react";
import { Link } from "react-router-dom";
import { HealthStatusPanel } from "../components/dashboard/HealthStatusPanel";
import { OnboardingChecklist } from "../components/dashboard/OnboardingChecklist";
import {
  useBenchmarks,
  useConnections,
  useQueryHistory,
  useSavedQueries,
} from "../hooks/useQueryAnalysis";
import { useAuthStore } from "../stores/authStore";

export function DashboardPage() {
  const { user, activeWorkspaceId } = useAuthStore();
  const activeWs =
    user?.workspaces.find((w) => w.workspace_id === activeWorkspaceId) ?? user?.workspaces[0];

  const connectionsQuery = useConnections();
  const historyQuery = useQueryHistory({ page: 1, page_size: 5 });
  const savedQuery = useSavedQueries({ page: 1, page_size: 1 });
  const benchmarksQuery = useBenchmarks({ page: 1, page_size: 1 });

  const analyzedCount = historyQuery.data?.total_count ?? 0;
  const savedCount = savedQuery.data?.total_count ?? 0;
  const benchmarkCount = benchmarksQuery.data?.total_count ?? 0;
  const connectionCount = connectionsQuery.data?.length ?? 0;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-[var(--ql-text)]">
            Overview Dashboard
          </h1>
          <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
            {activeWs
              ? `Workspace "${activeWs.name}" observability, SQL analysis telemetry, and optimization summaries.`
              : "Control-plane observability, execution metrics, and optimization opportunities."}
          </p>
        </div>
        <Link
          to="/workspace"
          className="rounded-md bg-sky-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-sky-500"
        >
          Open SQL Workspace
        </Link>
      </div>

      <HealthStatusPanel />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Link
          to="/history"
          className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4 hover:border-sky-500/40"
        >
          <div className="flex items-center justify-between text-xs text-[var(--ql-text-muted)]">
            <span>Analyzed Queries</span>
            <Activity className="h-4 w-4 text-sky-400" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-[var(--ql-text)]">
            {analyzedCount}
          </div>
        </Link>

        <Link
          to="/saved-queries"
          className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4 hover:border-sky-500/40"
        >
          <div className="flex items-center justify-between text-xs text-[var(--ql-text-muted)]">
            <span>Saved Queries</span>
            <Bookmark className="h-4 w-4 text-amber-400" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-[var(--ql-text)]">
            {savedCount}
          </div>
        </Link>

        <Link
          to="/benchmarks"
          className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4 hover:border-sky-500/40"
        >
          <div className="flex items-center justify-between text-xs text-[var(--ql-text-muted)]">
            <span>Benchmarks Run</span>
            <Gauge className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-[var(--ql-text)]">
            {benchmarkCount}
          </div>
        </Link>

        <Link
          to="/connections"
          className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4 hover:border-sky-500/40"
        >
          <div className="flex items-center justify-between text-xs text-[var(--ql-text-muted)]">
            <span>Active Connections</span>
            <Database className="h-4 w-4 text-purple-400" />
          </div>
          <div className="mt-2 font-mono text-2xl font-semibold text-[var(--ql-text)]">
            {connectionCount}
          </div>
        </Link>
      </div>

      <OnboardingChecklist
        workspaceId={activeWs?.workspace_id}
        role={activeWs?.role}
        connectionCount={connectionCount}
        analyzedCount={analyzedCount}
        savedCount={savedCount}
        benchmarkCount={benchmarkCount}
      />
    </div>
  );
}
