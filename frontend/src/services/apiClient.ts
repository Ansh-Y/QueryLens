import { useAuthStore } from "../stores/authStore";
import type { AuthTokenResponse } from "../types/auth";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "/api/v1";

const AUTH_EXEMPT_REFRESH_PATHS = new Set([
  "/auth/login",
  "/auth/register",
  "/auth/refresh",
  "/auth/logout",
]);

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function formatApiErrorDetail(error: unknown, fallback = "Request failed"): string {
  if (error instanceof ApiError) {
    try {
      const parsed = JSON.parse(error.message) as {
        detail?:
          | string
          | Array<{ msg?: string }>
          | { message?: string; errors?: Array<{ code: string; message: string }> };
      };
      if (typeof parsed.detail === "string") {
        return parsed.detail;
      }
      if (Array.isArray(parsed.detail)) {
        return parsed.detail.map((item) => item.msg || "Validation error").join(" ");
      }
      if (parsed.detail?.errors?.length) {
        return parsed.detail.errors.map((e) => `[${e.code}] ${e.message}`).join(" | ");
      }
      if (parsed.detail?.message) {
        return parsed.detail.message;
      }
    } catch {
      return error.message || fallback;
    }
    return error.message || fallback;
  }
  return error instanceof Error ? error.message : fallback;
}

let inflightRefresh: Promise<boolean> | null = null;

export async function refreshAccessSession(): Promise<boolean> {
  if (inflightRefresh) {
    return inflightRefresh;
  }

  inflightRefresh = (async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
      });
      if (!response.ok) {
        useAuthStore.getState().clearSession();
        return false;
      }
      const data = (await response.json()) as AuthTokenResponse;
      useAuthStore.getState().setSession(data);
      return true;
    } catch {
      useAuthStore.getState().clearSession();
      return false;
    } finally {
      inflightRefresh = null;
    }
  })();

  return inflightRefresh;
}

function buildAuthHeaders(initHeaders?: HeadersInit): Headers {
  const headers = new Headers(initHeaders);
  if (!headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const { accessToken, activeWorkspaceId } = useAuthStore.getState();
  if (accessToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }
  if (activeWorkspaceId && !headers.has("X-Workspace-Id")) {
    headers.set("X-Workspace-Id", activeWorkspaceId);
  }
  return headers;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const execFetch = () =>
    fetch(`${API_BASE_URL}${path}`, {
      ...init,
      credentials: "include",
      headers: buildAuthHeaders(init?.headers),
    });

  let response = await execFetch();

  if (response.status === 401 && !AUTH_EXEMPT_REFRESH_PATHS.has(path)) {
    const refreshed = await refreshAccessSession();
    if (refreshed) {
      response = await execFetch();
    }
  }

  if (!response.ok) {
    const bodyText = await response.text();
    throw new ApiError(bodyText || `Request failed with status ${response.status}`, response.status);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export async function apiFetchAllowStatus<T>(
  path: string,
  allowedStatuses: number[] = [200, 503],
): Promise<{ status: number; data: T }> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    credentials: "include",
    headers: { "Content-Type": "application/json" },
  });

  if (!allowedStatuses.includes(response.status)) {
    throw new ApiError(`Unexpected status ${response.status}`, response.status);
  }

  const data = (await response.json()) as T;
  return { status: response.status, data };
}
