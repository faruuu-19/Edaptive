"use client";

import { useEffect, useRef, useState } from 'react';
import { createCameraFrameSource, type DeviceInputState } from '@/features/device-input';
import type { Observation } from './attention-state';
import { CHECK_TARGETS, FIT_TARGETS, finishCalibration, medianFeatures } from './calibration-run';
import { clearCalibration, loadCalibration, saveCalibration } from './calibration-store';
import type { Features, Point } from './gaze-math';
import { createFaceLandmarker, createFrameDetector, observe } from './landmarker';
import styles from './attention.module.css';

type Phase = 'ready' | 'running' | 'done' | 'failed';
const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));

/**
 * Optional, before class, and only when the parent chose calibration: the child follows a dot for
 * about 40 seconds on the full screen. It uses the camera device-input already opened. During class
 * there are no dots; the saved calibration (numbers only, for 12 hours) is used in the background.
 */
type CalibrationProps = {
  camera: DeviceInputState; studentId: string;
  /** Start as soon as the camera is on (the parent just chose calibration). */
  autoStart?: boolean;
  /** Short wording for the parent's dashboard instead of the child's card. */
  variant?: 'child' | 'parent';
  onClose?(): void;
};

export function AttentionCalibration({ camera, studentId, autoStart = false, variant = 'child', onClose }: CalibrationProps) {
  const [phase, setPhase] = useState<Phase>('ready');
  const [target, setTarget] = useState<Point | null>(null);
  const [step, setStep] = useState('');
  const [message, setMessage] = useState('');
  // Rendered only in the browser (after sign-in loads), so reading storage here is safe.
  const [hasSaved, setHasSaved] = useState(() => !!loadCalibration(studentId));
  const stage = useRef<HTMLDivElement>(null);
  const latest = useRef<Observation | null>(null);
  const cancelled = useRef(false);
  const active = camera.status === 'active' && !!camera.stream;

  useEffect(() => () => { cancelled.current = true; }, []);
  const autoStarted = useRef(false);
  useEffect(() => {
    if (!autoStart || !active || autoStarted.current) return;
    autoStarted.current = true;
    void run();
  });

  async function run() {
    if (!camera.stream) return;
    cancelled.current = false;
    setPhase('running'); setMessage('');
    let landmarker: Awaited<ReturnType<typeof createFaceLandmarker>> | null = null;
    const frames = createCameraFrameSource(camera.stream, { fps: 15 });
    try {
      await new Promise(r => requestAnimationFrame(r)); // let the full-screen stage render first
      await stage.current?.requestFullscreen?.().catch(() => undefined);
      landmarker = await createFaceLandmarker();
      const detect = createFrameDetector(landmarker);
      let lastTs = 0;
      frames.onFrame((video, now) => {
        const ts = Math.max(lastTs + 1, Math.round(now)); lastTs = ts;
        try {
          const result = detect(video, ts);
          latest.current = result ? observe(result, video.videoWidth, video.videoHeight, now / 1000) : null;
        }
        catch { latest.current = null; }
      });

      // Faryal's collect(): wait 0.7 s to let the eyes land, then gather `need` s of valid samples (at least 8).
      const collect = async (point: Point, label: string, need = 1.2): Promise<Features | null> => {
        setTarget(point); setStep(label);
        const start = performance.now();
        const samples: Features[] = [];
        let good = 0, last = start, seen: Observation | null = null;
        while (performance.now() - start < 8000) {
          if (cancelled.current) throw new Error('cancelled');
          await sleep(30);
          const now = performance.now();
          const dt = Math.min(now - last, 100) / 1000; last = now;
          const o = latest.current;
          if (!o || o === seen) continue;
          seen = o;
          if (now - start >= 700 && o.features) { samples.push(o.features); good += dt; }
          if (good >= need && samples.length >= 8) return medianFeatures(samples);
        }
        return null;
      };

      if (!(await collect([0.5, 0.5], 'Look at the dot in the middle'))) throw new Error('eyes');
      const fit: Features[] = [];
      for (let i = 0; i < FIT_TARGETS.length; i++) {
        const f = await collect(FIT_TARGETS[i], `Follow the dot with your eyes: ${i + 1} of ${FIT_TARGETS.length}`);
        if (!f) throw new Error('eyes');
        fit.push(f);
      }
      const checks: Features[] = [];
      for (let i = 0; i < CHECK_TARGETS.length; i++) {
        const f = await collect(CHECK_TARGETS[i], `Nearly done: ${i + 1} of ${CHECK_TARGETS.length}`, 0.8);
        if (!f) throw new Error('eyes');
        checks.push(f);
      }
      const outcome = finishCalibration(fit, checks);
      if (!outcome.ok) throw new Error(outcome.reason);
      saveCalibration(studentId, outcome.saved);
      setHasSaved(true);
      setPhase('done');
    } catch (error) {
      const reason = (error as Error).message;
      if (reason === 'cancelled') return;
      setMessage(reason === 'eyes' ? 'The camera could not see open eyes clearly. Sit facing the screen in good light and try again.'
        : reason === 'inconsistent' ? 'The dots did not line up. Keep your head still and move only your eyes, then try again.'
        : reason === 'validation' ? 'The check was not accurate enough. Avoid glare on glasses and try again.'
        : 'Calibration could not start on this browser. Class works without it.');
      setPhase('failed');
    } finally {
      setTarget(null);
      frames.close(); landmarker?.close();
      if (document.fullscreenElement) await document.exitFullscreen().catch(() => undefined);
    }
  }

  if (variant === 'parent') return <div className="stack">
    {!active && phase === 'ready' && <p className="muted" role="status">Turning the camera on…</p>}
    {phase === 'running' && <p className="muted" role="status">Calibrating…</p>}
    {phase === 'done' && <p className="notice" role="status">Calibrated for 12 hours.</p>}
    {phase === 'failed' && <p className="notice" role="alert">{message}</p>}
    {phase !== 'running' && <div className="row">
      {(phase === 'failed' || (phase === 'ready' && active && autoStarted.current)) && <button type="button" className="btn btn-primary" onClick={() => void run()}>Try again</button>}
      {onClose && <button type="button" className="btn" onClick={onClose}>{phase === 'done' ? 'Done' : 'Close'}</button>}
    </div>}
    <div ref={stage} className={phase === 'running' ? styles.stage : styles.hidden} aria-hidden={phase !== 'running'}>
      <p className={styles.step} role="status">{step}</p>
      {target && <span className={styles.dot} style={{ left: `${target[0] * 100}%`, top: `${target[1] * 100}%` }} />}
      <button type="button" className={`btn ${styles.stop}`} onClick={() => { cancelled.current = true; setPhase('ready'); }}>Stop</button>
    </div>
  </div>;

  return <section className={`card stack ${styles.calibration}`} aria-labelledby="attention-calibration-title">
    <h2 id="attention-calibration-title">Attention calibration</h2>
    <p>Your grown-up chose calibrated attention. Follow a dot with your eyes for about 40 seconds. Keep your head still. Nothing is recorded.</p>
    {hasSaved && phase !== 'running' && <p className="muted">Calibrated for today. You can do it again if you moved your seat.</p>}
    {phase === 'done' && <p className="notice" role="status">Calibration saved for today.</p>}
    {phase === 'failed' && <p className="notice" role="alert">{message}</p>}
    <div className="row">
      <button type="button" className="btn btn-primary" disabled={!active || phase === 'running'} onClick={() => void run()}>
        {hasSaved ? 'Calibrate again' : 'Start calibration'}</button>
      {hasSaved && phase !== 'running' && <button type="button" className="btn" onClick={() => { clearCalibration(studentId); setHasSaved(false); }}>Forget calibration</button>}
    </div>
    {!active && <p className="muted">Turn the camera on above first.</p>}
    <div ref={stage} className={phase === 'running' ? styles.stage : styles.hidden} aria-hidden={phase !== 'running'}>
      <p className={styles.step} role="status">{step}</p>
      {target && <span className={styles.dot} style={{ left: `${target[0] * 100}%`, top: `${target[1] * 100}%` }} />}
      <button type="button" className={`btn ${styles.stop}`} onClick={() => { cancelled.current = true; setPhase('ready'); }}>Stop</button>
    </div>
  </section>;
}
