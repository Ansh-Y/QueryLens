import { CheckCircle2, Filter, Lightbulb, ShieldAlert } from "lucide-react";
import { useMemo, useState } from "react";
import type { QueryRecommendationsResponse, RecommendationItem } from "../../types/query";
import { EmptyState } from "../common/EmptyState";
import { StatusBadge } from "../common/StatusBadge";

interface RecommendationsListProps {
  data: QueryRecommendationsResponse;
}

const SEVERITY_OPTIONS = ["all", "critical", "high", "medium", "low", "info"] as const;
const CATEGORY_OPTIONS = ["all", "indexing", "sorting", "cardinality", "joins", "io"] as const;

function getSeverityTone(severity: string): "danger" | "warning" | "neutral" | "success" {
  if (severity === "critical" || severity === "high") return "danger";
  if (severity === "medium") return "warning";
  if (severity === "info") return "success";
  return "neutral";
}

function getDiagTone(status: string): "danger" | "warning" | "neutral" | "success" {
  if (status === "triggered") return "warning";
  if (status === "passed") return "success";
  return "neutral";
}

function RecommendationCard({ item }: { item: RecommendationItem }) {
  return (
    <article className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-4">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--ql-border)] pb-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge tone={getSeverityTone(item.severity)}>
              <span className="uppercase">{item.severity}</span>
            </StatusBadge>
            <span className="rounded border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2 py-0.5 font-mono text-[11px] font-semibold text-sky-400">
              {item.rule_id}
            </span>
            <span className="rounded border border-[var(--ql-border)] px-2 py-0.5 text-[11px] capitalize text-[var(--ql-text-muted)]">
              {item.category}
            </span>
          </div>
          <h3 className="text-sm font-semibold text-[var(--ql-text)]">{item.title}</h3>
        </div>

        <div className="text-right font-mono text-xs">
          <div className="text-[10px] text-[var(--ql-text-muted)]">Confidence</div>
          <div className="font-semibold text-[var(--ql-text)]">
            {Math.round(item.confidence_score * 100)}%
          </div>
        </div>
      </div>

      <div className="mt-3 grid gap-3 text-xs md:grid-cols-2">
        <div className="space-y-2">
          <div>
            <div className="font-semibold text-[var(--ql-text)]">Detected Issue</div>
            <p className="mt-0.5 leading-relaxed text-[var(--ql-text-muted)]">{item.explanation}</p>
          </div>
          <div>
            <div className="font-semibold text-[var(--ql-text)]">Suggested Optimization</div>
            <p className="mt-0.5 leading-relaxed text-emerald-600 dark:text-emerald-300">
              {item.suggested_action}
            </p>
          </div>
          <div>
            <div className="font-semibold text-[var(--ql-text)]">Trade-offs</div>
            <p className="mt-0.5 leading-relaxed text-[var(--ql-text-muted)]">{item.trade_offs}</p>
          </div>
        </div>

        <div>
          <div className="mb-1 font-semibold text-[var(--ql-text)]">Supporting Evidence</div>
          <pre className="max-h-48 overflow-auto rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] p-2.5 font-mono text-[11px] text-[var(--ql-text)]">
            {JSON.stringify(item.evidence, null, 2)}
          </pre>
        </div>
      </div>
    </article>
  );
}

export function RecommendationsList({ data }: RecommendationsListProps) {
  const [severityFilter, setSeverityFilter] = useState<string>("all");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");

  const filtered = useMemo(
    () =>
      data.recommendations.filter((rec) => {
        if (severityFilter !== "all" && rec.severity !== severityFilter) {
          return false;
        }
        if (categoryFilter !== "all" && rec.category !== categoryFilter) {
          return false;
        }
        return true;
      }),
    [data.recommendations, severityFilter, categoryFilter],
  );

  const diagnosticEntries = useMemo(
    () => Object.values(data.diagnostics).sort((a, b) => a.rule_id.localeCompare(b.rule_id)),
    [data.diagnostics],
  );

  return (
    <div className="space-y-4">
      {diagnosticEntries.length > 0 && (
        <section className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-3">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-[var(--ql-text)]">
            <ShieldAlert className="h-3.5 w-3.5 text-sky-400" />
            <span>Rule Evaluation Telemetry</span>
          </div>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-5">
            {diagnosticEntries.map((diag) => (
              <div
                key={diag.rule_id}
                className="rounded border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] p-2 text-xs"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono font-semibold text-[var(--ql-text)]">
                    {diag.rule_id}
                  </span>
                  <StatusBadge tone={getDiagTone(diag.status)}>
                    {diag.status.replace("_", " ")}
                  </StatusBadge>
                </div>
                {diag.reason && (
                  <p className="mt-1 line-clamp-2 text-[11px] text-[var(--ql-text-muted)]">
                    {diag.reason}
                  </p>
                )}
              </div>
            ))}
          </div>
        </section>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] px-4 py-2.5 text-xs">
        <div className="flex items-center gap-2 text-[var(--ql-text-muted)]">
          <Filter className="h-3.5 w-3.5 text-sky-400" />
          <span>
            Showing <strong className="text-[var(--ql-text)]">{filtered.length}</strong> of{" "}
            <strong className="text-[var(--ql-text)]">{data.total_count}</strong> recommendations
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-1.5 text-[var(--ql-text-muted)]">
            <span>Severity</span>
            <select
              aria-label="Filter by severity"
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="rounded border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2 py-1 text-xs text-[var(--ql-text)]"
            >
              {SEVERITY_OPTIONS.map((opt) => (
                <option key={opt} value={opt}>
                  {opt === "all" ? "All severities" : opt}
                </option>
              ))}
            </select>
          </label>

          <label className="flex items-center gap-1.5 text-[var(--ql-text-muted)]">
            <span>Category</span>
            <select
              aria-label="Filter by category"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="rounded border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2 py-1 text-xs text-[var(--ql-text)]"
            >
              {CATEGORY_OPTIONS.map((opt) => (
                <option key={opt} value={opt}>
                  {opt === "all" ? "All categories" : opt}
                </option>
              ))}
            </select>
          </label>
        </div>
      </div>

      {data.recommendations.length === 0 ? (
        <EmptyState
          icon={CheckCircle2}
          title="No Optimization Issues Detected"
          description="No deterministic optimization rules fired for this query plan. Rules requiring runtime execution or buffer telemetry (such as R3 and R5) are marked as insufficient evidence under planner-only EXPLAIN."
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Lightbulb}
          title="No Recommendations Match Active Filters"
          description="Adjust the severity or category filters above to inspect persisted optimization findings."
        />
      ) : (
        <div className="space-y-3">
          {filtered.map((item) => (
            <RecommendationCard key={item.id} item={item} />
          ))}
        </div>
      )}
    </div>
  );
}
