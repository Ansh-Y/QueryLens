import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "../stores/authStore";
import { useWorkspaceStore } from "../stores/workspaceStore";
import { SqlWorkspacePage } from "./SqlWorkspacePage";

vi.mock("@monaco-editor/react", () => ({
  default: ({
    value,
    onChange,
  }: {
    value: string;
    onChange?: (val: string) => void;
  }) => (
    <textarea
      aria-label="SQL Editor"
      value={value}
      onChange={(e) => onChange?.(e.target.value)}
    />
  ),
}));

vi.mock("@xyflow/react", () => ({
  ReactFlow: ({
    nodes,
    onNodeClick,
    children,
  }: {
    nodes: Array<{ id: string; data: { node_type: string; total_cost: number; plan_rows: number } }>;
    onNodeClick?: (_e: unknown, node: { id: string }) => void;
    children?: React.ReactNode;
  }) => (
    <div data-testid="react-flow-mock">
      {nodes.map((node) => (
        <button
          key={node.id}
          type="button"
          onClick={() => onNodeClick?.({}, node)}
        >
          {node.data.node_type} ({node.data.total_cost})
        </button>
      ))}
      {children}
    </div>
  ),
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
  Handle: () => null,
  Position: { Top: "top", Bottom: "bottom" },
}));

function renderWorkspace() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <SqlWorkspacePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("SqlWorkspacePage", () => {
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
    useWorkspaceStore.setState({
      sql: "SELECT id FROM orders LIMIT 5;",
      selectedConnectionId: null,
      activeJobId: null,
      selectedPlanNodeId: null,
    });
  });

  it("loads connections, validates SQL, submits analysis, and inspects plan nodes", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/connections")) {
        return new Response(
          JSON.stringify([
            {
              id: "00000000-0000-4000-8000-000000000003",
              workspace_id: "00000000-0000-4000-8000-000000000002",
              name: "Controlled Demo DB (querylens_demo)",
              engine: "postgresql",
              host: "demo-postgres",
              port: 5432,
              database_name: "querylens_demo",
              is_demo: true,
              allow_explain_analyze: false,
              is_active: true,
            },
          ]),
          { status: 200 },
        );
      }
      if (url.endsWith("/queries/validate")) {
        return new Response(
          JSON.stringify({
            is_valid: true,
            normalized_sql: "SELECT id FROM orders LIMIT 5",
            metadata: {
              statement_type: "SELECT",
              tables: ["orders"],
              cte_names: [],
              columns: ["id"],
              joins: [],
              where_conditions_count: 0,
              has_joins: false,
              has_subquery: false,
              has_order_by: false,
              has_group_by: false,
              has_aggregation: false,
              has_distinct: false,
              has_limit: true,
            },
            errors: [],
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/queries/analyze")) {
        return new Response(
          JSON.stringify({
            job_id: "job-111",
            query_run_id: "job-111",
            connection_id: "00000000-0000-4000-8000-000000000003",
            status: "queued",
            celery_task_id: "celery-1",
            metadata: null,
          }),
          { status: 202 },
        );
      }
      if (url.endsWith("/queries/jobs/job-111")) {
        return new Response(
          JSON.stringify({
            job_id: "job-111",
            query_run_id: "job-111",
            connection_id: "00000000-0000-4000-8000-000000000003",
            status: "completed",
            celery_task_id: "celery-1",
            explain_mode: "explain",
            planning_time_ms: 0.72,
            total_cost: 19.36,
            error_message: null,
            started_at: "2026-12-01T00:00:00Z",
            completed_at: "2026-12-01T00:00:01Z",
            created_at: "2026-12-01T00:00:00Z",
            has_plan: true,
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/queries/job-111/plan")) {
        return new Response(
          JSON.stringify({
            query_run_id: "job-111",
            connection_id: "00000000-0000-4000-8000-000000000003",
            status: "completed",
            raw_sql: "SELECT id FROM orders LIMIT 5;",
            normalized_sql: "SELECT id FROM orders LIMIT 5",
            planning_time_ms: 0.72,
            total_cost: 19.36,
            node_count: 2,
            max_depth: 1,
            has_seq_scan: true,
            has_index_scan: false,
            has_nested_loop: false,
            has_sort: false,
            raw_plan_json: [{ Plan: { "Node Type": "Limit" } }],
            normalized_tree_json: {
              root: {},
              nodes: [
                {
                  id: "n0",
                  type: "planNode",
                  position: { x: 0, y: 0 },
                  data: {
                    node_id: "n0",
                    parent_id: null,
                    depth: 0,
                    node_type: "Limit",
                    startup_cost: 0,
                    total_cost: 19.36,
                    exclusive_cost: 0.01,
                    plan_rows: 5,
                    plan_width: 8,
                    actual_rows: null,
                    actual_startup_time_ms: null,
                    actual_total_time_ms: null,
                    actual_loops: null,
                    shared_hit_blocks: null,
                    shared_read_blocks: null,
                    relation_name: null,
                    alias: null,
                    schema_name: null,
                    index_name: null,
                    join_type: null,
                    sort_key: [],
                    sort_method: null,
                    filter_condition: null,
                    index_cond: null,
                    hash_cond: null,
                    merge_cond: null,
                    group_key: [],
                    strategy: null,
                    parent_relationship: null,
                    subplan_name: null,
                    parallel_aware: false,
                    is_expensive: false,
                  },
                },
                {
                  id: "n1",
                  type: "planNode",
                  position: { x: 0, y: 190 },
                  data: {
                    node_id: "n1",
                    parent_id: "n0",
                    depth: 1,
                    node_type: "Seq Scan",
                    startup_cost: 0,
                    total_cost: 19.35,
                    exclusive_cost: 19.35,
                    plan_rows: 100000,
                    plan_width: 8,
                    actual_rows: null,
                    actual_startup_time_ms: null,
                    actual_total_time_ms: null,
                    actual_loops: null,
                    shared_hit_blocks: null,
                    shared_read_blocks: null,
                    relation_name: "orders",
                    alias: "orders",
                    schema_name: null,
                    index_name: null,
                    join_type: null,
                    sort_key: [],
                    sort_method: null,
                    filter_condition: "(status = 'paid')",
                    index_cond: null,
                    hash_cond: null,
                    merge_cond: null,
                    group_key: [],
                    strategy: null,
                    parent_relationship: "Outer",
                    subplan_name: null,
                    parallel_aware: false,
                    is_expensive: true,
                  },
                },
              ],
              edges: [{ id: "e-n0-n1", source: "n0", target: "n1", label: "Outer" }],
              summary: {
                node_count: 2,
                max_depth: 1,
                total_cost: 19.36,
                root_plan_rows: 5,
                planning_time_ms: 0.72,
                execution_time_ms: null,
                actual_rows: null,
                shared_hit_blocks: null,
                shared_read_blocks: null,
                has_seq_scan: true,
                has_index_scan: false,
                has_nested_loop: false,
                has_hash_join: false,
                has_merge_join: false,
                has_sort: false,
                has_aggregate: false,
                expensive_node_ids: ["n1"],
              },
            },
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/queries/job-111/recommendations")) {
        return new Response(
          JSON.stringify({
            query_run_id: "job-111",
            workspace_id: "00000000-0000-4000-8000-000000000002",
            status: "completed",
            sql_fingerprint: "a".repeat(64),
            total_count: 1,
            diagnostics: {
              R1: { rule_id: "R1", status: "triggered", reason: null, findings_count: 1 },
            },
            recommendations: [
              {
                id: "rec-1",
                query_run_id: "job-111",
                rule_id: "R1",
                category: "indexing",
                severity: "high",
                title: "Evaluate index on orders(status)",
                explanation: "Sequential scan on orders.",
                evidence: { node_ids: ["n1"] },
                suggested_action: "Add B-tree index",
                trade_offs: "Write overhead",
                confidence_score: 0.88,
                created_at: "2026-12-01T00:00:00Z",
              },
            ],
          }),
          { status: 200 },
        );
      }
      return new Response("Not Found", { status: 404 });
    });

    renderWorkspace();

    await waitFor(() => {
      expect(screen.getByLabelText("SQL Editor")).toBeInTheDocument();
      expect(
        (screen.getByRole("combobox", { name: /Target Database Connection/i }) as HTMLSelectElement)
          .value,
      ).toBe("00000000-0000-4000-8000-000000000003");
    });

    await user.click(screen.getByRole("button", { name: /Validate/i }));
    await waitFor(() => {
      expect(screen.getByText("Valid PostgreSQL SELECT statement")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Analyze/i }));
    await waitFor(() => {
      expect(screen.getByTestId("react-flow-mock")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Recommendations \(1\)/i })).toBeInTheDocument();
    });

    // Click Seq Scan node and confirm side inspector updates
    await user.click(screen.getByRole("button", { name: /Seq Scan \(19\.35\)/i }));
    expect(screen.getByText("Node n1 · Depth 1")).toBeInTheDocument();
    expect(screen.getAllByText("orders").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("(status = 'paid')")).toBeInTheDocument();

    // Switch to Recommendations tab and confirm persisted recommendation renders
    await user.click(screen.getByRole("button", { name: /Recommendations \(1\)/i }));
    await waitFor(() => {
      expect(screen.getByText("Evaluate index on orders(status)")).toBeInTheDocument();
    });
    expect(fetchSpy).toHaveBeenCalled();
  });
});
