import type {
  ConnectionSummary,
  QueryAnalyzeResponse,
  QueryJobStatusResponse,
  QueryPlanResponse,
  QueryRecommendationsResponse,
  QueryValidateResponse,
} from "../types/query";
import { apiFetch } from "./apiClient";

export function fetchConnections(): Promise<ConnectionSummary[]> {
  return apiFetch<ConnectionSummary[]>("/connections");
}

export function validateSqlQuery(sql: string): Promise<QueryValidateResponse> {
  return apiFetch<QueryValidateResponse>("/queries/validate", {
    method: "POST",
    body: JSON.stringify({ sql }),
  });
}

export function submitQueryAnalysis(payload: {
  sql: string;
  connection_id?: string | null;
  idempotency_key?: string;
}): Promise<QueryAnalyzeResponse> {
  return apiFetch<QueryAnalyzeResponse>("/queries/analyze", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchJobStatus(jobId: string): Promise<QueryJobStatusResponse> {
  return apiFetch<QueryJobStatusResponse>(`/queries/jobs/${jobId}`);
}

export function fetchExecutionPlan(queryRunId: string): Promise<QueryPlanResponse> {
  return apiFetch<QueryPlanResponse>(`/queries/${queryRunId}/plan`);
}

export function fetchRecommendations(queryRunId: string): Promise<QueryRecommendationsResponse> {
  return apiFetch<QueryRecommendationsResponse>(`/queries/${queryRunId}/recommendations`);
}
