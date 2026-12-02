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
  testConnectionHealth,
  updateSavedQuery,
  validateSqlQuery,
  type QueryHistoryFilterParams,
} from "../services/queriesApi";
import { useAuthStore } from "../stores/authStore";

const TERMINAL_JOB_STATUSES = new Set(["completed", "failed", "timed_out"]);

export function useConnections() {
  const activeWorkspaceId = useAuthStore((s) => s.activeWorkspaceId);
  return useQuery({
    queryKey: ["connections", activeWorkspaceId],
    queryFn: fetchConnections,
  });
}

export function useTestConnection() {
  return useMutation({
    mutationFn: (connectionId: string) => testConnectionHealth(connectionId),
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
  const activeWorkspaceId = useAuthStore((s) => s.activeWorkspaceId);
  return useQuery({
    queryKey: ["query-job", activeWorkspaceId, jobId],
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
  const activeWorkspaceId = useAuthStore((s) => s.activeWorkspaceId);
  return useQuery({
    queryKey: ["query-plan", activeWorkspaceId, queryRunId],
    queryFn: () => fetchExecutionPlan(queryRunId!),
    enabled: Boolean(queryRunId) && enabled,
    retry: 1,
  });
}

export function useRecommendations(queryRunId: string | null, enabled: boolean) {
  const activeWorkspaceId = useAuthStore((s) => s.activeWorkspaceId);
  return useQuery({
    queryKey: ["query-recommendations", activeWorkspaceId, queryRunId],
    queryFn: () => fetchRecommendations(queryRunId!),
    enabled: Boolean(queryRunId) && enabled,
    retry: 1,
  });
}

export function useQueryHistory(filters: QueryHistoryFilterParams) {
  const activeWorkspaceId = useAuthStore((s) => s.activeWorkspaceId);
  return useQuery({
    queryKey: ["query-history", activeWorkspaceId, filters],
    queryFn: () => fetchQueryHistory(filters),
  });
}

export function useSavedQueries(params: { search?: string; page?: number; page_size?: number }) {
  const activeWorkspaceId = useAuthStore((s) => s.activeWorkspaceId);
  return useQuery({
    queryKey: ["saved-queries", activeWorkspaceId, params],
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
  const activeWorkspaceId = useAuthStore((s) => s.activeWorkspaceId);
  return useQuery({
    queryKey: ["benchmarks", activeWorkspaceId, params],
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
