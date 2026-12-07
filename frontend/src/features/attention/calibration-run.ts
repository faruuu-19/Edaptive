// The calibration procedure, Faryal's calibrate() without the drawing: a neutral look at the centre,
// 16 targets to fit the screen mapping, then 5 separate targets (edges and centre) that are NOT used
// for fitting and decide whether the result is good enough. Pure logic; the screen is in the component.

import { percentile, selectModel, type Features, type Point } from './gaze-math';
import type { SavedCalibration } from './calibration-store';

export const GRID = [0.06, 0.3533, 0.6467, 0.94];
export const FIT_TARGETS: Point[] = GRID.flatMap(y => GRID.map(x => [x, y] as Point));
export const CHECK_TARGETS: Point[] = [[0.5, 0.03], [0.03, 0.5], [0.97, 0.5], [0.5, 0.97], [0.5, 0.5]];
export const LIMITS = { median: 0.18, p90: 0.30 };

/** Middle value of each feature over the samples gathered at one target. */
export function medianFeatures(samples: Features[]): Features {
  return [0, 1, 2, 3].map(i => percentile(samples.map(s => s[i]), 50)) as Features;
}

export type CalibrationOutcome =
  | { ok: true; saved: SavedCalibration }
  | { ok: false; reason: 'inconsistent' | 'validation'; medianError?: number };

/** Fit on the 16 targets, then judge on the 5 independent checks. */
export function finishCalibration(fit: Features[], checks: Features[]): CalibrationOutcome {
  const model = selectModel(fit, FIT_TARGETS);
  if (!model) return { ok: false, reason: 'inconsistent' };
  const residuals = checks.map((f, i) => {
    const p = model.predict(f);
    return [Math.abs(p[0] - CHECK_TARGETS[i][0]), Math.abs(p[1] - CHECK_TARGETS[i][1])] as Point;
  });
  const errors = residuals.map(r => Math.hypot(r[0], r[1]));
  const medianError = percentile(errors, 50), p90Error = percentile(errors, 90);
  if (checks.length !== CHECK_TARGETS.length || !Number.isFinite(medianError) || medianError > LIMITS.median || p90Error > LIMITS.p90) {
    return { ok: false, reason: 'validation', medianError };
  }
  const edgeError: Point = [percentile(residuals.map(r => r[0]), 90), percentile(residuals.map(r => r[1]), 90)];
  return { ok: true, saved: { model: model.toJSON(), edgeError, medianError, p90Error } };
}
