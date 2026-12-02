import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense, useEffect } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { PublicOnlyRoute, RequireAuth } from "./components/auth/AuthGuard";
import { AppLayout } from "./components/common/AppLayout";
import { ErrorBoundary } from "./components/common/ErrorBoundary";
import { refreshAccessSession } from "./services/apiClient";
import { useAuthStore } from "./stores/authStore";

const DashboardPage = lazy(() =>
  import("./pages/DashboardPage").then((m) => ({ default: m.DashboardPage })),
);
const SqlWorkspacePage = lazy(() =>
  import("./pages/SqlWorkspacePage").then((m) => ({ default: m.SqlWorkspacePage })),
);
const ExecutionPlanPage = lazy(() =>
  import("./pages/ExecutionPlanPage").then((m) => ({ default: m.ExecutionPlanPage })),
);
const RecommendationsPage = lazy(() =>
  import("./pages/RecommendationsPage").then((m) => ({ default: m.RecommendationsPage })),
);
const HistoryPage = lazy(() =>
  import("./pages/HistoryPage").then((m) => ({ default: m.HistoryPage })),
);
const SavedQueriesPage = lazy(() =>
  import("./pages/SavedQueriesPage").then((m) => ({ default: m.SavedQueriesPage })),
);
const BenchmarksPage = lazy(() =>
  import("./pages/BenchmarksPage").then((m) => ({ default: m.BenchmarksPage })),
);
const ConnectionsPage = lazy(() =>
  import("./pages/ConnectionsPage").then((m) => ({ default: m.ConnectionsPage })),
);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);
const LoginPage = lazy(() =>
  import("./pages/LoginPage").then((m) => ({ default: m.LoginPage })),
);

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 10_000,
      refetchOnWindowFocus: false,
    },
  },
});

function PageLoadingFallback() {
  return (
    <div className="mx-auto max-w-6xl rounded-lg border border-[var(--ql-border)] bg-[var(--ql-surface)] p-8 text-center font-mono text-xs text-[var(--ql-text-muted)]">
      Loading view...
    </div>
  );
}

function ProtectedShell({ children }: { children: React.ReactNode }) {
  return (
    <RequireAuth>
      <AppLayout>
        <Suspense fallback={<PageLoadingFallback />}>{children}</Suspense>
      </AppLayout>
    </RequireAuth>
  );
}

export function AppRoutes() {
  useEffect(() => {
    if (useAuthStore.getState().authStatus === "initializing") {
      void refreshAccessSession();
    }
  }, []);

  return (
    <Routes>
      <Route
        path="/login"
        element={
          <PublicOnlyRoute>
            <Suspense fallback={<PageLoadingFallback />}>
              <LoginPage key="login" initialMode="login" />
            </Suspense>
          </PublicOnlyRoute>
        }
      />
      <Route
        path="/register"
        element={
          <PublicOnlyRoute>
            <Suspense fallback={<PageLoadingFallback />}>
              <LoginPage key="register" initialMode="register" />
            </Suspense>
          </PublicOnlyRoute>
        }
      />
      <Route
        path="/"
        element={
          <ProtectedShell>
            <DashboardPage />
          </ProtectedShell>
        }
      />
      <Route
        path="/workspace"
        element={
          <ProtectedShell>
            <SqlWorkspacePage />
          </ProtectedShell>
        }
      />
      <Route
        path="/plans"
        element={
          <ProtectedShell>
            <ExecutionPlanPage />
          </ProtectedShell>
        }
      />
      <Route
        path="/recommendations"
        element={
          <ProtectedShell>
            <RecommendationsPage />
          </ProtectedShell>
        }
      />
      <Route
        path="/history"
        element={
          <ProtectedShell>
            <HistoryPage />
          </ProtectedShell>
        }
      />
      <Route
        path="/saved-queries"
        element={
          <ProtectedShell>
            <SavedQueriesPage />
          </ProtectedShell>
        }
      />
      <Route
        path="/benchmarks"
        element={
          <ProtectedShell>
            <BenchmarksPage />
          </ProtectedShell>
        }
      />
      <Route
        path="/connections"
        element={
          <ProtectedShell>
            <ConnectionsPage />
          </ProtectedShell>
        }
      />
      <Route
        path="/settings"
        element={
          <ProtectedShell>
            <SettingsPage />
          </ProtectedShell>
        }
      />
    </Routes>
  );
}

export default function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
