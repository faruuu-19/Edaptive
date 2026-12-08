"use client";

/* Native images preserve the supplied GIF animations; all media is bundled for offline use. */
/* eslint-disable @next/next/no-img-element */
import { useEffect, useRef, useState, type CSSProperties } from 'react';
import type { Offer } from './break-flow';
import { ACTIVITY_SCENES, nextCount, stepTool, type StepTool } from './activity-scenes';
import styles from './activity-experience.module.css';

export function ActivityScene({ activity }: { activity: Offer }) {
  const [paused, setPaused] = useState(false);
  const scene = ACTIVITY_SCENES[activity.id];
  if (!scene) return null;
  const base = `/break-activities/${scene.folder}/assets/`;
  return <><div className={`${styles.scene} ${scene.window ? styles.windowScene : ''} ${paused ? styles.paused : ''}`} role="img" aria-label={`${activity.title} activity scene`}>
    <img className={styles.background} src={base + scene.background} alt="" />
    {scene.characters.map(c => <span key={c.file}>
      <img className={`${styles.character} ${styles.animated}`} src={base + c.file} alt="" style={{ left: `${c.left}%`, bottom: `${c.bottom}%`, width: `${c.width}%` }} />
      <img className={`${styles.character} ${styles.still}`} src={base + c.file.replace('.gif', '-still.png')} alt="" style={{ left: `${c.left}%`, bottom: `${c.bottom}%`, width: `${c.width}%` }} />
    </span>)}
  </div><button className={`btn btn-quiet ${styles.motionButton}`} aria-pressed={paused} onClick={() => setPaused(value => !value)}>{paused ? 'Play animation' : 'Pause animation'}</button></>;
}

function Stars() {
  return <span className={styles.stars} aria-hidden="true">{[0, 1, 2].map(n => <svg key={n} viewBox="0 0 24 24"><path d="m12 2 3 6 7 1-5 5 1 7-6-3-6 3 1-7-5-5 7-1Z" /></svg>)}</span>;
}

export function ActivityExperience({ activity, doing, onComplete }: { activity: Offer; doing: boolean; onComplete: () => void }) {
  const [toolDone, setToolDone] = useState(false);
  const tool = activity.instructions.map((_, i) => stepTool(activity.id, i)).find(Boolean) ?? null;
  return <div className={styles.experience}>
    <div className={styles.instructions}>
      <p className="eyebrow">{doing ? 'Time for your activity' : 'A little break, a little magic'}</p>
      <h2 className={styles.title}>{activity.title}<Stars /></h2>
      <p className={styles.intro}>{activity.intro}</p>
      <ol className={styles.overview}>{activity.instructions.map((line, i) => <li key={line}><span>{i + 1}</span>{line}</li>)}</ol>
      {tool && <StepInteraction key={`${activity.id}:${doing}`} tool={tool} onDone={setToolDone} preview={!doing} />}
      {activity.id === 'dancing' && <div className={styles.music}>
        <label htmlFor="dance-music">A little music for your dance</label>
        <audio id="dance-music" aria-label="Optional dance music" controls loop preload="none" src="/break-activities/dancing/dance-music.wav" onPlay={event => { event.currentTarget.volume = 0.3; }} />
        <p>Press play when you are ready. You can pause the music anytime.</p>
      </div>}
      {doing && <>
        <button className={`btn btn-primary ${styles.next}`} disabled={!!tool && !toolDone} onClick={onComplete}>I finished!<span aria-hidden="true"> →</span></button>
        {tool && !toolDone && <p className={styles.hint}>You can stop early whenever you need to.</p>}
      </>}
    </div>
    <div className={styles.art}><ActivityScene activity={activity} /><span className={styles.sceneCaption}>{activity.space === 'outdoor' ? 'An outdoor adventure' : 'Your little moment'}<Stars /></span></div>
  </div>;
}

function StepInteraction({ tool, onDone, preview = false }: { tool: StepTool; onDone: (done: boolean) => void; preview?: boolean }) {
  const [count, setCount] = useState(0);
  const [remaining, setRemaining] = useState(tool.target);
  const [running, setRunning] = useState(false);
  const deadline = useRef(0);
  const done = tool.kind === 'count' ? count === tool.target : remaining === 0;
  useEffect(() => {
    onDone(done);
  }, [done, onDone]);
  useEffect(() => {
    if (!running) return;
    const tick = () => {
      const left = Math.max(0, Math.ceil((deadline.current - Date.now()) / 1000));
      setRemaining(left);
      if (!left) setRunning(false);
    };
    tick();
    const interval = setInterval(tick, 200);
    return () => clearInterval(interval);
  }, [running]);
  return <div className={styles.tool}>
    <p className={styles.toolLabel}>{tool.label}</p>
    {tool.kind === 'count' ? <>
      <p className={styles.progress} role="status">{count} of {tool.target}{done ? ' · Well done!' : ''}</p>
      <div className={styles.numbers} aria-label="Tap each number in order">{Array.from({ length: tool.target }, (_, i) => i + 1).map(n => <button key={n} className={n <= count ? styles.counted : ''} aria-label={`${n}${n <= count ? ', completed' : ''}`} aria-pressed={n <= count} disabled={preview || n !== count + 1} onClick={() => setCount(value => nextCount(value, n, tool.target))}>{n}</button>)}</div>
    </> : <>
      <div className={styles.timer} role="timer" aria-label={`${remaining} seconds remaining`} style={{ '--timer-progress': `${(tool.target - remaining) / tool.target * 100}%` } as CSSProperties}><strong>{remaining}</strong><span>seconds</span></div>
      <div className={styles.timerActions}><button className="btn" disabled={preview || done} onClick={() => {
        if (running) { setRemaining(Math.max(0, Math.ceil((deadline.current - Date.now()) / 1000))); setRunning(false); }
        else { deadline.current = Date.now() + remaining * 1000; setRunning(true); }
      }}>{done ? 'Finished' : running ? 'Pause' : remaining === tool.target ? 'Start counting' : 'Continue'}</button>
      <button className="btn btn-quiet" disabled={remaining === tool.target && !running} onClick={() => { setRunning(false); setRemaining(tool.target); }}>Start again</button></div>
    </>}
    <p className={styles.completion} role="status">{preview ? 'Choose the start button below to begin counting.' : done ? 'Well done! You can continue now.' : ''}</p>
  </div>;
}
