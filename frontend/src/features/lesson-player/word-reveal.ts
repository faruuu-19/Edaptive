// Words appear as the teacher says them. The voice gives a cue when each sentence starts, not per word,
// so words inside a sentence are paced by the measured speaking speed. Earlier words stay on screen.

/** Kokoro at normal speed says about 14 characters a second (measured on the lesson voices). */
export const CHARS_PER_SECOND = 14;

export type RevealPlan = { full: number; partialWords: number };

/** How much of the turn to show: sentences before the current one in full, then the current sentence's words so far. */
export function revealPlan(lines: string[], caption: number, elapsedSeconds: number, done: boolean): RevealPlan {
  if (done) return { full: lines.length, partialWords: 0 };
  if (caption < 0) return { full: 0, partialWords: 0 };
  const words = (lines[caption] ?? "").split(/\s+/).filter(Boolean);
  let budget = elapsedSeconds * CHARS_PER_SECOND;
  let shown = 0;
  for (const word of words) {
    if (budget <= 0) break;
    shown++; budget -= word.length + 1;
  }
  return { full: caption, partialWords: Math.min(words.length, Math.max(1, shown)) };
}

export type RevealMode = "hidden" | "live" | "full";

/**
 * Whether the turn's text shows at all. A turn that has not been spoken yet shows nothing (otherwise the whole
 * paragraph flashed up before the words started); while it is spoken it appears word by word; once heard it stays.
 */
export function revealMode(status: string, presented: boolean): RevealMode {
  if (!presented) return "hidden";
  return status === "speaking" || status === "paused" || status === "preparing" ? "live" : "full";
}
