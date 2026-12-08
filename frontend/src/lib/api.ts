import type { Actor, EventEnvelope } from "@/contracts/generated";

// Shared client for the local backend. Feature code calls these helpers instead of fetch()
// so every request goes through one place. The browser holds an HTTP-only session cookie
// set by the auth endpoints; features never see or attach tokens themselves.
const base = typeof window === "undefined" ? (process.env.EDAPTIVE_API_URL ?? "http://localhost:8000") : "";

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: unknown,
    public retryAfter?: number,
  ) {
    super(typeof detail === "string" ? detail : `API ${status}`);
  }
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${base}${path}`, {
    cache: "no-store",
    credentials: "same-origin",
    ...init,
    headers: init.body ? { "Content-Type": "application/json", ...init.headers } : init.headers,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const retry = res.headers.get("Retry-After");
    throw new ApiError(res.status, body?.detail ?? null, retry ? Number(retry) : undefined);
  }
  return res.status === 204 || res.headers.get("content-length") === "0"
    ? (undefined as T)
    : ((await res.json().catch(() => undefined)) as T);
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export async function checkHealth(): Promise<boolean> {
  try {
    await request("/api/health");
    return true;
  } catch {
    return false;
  }
}

// --- auth ---------------------------------------------------------------------------

export type AuthStatus = { setup_complete: boolean; actor: Actor | null; parent_pin_required?: boolean };

export const AUTH_CHANGED_EVENT = 'edaptive-auth-changed';
async function authPost(path: string, body?: unknown) {
  await post<void>(path, body);
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new Event(AUTH_CHANGED_EVENT));
    try { localStorage.setItem(AUTH_CHANGED_EVENT, `${Date.now()}-${Math.random()}`); } catch { /* storage may be disabled */ }
  }
}

export const getAuthStatus = () => request<AuthStatus>("/api/auth/status");
export const setupHousehold = (pin: string) => post<void>("/api/auth/setup", { pin });
export const unlockParent = (pin = "") => authPost("/api/auth/parent", { pin });
export const pickProfile = (studentId: string) => authPost("/api/auth/student", { student_id: studentId });
export const signOut = () => authPost("/api/auth/logout");
// Parent only. Signs out every other device; this browser gets a fresh parent session.
export const changeParentPin = (currentPin: string, newPin: string) =>
  authPost("/api/auth/pin", { current_pin: currentPin, new_pin: newPin });

// --- profiles -----------------------------------------------------------------------

export type Profile = { id: string; display_name: string; grade: number; avatar_key: string };
export type ProfileInput = Omit<Profile, "id">;

export const listProfiles = () => request<Profile[]>("/api/profiles");
export const getProfile = (id: string) => request<Profile>(`/api/profiles/${id}`);
export const createProfile = (input: ProfileInput) => post<Profile>("/api/profiles", input);
export const updateProfile = (id: string, input: Partial<ProfileInput>) =>
  request<Profile>(`/api/profiles/${id}`, { method: "PATCH", body: JSON.stringify(input) });
// Permanently deletes the child and their stored data. The parent PIN is asked again.
export const unenrollProfile = (id: string, pin: string) => authPost(`/api/profiles/${id}/unenroll`, { pin });

// --- session log --------------------------------------------------------------------

/** Append one event to the shared session log. Safe to retry: the same event_id is stored once. */
export async function appendEvent(event: EventEnvelope): Promise<number> {
  return (await post<{ seq: number }>("/api/events", event)).seq;
}
