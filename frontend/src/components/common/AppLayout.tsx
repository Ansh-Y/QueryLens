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
  LogIn,
  Moon,
  Settings,
  Sun,
} from "lucide-react";
import type { ReactNode } from "react";
import { NavLink } from "react-router-dom";
import { useSystemHealth } from "../../hooks/useSystemHealth";
import { useUIStore } from "../../stores/uiStore";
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
  { to: "/login", label: "Account", icon: LogIn },
];

interface AppLayoutProps {
  children: ReactNode;
}

export function AppLayout({ children }: AppLayoutProps) {
  const { theme, sidebarCollapsed, toggleTheme, toggleSidebar } = useUIStore();
  const { data: health, isError } = useSystemHealth();

  return (
    <div className="flex min-h-screen bg-[var(--ql-bg)] text-[var(--ql-text)]">
      <aside
        className={cn(
          "flex flex-col border-r border-[var(--ql-border)] bg-[var(--ql-surface)] transition-all duration-150",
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
        <header className="flex h-14 items-center justify-between border-b border-[var(--ql-border)] bg-[var(--ql-surface)] px-6">
          <div className="flex items-center gap-3">
            <span className="text-xs font-medium text-[var(--ql-text-muted)]">
              PostgreSQL Performance Engineering Platform
            </span>
          </div>
          <div className="flex items-center gap-3">
            {isError ? (
              <StatusBadge tone="danger">Backend Offline</StatusBadge>
            ) : health?.status === "ready" ? (
              <StatusBadge tone="success">API + DB Ready</StatusBadge>
            ) : health ? (
              <StatusBadge tone="warning">API Degraded</StatusBadge>
            ) : (
              <StatusBadge tone="neutral">Checking API...</StatusBadge>
            )}
            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Toggle color theme"
              className="inline-flex items-center gap-1.5 rounded-md border border-[var(--ql-border)] bg-[var(--ql-surface-elevated)] px-2.5 py-1.5 text-xs font-medium text-[var(--ql-text)] hover:border-sky-500/50"
            >
              {theme === "dark" ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              <span>{theme === "dark" ? "Light" : "Dark"}</span>
            </button>
          </div>
        </header>

        <main className="flex-1 p-6">{children}</main>
      </div>
    </div>
  );
}
