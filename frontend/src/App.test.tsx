import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";

describe("QueryLens App Shell", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders navigation shell and displays live readiness check from backend", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue({
      status: 200,
      ok: true,
      json: async () => ({
        status: "ready",
        service: "querylens-api",
        version: "0.1.0",
        checks: {
          app_db: { status: "up", latency_ms: 1.5, detail: null },
          demo_db: { status: "up", latency_ms: 1.1, detail: null },
          redis: { status: "up", latency_ms: 0.4, detail: null },
        },
      }),
    } as Response);

    render(<App />);

    expect(screen.getByText("QueryLens")).toBeInTheDocument();
    expect(await screen.findByText("Overview Dashboard")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("All Systems Ready")).toBeInTheDocument();
    });
    expect(screen.getByText("1.50 ms")).toBeInTheDocument();
    expect(screen.getByText("1.10 ms")).toBeInTheDocument();
    expect(screen.getByText("0.40 ms")).toBeInTheDocument();
  });
});
