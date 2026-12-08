// Gaze geometry and screen calibration, ported from Faryal's tracker (tracker/gaze_math.py on
// branch codex/attention-hybrid). Pure numbers: no camera, no DOM, so it is unit-tested in Node.
// Head pose comes from MediaPipe's face transformation matrix, never from the eye opening.

export type Point = [number, number];
/** [iris across the eye 0..1, iris up/down by eye width, head yaw deg, head pitch deg] */
export type Features = [number, number, number, number];

/**
 * Yaw and pitch in degrees from MediaPipe's 4x4 facial transformation matrix. MediaPipe's browser
 * build flattens it column by column; the bottom row of a pose matrix is always 0 0 0 1, which
 * tells the two layouts apart, so either order is read correctly.
 */
export function headAngles(data: ArrayLike<number>): [number, number] {
  if (data.length < 16) throw new Error('A 4x4 matrix is required');
  const rowMajor = Math.abs(data[12]) < 1e-6 && Math.abs(data[13]) < 1e-6 && Math.abs(data[14]) < 1e-6 && Math.abs(data[15] - 1) < 1e-6
    && !(Math.abs(data[3]) < 1e-6 && Math.abs(data[7]) < 1e-6 && Math.abs(data[11]) < 1e-6);
  const at = (r: number, c: number) => rowMajor ? data[r * 4 + c] : data[c * 4 + r];
  // Remove scale from the 3x3 part by normalising each column (Faryal uses SVD; for a rotation
  // times a uniform scale this gives the same angles).
  const cols = [0, 1, 2].map(c => [at(0, c), at(1, c), at(2, c)]);
  const unit = cols.map(v => { const n = Math.hypot(v[0], v[1], v[2]) || 1; return v.map(x => x / n); });
  const r = (row: number, col: number) => unit[col][row];
  const yaw = Math.atan2(-r(2, 0), Math.hypot(r(0, 0), r(1, 0)));
  const pitch = Math.atan2(r(2, 1), r(2, 2));
  return [yaw * 180 / Math.PI, pitch * 180 / Math.PI];
}

const sub = (a: Point, b: Point): Point => [a[0] - b[0], a[1] - b[1]];
const dot = (a: Point, b: Point) => a[0] * b[0] + a[1] * b[1];

/**
 * Where the iris sits in one eye. Returns null for a blink or closed eye (that is not evidence of
 * looking away) or an implausible reading. Vertical position is divided by the eye's WIDTH.
 */
export function eyeMeasurement(iris: Point, a: Point, b: Point, top: Point, bottom: Point): [number, number] | null {
  const axis = sub(b, a);
  const width = Math.hypot(axis[0], axis[1]);
  if (width < 8) return null;
  let unit: Point = [axis[0] / width, axis[1] / width];
  if (unit[0] < 0) unit = [-unit[0], -unit[1]];
  const vertical: Point = [-unit[1], unit[0]];
  const opening = Math.abs(dot(sub(bottom, top), vertical)) / width;
  if (opening < 0.075) return null;
  const hx = dot(sub(iris, a), axis) / (width * width);
  const mid: Point = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
  const vy = dot(sub(iris, mid), vertical) / width;
  if (!(hx >= -0.15 && hx <= 1.15 && Math.abs(vy) <= 0.45)) return null;
  return [hx, vy];
}

/** True when the eye is closed (used to notice long eye closure, never a single blink). */
export function eyeClosed(a: Point, b: Point, top: Point, bottom: Point): boolean {
  const axis = sub(b, a);
  const width = Math.hypot(axis[0], axis[1]);
  if (width < 8) return false;
  const unit: Point = [axis[0] / width, axis[1] / width];
  const vertical: Point = [-unit[1], unit[0]];
  return Math.abs(dot(sub(bottom, top), vertical)) / width < 0.075;
}

// --- screen calibration (polynomial ridge fit, as Faryal's 'poly' model) ---------------------

const SCALE_FLOOR = [0.02, 0.008, 8, 8];

function median(values: number[]): number {
  const s = [...values].sort((x, y) => x - y);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}

function std(values: number[]): number {
  const mean = values.reduce((t, v) => t + v, 0) / values.length;
  return Math.sqrt(values.reduce((t, v) => t + (v - mean) ** 2, 0) / values.length);
}

function design(z: number[]): number[] {
  const [x, y, yaw, pitch] = z;
  return [1, x, y, x * x, y * y, x * y, yaw, pitch];
}

/** Solves A x = b for a small square system (Gaussian elimination with partial pivoting). */
export function solve(a: number[][], b: number[]): number[] {
  const n = a.length;
  const m = a.map((row, i) => [...row, b[i]]);
  for (let col = 0; col < n; col++) {
    let pivot = col;
    for (let row = col + 1; row < n; row++) if (Math.abs(m[row][col]) > Math.abs(m[pivot][col])) pivot = row;
    if (Math.abs(m[pivot][col]) < 1e-12) throw new Error('Singular system');
    [m[col], m[pivot]] = [m[pivot], m[col]];
    for (let row = 0; row < n; row++) {
      if (row === col) continue;
      const f = m[row][col] / m[col][col];
      for (let k = col; k <= n; k++) m[row][k] -= f * m[col][k];
    }
  }
  return m.map((row, i) => row[n] / row[i]);
}

export type ScreenModelData = { center: number[]; scale: number[]; weights: number[][] };

/** Maps eye features to a screen position (0..1 across, 0..1 down). */
export class ScreenModel {
  readonly center: number[];
  readonly scale: number[];
  readonly weights: number[][]; // 8 x 2

  constructor(data: ScreenModelData) {
    this.center = data.center; this.scale = data.scale; this.weights = data.weights;
  }

  static fit(features: Features[], targets: Point[]): ScreenModel {
    const center = [0, 1, 2, 3].map(i => median(features.map(f => f[i])));
    const scale = [0, 1, 2, 3].map(i => Math.max(std(features.map(f => f[i])), SCALE_FLOOR[i]));
    const rows = features.map(f => design(f.map((v, i) => (v - center[i]) / scale[i])));
    const k = rows[0].length;
    const ata = Array.from({ length: k }, (_, i) => Array.from({ length: k }, (_, j) =>
      rows.reduce((t, r) => t + r[i] * r[j], 0) + (i === j && i > 0 ? 0.5 : 0)));
    const weights = Array.from({ length: k }, () => [0, 0]);
    for (const out of [0, 1]) {
      const atb = Array.from({ length: k }, (_, i) => rows.reduce((t, r, n) => t + r[i] * targets[n][out], 0));
      solve(ata, atb).forEach((w, i) => { weights[i][out] = w; });
    }
    return new ScreenModel({ center, scale, weights });
  }

  predict(f: Features): Point {
    const row = design(f.map((v, i) => (v - this.center[i]) / this.scale[i]));
    return [0, 1].map(out => row.reduce((t, v, i) => t + v * this.weights[i][out], 0)) as Point;
  }

  toJSON(): ScreenModelData { return { center: this.center, scale: this.scale, weights: this.weights }; }
}

export function percentile(values: number[], p: number): number {
  const s = [...values].sort((x, y) => x - y);
  if (!s.length) return Infinity;
  const idx = (s.length - 1) * p / 100;
  const lo = Math.floor(idx), hi = Math.ceil(idx);
  return s[lo] + (s[hi] - s[lo]) * (idx - lo);
}

/**
 * Leave one whole target out and refit; accept only if held-out error is small (Faryal's
 * thresholds: median <= 0.18 and 90th percentile <= 0.35 screen units). Null means "retry".
 */
export function selectModel(features: Features[], targets: Point[]): ScreenModel | null {
  try {
    const errors = features.map((f, i) => {
      const keep = features.map((_, j) => j).filter(j => j !== i);
      const model = ScreenModel.fit(keep.map(j => features[j]), keep.map(j => targets[j]));
      const p = model.predict(f);
      return Math.hypot(p[0] - targets[i][0], p[1] - targets[i][1]);
    });
    const med = percentile(errors, 50), p90 = percentile(errors, 90);
    if (!Number.isFinite(med) || med > 0.18 || p90 > 0.35) return null;
    return ScreenModel.fit(features, targets);
  } catch {
    return null;
  }
}

export { median };
