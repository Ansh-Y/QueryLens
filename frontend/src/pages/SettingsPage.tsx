import { Settings } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";

export function SettingsPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-lg font-semibold text-[var(--ql-text)]">Workspace Settings</h1>
        <p className="mt-1 text-xs text-[var(--ql-text-muted)]">
          Manage workspace members, roles, execution timeout policies, and RLS isolation boundaries.
        </p>
      </div>
      <EmptyState
        icon={Settings}
        title="Workspace Administration Ready in Phase 5"
        description="Member invitations, RBAC role management, and workspace configuration will be wired alongside JWT authentication."
        phaseLabel="Phase 5: Workspace RBAC"
      />
    </div>
  );
}
