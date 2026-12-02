import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { apiFetch } from "../services/apiClient";
import { useAuthStore } from "../stores/authStore";
import { ConnectionsPage } from "./ConnectionsPage";
import { DashboardPage } from "./DashboardPage";
import { LoginPage } from "./LoginPage";
import { SavedQueriesPage } from "./SavedQueriesPage";
import { SettingsPage } from "./SettingsPage";

function renderWithQuery(ui: React.ReactNode, initialRoute = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialRoute]}>
        <Routes>
          <Route path="/" element={ui} />
          <Route path="/login" element={<LoginPage initialMode="login" />} />
          <Route path="/register" element={<LoginPage initialMode="register" />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Stage 5 Auth, Refresh Retry, Connections, and RBAC Settings UI", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
    sessionStorage.clear();
    useAuthStore.setState({
      authStatus: "initializing",
      accessToken: null,
      user: null,
      activeWorkspaceId: null,
    });
  });

  it("submits login credentials, stores token in memory only, and navigates on success", async () => {
    const user = userEvent.setup();
    const wsId = "ws-auth-1";
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          access_token: "mem-only-jwt",
          token_type: "bearer",
          expires_in: 1800,
          active_workspace_id: wsId,
          user: {
            id: "u1",
            email: "alice@example.com",
            full_name: "Alice Dev",
            is_active: true,
            created_at: "2026-12-02T00:00:00Z",
            default_workspace_id: wsId,
            workspaces: [
              { workspace_id: wsId, name: "Alice WS", slug: "alice-ws", role: "owner" },
            ],
          },
        }),
        { status: 200 },
      ),
    );

    renderWithQuery(<div>Signed-in Landing</div>, "/login");

    await user.type(screen.getByPlaceholderText("developer@company.com"), "alice@example.com");
    await user.type(screen.getByPlaceholderText("••••••••••••"), "Strong!Password2026");
    await user.click(screen.getByRole("button", { name: /Sign In to QueryLens/i }));

    expect(await screen.findByText("Signed-in Landing")).toBeInTheDocument();
    expect(useAuthStore.getState().accessToken).toBe("mem-only-jwt");
    expect(localStorage.length).toBe(0);
  });

  it("transparently refreshes expired access token once on parallel 401 calls", async () => {
    const wsId = "ws-1";
    useAuthStore.setState({
      authStatus: "authenticated",
      accessToken: "expired-jwt",
      activeWorkspaceId: wsId,
      user: {
        id: "u1",
        email: "alice@example.com",
        full_name: "Alice",
        is_active: true,
        created_at: "2026-12-02T00:00:00Z",
        default_workspace_id: wsId,
        workspaces: [{ workspace_id: wsId, name: "WS", slug: "ws", role: "owner" }],
      },
    });

    let refreshCount = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        refreshCount += 1;
        return new Response(
          JSON.stringify({
            access_token: "fresh-jwt-2",
            token_type: "bearer",
            expires_in: 1800,
            active_workspace_id: wsId,
            user: useAuthStore.getState().user,
          }),
          { status: 200 },
        );
      }
      const headers = new Headers(init?.headers);
      if (headers.get("Authorization") === "Bearer expired-jwt") {
        return new Response(JSON.stringify({ detail: "Access token has expired." }), {
          status: 401,
        });
      }
      return new Response(JSON.stringify({ ok: true }), { status: 200 });
    });

    const [r1, r2] = await Promise.all([
      apiFetch<{ ok: boolean }>("/workspaces"),
      apiFetch<{ ok: boolean }>("/connections"),
    ]);

    expect(r1.ok).toBe(true);
    expect(r2.ok).toBe(true);
    expect(refreshCount).toBe(1);
    expect(useAuthStore.getState().accessToken).toBe("fresh-jwt-2");
  });

  it("enforces viewer read-only UI and renders live connections test & member controls", async () => {
    const user = userEvent.setup();
    const wsId = "ws-rbac-1";
    useAuthStore.setState({
      authStatus: "authenticated",
      accessToken: "jwt-tok",
      activeWorkspaceId: wsId,
      user: {
        id: "u-viewer",
        email: "viewer@example.com",
        full_name: "Viewer Person",
        is_active: true,
        created_at: "2026-12-02T00:00:00Z",
        default_workspace_id: wsId,
        workspaces: [{ workspace_id: wsId, name: "Core DB Team", slug: "core", role: "viewer" }],
      },
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes("/saved-queries")) {
        return new Response(
          JSON.stringify({
            workspace_id: wsId,
            items: [],
            total_count: 0,
            page: 1,
            page_size: 12,
            total_pages: 1,
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/connections")) {
        return new Response(
          JSON.stringify([
            {
              id: "conn-1",
              workspace_id: wsId,
              name: "Controlled Demo DB",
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
      if (url.endsWith("/connections/conn-1/test")) {
        return new Response(
          JSON.stringify({
            connection_id: "conn-1",
            status: "healthy",
            latency_ms: 2.34,
            tested_at: "2026-12-02T00:00:00Z",
          }),
          { status: 200 },
        );
      }
      if (url.endsWith(`/workspaces/${wsId}/members`)) {
        return new Response(
          JSON.stringify({
            workspace_id: wsId,
            total_count: 1,
            items: [
              {
                id: "m1",
                workspace_id: wsId,
                user_id: "u-viewer",
                email: "viewer@example.com",
                full_name: "Viewer Person",
                role: "viewer",
                joined_at: "2026-12-02T00:00:00Z",
              },
            ],
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 200 });
    });

    const sqView = renderWithQuery(<SavedQueriesPage />);
    const newSavedBtn = await screen.findByRole("button", { name: /New Saved Query/i });
    expect(newSavedBtn).toBeDisabled();
    sqView.unmount();

    const connView = renderWithQuery(<ConnectionsPage />);
    expect(await screen.findByText("Controlled Demo DB")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Test Connection/i }));
    await waitFor(() => {
      expect(screen.getByText(/Status: healthy/i)).toBeInTheDocument();
      expect(screen.getByText(/2\.34 ms/)).toBeInTheDocument();
    });
    connView.unmount();

    renderWithQuery(<SettingsPage />);
    expect(await screen.findByText(/Read-only settings view/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Add Member/i })).not.toBeInTheDocument();
  });

  it("launches sandboxed guided demo session and loads onboarding checklist scenarios", async () => {
    const user = userEvent.setup();
    const demoWsId = "00000000-0000-4000-8000-000000000077";

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/auth/demo")) {
        return new Response(
          JSON.stringify({
            access_token: "demo-jwt-token",
            token_type: "bearer",
            expires_in: 1800,
            active_workspace_id: demoWsId,
            user: {
              id: "demo-user",
              email: "demo-123@demo.querylens.local",
              full_name: "Interactive Demo Visitor",
              is_active: true,
              created_at: "2026-12-02T00:00:00Z",
              default_workspace_id: demoWsId,
              workspaces: [
                {
                  workspace_id: demoWsId,
                  name: "Interactive Demo",
                  slug: "demo-123",
                  role: "member",
                },
              ],
            },
          }),
          { status: 201 },
        );
      }
      if (url.endsWith(`/workspaces/${demoWsId}/seed-demo`) && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            workspace_id: demoWsId,
            seeded_runs: 3,
            seeded_recommendations: 4,
            seeded_saved_queries: 3,
            seeded_benchmarks: 1,
          }),
          { status: 201 },
        );
      }
      if (url.includes("/health/ready")) {
        return new Response(
          JSON.stringify({
            status: "ready",
            service: "querylens-api",
            version: "0.1.0",
            checks: {
              app_db: { status: "up", latency_ms: 1.0, detail: null },
              demo_db: { status: "up", latency_ms: 1.0, detail: null },
              redis: { status: "up", latency_ms: 0.5, detail: null },
            },
          }),
          { status: 200 },
        );
      }
      if (url.includes("/connections")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(
        JSON.stringify({ items: [], total_count: 0, page: 1, page_size: 20, total_pages: 1 }),
        { status: 200 },
      );
    });

    renderWithQuery(<DashboardPage />, "/login");
    await user.click(screen.getByRole("button", { name: /Explore Guided Demo Workspace/i }));

    expect(await screen.findByText(/Guided SQL Optimization Workflow/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Load \/ Reset Sample Scenarios/i }));

    expect(
      await screen.findByText(/Seeded 3 plans, 4 recommendations, 3 saved queries, and 1 benchmark/i),
    ).toBeInTheDocument();
  });
});
