import { LogIn } from "lucide-react";
import { EmptyState } from "../components/common/EmptyState";

export function LoginPage() {
  return (
    <div className="mx-auto max-w-md py-12">
      <EmptyState
        icon={LogIn}
        title="Authentication & Registration (Phase 5)"
        description="JWT access/refresh authentication backed by Argon2id password hashing and workspace RBAC will be activated in Phase 5."
        phaseLabel="Phase 5: Auth"
      />
    </div>
  );
}
