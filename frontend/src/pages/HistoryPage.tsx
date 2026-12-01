import { History } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";

export function HistoryPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold text-[var(--ql-text)]">Query History</h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Paginated execution history grouped by structural SHA-256 SQL fingerprints.
        </p>
      </div>
      <EmptyState
        icon={History}
        title="Query History Is Empty"
        description="Executed query runs, statuses, fingerprints, and latency measurements will populate as queries are analyzed."
        phaseLabel="Phase 2–4: History & Fingerprinting"
      />
    </div>
  );
}
