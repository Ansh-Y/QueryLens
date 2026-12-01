import { Code2 } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";

export function SqlWorkspacePage() {
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold text-[var(--ql-text)]">SQL Workspace</h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Write, validate with pglast, and analyze read-only PostgreSQL SELECT queries.
        </p>
      </div>
      <EmptyState
        icon={Code2}
        title="Interactive Monaco SQL Editor Ready for Phase 2 Wiring"
        description="The workspace editor, PostgreSQL AST validation endpoint, and asynchronous Celery EXPLAIN submission flow will be enabled in Phase 2."
        phaseLabel="Phase 2: Vertical Slice"
      />
    </div>
  );
}
