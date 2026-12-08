import type { AuthStatus } from "@/lib/api";

// Plain decisions for useAuthStatus, kept apart from React so they can be tested in Node.

/**
 * A failed status check shows an error only when nothing has loaded yet. A failed background
 * refetch (on focus or after a sign-in change) keeps the screen that is already showing.
 */
export function shouldShowLoadError(current: AuthStatus | null): boolean {
  return current === null;
}

/** Keeps the previous object when nothing that matters changed, so effects keyed on it stay quiet. */
export function nextAuthStatus(previous: AuthStatus | null, next: AuthStatus): AuthStatus {
  if (
    previous !== null &&
    previous.setup_complete === next.setup_complete &&
    previous.actor?.role === next.actor?.role &&
    previous.actor?.student_id === next.actor?.student_id
  ) {
    return previous;
  }
  return next;
}
