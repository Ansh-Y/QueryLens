import { Activity, CheckCircle2, Database, Lock, RefreshCw, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { StatusBadge } from "../components/common/StatusBadge";
import { useConnections, useTestConnection } from "../hooks/useQueryAnalysis";
import { formatApiErrorDetail } from "../services/apiClient";
import { resolveActiveWorkspaceRole, useAuthStore } from "../stores/authStore";

interface TestResultState {
  status: string;
  latency_ms: number;
  tested_at: string;
  detail?: string;
}

export function ConnectionsPage() {
  const { user, activeWorkspaceId } = useAuthStore();
  const activeRole = resolveActiveWorkspaceRole(user, activeWorkspaceId);
  const connectionsQuery = useConnections();
  const testMut = useTestConnection();
  const [resultsById, setResultsById] = useState<Record<string, TestResultState>>({});
  const [testError, setTestError] = useState<string | null>(null);

  const handleTest = (connectionId: string) => {
    setTestError(null);
    testMut.mutate(connectionId, {
      onSuccess: (res) => {
        setResultsById((prev) => ({
          ...prev,
          [connectionId]: res,
        }));
      },
      onError: (err) => {
        setTestError(formatApiErrorDetail(err, "Connection probe failed."));
      },
    });
  };

  const connections = connectionsQuery.data ?? [];

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-[var(--ql-text)]">Database Connections</h1>
          <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
            Workspace-isolated allowlisted PostgreSQL targets secured with Fernet encryption and read-only execution roles.
          </p>
        </div>
        {activeRole && (
          <StatusBadge tone="neutral">Workspace Role: {activeRole.toUpperCase()}</StatusBadge>
        )}
      </div>

      {testError && (
        <div className="rounded-md border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-300">
          {testError}
        </div>
      )}

      {connectionsQuery.isLoading ? (
        <div className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-8 text-center font-mono text-xs text-[var(--ql-text-muted)]">
          Loading workspace database connections...
        </div>
      ) : connectionsQuery.isError ? (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-6 text-xs text-rose-300">
          Failed to load connections: {formatApiErrorDetail(connectionsQuery.error)}
        </div>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {connections.map((conn) => {
            const probe = resultsById[conn.id];
            return (
              <div
                key={conn.id}
                className="space-y-4 rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4"
              >
                <div className="flex items-start justify-between gap-3 border-b border-[var(--ql-border)] pb-3">
                  <div className="flex items-center gap-2.5">
                    <div className="flex h-8 w-8 items-center justify-center rounded-md bg-sky-500/15 text-sky-400">
                      <Database className="h-4 w-4" />
                    </div>
                    <div>
                      <h2 className="text-sm font-semibold text-[var(--ql-text)]">{conn.name}</h2>
                      <div className="font-mono text-[11px] text-[var(--ql-text-muted)]">
                        {conn.engine}://{conn.host}:{conn.port}/{conn.database_name}
                      </div>
                    </div>
                  </div>
                  <StatusBadge tone={conn.is_active ? "success" : "danger"}>
                    {conn.is_active ? "Active" : "Inactive"}
                  </StatusBadge>
                </div>

                <div className="flex flex-wrap gap-2">
                  {conn.is_demo && (
                    <span className="inline-flex items-center gap-1 rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[11px] text-emerald-400">
                      <ShieldCheck className="h-3 w-3" /> Controlled Demo Target
                    </span>
                  )}
                  <span className="inline-flex items-center gap-1 rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2 py-0.5 text-[11px] text-[var(--ql-text-muted)]">
                    <Lock className="h-3 w-3" />{" "}
                    {conn.allow_explain_analyze ? "EXPLAIN + ANALYZE" : "Planner EXPLAIN Only"}
                  </span>
                </div>

                {probe && (
                  <div className="flex items-center justify-between rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-3 py-2 font-mono text-[11px]">
                    <span className="inline-flex items-center gap-1.5">
                      <CheckCircle2
                        className={`h-3.5 w-3.5 ${
                          probe.status === "healthy" ? "text-emerald-400" : "text-rose-400"
                        }`}
                      />
                      <span>Status: {probe.status}</span>
                    </span>
                    <span className="text-[var(--ql-text-muted)]">{probe.latency_ms.toFixed(2)} ms</span>
                  </div>
                )}

                <div className="flex items-center justify-between pt-1">
                  <span className="font-mono text-[10px] text-[var(--ql-text-muted)]">
                    ID: {conn.id.slice(0, 8)}…
                  </span>
                  <button
                    type="button"
                    disabled={testMut.isPending}
                    onClick={() => handleTest(conn.id)}
                    className="inline-flex items-center gap-1.5 rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-3 py-1.5 text-xs font-medium text-[var(--ql-text)] hover:border-sky-500/50 disabled:opacity-60"
                  >
                    {testMut.isPending ? (
                      <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Activity className="h-3.5 w-3.5 text-sky-400" />
                    )}
                    <span>Test Connection</span>
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
