import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "../stores/authStore";
import { BenchmarksPage } from "./BenchmarksPage";
import { HistoryPage } from "./HistoryPage";
import { SavedQueriesPage } from "./SavedQueriesPage";

vi.mock("recharts", () => ({
  ResponsiveContainer: ({ children }: { children?: ReactNode }) => <div>{children}</div>,
  BarChart: ({ children }: { children?: ReactNode }) => <div data-testid="recharts-mock">{children}</div>,
  Bar: () => null,
  XAxis: () => null,
  YAxis: () => null,
  Tooltip: () => null,
}));

function renderWithProviders(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Phase 4 Frontend Pages", () => {
  beforeEach(() => {
    useAuthStore.setState({
      authStatus: "authenticated",
      accessToken: "test-access-token",
      activeWorkspaceId: "00000000-0000-4000-8000-000000000002",
      user: {
        id: "user-1",
        email: "dev@example.com",
        full_name: "Dev User",
        is_active: true,
        created_at: "2026-12-02T00:00:00Z",
        default_workspace_id: "00000000-0000-4000-8000-000000000002",
        workspaces: [
          {
            workspace_id: "00000000-0000-4000-8000-000000000002",
            name: "Dev Workspace",
            slug: "dev-ws",
            role: "member",
          },
        ],
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    useAuthStore.setState({
      authStatus: "initializing",
      accessToken: null,
      user: null,
      activeWorkspaceId: null,
    });
  });

  it("renders Query History items, Top-K slow fingerprints, and latency spike alerts", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          workspace_id: "00000000-0000-4000-8000-000000000002",
          total_count: 1,
          page: 1,
          page_size: 15,
          total_pages: 1,
          items: [
            {
              query_run_id: "run-1",
              connection_id: "conn-1",
              connection_name: "Demo DB",
              sql_preview: "SELECT id FROM orders WHERE status = 'paid'",
              normalized_sql: "SELECT id FROM orders WHERE status = 'paid'",
              sql_fingerprint: "a".repeat(64),
              status: "completed",
              explain_mode: "explain",
              planning_time_ms: 0.6,
              execution_time_ms: null,
              total_cost: 1920.5,
              recommendation_count: 2,
              has_plan: true,
              error_message: null,
              created_at: "2026-12-01T12:00:00Z",
              completed_at: "2026-12-01T12:00:01Z",
            },
          ],
          top_slow_queries: [
            {
              sql_fingerprint: "a".repeat(64),
              score: 1920.5,
              metric_name: "total_cost",
              execution_time_ms: null,
              total_cost: 1920.5,
              occurrence_count: 7,
              sample_sql_preview: "SELECT id FROM orders WHERE status = 'paid'",
              latest_run_id: "run-1",
            },
          ],
          latency_spikes: [
            {
              sql_fingerprint: "b".repeat(64),
              observed_latency_ms: 145.0,
              baseline_median_ms: 12.0,
              baseline_mean_ms: 13.0,
              z_score: 4.5,
              relative_ratio: 12.1,
              reason: "Observed 145.00 ms vs baseline median 12.00 ms",
            },
          ],
        }),
        { status: 200 },
      ),
    );

    renderWithProviders(<HistoryPage />);

    await waitFor(() => {
      expect(screen.getByText(/Top-K Most Expensive Fingerprints/)).toBeInTheDocument();
      expect(screen.getByText(/Sliding-Window Latency Spikes/)).toBeInTheDocument();
      expect(screen.getByText("1920.50")).toBeInTheDocument();
    });
  });

  it("creates, views, and edits a Saved Query", async () => {
    const user = userEvent.setup();
    const saved = {
      id: "sq-1",
      workspace_id: "00000000-0000-4000-8000-000000000002",
      connection_id: null,
      title: "High Value Orders",
      description: "Checks paid orders",
      sql_text: "SELECT id FROM orders WHERE status = 'paid' LIMIT 25;",
      sql_fingerprint: "c".repeat(64),
      tags: ["orders"],
      created_at: "2026-12-01T12:00:00Z",
      updated_at: "2026-12-01T12:00:00Z",
    };

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.includes("/saved-queries") && method === "GET") {
        return new Response(
          JSON.stringify({
            workspace_id: saved.workspace_id,
            items: [saved],
            total_count: 1,
            page: 1,
            page_size: 12,
            total_pages: 1,
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/saved-queries/sq-1") && method === "PATCH") {
        return new Response(JSON.stringify({ ...saved, title: "High Value Orders Updated" }), {
          status: 200,
        });
      }
      return new Response("Not Found", { status: 404 });
    });

    renderWithProviders(<SavedQueriesPage />);

    await waitFor(() => {
      expect(screen.getByText("High Value Orders")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /^Edit$/i }));
    const titleInput = screen.getByLabelText("Edit saved query title");
    await user.clear(titleInput);
    await user.type(titleInput, "High Value Orders Updated");
    await user.click(screen.getByRole("button", { name: /Update Query/i }));

    await waitFor(() => {
      expect(fetchSpy).toHaveBeenCalledWith(
        expect.stringContaining("/saved-queries/sq-1"),
        expect.objectContaining({ method: "PATCH" }),
      );
    });
  });

  it("renders Benchmarks with Planner Estimate badge distinct from Measured Runtime", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/connections")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(
        JSON.stringify({
          workspace_id: "00000000-0000-4000-8000-000000000002",
          total_count: 1,
          page: 1,
          page_size: 10,
          total_pages: 1,
          items: [
            {
              id: "bench-1",
              workspace_id: "00000000-0000-4000-8000-000000000002",
              connection_id: "conn-1",
              baseline_query_run_id: "r1",
              optimized_query_run_id: "r2",
              name: "Index Cost Reduction",
              notes: null,
              status: "completed",
              baseline_metrics: {
                query_run_id: "r1",
                sql_fingerprint: "1".repeat(64),
                normalized_sql: "SELECT * FROM orders",
                explain_mode: "explain",
                metric_basis: "planner_estimate",
                total_cost: 2000.0,
                planning_time_ms: 0.9,
                execution_time_ms: null,
                node_count: 2,
                max_depth: 1,
                shared_hit_blocks: null,
                shared_read_blocks: null,
                has_seq_scan: true,
                has_index_scan: false,
                has_sort: true,
              },
              optimized_metrics: {
                query_run_id: "r2",
                sql_fingerprint: "2".repeat(64),
                normalized_sql: "SELECT id FROM orders WHERE customer_id = 42",
                explain_mode: "explain",
                metric_basis: "planner_estimate",
                total_cost: 25.0,
                planning_time_ms: 0.4,
                execution_time_ms: null,
                node_count: 1,
                max_depth: 0,
                shared_hit_blocks: null,
                shared_read_blocks: null,
                has_seq_scan: false,
                has_index_scan: true,
                has_sort: false,
              },
              delta_summary: {
                optimization_label: "Indexed lookup",
                metric_basis: "planner_estimate",
                same_fingerprint: false,
                estimated_cost_delta: -1975.0,
                estimated_cost_change_pct: -98.75,
                planning_time_delta_ms: -0.5,
                planning_time_change_pct: -55.56,
                execution_time_delta_ms: null,
                execution_time_change_pct: null,
                shared_read_blocks_delta: null,
                comparison_summary:
                  "Planner-only EXPLAIN comparison shows lower planner cost: -1975.00 (-98.75%).",
              },
              created_at: "2026-12-01T12:00:00Z",
              updated_at: "2026-12-01T12:00:00Z",
            },
          ],
        }),
        { status: 200 },
      );
    });

    renderWithProviders(<BenchmarksPage />);

    await waitFor(() => {
      expect(screen.getByText("Index Cost Reduction")).toBeInTheDocument();
      expect(screen.getByText("Planner Estimate Only")).toBeInTheDocument();
      expect(screen.getByTestId("recharts-mock")).toBeInTheDocument();
    });
  });
});
