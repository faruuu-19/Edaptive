"use client";

import { useEffect, useState } from 'react';
import { SelfView, type DeviceInputState } from '@/features/device-input';
import { getAttentionSetting, type AttentionSetting } from '@/lib/attention-api';
import { AttentionCalibration } from './AttentionCalibration';
import { useAttention } from './useAttention';
import styles from './attention.module.css';

type Camera = DeviceInputState & { retry(): void };

/**
 * On the "before class" device check: if the parent chose attention monitoring, the child can see the
 * edge turn green and red, and (only if the parent chose calibration) calibrate. Nothing is logged here.
 */
export function AttentionCheck({ studentId, camera }: { studentId: string; camera: Camera }) {
  const [setting, setSetting] = useState<AttentionSetting | null>(null);
  useEffect(() => {
    let live = true;
    getAttentionSetting(studentId).then(s => { if (live) setSetting(s); }, () => { if (live) setSetting(null); });
    return () => { live = false; };
  }, [studentId, camera.status]);
  const attention = useAttention(camera, studentId, null);

  if (!setting?.enabled) return null;
  return <>
    <section className="card stack" aria-labelledby="attention-check-title">
      <h2 id="attention-check-title">Attention check</h2>
      <p>Look at the screen: the edge of your picture turns green. Look away for a few seconds: it turns red.</p>
      {camera.status !== 'active' && <p className="muted">Turn the camera on above to try it.</p>}
      <div className={styles.preview}><SelfView state={camera} onRetry={camera.retry} attention={attention.level} /></div>
      {attention.unavailable && <p className="notice" role="alert">Attention could not start on this browser. Class still works.</p>}
      {attention.calibrationMissing && <p className="muted">Not calibrated yet, so the simple check is running.</p>}
    </section>
    {setting.calibration && <AttentionCalibration camera={camera} studentId={studentId} />}
  </>;
}
