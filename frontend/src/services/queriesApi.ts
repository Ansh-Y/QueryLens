import type {
  BenchmarkListResponse,
  BenchmarkRunItem,
  ConnectionSummary,
  QueryAnalyzeResponse,
  QueryHistoryResponse,
  QueryJobStatusResponse,
  QueryPlanResponse,
  QueryRecommendationsResponse,
  QueryValidateResponse,
  SavedQueryItem,
  SavedQueryListResponse,
  SQLAutocompleteResponse,
} from "../types/query";
import { apiFetch } from "./apiClient";

export function fetchConnections(): Promise<ConnectionSummary[]> {
  return apiFetch<ConnectionSummary[]>("/connections");
}

export function testConnectionHealth(connectionId: string): Promise<{
  connection_id: string;
  status: string;
  latency_ms: number;
  tested_at: string;
  detail?: string;
}> {
  return apiFetch(`/connections/${connectionId}/test`, { method: "POST" });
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

export function fetchSqlAutocomplete(
  prefix: string,
  connectionId?: string | null,
): Promise<SQLAutocompleteResponse> {
  const params = new URLSearchParams({ prefix, limit: "15" });
  if (connectionId) {
    params.set("connection_id", connectionId);
  }
  return apiFetch<SQLAutocompleteResponse>(`/queries/autocomplete?${params.toString()}`);
}

export interface QueryHistoryFilterParams {
  page?: number;
  page_size?: number;
  status?: string;
  fingerprint?: string;
  search?: string;
  sort_by?: "created_at" | "execution_time_ms" | "total_cost" | "planning_time_ms";
  sort_order?: "asc" | "desc";
}

export function fetchQueryHistory(
  filters: QueryHistoryFilterParams = {},
): Promise<QueryHistoryResponse> {
  const params = new URLSearchParams();
  if (filters.page) params.set("page", String(filters.page));
  if (filters.page_size) params.set("page_size", String(filters.page_size));
  if (filters.status) params.set("status", filters.status);
  if (filters.fingerprint) params.set("fingerprint", filters.fingerprint);
  if (filters.search) params.set("search", filters.search);
  if (filters.sort_by) params.set("sort_by", filters.sort_by);
  if (filters.sort_order) params.set("sort_order", filters.sort_order);
  const qs = params.toString();
  return apiFetch<QueryHistoryResponse>(qs ? `/queries/history?${qs}` : "/queries/history");
}

export function fetchSavedQueries(
  paramsObj: { search?: string; page?: number; page_size?: number } = {},
): Promise<SavedQueryListResponse> {
  const params = new URLSearchParams();
  if (paramsObj.search) params.set("search", paramsObj.search);
  if (paramsObj.page) params.set("page", String(paramsObj.page));
  if (paramsObj.page_size) params.set("page_size", String(paramsObj.page_size));
  const qs = params.toString();
  return apiFetch<SavedQueryListResponse>(qs ? `/saved-queries?${qs}` : "/saved-queries");
}

export function createSavedQuery(payload: {
  title: string;
  description?: string | null;
  sql_text: string;
  connection_id?: string | null;
  tags?: string[];
}): Promise<SavedQueryItem> {
  return apiFetch<SavedQueryItem>("/saved-queries", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateSavedQuery(
  id: string,
  payload: {
    title?: string;
    description?: string | null;
    sql_text?: string;
    connection_id?: string | null;
    tags?: string[];
  },
): Promise<SavedQueryItem> {
  return apiFetch<SavedQueryItem>(`/saved-queries/${id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteSavedQuery(id: string): Promise<void> {
  return apiFetch<void>(`/saved-queries/${id}`, {
    method: "DELETE",
  });
}

export function fetchBenchmarks(
  paramsObj: { page?: number; page_size?: number } = {},
): Promise<BenchmarkListResponse> {
  const params = new URLSearchParams();
  if (paramsObj.page) params.set("page", String(paramsObj.page));
  if (paramsObj.page_size) params.set("page_size", String(paramsObj.page_size));
  const qs = params.toString();
  return apiFetch<BenchmarkListResponse>(qs ? `/benchmarks?${qs}` : "/benchmarks");
}

export function createBenchmark(payload: {
  name: string;
  optimization_label: string;
  notes?: string | null;
  connection_id?: string | null;
  execution_mode?: "explain" | "explain_analyze";
  baseline_sql?: string;
  optimized_sql?: string;
  baseline_query_run_id?: string;
  optimized_query_run_id?: string;
}): Promise<BenchmarkRunItem> {
  return apiFetch<BenchmarkRunItem>("/benchmarks", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}
