import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { AppLayout } from "./components/common/AppLayout";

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

export function AppRoutes() {
  return (
    <AppLayout>
      <Suspense fallback={<PageLoadingFallback />}>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/workspace" element={<SqlWorkspacePage />} />
          <Route path="/plans" element={<ExecutionPlanPage />} />
          <Route path="/recommendations" element={<RecommendationsPage />} />
          <Route path="/history" element={<HistoryPage />} />
          <Route path="/saved-queries" element={<SavedQueriesPage />} />
          <Route path="/benchmarks" element={<BenchmarksPage />} />
          <Route path="/connections" element={<ConnectionsPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/login" element={<LoginPage />} />
        </Routes>
      </Suspense>
    </AppLayout>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </QueryClientProvider>
  );
}
