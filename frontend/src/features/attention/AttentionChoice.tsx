"use client";

import type { AttentionMode } from './useAttention';
import styles from './attention.module.css';

type Props = { childName: string; mode: AttentionMode; cameraAllowed: boolean; saving: boolean; onChoose(mode: AttentionMode): void };

const CHOICES: { mode: AttentionMode; label: string; detail: string }[] = [
  { mode: 'off', label: 'Off', detail: 'The camera only shows the child’s picture.' },
  { mode: 'simple', label: 'On, without calibration', detail: 'Works at once. Uses which way the head and eyes face. Rough, but needs nothing from the child.' },
  { mode: 'calibrated', label: 'On, with calibration', detail: 'More precise. The child follows a dot for about 40 seconds on the device check page before class, once a day.' },
];

/** The parent's attention choice, shown under the camera and microphone permission. */
export function AttentionChoice({ childName, mode, cameraAllowed, saving, onChoose }: Props) {
  const shown = cameraAllowed ? mode : 'off';
  return <div className={styles.choice}>
    <div className="row spread"><h3>Attention monitoring</h3><span className={styles.choiceStatus}>{CHOICES.find(c => c.mode === shown)!.label}</span></div>
    <p>While class runs, the camera picture can be checked on this computer to see whether {childName} is looking at the lesson. A green edge around {childName}’s camera picture means attentive, red means looking away. Only numbers are saved for your dashboard: never pictures or video.</p>
    {!cameraAllowed && <p className="muted">Allow the camera first to choose attention monitoring.</p>}
    <fieldset className={styles.options} disabled={!cameraAllowed || saving}>
      <legend className={styles.legend}>How should attention be measured?</legend>
      {CHOICES.map(choice => <label key={choice.mode} className={styles.option}>
        <input type="radio" name="attention-mode" value={choice.mode} checked={shown === choice.mode} onChange={() => onChoose(choice.mode)} />
        <span><strong>{choice.label}</strong><br /><span className="muted">{choice.detail}</span></span>
      </label>)}
    </fieldset>
  </div>;
}
