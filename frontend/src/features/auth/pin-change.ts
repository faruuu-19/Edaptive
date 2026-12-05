import { ApiError } from "@/lib/api";

// Plain logic for the Change PIN card, kept apart from React so it can be tested in Node.
const PIN = /^\d{4,6}$/;

export const PIN_CHANGED_MESSAGE = "PIN changed. Other devices have been signed out.";

/** Checks the three fields before anything is sent. Returns a message, or null when ready. */
export function checkPinChange(current: string, next: string, again: string): string | null {
  if (!PIN.test(current)) return "Enter your current PIN (4 to 6 digits).";
  if (!PIN.test(next)) return "The new PIN must be 4 to 6 digits.";
  if (next !== again) return "The two new PINs don't match.";
  if (next === current) return "The new PIN must be different from the current one.";
  return null;
}

/** Turns an API failure into a sentence for the parent. Never includes a PIN. */
export function pinChangeError(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong. Is the backend running?";
  switch (error.status) {
    case 401:
      return "Your current PIN isn't right.";
    case 429: {
      const minutes = Math.max(1, Math.ceil((error.retryAfter ?? 60) / 60));
      return `Too many wrong tries. Wait ${minutes} min and try again.`;
    }
    case 400:
      return "The new PIN must be different from the current one.";
    case 422:
      return "The new PIN must be 4 to 6 digits.";
    case 403:
      return "Only a parent can change the PIN.";
    default:
      return "Couldn't change the PIN. Please try again.";
  }
}
