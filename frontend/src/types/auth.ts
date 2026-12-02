export type WorkspaceRole = "owner" | "admin" | "member" | "viewer";

export interface WorkspaceMembershipSummary {
  workspace_id: string;
  name: string;
  slug: string;
  role: WorkspaceRole;
}

export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
  default_workspace_id: string | null;
  workspaces: WorkspaceMembershipSummary[];
}

export interface AuthTokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  active_workspace_id: string | null;
  user: UserProfile;
}

export interface WorkspaceItem {
  id: string;
  name: string;
  slug: string;
  owner_id: string;
  role: WorkspaceRole;
  member_count: number;
  created_at: string;
  updated_at: string;
}

export interface WorkspaceListResponse {
  items: WorkspaceItem[];
  total_count: number;
}

export interface WorkspaceMemberItem {
  id: string;
  workspace_id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: WorkspaceRole;
  joined_at: string;
}

export interface WorkspaceMemberListResponse {
  workspace_id: string;
  items: WorkspaceMemberItem[];
  total_count: number;
}
