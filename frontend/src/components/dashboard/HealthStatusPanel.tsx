import { RefreshCw } from "lucide-react";
import { useSystemHealth } from "../../hooks/useSystemHealth";
import { StatusBadge } from "../common/StatusBadge";

const SERVICE_LABELS: Array<{ key: "app_db" | "demo_db" | "redis"; label: string; role: string }> = [
  { key: "app_db", label: "Application DB", role: "PostgreSQL Control Plane" },
  { key: "demo_db", label: "Controlled Demo DB", role: "PostgreSQL Target (Read-Only)" },
  { key: "redis", label: "Redis Broker & Cache", role: "Celery Queue & Cache" },
];

export function HealthStatusPanel() {
  const { data, isLoading, isError, refetch, isFetching } = useSystemHealth();

  return (
    <section className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4">
      <div className="flex items-center justify-between gap-4 border-b border-[var(--ql-border)] pb-3">
        <div>
          <h2 className="text-sm font-semibold text-[var(--ql-text)]">
            Live Platform Infrastructure Status
          </h2>
          <p className="text-xs text-[var(--ql-text-muted)]">
            Real-time dependency probes from <code className="font-mono">/api/v1/health/ready</code>
          </p>
        </div>
        <div className="flex items-center gap-2">
          {isLoading ? (
            <StatusBadge tone="neutral">Probing...</StatusBadge>
          ) : isError || !data ? (
            <StatusBadge tone="danger">API Unreachable</StatusBadge>
          ) : data.status === "ready" ? (
            <StatusBadge tone="success">All Systems Ready</StatusBadge>
          ) : (
            <StatusBadge tone="warning">Degraded</StatusBadge>
          )}
          <button
            type="button"
            onClick={() => void refetch()}
            className="inline-flex items-center gap-1 rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2.5 py-1 text-xs font-medium text-[var(--ql-text)] hover:border-sky-500/50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${isFetching ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        {SERVICE_LABELS.map((item) => {
          const check = data?.checks[item.key];
          return (
            <div
              key={item.key}
              className="rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] p-3"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-[var(--ql-text)]">{item.label}</span>
                {isLoading ? (
                  <StatusBadge tone="neutral">...</StatusBadge>
                ) : check?.status === "up" ? (
                  <StatusBadge tone="success">UP</StatusBadge>
                ) : check?.status === "disabled" ? (
                  <StatusBadge tone="neutral">DISABLED</StatusBadge>
                ) : (
                  <StatusBadge tone="danger">DOWN</StatusBadge>
                )}
              </div>
              <p className="mt-1 text-[11px] text-[var(--ql-text-muted)]">{item.role}</p>
              <div className="mt-2 font-mono text-xs text-[var(--ql-text)]">
                {check ? `${check.latency_ms.toFixed(2)} ms` : "—"}
                {check?.detail ? (
                  <span
                    className={`ml-2 text-[11px] ${
                      check.status === "disabled"
                        ? "text-[var(--ql-text-muted)]"
                        : "text-rose-400"
                    }`}
                  >
                    ({check.detail})
                  </span>
                ) : null}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
