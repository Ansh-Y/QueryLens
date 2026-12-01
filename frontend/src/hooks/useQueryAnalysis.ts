import { useMutation, useQuery } from "@tanstack/react-query";
import {
  fetchConnections,
  fetchExecutionPlan,
  fetchJobStatus,
  fetchRecommendations,
  submitQueryAnalysis,
  validateSqlQuery,
} from "../services/queriesApi";

const TERMINAL_JOB_STATUSES = new Set(["completed", "failed", "timed_out"]);

export function useConnections() {
  return useQuery({
    queryKey: ["connections"],
    queryFn: fetchConnections,
  });
}

export function useValidateQuery() {
  return useMutation({
    mutationFn: (sql: string) => validateSqlQuery(sql),
  });
}

export function useAnalyzeQuery() {
  return useMutation({
    mutationFn: (payload: { sql: string; connection_id?: string | null }) =>
      submitQueryAnalysis(payload),
  });
}

export function useJobStatus(jobId: string | null) {
  return useQuery({
    queryKey: ["query-job", jobId],
    queryFn: () => fetchJobStatus(jobId!),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status && TERMINAL_JOB_STATUSES.has(status)) {
        return false;
      }
      return 600;
    },
  });
}

export function useExecutionPlan(queryRunId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["query-plan", queryRunId],
    queryFn: () => fetchExecutionPlan(queryRunId!),
    enabled: Boolean(queryRunId) && enabled,
    retry: 1,
  });
}

export function useRecommendations(queryRunId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["query-recommendations", queryRunId],
    queryFn: () => fetchRecommendations(queryRunId!),
    enabled: Boolean(queryRunId) && enabled,
    retry: 1,
  });
}
