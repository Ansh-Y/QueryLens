import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import type { QueryRecommendationsResponse } from "../../types/query";
import { RecommendationsList } from "./RecommendationsList";

const SAMPLE_RECOMMENDATIONS: QueryRecommendationsResponse = {
  query_run_id: "run-1",
  workspace_id: "ws-1",
  status: "completed",
  sql_fingerprint: "a".repeat(64),
  total_count: 2,
  diagnostics: {
    R1: { rule_id: "R1", status: "triggered", reason: null, findings_count: 1 },
    R2: { rule_id: "R2", status: "triggered", reason: null, findings_count: 1 },
    R3: {
      rule_id: "R3",
      status: "insufficient_evidence",
      reason: "Actual row counts unavailable.",
      findings_count: 0,
    },
  },
  recommendations: [
    {
      id: "rec-1",
      query_run_id: "run-1",
      rule_id: "R1",
      category: "indexing",
      severity: "high",
      title: "Evaluate index on orders(status) for selective Seq Scan",
      explanation: "Sequential scan on orders filters status.",
      evidence: { node_ids: ["n2"], relation: "orders" },
      suggested_action: "Add B-tree index on orders(status)",
      trade_offs: "Adds write overhead.",
      confidence_score: 0.88,
      created_at: "2026-12-01T00:00:00Z",
    },
    {
      id: "rec-2",
      query_run_id: "run-1",
      rule_id: "R2",
      category: "sorting",
      severity: "medium",
      title: "Expensive Sort on orders (total_cents DESC)",
      explanation: "Sort processes 20,000 rows.",
      evidence: { node_ids: ["n1"], sort_key: ["total_cents DESC"] },
      suggested_action: "Consider composite index.",
      trade_offs: "Extra index storage.",
      confidence_score: 0.75,
      created_at: "2026-12-01T00:00:00Z",
    },
  ],
};

describe("RecommendationsList", () => {
  it("displays recommendations and filters by severity and category", async () => {
    const user = userEvent.setup();
    render(<RecommendationsList data={SAMPLE_RECOMMENDATIONS} />);

    expect(
      screen.getByText("Evaluate index on orders(status) for selective Seq Scan"),
    ).toBeInTheDocument();
    expect(screen.getByText("Expensive Sort on orders (total_cents DESC)")).toBeInTheDocument();
    expect(screen.getByText("88%")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Filter by severity"), "high");
    expect(
      screen.getByText("Evaluate index on orders(status) for selective Seq Scan"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Expensive Sort on orders (total_cents DESC)"),
    ).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Filter by severity"), "all");
    await user.selectOptions(screen.getByLabelText("Filter by category"), "sorting");
    expect(
      screen.queryByText("Evaluate index on orders(status) for selective Seq Scan"),
    ).not.toBeInTheDocument();
    expect(screen.getByText("Expensive Sort on orders (total_cents DESC)")).toBeInTheDocument();
  });

  it("shows honest empty state when no recommendations are generated", () => {
    render(
      <RecommendationsList
        data={{
          ...SAMPLE_RECOMMENDATIONS,
          total_count: 0,
          recommendations: [],
        }}
      />,
    );
    expect(screen.getByText("No Optimization Issues Detected")).toBeInTheDocument();
  });
});
