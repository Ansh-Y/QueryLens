import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, Compass, RefreshCw, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { formatApiErrorDetail } from "../../services/apiClient";
import { seedDemoWorkspace } from "../../services/workspacesApi";
import type { WorkspaceRole } from "../../types/auth";

interface OnboardingChecklistProps {
  workspaceId?: string;
  role?: WorkspaceRole;
  connectionCount: number;
  analyzedCount: number;
  savedCount: number;
  benchmarkCount: number;
}

export function OnboardingChecklist({
  workspaceId,
  role,
  connectionCount,
  analyzedCount,
  savedCount,
  benchmarkCount,
}: OnboardingChecklistProps) {
  const queryClient = useQueryClient();
  const [seeding, setSeeding] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const canWrite = role !== "viewer";

  const steps = [
    {
      id: "connect",
      title: "1. Connect to PostgreSQL",
      description: "Inspect or test your controlled target connection.",
      done: connectionCount > 0,
      to: "/connections",
      cta: "Open Connections",
    },
    {
      id: "validate",
      title: "2. Validate SQL Safely",
      description: "Parse queries with PostgreSQL AST (pglast) before execution.",
      done: analyzedCount > 0 || savedCount > 0,
      to: "/workspace",
      cta: "Open SQL Editor",
    },
    {
      id: "analyze",
      title: "3. Analyze Execution Cost",
      description: "Run asynchronous Celery EXPLAIN jobs against demo tables.",
      done: analyzedCount > 0,
      to: "/workspace",
      cta: "Run EXPLAIN",
    },
    {
      id: "plan",
      title: "4. Understand Execution Plan Trees",
      description: "Inspect sequential scans, nested loops, sorts, and subtree cost.",
      done: analyzedCount > 0,
      to: "/plans",
      cta: "View Plan Tree",
    },
    {
      id: "recommendations",
      title: "5. Review Optimization Rules (R1–R10)",
      description: "Check deterministic index, sort, SELECT *, and offset diagnostics.",
      done: analyzedCount > 0,
      to: "/recommendations",
      cta: "View Findings",
    },
    {
      id: "benchmark",
      title: "6. Compare Before / After Benchmarks",
      description: "Measure planner cost & runtime deltas between baseline and rewrite.",
      done: benchmarkCount > 0,
      to: "/benchmarks",
      cta: "Open Benchmarks",
    },
  ];

  const completedCount = steps.filter((s) => s.done).length;

  const handleSeedDemo = async () => {
    if (!workspaceId) return;
    setSeeding(true);
    setFeedback(null);
    setErrorMsg(null);
    try {
      const res = await seedDemoWorkspace(workspaceId);
      setFeedback(
        `Seeded ${res.seeded_runs} plans, ${res.seeded_recommendations} recommendations, ` +
          `${res.seeded_saved_queries} saved queries, and ${res.seeded_benchmarks} benchmark.`,
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["connections"] }),
        queryClient.invalidateQueries({ queryKey: ["history"] }),
        queryClient.invalidateQueries({ queryKey: ["saved-queries"] }),
        queryClient.invalidateQueries({ queryKey: ["benchmarks"] }),
      ]);
    } catch (err) {
      setErrorMsg(formatApiErrorDetail(err, "Failed to load demo optimization scenarios."));
    } finally {
      setSeeding(false);
    }
  };

  return (
    <section
      aria-label="Guided Onboarding Checklist"
      className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--ql-border)] pb-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-md bg-sky-500/15 text-sky-400">
            <Compass className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-[var(--ql-text)]">
              Guided SQL Optimization Workflow ({completedCount}/{steps.length} Ready)
            </h2>
            <p className="text-xs text-[var(--ql-text-muted)]">
              Follow the six core QueryLens stages or load curated sample scenarios safely into this
              workspace.
            </p>
          </div>
        </div>

        <button
          type="button"
          disabled={!canWrite || !workspaceId || seeding}
          onClick={handleSeedDemo}
          className="inline-flex items-center gap-1.5 rounded-md border border-sky-500/40 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-300 transition-colors hover:bg-sky-500/20 disabled:cursor-not-allowed disabled:opacity-50"
          title={canWrite ? "Seed or safely reset demo optimization scenarios" : "Viewers have read-only access"}
        >
          {seeding ? (
            <RefreshCw className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Sparkles className="h-3.5 w-3.5" />
          )}
          {seeding ? "Loading Scenarios..." : "Load / Reset Sample Scenarios"}
        </button>
      </div>

      {feedback && (
        <div className="mt-3 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">
          {feedback}
        </div>
      )}
      {errorMsg && (
        <div className="mt-3 rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300">
          {errorMsg}
        </div>
      )}

      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {steps.map((step) => (
          <div
            key={step.id}
            className="flex flex-col justify-between rounded-md border border-[var(--ql-border)] bg-[var(--ql-bg)] p-3.5"
          >
            <div>
              <div className="flex items-start gap-2">
                {step.done ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                ) : (
                  <Circle className="mt-0.5 h-4 w-4 shrink-0 text-slate-500" />
                )}
                <div>
                  <h3 className="text-xs font-semibold text-[var(--ql-text)]">{step.title}</h3>
                  <p className="mt-1 text-[11px] leading-relaxed text-[var(--ql-text-muted)]">
                    {step.description}
                  </p>
                </div>
              </div>
            </div>
            <div className="mt-3 flex justify-end">
              <Link
                to={step.to}
                className="text-[11px] font-medium text-sky-400 hover:text-sky-300"
              >
                {step.cta} →
              </Link>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
