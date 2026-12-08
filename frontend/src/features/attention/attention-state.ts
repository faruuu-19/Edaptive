// Turning per-frame measurements into attentive / inattentive / unknown. Missing data (no face,
// a blink, a hidden tab, a stalled camera) is NEVER counted as inattention; it is "unknown".
// Calibrated rules are Faryal's GazeState (tracker/attention_logic.py); the uncalibrated rules
// are new and use head direction and iris position against the child's own resting position.

import { median, type Features, type Point } from './gaze-math';

export type AttentionLevel = 'attentive' | 'inattentive' | 'unknown';
export type AttentionReading = { level: AttentionLevel; reason: string };

/** One frame. `features` is null when the face or open eyes could not be measured. */
export type Observation = { now: number; face: boolean; eyesClosed: boolean; features: Features | null };

const STALL_S = 0.75;          // a gap this long resets any running look-away timer
const AWAY_AFTER_S = 2.0;      // sustained off-screen time before the border turns red
const DEBOUNCE_S = 0.35;       // shorter glances are ignored
const CLOSED_AFTER_S = 3.0;    // eyes shut this long counts as not attending (blinks are < 0.5 s)

/** Shared timing: a direction must stay "off" for AWAY_AFTER_S before it counts. */
class Debounce {
  private offSince: number | null = null;
  private closedSince: number | null = null;
  private last: number | null = null;

  step(now: number, off: boolean | null, closed: boolean): AttentionReading {
    if (this.last !== null && now - this.last > STALL_S) { this.offSince = null; this.closedSince = null; }
    this.last = now;
    if (closed) {
      this.offSince = null;
      this.closedSince ??= now;
      return now - this.closedSince >= CLOSED_AFTER_S
        ? { level: 'inattentive', reason: 'Eyes closed for a while' }
        : { level: 'unknown', reason: 'Blink' };
    }
    this.closedSince = null;
    if (off === null) { this.offSince = null; return { level: 'unknown', reason: 'No reliable eye measurement' }; }
    if (!off) { this.offSince = null; return { level: 'attentive', reason: 'Looking at the lesson' }; }
    this.offSince ??= now;
    const away = now - this.offSince;
    if (away < DEBOUNCE_S) return { level: 'unknown', reason: 'Brief movement' };
    if (away < AWAY_AFTER_S) return { level: 'attentive', reason: 'Short glance away' };
    return { level: 'inattentive', reason: 'Looking away from the lesson' };
  }
}

/**
 * No calibration: the first few seconds with a visible face set the child's own resting head
 * direction and iris position. Turning the head or eyes well away from it counts as looking away.
 * Rough by design: it cannot tell where on the screen the child looks.
 */
export class UncalibratedAttention {
  private samples: Features[] = [];
  private baseline: Features | null = null;
  private timer = new Debounce();
  private lastFace: number | null = null;
  static readonly BASELINE_FRAMES = 15;
  static readonly LIMITS = { yaw: 25, pitch: 20, hx: 0.18, vy: 0.12 };

  update(o: Observation): AttentionReading {
    if (!o.face) {
      // Gone for a long time (child moved): learn the resting position again when they are back.
      if (this.lastFace !== null && o.now - this.lastFace > 20) { this.baseline = null; this.samples = []; }
      return this.timer.step(o.now, null, false);
    }
    this.lastFace = o.now;
    if (o.eyesClosed) return this.timer.step(o.now, null, true);
    if (!o.features) return this.timer.step(o.now, null, false);
    if (!this.baseline) {
      // Only frames where the head is roughly frontal teach the resting position.
      if (Math.abs(o.features[2]) < 30 && Math.abs(o.features[3]) < 30) this.samples.push(o.features);
      if (this.samples.length < UncalibratedAttention.BASELINE_FRAMES) return { level: 'unknown', reason: 'Learning where the child usually looks' };
      this.baseline = [0, 1, 2, 3].map(i => median(this.samples.map(s => s[i]))) as Features;
    }
    const d = o.features.map((v, i) => v - this.baseline![i]);
    const L = UncalibratedAttention.LIMITS;
    const off = Math.abs(d[2]) > L.yaw || Math.abs(d[3]) > L.pitch || Math.abs(d[0]) > L.hx || Math.abs(d[1]) > L.vy;
    return this.timer.step(o.now, off, false);
  }

  get learned() { return this.baseline !== null; }
}

/** With calibration: the gaze point on the screen decides (Faryal's GazeState). */
export class CalibratedAttention {
  private timer = new Debounce();
  private history: Features[] = [];
  private point: Point | null = null;
  private previous: number | null = null;

  constructor(private readonly predict: (f: Features) => Point, private readonly edgeError: Point = [0, 0]) {}

  update(o: Observation): AttentionReading {
    if (!o.face) { this.reset(); return this.timer.step(o.now, null, false); }
    if (o.eyesClosed) { this.reset(); return this.timer.step(o.now, null, true); }
    if (!o.features) { this.reset(); return this.timer.step(o.now, null, false); }
    if (this.previous === null || o.now - this.previous > STALL_S) this.history = [];
    this.history = [...this.history, o.features].slice(-3);
    const smoothed = [0, 1, 2, 3].map(i => median(this.history.map(h => h[i]))) as Features;
    const predicted = this.predict(smoothed);
    if (!predicted.every(Number.isFinite) || Math.max(Math.abs(predicted[0]), Math.abs(predicted[1])) > 3) {
      this.reset();
      return { level: 'unknown', reason: 'Outside the calibrated range' };
    }
    const alpha = this.point === null || this.previous === null ? 1 : 1 - Math.exp(-(o.now - this.previous) / 0.10);
    this.point = this.point === null ? predicted : [this.point[0] + alpha * (predicted[0] - this.point[0]), this.point[1] + alpha * (predicted[1] - this.point[1])];
    this.previous = o.now;
    const [x, y] = this.point;
    const margin = 0.10;
    if (x >= -margin && x <= 1 + margin && y >= -margin && y <= 1 + margin) return this.timer.step(o.now, false, false);
    const [ex, ey] = this.edgeError;
    if (x >= -margin - ex && x <= 1 + margin + ex && y >= -margin - ey && y <= 1 + margin + ey) {
      return { level: 'unknown', reason: 'Near the edge of the screen' };
    }
    return this.timer.step(o.now, true, false);
  }

  private reset() { this.history = []; this.point = null; this.previous = null; }
}

/** Seconds spent in each state over a window, for the attention.sampled event. */
export class AttentionWindow {
  attentive = 0; inattentive = 0; unknown = 0; facePresent = 0; total = 0; lookAways = 0;
  private last: number | null = null;
  private lastLevel: AttentionLevel | null = null;

  add(now: number, level: AttentionLevel, face: boolean) {
    if (this.last !== null) {
      const dt = Math.min(Math.max(now - this.last, 0), STALL_S);
      this[this.lastLevel ?? 'unknown'] += dt;
      this.total += dt;
      if (face) this.facePresent += dt;
    }
    if (level === 'inattentive' && this.lastLevel !== 'inattentive') this.lookAways += 1;
    this.last = now; this.lastLevel = level;
  }

  /** Attentive share of the time that could be judged, or null if nothing could be judged. */
  get engagement(): number | null {
    const judged = this.attentive + this.inattentive;
    return judged > 0 ? this.attentive / judged : null;
  }

  reset() {
    this.attentive = this.inattentive = this.unknown = this.facePresent = this.total = 0;
    this.lookAways = 0;
    // keep last/lastLevel so the next window continues the same timeline
  }
}
