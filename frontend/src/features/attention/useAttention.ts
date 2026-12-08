"use client";

import { useEffect, useRef, useState } from 'react';
import { createCameraFrameSource, type DeviceInputState } from '@/features/device-input';
import { getAttentionSetting, sendAttentionSample, type AttentionSetting } from '@/lib/attention-api';
import { AttentionWindow, CalibratedAttention, UncalibratedAttention, type AttentionLevel } from './attention-state';
import { loadCalibration } from './calibration-store';
import { createFaceLandmarker, createFrameDetector, observe } from './landmarker';

export type AttentionMode = 'off' | 'simple' | 'calibrated';
/** Where to log the numbers. Without it, attention still drives the border but nothing is sent. */
export type AttentionContext = { timetableId: string; slotId: string; conceptId?: string };
export type AttentionStatus = {
  /** What the border shows. `off` when the parent did not choose attention monitoring. */
  level: AttentionLevel | 'off';
  mode: AttentionMode;
  /** The parent chose calibration but this child has no valid calibration today, so simple mode runs. */
  calibrationMissing: boolean;
  /** MediaPipe could not start (an old browser, for example). The lesson carries on without it. */
  unavailable: boolean;
};

const FPS = 5;
const SAMPLE_EVERY_MS = 60_000;
const SETTING_EVERY_MS = 30_000;
const STALE_MS = 1500;

const OFF: AttentionStatus = { level: 'off', mode: 'off', calibrationMissing: false, unavailable: false };

/**
 * Attention runs in the background on the very camera the device-input feature opened: it never
 * opens a camera, asks for permission or shows anything but the border colour. It runs only while
 * the camera is active and the parent chose attention monitoring. Any failure here leaves the
 * lesson, microphone and questions untouched; the border simply stays neutral.
 */
export function useAttention(camera: DeviceInputState, studentId: string | null, context: AttentionContext | null): AttentionStatus {
  const [setting, setSetting] = useState<AttentionSetting | null>(null);
  const [status, setStatus] = useState<AttentionStatus>(OFF);
  const contextRef = useRef(context);
  useEffect(() => { contextRef.current = context; }, [context]);

  const active = camera.status === 'active' && !!camera.stream && !!studentId;

  // 1. The parent's choice, read when the camera opens and every 30 s while it is open.
  useEffect(() => {
    if (!active || !studentId) return;
    let live = true;
    const read = () => getAttentionSetting(studentId).then(
      next => { if (live) setSetting(prev => (prev?.enabled === next.enabled && prev?.calibration === next.calibration ? prev : next)); },
      () => { if (live) setSetting(null); }, // unknown means off
    );
    void read();
    const timer = setInterval(read, SETTING_EVERY_MS);
    return () => { live = false; clearInterval(timer); };
  }, [active, studentId]);

  const enabled = active && !!setting?.enabled;
  const wantsCalibration = !!setting?.calibration;
  const stream = camera.stream;

  // 2. The measuring loop, on the camera's own frames.
  useEffect(() => {
    if (!enabled || !stream || !studentId) return;
    let live = true;
    let off: (() => void) | null = null;
    let frames: ReturnType<typeof createCameraFrameSource> | null = null;
    let landmarker: Awaited<ReturnType<typeof createFaceLandmarker>> | null = null;
    let lastFrame = 0;
    let lastTs = 0;
    const calibration = wantsCalibration ? loadCalibration(studentId) : null;
    const mode: AttentionMode = calibration ? 'calibrated' : 'simple';
    const engine = calibration ? new CalibratedAttention(calibration.predict, calibration.edgeError) : new UncalibratedAttention();
    const tally = new AttentionWindow();
    let windowStart = performance.now();
    let shown: AttentionLevel | null = null;
    const base = { mode, calibrationMissing: wantsCalibration && !calibration, unavailable: false };
    const show = (level: AttentionLevel) => {
      if (level !== shown) { shown = level; setStatus({ ...base, level }); }
    };
    show('unknown');

    const flush = () => {
      const ctx = contextRef.current;
      const seconds = (performance.now() - windowStart) / 1000;
      windowStart = performance.now();
      const sample = { ...tally, engagement: tally.engagement };
      tally.reset();
      if (!ctx || seconds < 5) return;
      const round = (n: number) => Math.round(n * 10) / 10;
      void sendAttentionSample(studentId, {
        timetable_id: ctx.timetableId, slot_id: ctx.slotId, ...(ctx.conceptId ? { concept_id: ctx.conceptId } : {}),
        mode, window_s: Math.max(1, Math.min(600, Math.round(seconds))),
        engagement: sample.engagement === null ? null : Math.round(sample.engagement * 1000) / 1000,
        face_present: sample.total > 0 ? Math.round(Math.min(1, sample.facePresent / sample.total) * 1000) / 1000 : 0,
        attentive_s: round(sample.attentive), inattentive_s: round(sample.inattentive), unknown_s: round(sample.unknown),
        look_aways: sample.lookAways,
      }).catch(() => undefined); // logging must never disturb the class
    };

    // A hidden tab or a stalled camera stops frames: show "unknown" instead of the last colour.
    const staleTimer = setInterval(() => { if (performance.now() - lastFrame > STALE_MS) show('unknown'); }, 500);
    const sampleTimer = setInterval(flush, SAMPLE_EVERY_MS);

    createFaceLandmarker().then(made => {
      if (!live) { made.close(); return; }
      landmarker = made;
      const detect = createFrameDetector(made);
      frames = createCameraFrameSource(stream, { fps: FPS });
      off = frames.onFrame((video, now) => {
        if (!landmarker) return;
        const ts = Math.max(lastTs + 1, Math.round(now));
        lastTs = ts;
        let reading: AttentionLevel = 'unknown';
        let face = false;
        try {
          const result = detect(video, ts);
          if (result) {
            const o = observe(result, video.videoWidth, video.videoHeight, now / 1000);
            face = o.face;
            reading = engine.update(o).level;
          }
        } catch { reading = 'unknown'; }
        lastFrame = performance.now();
        tally.add(now / 1000, reading, face);
        show(reading);
      });
    }, () => { if (live) setStatus({ ...base, level: 'unknown', unavailable: true }); });

    return () => {
      live = false;
      clearInterval(staleTimer); clearInterval(sampleTimer);
      flush();
      off?.(); frames?.close();
      landmarker?.close();
      setStatus(OFF);
    };
  }, [enabled, wantsCalibration, stream, studentId]);

  return enabled ? status : OFF;
}
