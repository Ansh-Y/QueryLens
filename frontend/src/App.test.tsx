import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { ErrorBoundary } from "./components/common/ErrorBoundary";
import { useAuthStore } from "./stores/authStore";

describe("QueryLens App Shell", () => {
  beforeEach(() => {
    window.history.pushState({}, "", "/");
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    sessionStorage.clear();
    window.history.pushState({}, "", "/");
    useAuthStore.setState({
      authStatus: "initializing",
      accessToken: null,
      user: null,
      activeWorkspaceId: null,
    });
  });

  it("redirects unauthenticated visitors to login without flashing dashboard content", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        return new Response(JSON.stringify({ detail: "Missing refresh token." }), { status: 401 });
      }
      return new Response(JSON.stringify({ status: "ready" }), { status: 200 });
    });

    render(<App />);

    expect(await screen.findByRole("button", { name: /Sign In to QueryLens/i })).toBeInTheDocument();
    expect(screen.queryByText("Overview Dashboard")).not.toBeInTheDocument();
  });

  it("renders navigation shell, workspace selector, and live readiness check when authenticated", async () => {
    const wsId = "00000000-0000-4000-8000-000000000002";
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        return new Response(
          JSON.stringify({
            access_token: "test-jwt-token",
            token_type: "bearer",
            expires_in: 1800,
            active_workspace_id: wsId,
            user: {
              id: "user-1",
              email: "alex@example.com",
              full_name: "Alex Rivera",
              is_active: true,
              created_at: "2026-12-02T00:00:00Z",
              default_workspace_id: wsId,
              workspaces: [
                {
                  workspace_id: wsId,
                  name: "Alex's Workspace",
                  slug: "alex-ws",
                  role: "owner",
                },
              ],
            },
          }),
          { status: 200 },
        );
      }
      if (url.includes("/health/ready")) {
        return new Response(
          JSON.stringify({
            status: "ready",
            service: "querylens-api",
            version: "0.1.0",
            checks: {
              app_db: { status: "up", latency_ms: 1.5, detail: null },
              demo_db: { status: "up", latency_ms: 1.1, detail: null },
              redis: { status: "up", latency_ms: 0.4, detail: null },
            },
          }),
          { status: 200 },
        );
      }
      if (url.includes("/connections")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      return new Response(JSON.stringify({ items: [], total_count: 0, page: 1, page_size: 20, total_pages: 1 }), {
        status: 200,
      });
    });

    render(<App />);

    expect(await screen.findByText("Overview Dashboard")).toBeInTheDocument();
    expect(screen.getByLabelText("Active Workspace")).toBeInTheDocument();
    expect(screen.getByText("Alex Rivera")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("All Systems Ready")).toBeInTheDocument();
    });
    expect(screen.getByText("1.50 ms")).toBeInTheDocument();
    expect(screen.getByText("1.10 ms")).toBeInTheDocument();
    expect(screen.getByText("0.40 ms")).toBeInTheDocument();
  });

  it("catches unexpected component render errors inside ErrorBoundary", () => {
    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const BrokenChild = () => {
      throw new Error("Simulated chart render crash");
    };
    render(
      <ErrorBoundary>
        <BrokenChild />
      </ErrorBoundary>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(/Something went wrong while rendering QueryLens/i);
    expect(screen.getByRole("alert")).toHaveTextContent(/Simulated chart render crash/i);
    consoleSpy.mockRestore();
  });
});
