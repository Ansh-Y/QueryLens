import type { LivenessResponse, ReadinessResponse } from "../types/health";
import { apiFetch, apiFetchAllowStatus } from "./apiClient";

export function fetchLiveness(): Promise<LivenessResponse> {
  return apiFetch<LivenessResponse>("/health");
}

export async function fetchReadiness(): Promise<ReadinessResponse> {
  const { data } = await apiFetchAllowStatus<ReadinessResponse>("/health/ready", [200, 503]);
  return data;
}
