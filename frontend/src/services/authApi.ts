import type { AuthTokenResponse, UserProfile } from "../types/auth";
import { apiFetch } from "./apiClient";

export function loginAccount(payload: {
  email: string;
  password: string;
}): Promise<AuthTokenResponse> {
  return apiFetch<AuthTokenResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function registerAccount(payload: {
  email: string;
  full_name: string;
  password: string;
}): Promise<AuthTokenResponse> {
  return apiFetch<AuthTokenResponse>("/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function logoutAccount(): Promise<{ status: string }> {
  return apiFetch<{ status: string }>("/auth/logout", {
    method: "POST",
  });
}

export function launchDemoAccount(): Promise<AuthTokenResponse> {
  return apiFetch<AuthTokenResponse>("/auth/demo", {
    method: "POST",
  });
}

export function fetchCurrentUser(): Promise<UserProfile> {
  return apiFetch<UserProfile>("/users/me");
}
