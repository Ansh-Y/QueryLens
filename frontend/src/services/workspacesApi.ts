import type {
  WorkspaceItem,
  WorkspaceListResponse,
  WorkspaceMemberItem,
  WorkspaceMemberListResponse,
  WorkspaceRole,
} from "../types/auth";
import { apiFetch } from "./apiClient";

export function fetchWorkspaces(): Promise<WorkspaceListResponse> {
  return apiFetch<WorkspaceListResponse>("/workspaces");
}

export function createWorkspace(payload: { name: string }): Promise<WorkspaceItem> {
  return apiFetch<WorkspaceItem>("/workspaces", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateWorkspace(
  workspaceId: string,
  payload: { name: string },
): Promise<WorkspaceItem> {
  return apiFetch<WorkspaceItem>(`/workspaces/${workspaceId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteWorkspace(workspaceId: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}`, {
    method: "DELETE",
  });
}

export function fetchWorkspaceMembers(workspaceId: string): Promise<WorkspaceMemberListResponse> {
  return apiFetch<WorkspaceMemberListResponse>(`/workspaces/${workspaceId}/members`);
}

export function inviteWorkspaceMember(
  workspaceId: string,
  payload: { email: string; role: WorkspaceRole },
): Promise<WorkspaceMemberItem> {
  return apiFetch<WorkspaceMemberItem>(`/workspaces/${workspaceId}/members`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateWorkspaceMemberRole(
  workspaceId: string,
  userId: string,
  payload: { role: WorkspaceRole },
): Promise<WorkspaceMemberItem> {
  return apiFetch<WorkspaceMemberItem>(`/workspaces/${workspaceId}/members/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function removeWorkspaceMember(workspaceId: string, userId: string): Promise<void> {
  return apiFetch<void>(`/workspaces/${workspaceId}/members/${userId}`, {
    method: "DELETE",
  });
}

export interface DemoSeedSummary {
  workspace_id: string;
  seeded_runs: number;
  seeded_recommendations: number;
  seeded_saved_queries: number;
  seeded_benchmarks: number;
}

export function seedDemoWorkspace(workspaceId: string): Promise<DemoSeedSummary> {
  return apiFetch<DemoSeedSummary>(`/workspaces/${workspaceId}/seed-demo`, {
    method: "POST",
  });
}
