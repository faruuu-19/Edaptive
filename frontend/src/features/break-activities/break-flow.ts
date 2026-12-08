// The break between lessons, as pure state: no DOM, no network, so every transition can be tested in node.
// The server picks and orders the activities (lesson_delivery/breaks.py); this decides what the child sees.

/** Minutes kept free at the end of the break for the reminder and getting ready (same as the server). */
export const REMINDER_MINUTES = 2;

export type Offer = {
  id: string; title: string; category: string; intro: string; instructions: string[]; minutes: number;
  space: 'indoor' | 'outdoor'; equipment: string[]; effort: string; grown_up: boolean; picture: boolean;
};
export type BreakLines = Record<
  'rest' | 'welcome' | 'welcome_picture' | 'thanks' | 'tell' | 'reminder' | 'class_ready' | 'no_time' | 'none_left', string>;

type Slot = { id: string; kind: string; subject: string; start_ms: number; end_ms: number; status?: string; class_phase?: string; ended_at_ms?: number };
type Day = { id: string; status: string; slots: Slot[] };

export type BreakWindow = {
  /** One break, stable across reloads: timetable id and break slot id. */
  key: string; timetableId: string; breakSlotId: string;
  startMs: number; endMs: number; nextTitle: string | null; nextSlotId: string | null; nextReady: boolean;
};

const TITLES: Record<string, string> = { math: 'Maths', science: 'Science', english: 'English' };
const ENDED = new Set(['completed', 'unfinished']);
const CLOSED = new Set(['completed', 'unfinished', 'cancelled']);

/**
 * The break the child is in now: a break slot whose lesson before it has ended, until the next class starts.
 * A lesson that ends late still leads into what is left of the break, even if the next class is already due.
 */
export function breakWindow(day: Day | null | undefined, nowMs: number): BreakWindow | null {
  if (!day || day.status !== 'active') return null;
  for (let i = 1; i < day.slots.length; i++) {
    const slot = day.slots[i];
    const before = day.slots[i - 1];
    if (slot.kind !== 'break' || before.kind !== 'lesson' || !ENDED.has(before.status ?? before.class_phase ?? '')) continue;
    const next = day.slots.slice(i + 1).find(s => s.kind === 'lesson') ?? null;
    if (next && CLOSED.has(next.status ?? next.class_phase ?? '')) continue;
    // Once the next class has begun (running, or left and still rejoinable) the break is over.
    if (next && [next.status, next.class_phase].some(s => s === 'started' || s === 'exited')) continue;
    const endMs = next ? next.start_ms : slot.end_ms;
    const startMs = Math.min(slot.start_ms, before.ended_at_ms ?? slot.start_ms);
    if (nowMs < startMs) continue;
    // Over once the next class ends its own waiting, or (no next class) when the break slot ends.
    if (!next && nowMs >= slot.end_ms) continue;
    if (next && next.class_phase !== 'ringing' && nowMs >= next.end_ms) continue;
    return {
      key: `${day.id}:${slot.id}`, timetableId: day.id, breakSlotId: slot.id, startMs, endMs,
      nextTitle: next ? TITLES[next.subject] ?? null : null, nextSlotId: next?.id ?? null,
      nextReady: next?.class_phase === 'ringing',
    };
  }
  return null;
}

export const minutesLeft = (w: BreakWindow, nowMs: number) => (w.endMs - nowMs) / 60000;

/** Activities that still fit the time left. Outdoor cards are dropped too if a parent switched outdoor off. */
export function visibleOffers(offers: Offer[], minutes: number, rules: { outdoorAllowed?: boolean } = {}) {
  return offers.filter(o => o.minutes + REMINDER_MINUTES <= minutes && (rules.outdoorAllowed !== false || o.space !== 'outdoor'));
}

export type Outcome = 'started' | 'done' | 'finished_early' | 'unfinished' | 'rested';
export type BreakState = {
  phase: 'offer' | 'doing' | 'back' | 'share' | 'resting' | 'done';
  index: number; activity: Offer | null; outcome: Outcome | null; shared: boolean; told: boolean;
};
export type BreakEvent =
  | { type: 'accept'; offer?: Offer } | { type: 'another' } | { type: 'rest' }
  | { type: 'done' } | { type: 'early' } | { type: 'not_finished' }
  | { type: 'show_picture' } | { type: 'keep_going' } | { type: 'shared' } | { type: 'told' } | { type: 'skip_share' }
  | { type: 'class_ready' } | { type: 'try_activity' };

export const initialBreak = (): BreakState => ({ phase: 'offer', index: 0, activity: null, outcome: null, shared: false, told: false });

/** `offers` is the list the child is choosing from (the same one passed to `screen`). */
export function reduce(s: BreakState, e: BreakEvent, offers: Offer[] = []): BreakState {
  switch (e.type) {
    case 'accept': {
      const activity = e.offer ?? offers[s.index] ?? null;
      return activity ? { ...s, phase: 'doing', activity, outcome: 'started' } : s;
    }
    case 'another': return { ...s, index: s.index + 1 };
    case 'rest': return { ...s, phase: 'resting', activity: null, outcome: 'rested' };
    case 'try_activity': return { ...initialBreak(), index: s.index };
    case 'done': case 'early': case 'not_finished': {
      if (s.phase !== 'doing' || !s.activity) return s;
      const outcome: Outcome = e.type === 'done' ? 'done' : e.type === 'early' ? 'finished_early' : 'unfinished';
      return { ...s, outcome, phase: s.activity.picture ? 'back' : 'done' };
    }
    case 'keep_going': return s.activity ? { ...s, phase: 'doing', outcome: 'started' } : s;
    case 'show_picture': return s.phase === 'back' ? { ...s, phase: 'share' } : s;
    case 'shared': return s.phase === 'share' ? { ...s, phase: 'done', shared: true } : s;
    case 'told': return s.phase === 'share' ? { ...s, phase: 'done', told: true, shared: true } : s;
    case 'skip_share': return s.phase === 'share' || s.phase === 'back' ? { ...s, phase: 'done' } : s;
    case 'class_ready': return s.phase === 'doing' ? { ...s, phase: 'done', outcome: 'unfinished' } : s;
  }
}

/** What to save for this break: only an activity id and an outcome, never a picture. */
export function recordFor(s: BreakState): { activity_id: string | null; outcome: Outcome; shared_picture: boolean } | null {
  if (!s.outcome) return null;
  return { activity_id: s.outcome === 'rested' ? null : s.activity?.id ?? null, outcome: s.outcome, shared_picture: s.shared };
}

export type Camera = 'checking' | 'on' | 'off';
export type ActionId = BreakEvent['type'] | 'join';
export type Speak = { line: string; activity_id?: string; first?: boolean };
export type Screen = {
  title: string; line: string; steps: string[];
  actions: { id: ActionId; label: string; primary?: boolean }[];
  reminder: string | null; join: boolean; showCamera: boolean; speak: Speak | null;
};
export type ScreenContext = { window: BreakWindow; now: number; offers: Offer[]; lines: BreakLines; camera: Camera };

const A = {
  accept: { id: 'accept', label: 'Let’s do it', primary: true }, another: { id: 'another', label: 'Try something else' },
  rest: { id: 'rest', label: 'Just rest' }, done: { id: 'done', label: 'I’m done', primary: true },
  early: { id: 'early', label: 'Stop early' }, not_finished: { id: 'not_finished', label: 'I didn’t finish' },
  show_picture: { id: 'show_picture', label: 'Show my picture', primary: true }, keep_going: { id: 'keep_going', label: 'Keep going' },
  skip_share: { id: 'skip_share', label: 'Carry on' }, shared: { id: 'shared', label: 'I’m showing it', primary: true },
  told: { id: 'told', label: 'I told you about it', primary: true }, try_activity: { id: 'try_activity', label: 'Try an activity' },
  join: { id: 'join', label: 'Join class', primary: true },
} as const;

/** What the child sees and hears now. Every screen either has a next step or says to wait for class. */
export function screen(s: BreakState, c: ScreenContext): Screen {
  const left = minutesLeft(c.window, c.now);
  const reminder = !c.window.nextReady && left > 0 && left <= REMINDER_MINUTES ? c.lines.reminder : null;
  const base = { steps: [] as string[], reminder, join: c.window.nextReady, showCamera: false };
  if (c.window.nextReady) {
    // The next class is ready: whatever the child is doing, the one next step is joining it.
    const busy = s.phase === 'doing' || s.phase === 'back' || s.phase === 'share';
    return { ...base, title: `${c.window.nextTitle ?? 'Class'} is ready`, line: busy ? c.lines.class_ready : `${c.window.nextTitle ?? 'Your class'} is ready. Let’s join the class.`,
      actions: [A.join], speak: busy ? { line: 'class_ready' } : null };
  }
  switch (s.phase) {
    case 'offer': {
      const offer = c.offers[s.index];
      if (!offer) {
        // Nothing fits (the shortest activity is a minute): the lesson ran late, so rest and get ready.
        const line = left <= REMINDER_MINUTES + 1 ? c.lines.no_time : c.lines.none_left;
        return { ...base, title: 'Break time', line, actions: [A.rest], speak: { line: line === c.lines.no_time ? 'no_time' : 'none_left' } };
      }
      const first = s.index === 0;
      return { ...base, title: offer.title, line: (first ? 'It\'s break time! ' : '') + offer.intro,
        steps: details(offer), actions: [A.accept, A.another, A.rest], speak: { line: 'offer', activity_id: offer.id, first } };
    }
    case 'doing':
      return { ...base, title: s.activity!.title, line: s.activity!.grown_up ? 'Ask a grown-up to come with you.' : 'Have fun! Come back when you are ready.',
        steps: s.activity!.instructions, actions: [A.done, A.early, A.not_finished], speak: { line: 'instructions', activity_id: s.activity!.id } };
    case 'back':
      return { ...base, title: 'Welcome back!', line: c.lines.welcome_picture, actions: [A.show_picture, A.keep_going, A.skip_share], speak: { line: 'welcome_picture' } };
    case 'share':
      if (c.camera === 'on') return { ...base, title: 'Show me your picture', line: 'Hold your picture up to the camera. Nothing is saved.', showCamera: true, actions: [A.shared, A.skip_share], speak: null };
      if (c.camera === 'checking') return { ...base, title: 'Show me your picture', line: 'Getting the camera ready…', actions: [A.skip_share], speak: null };
      return { ...base, title: 'Tell me about it', line: c.lines.tell, actions: [A.told, A.skip_share], speak: { line: 'tell' } };
    case 'resting':
      return { ...base, title: 'Rest time', line: c.lines.rest, actions: left > REMINDER_MINUTES + 1 ? [A.try_activity] : [], speak: { line: 'rest' } };
    case 'done': {
      const line = s.shared ? c.lines.thanks : c.lines.welcome;
      return { ...base, title: s.shared ? 'Thank you!' : 'Well done', line, actions: [], speak: { line: s.shared ? 'thanks' : 'welcome' } };
    }
  }
}

function details(o: Offer): string[] {
  const out = [`About ${o.minutes} ${o.minutes === 1 ? 'minute' : 'minutes'}`, o.space === 'outdoor' ? 'Outside' : 'Inside'];
  if (o.equipment.length) out.push(`You need: ${o.equipment.join(', ')}`);
  if (o.grown_up) out.push('With a grown-up');
  return out;
}
