import { create } from "zustand";
import type { AuthTokenResponse, UserProfile, WorkspaceRole } from "../types/auth";

export type AuthStatus = "initializing" | "authenticated" | "unauthenticated";

const ACTIVE_WS_STORAGE_KEY = "ql_active_workspace_id";

function readStoredWorkspaceId(): string | null {
  try {
    return typeof sessionStorage !== "undefined"
      ? sessionStorage.getItem(ACTIVE_WS_STORAGE_KEY)
      : null;
  } catch {
    return null;
  }
}

function writeStoredWorkspaceId(workspaceId: string | null): void {
  try {
    if (typeof sessionStorage === "undefined") {
      return;
    }
    if (workspaceId) {
      sessionStorage.setItem(ACTIVE_WS_STORAGE_KEY, workspaceId);
    } else {
      sessionStorage.removeItem(ACTIVE_WS_STORAGE_KEY);
    }
  } catch {
    // Ignore storage access errors in restricted browser contexts.
  }
}

interface AuthState {
  authStatus: AuthStatus;
  accessToken: string | null;
  user: UserProfile | null;
  activeWorkspaceId: string | null;
  setSession: (payload: AuthTokenResponse) => void;
  setUser: (user: UserProfile) => void;
  setActiveWorkspaceId: (workspaceId: string | null) => void;
  clearSession: () => void;
  setInitializing: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  authStatus: "initializing",
  accessToken: null,
  user: null,
  activeWorkspaceId: null,
  setSession: (payload) =>
    set((state) => {
      const memberships = payload.user.workspaces;
      const preferred = state.activeWorkspaceId ?? readStoredWorkspaceId();
      const keepPreferred =
        preferred && memberships.some((m) => m.workspace_id === preferred);
      const nextWsId = keepPreferred
        ? preferred
        : (payload.active_workspace_id ?? memberships[0]?.workspace_id ?? null);
      writeStoredWorkspaceId(nextWsId);
      return {
        authStatus: "authenticated",
        accessToken: payload.access_token,
        user: payload.user,
        activeWorkspaceId: nextWsId,
      };
    }),
  setUser: (user) =>
    set((state) => {
      const memberships = user.workspaces;
      const preferred = state.activeWorkspaceId ?? readStoredWorkspaceId();
      const keepPreferred =
        preferred && memberships.some((m) => m.workspace_id === preferred);
      const nextWsId = keepPreferred
        ? preferred
        : (user.default_workspace_id ?? memberships[0]?.workspace_id ?? null);
      writeStoredWorkspaceId(nextWsId);
      return {
        authStatus: "authenticated",
        user,
        activeWorkspaceId: nextWsId,
      };
    }),
  setActiveWorkspaceId: (workspaceId) => {
    writeStoredWorkspaceId(workspaceId);
    set({ activeWorkspaceId: workspaceId });
  },
  clearSession: () => {
    writeStoredWorkspaceId(null);
    set({
      authStatus: "unauthenticated",
      accessToken: null,
      user: null,
      activeWorkspaceId: null,
    });
  },
  setInitializing: () => set({ authStatus: "initializing" }),
}));

export function resolveActiveWorkspaceRole(
  user: UserProfile | null,
  activeWorkspaceId: string | null,
): WorkspaceRole | null {
  if (!user || !user.workspaces.length) {
    return null;
  }
  const found = activeWorkspaceId
    ? user.workspaces.find((w) => w.workspace_id === activeWorkspaceId)
    : user.workspaces[0];
  return found?.role ?? null;
}

export function canWriteWorkspaceContent(role: WorkspaceRole | null): boolean {
  return role === "owner" || role === "admin" || role === "member";
}

export function canManageWorkspace(role: WorkspaceRole | null): boolean {
  return role === "owner" || role === "admin";
}
