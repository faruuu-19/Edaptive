"use client";

import { useState } from 'react';
import { CalibrateNow } from './CalibrateNow';
import type { AttentionMode } from './useAttention';
import styles from './attention.module.css';

type Props = { childName: string; studentId: string; mode: AttentionMode; cameraAllowed: boolean; saving: boolean; onChoose(mode: AttentionMode): void };

const CHOICES: { mode: AttentionMode; label: string; detail: string }[] = [
  { mode: 'off', label: 'Off', detail: '' },
  { mode: 'simple', label: 'On, without calibration', detail: 'quick, less precise' },
  { mode: 'calibrated', label: 'On, with calibration', detail: '40-second setup, more precise' },
];

/** The parent's attention choice, shown under the camera and microphone permission. */
export function AttentionChoice({ studentId, mode, cameraAllowed, saving, onChoose }: Props) {
  const shown = cameraAllowed ? mode : 'off';
  const [calibrating, setCalibrating] = useState(false);
  return <div className={styles.choice}>
    <div className="row spread"><h3>Attention</h3><span className={styles.choiceStatus}>{CHOICES.find(c => c.mode === shown)!.label}</span></div>
    <p className="muted">Green edge = looking. No video saved.</p>
    {!cameraAllowed && <p className="muted">Allow the camera first.</p>}
    <fieldset className={styles.options} disabled={!cameraAllowed || saving}>
      <legend className={styles.srOnly}>Attention mode</legend>
      {CHOICES.map(choice => <label key={choice.mode} className={styles.option}>
        <input type="radio" name="attention-mode" value={choice.mode} checked={shown === choice.mode} onChange={() => { onChoose(choice.mode); setCalibrating(choice.mode === 'calibrated'); }} />
        <span><strong>{choice.label}</strong>{choice.detail && <span className="muted"> · {choice.detail}</span>}</span>
      </label>)}
    </fieldset>
    {calibrating && <CalibrateNow studentId={studentId} onClose={() => setCalibrating(false)} />}
    {!calibrating && shown === 'calibrated' && <button type="button" className="btn" onClick={() => setCalibrating(true)}>Calibrate now</button>}
  </div>;
}
