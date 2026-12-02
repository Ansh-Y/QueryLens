import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAuthStore } from "../../stores/authStore";

function SessionCheckScreen() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-[var(--ql-bg)] text-[var(--ql-text-muted)]">
      <div className="rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] px-6 py-4 font-mono text-xs">
        Verifying authenticated session...
      </div>
    </div>
  );
}

export function RequireAuth({ children }: { children: ReactNode }) {
  const authStatus = useAuthStore((s) => s.authStatus);
  const location = useLocation();

  if (authStatus === "initializing") {
    return <SessionCheckScreen />;
  }

  if (authStatus === "unauthenticated") {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return <>{children}</>;
}

export function PublicOnlyRoute({ children }: { children: ReactNode }) {
  const authStatus = useAuthStore((s) => s.authStatus);
  const location = useLocation();
  const fromPath =
    (location.state as { from?: { pathname?: string } } | null)?.from?.pathname || "/";

  if (authStatus === "initializing") {
    return <SessionCheckScreen />;
  }

  if (authStatus === "authenticated") {
    return <Navigate to={fromPath === "/login" || fromPath === "/register" ? "/" : fromPath} replace />;
  }

  return <>{children}</>;
}
