import { Database } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";

export function ConnectionsPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold text-[var(--ql-text)]">Database Connections</h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Allowlisted PostgreSQL target databases with Fernet-encrypted credentials and read-only roles.
        </p>
      </div>
      <EmptyState
        icon={Database}
        title="Connection Registry Pending Auth & Workspace RBAC"
        description="Controlled demo PostgreSQL connection management and live connection testing endpoints will be enabled in Phases 2 and 5."
        phaseLabel="Phase 2 / 5: Connections"
      />
    </div>
  );
}
