// A child's screen calibration, kept on this computer only. It holds a few fitted numbers, never a
// picture. It expires after 12 hours because a calibration is only good for one seating position.

import { ScreenModel, type Features, type Point, type ScreenModelData } from './gaze-math';

export type SavedCalibration = { model: ScreenModelData; edgeError: Point; medianError: number; p90Error: number };
export type Calibration = SavedCalibration & { predict(f: Features): Point; savedAt: number };

type Storage = Pick<globalThis.Storage, 'getItem' | 'setItem' | 'removeItem'>;
const MAX_AGE_MS = 12 * 3600_000;
const key = (studentId: string) => `edaptive.attention.calibration.${studentId}`;

function defaultStorage(): Storage | null {
  try { return typeof window === 'undefined' ? null : window.localStorage; } catch { return null; }
}

export function saveCalibration(studentId: string, saved: SavedCalibration, storage = defaultStorage(), now = Date.now()) {
  try { storage?.setItem(key(studentId), JSON.stringify({ ...saved, savedAt: now })); } catch { /* storage full or blocked: run uncalibrated */ }
}

export function loadCalibration(studentId: string, storage = defaultStorage(), now = Date.now()): Calibration | null {
  try {
    const raw = storage?.getItem(key(studentId));
    if (!raw) return null;
    const data = JSON.parse(raw) as SavedCalibration & { savedAt: number };
    if (!(now - data.savedAt >= 0 && now - data.savedAt <= MAX_AGE_MS) || !data.model?.weights?.length) {
      storage?.removeItem(key(studentId));
      return null;
    }
    const model = new ScreenModel(data.model);
    return { ...data, predict: f => model.predict(f) };
  } catch {
    return null;
  }
}

export function clearCalibration(studentId: string, storage = defaultStorage()) {
  try { storage?.removeItem(key(studentId)); } catch { /* nothing to clear */ }
}
