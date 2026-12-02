import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createBenchmark,
  createSavedQuery,
  deleteSavedQuery,
  fetchBenchmarks,
  fetchConnections,
  fetchExecutionPlan,
  fetchJobStatus,
  fetchQueryHistory,
  fetchRecommendations,
  fetchSavedQueries,
  submitQueryAnalysis,
  updateSavedQuery,
  validateSqlQuery,
  type QueryHistoryFilterParams,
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

export function useQueryHistory(filters: QueryHistoryFilterParams) {
  return useQuery({
    queryKey: ["query-history", filters],
    queryFn: () => fetchQueryHistory(filters),
  });
}

export function useSavedQueries(params: { search?: string; page?: number; page_size?: number }) {
  return useQuery({
    queryKey: ["saved-queries", params],
    queryFn: () => fetchSavedQueries(params),
  });
}

export function useCreateSavedQuery() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createSavedQuery,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["saved-queries"] });
    },
  });
}

export function useUpdateSavedQuery() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      payload,
    }: {
      id: string;
      payload: Parameters<typeof updateSavedQuery>[1];
    }) => updateSavedQuery(id, payload),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["saved-queries"] });
    },
  });
}

export function useDeleteSavedQuery() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => deleteSavedQuery(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["saved-queries"] });
    },
  });
}

export function useBenchmarks(params: { page?: number; page_size?: number }) {
  return useQuery({
    queryKey: ["benchmarks", params],
    queryFn: () => fetchBenchmarks(params),
  });
}

export function useCreateBenchmark() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createBenchmark,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["benchmarks"] });
      void queryClient.invalidateQueries({ queryKey: ["query-history"] });
    },
  });
}
