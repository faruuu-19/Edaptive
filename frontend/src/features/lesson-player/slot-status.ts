import type { PreparedSlot, SavedTimetable } from '@/lib/lesson-delivery-api';
import { needsMemoryHelp, preparationPercent } from './preparation-message';
import { isWaitingToPrepare, prepareTimeText } from './prepare-time';

export const SUBJECT_NAMES: Record<string, string> = { math: 'Maths', science: 'Science', english: 'English' };

export type SlotState =
  | 'coming_soon' | 'waiting' | 'preparing' | 'paused' | 'needs_check' | 'ready'
  | 'ringing' | 'in_class' | 'left' | 'done' | 'unfinished' | 'break';
export type SlotStatus = { state: SlotState; text: string; percent?: number };

const clock = (ms: number) =>
  new Intl.DateTimeFormat('en-PK', { timeZone: 'Asia/Karachi', hour: '2-digit', minute: '2-digit' }).format(ms);

/** The one wording for a timetable slot, used by every page so they never disagree. */
export function slotStatus(slot: PreparedSlot, nowMs: number): SlotStatus {
  if (slot.kind === 'break') return { state: 'break', text: 'Time to rest' };
  if (slot.kind !== 'lesson') return { state: 'coming_soon', text: 'Coming soon' };
  const prep = slot.preparation;
  switch (slot.class_phase) {
    case 'completed': return { state: 'done', text: 'Finished today' };
    case 'unfinished': return { state: 'unfinished', text: 'Ended for today' };
    case 'started': return { state: 'in_class', text: 'In class now' };
    case 'exited': return { state: 'left', text: `Left class · can rejoin until ${clock(slot.end_ms)}` };
  }
  if (needsMemoryHelp(prep)) return { state: 'paused', text: 'Paused · needs more memory' };
  if (prep?.status === 'failed' || prep?.status === 'cancelled') return { state: 'needs_check', text: 'Needs a check' };
  if (slot.class_phase === 'ringing') return { state: 'ringing', text: prep?.status === 'ready' ? 'Class time now' : `Class time now · preparing ${preparationPercent(prep)}%` };
  if (prep?.status === 'ready') return { state: 'ready', text: `Ready · starts at ${clock(slot.start_ms)}` };
  if (isWaitingToPrepare(prep)) return { state: 'waiting', text: `Lesson prepares ${prepareTimeText(slot.prepare_at_ms, nowMs)}` };
  const percent = preparationPercent(prep);
  return { state: 'preparing', text: `Preparing · ${percent}%`, percent };
}

/** Today's lesson slot for one subject, or the subject's "coming soon" place in the day. */
export function subjectSlot(day: SavedTimetable | null | undefined, subject: string): PreparedSlot | undefined {
  return day?.slots.find(s => s.subject === subject && s.kind === 'lesson') ?? day?.slots.find(s => s.subject === subject);
}

/** What one subject's card says. `null` when there is no timetable at all. */
export function subjectStatus(day: SavedTimetable | null | undefined, subject: string): SlotStatus | null {
  if (!day) return null;
  const slot = subjectSlot(day, subject);
  return slot ? slotStatus(slot, day.server_now_ms) : { state: 'coming_soon', text: 'Coming soon' };
}
