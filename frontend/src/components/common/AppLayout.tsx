import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  Code2,
  Database,
  Gauge,
  GitBranch,
  History,
  Lightbulb,
  LogOut,
  Menu,
  Moon,
  Plus,
  Settings,
  Sun,
  X,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { useSystemHealth } from "../../hooks/useSystemHealth";
import { formatApiErrorDetail } from "../../services/apiClient";
import { fetchCurrentUser, logoutAccount } from "../../services/authApi";
import { createWorkspace } from "../../services/workspacesApi";
import { resolveActiveWorkspaceRole, useAuthStore } from "../../stores/authStore";
import { useUIStore } from "../../stores/uiStore";
import { useWorkspaceStore } from "../../stores/workspaceStore";
import { cn } from "../../utils/cn";
import { StatusBadge } from "./StatusBadge";

const NAV_ITEMS = [
  { to: "/", label: "Overview", icon: Activity, end: true },
  { to: "/workspace", label: "SQL Workspace", icon: Code2 },
  { to: "/plans", label: "Execution Plan", icon: GitBranch },
  { to: "/recommendations", label: "Recommendations", icon: Lightbulb },
  { to: "/history", label: "Query History", icon: History },
  { to: "/saved-queries", label: "Saved Queries", icon: Bookmark },
  { to: "/benchmarks", label: "Benchmarks", icon: Gauge },
  { to: "/connections", label: "Connections", icon: Database },
  { to: "/settings", label: "Settings", icon: Settings },
];

interface AppLayoutProps {
  children: ReactNode;
}

export function AppLayout({ children }: AppLayoutProps) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { theme, sidebarCollapsed, toggleTheme, toggleSidebar } = useUIStore();
  const { user, activeWorkspaceId, setActiveWorkspaceId, setUser, clearSession } = useAuthStore();
  const { setActiveJobId, setSelectedConnectionId, setSelectedPlanNodeId } = useWorkspaceStore();
  const { data: health, isError } = useSystemHealth();

  const [creatingWs, setCreatingWs] = useState(false);
  const [newWsName, setNewWsName] = useState("");
  const [wsError, setWsError] = useState<string | null>(null);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const workspaces = user?.workspaces ?? [];
  const activeRole = resolveActiveWorkspaceRole(user, activeWorkspaceId);

  const handleWorkspaceSwitch = (nextId: string) => {
    setActiveWorkspaceId(nextId);
    setActiveJobId(null);
    setSelectedConnectionId(null);
    setSelectedPlanNodeId(null);
    void queryClient.invalidateQueries();
  };

  const createWsMut = useMutation({
    mutationFn: (name: string) => createWorkspace({ name }),
    onSuccess: async (created) => {
      const updatedUser = await fetchCurrentUser();
      setUser(updatedUser);
      handleWorkspaceSwitch(created.id);
      setNewWsName("");
      setCreatingWs(false);
      setWsError(null);
    },
    onError: (err) => {
      setWsError(formatApiErrorDetail(err, "Could not create workspace."));
    },
  });

  const handleLogout = async () => {
    try {
      await logoutAccount();
    } catch {
      // Clear local memory session regardless of transport state.
    }
    clearSession();
    setActiveJobId(null);
    setSelectedConnectionId(null);
    queryClient.clear();
    navigate("/login", { replace: true });
  };

  return (
    <div className="flex min-h-screen overflow-x-hidden bg-[var(--ql-bg)] text-[var(--ql-text)]">
      {mobileNavOpen && (
        <div
          className="fixed inset-0 z-50 flex md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Mobile Navigation"
        >
          <div
            className="fixed inset-0 bg-black/60"
            onClick={() => setMobileNavOpen(false)}
            aria-hidden="true"
          />
          <aside className="relative z-10 flex w-64 flex-col border-r border-[var(--ql-border)] bg-[var(--ql-surface)]">
            <div className="flex h-14 items-center justify-between border-b border-[var(--ql-border)] px-3">
              <div className="flex items-center gap-2">
                <div className="flex h-7 w-7 items-center justify-center rounded-md bg-sky-500/15 text-sky-400">
                  <Database className="h-4 w-4" />
                </div>
                <div className="leading-tight">
                  <div className="text-sm font-semibold tracking-tight">QueryLens</div>
                  <div className="font-mono text-[10px] text-[var(--ql-text-muted)]">v0.1.0</div>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setMobileNavOpen(false)}
                aria-label="Close navigation menu"
                className="rounded-md p-1.5 text-[var(--ql-text-muted)] hover:bg-[var(--ql-surface-elevated)] hover:text-[var(--ql-text)]"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <nav className="flex-1 space-y-1 p-2" aria-label="Mobile Primary Navigation">
              {NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    onClick={() => setMobileNavOpen(false)}
                    className={({ isActive }) =>
                      cn(
                        "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-xs font-medium transition-colors",
                        isActive
                          ? "bg-sky-500/12 text-sky-500 dark:text-sky-400"
                          : "text-[var(--ql-text-muted)] hover:bg-[var(--ql-surface-elevated)] hover:text-[var(--ql-text)]",
                      )
                    }
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    <span>{item.label}</span>
                  </NavLink>
                );
              })}
            </nav>
          </aside>
        </div>
      )}

      <aside
        className={cn(
          "hidden flex-col border-r border-[var(--ql-border)] bg-[var(--ql-surface)] transition-all duration-150 md:flex",
          sidebarCollapsed ? "w-16" : "w-60",
        )}
      >
        <div className="flex h-14 items-center justify-between border-b border-[var(--ql-border)] px-3">
          {!sidebarCollapsed && (
            <div className="flex items-center gap-2">
              <div className="flex h-7 w-7 items-center justify-center rounded-md bg-sky-500/15 text-sky-400">
                <Database className="h-4 w-4" />
              </div>
              <div className="leading-tight">
                <div className="text-sm font-semibold tracking-tight">QueryLens</div>
                <div className="font-mono text-[10px] text-[var(--ql-text-muted)]">v0.1.0</div>
              </div>
            </div>
          )}
          <button
            type="button"
            onClick={toggleSidebar}
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            className="rounded-md p-1.5 text-[var(--ql-text-muted)] hover:bg-[var(--ql-surface-elevated)] hover:text-[var(--ql-text)]"
          >
            {sidebarCollapsed ? (
              <ChevronRight className="h-4 w-4" />
            ) : (
              <ChevronLeft className="h-4 w-4" />
            )}
          </button>
        </div>

        <nav className="flex-1 space-y-1 p-2" aria-label="Primary Navigation">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  cn(
                    "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-xs font-medium transition-colors",
                    isActive
                      ? "bg-sky-500/12 text-sky-500 dark:text-sky-400"
                      : "text-[var(--ql-text-muted)] hover:bg-[var(--ql-surface-elevated)] hover:text-[var(--ql-text)]",
                  )
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                {!sidebarCollapsed && <span>{item.label}</span>}
              </NavLink>
            );
          })}
        </nav>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center justify-between gap-2 border-b border-[var(--ql-border)] bg-[var(--ql-surface)] px-3 sm:gap-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label="Open navigation menu"
              className="rounded-md p-1.5 text-[var(--ql-text-muted)] hover:bg-[var(--ql-surface-elevated)] hover:text-[var(--ql-text)] md:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>
            {workspaces.length > 0 ? (
              <>
                <select
                  aria-label="Active Workspace"
                  value={activeWorkspaceId ?? workspaces[0]?.workspace_id ?? ""}
                  onChange={(e) => handleWorkspaceSwitch(e.target.value)}
                  className="min-w-0 max-w-[140px] truncate rounded-md border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2 py-1.5 text-xs font-medium text-[var(--ql-text)] sm:max-w-[230px] sm:px-2.5"
                >
                  {workspaces.map((ws) => (
                    <option key={ws.workspace_id} value={ws.workspace_id}>
                      {ws.name} ({ws.role.toUpperCase()})
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => {
                    setCreatingWs((prev) => !prev);
                    setWsError(null);
                  }}
                  aria-label="New Workspace"
                  className="inline-flex items-center gap-1 rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2 py-1.5 text-xs font-medium text-[var(--ql-text)] hover:border-sky-500/50"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">Workspace</span>
                </button>
              </>
            ) : (
              <span className="text-xs font-medium text-[var(--ql-text-muted)]">
                PostgreSQL Performance Engineering Platform
              </span>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2.5">
            <div className="hidden sm:block">
              {isError ? (
                <StatusBadge tone="danger">Backend Offline</StatusBadge>
              ) : health?.status === "ready" ? (
                <StatusBadge tone="success">API + DB Ready</StatusBadge>
              ) : health ? (
                <StatusBadge tone="warning">API Degraded</StatusBadge>
              ) : (
                <StatusBadge tone="neutral">Checking API...</StatusBadge>
              )}
            </div>

            {user && (
              <div className="hidden items-center gap-2 rounded-md border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1 text-xs md:flex">
                <span className="font-medium text-[var(--ql-text)]">{user.full_name}</span>
                {activeRole && (
                  <span className="rounded bg-sky-500/15 px-1.5 py-0.5 font-mono text-[10px] text-sky-400">
                    {activeRole.toUpperCase()}
                  </span>
                )}
              </div>
            )}

            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Toggle color theme"
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2.5 py-1.5 text-xs font-medium text-[var(--ql-text)] hover:border-sky-500/50"
            >
              {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">{theme === "dark" ? "Light" : "Dark"}</span>
            </button>

            {user && (
              <button
                type="button"
                onClick={handleLogout}
                aria-label="Sign Out"
                className="inline-flex items-center gap-1.5 rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2.5 py-1.5 text-xs font-medium text-[var(--ql-text)] hover:border-rose-500/50 hover:text-rose-400"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">Sign Out</span>
              </button>
            )}
          </div>
        </header>

        {creatingWs && (
          <div className="flex flex-wrap items-center gap-2 border-b border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-6 py-2.5 text-xs">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (newWsName.trim().length >= 2) {
                  createWsMut.mutate(newWsName.trim());
                }
              }}
              className="flex flex-wrap items-center gap-2"
            >
              <input
                type="text"
                required
                minLength={2}
                maxLength={120}
                value={newWsName}
                onChange={(e) => setNewWsName(e.target.value)}
                placeholder="New workspace name (e.g. Payments Team)"
                aria-label="New Workspace Name"
                className="w-64 rounded border border-[var(--ql-border)] bg-[var(--ql-bg)] px-2.5 py-1 text-xs text-[var(--ql-text)]"
              />
              <button
                type="submit"
                disabled={createWsMut.isPending}
                className="rounded bg-sky-600 px-3 py-1 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-60"
              >
                Create
              </button>
              <button
                type="button"
                onClick={() => setCreatingWs(false)}
                className="rounded border border-[var(--ql-border)] px-2.5 py-1 text-xs text-[var(--ql-text-muted)]"
              >
                Cancel
              </button>
            </form>
            {wsError && <span className="text-rose-400">{wsError}</span>}
          </div>
        )}

        <main className="min-w-0 flex-1 p-4 sm:p-6">{children}</main>
      </div>
    </div>
  );
}
