"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { LiveNarrator, type NarrationSink } from "@/features/voice";
import type { LessonSlot } from "@/features/lesson-interruption";
import { TeacherAvatar } from "@/features/avatar";
import { childMessage } from "@/lib/friendly-error";
import { getPreviewLesson, type PreviewLesson } from "@/lib/voice-preview-api";
import { deliveryAction, getDeliveryLesson, type DeliveryContext } from "@/lib/lesson-delivery-api";
import { LeaveClassDialog } from "./LeaveClassDialog";
import styles from "./lesson-player.module.css";

type Phase = "ready" | "preparing" | "playing" | "paused" | "complete";
const LABELS: Record<string, string> = {
  hook: "Let’s begin", lecture: "Explore the idea", worked_example: "Work it out together",
  transition: "Your turn", question: "Think it through", watch_out: "Look a little closer", recap: "What we learned",
};

function PlayIcon({ paused }: { paused: boolean }) {
  return <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
    {paused ? <><path d="M8 5v14M16 5v14" /></> : <path d="m8 5 11 7-11 7Z" />}
  </svg>;
}

/** Renders the optional question slot as its own element, so the player's refs are only read when a control is used. */
const Slot = ({ render, lesson }: { render: (lesson: LessonSlot) => ReactNode; lesson: LessonSlot }) => render(lesson);
const shown = (delivery: boolean, e: unknown) => (delivery ? childMessage(e) : (e as Error).message);

export function LessonPlayer({ onFinished, onLeave, autoStart = false, delivery, interruption }: { delivery?: DeliveryContext; onFinished?: () => void; onLeave?: () => Promise<void>; autoStart?: boolean; interruption?: (lesson: LessonSlot) => ReactNode } = {}) {
  const timetableId = delivery?.timetableId;
  const slotId = delivery?.slotId;
  const stableDelivery = useMemo(() => timetableId && slotId ? { timetableId, slotId } : undefined, [timetableId, slotId]);
  const [lesson, setLesson] = useState<PreviewLesson | null>(null);
  const [error, setError] = useState("");
  const [index, setIndex] = useState(0);
  const [voice, setVoice] = useState("af_heart");
  const [phase, setPhase] = useState<Phase>("ready");
  const [caption, setCaption] = useState(-1);
  const narrator = useRef<LiveNarrator | null>(null);
  const [analyser, setAnalyser] = useState<AnalyserNode | null>(null);
  const voiceSink = useRef<NarrationSink | null>(null);
  const [teacherReady, setTeacherReady] = useState(false);
  const generation = useRef(0);
  const advanceTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [reload, setReload] = useState(0);
  const [leaving, setLeaving] = useState(false);
  const [leaveBusy, setLeaveBusy] = useState(false);
  const wasPlaying = useRef(false);
  const autoStarted = useRef(false);
  const startButton = useRef<HTMLButtonElement | null>(null);

  function stop() {
    generation.current++;
    if (advanceTimer.current) clearTimeout(advanceTimer.current);
    advanceTimer.current = null;
    narrator.current?.cancel(); narrator.current = null;
    voiceSink.current?.stop();
  }

  useEffect(() => {
    const controller = new AbortController();
    (stableDelivery ? getDeliveryLesson(stableDelivery, controller.signal) : getPreviewLesson(controller.signal)).then(data => { setLesson(data); if ("position" in data) setIndex(data.position as number); }).catch(e => {
      if (!controller.signal.aborted) setError(shown(!!stableDelivery, e));
    });
    return () => controller.abort();
  }, [reload, stableDelivery]);

  useEffect(() => () => {
    generation.current++;
    if (advanceTimer.current) clearTimeout(advanceTimer.current);
    narrator.current?.cancel();
  }, []);

  useEffect(() => {
    if (!lesson || !teacherReady || !autoStart || autoStarted.current) return;
    autoStarted.current = true;
    const timer = setTimeout(() => startButton.current?.click(), 0);
    return () => clearTimeout(timer);
  }, [lesson, teacherReady, autoStart]);

  async function move(partIndex: number, data = lesson, selectedVoice = voice) {
    try {
      if (delivery) await deliveryAction(delivery, "position", partIndex);
      start(partIndex, data, selectedVoice);
    } catch (e) { setError(shown(!!delivery, e)); setPhase("ready"); }
  }

  function holdAdvance() { if (advanceTimer.current) clearTimeout(advanceTimer.current); advanceTimer.current = null; }

  function start(partIndex: number, data = lesson, selectedVoice = voice) {
    if (!data) return;
    stop();
    setIndex(partIndex); setCaption(-1); setPhase("preparing"); setError("");
    const token = generation.current;
    const part = data.segments[partIndex];
    voiceSink.current?.part?.(part.kind);
    const engine = new LiveNarrator(voiceSink.current ?? undefined); narrator.current = engine;
    setAnalyser(engine.analyser);
    void engine.speak(part.id, selectedVoice, {
      onPlaying: () => { if (generation.current === token) setPhase("playing"); },
      onCaption: current => { if (generation.current === token) setCaption(current); },
      onComplete: () => {
        if (generation.current !== token) return;
        setPhase("complete");
        if (partIndex === data.segments.length - 1) onFinished?.();
        if (!part.checkpoint && partIndex + 1 < data.segments.length) {
          advanceTimer.current = setTimeout(() => void move(partIndex + 1, data, selectedVoice), 600);
        }
      },
    }, delivery).catch(e => {
      if (generation.current === token) { setError(shown(!!delivery, e)); setPhase("ready"); }
    });
  }

  async function primary() {
    if (!lesson) return;
    if (phase === "playing") { await narrator.current?.pause(); setPhase("paused"); }
    else if (phase === "paused") { await narrator.current?.resume(); setPhase("playing"); }
    else if (phase === "complete" && index + 1 < lesson.segments.length) void move(index + 1);
    else start(index);
  }

  async function askToLeave() {
    wasPlaying.current = phase === "playing";
    if (wasPlaying.current) { await narrator.current?.pause(); setPhase("paused"); }
    setLeaving(true);
  }
  async function stay() {
    setLeaving(false);
    if (wasPlaying.current) { await narrator.current?.resume(); setPhase("playing"); }
  }
  async function confirmLeave() {
    if (!onLeave) return;
    setLeaveBusy(true); stop();
    try { await onLeave(); }
    catch (e) { setError(shown(true, e)); setPhase("ready"); setLeaveBusy(false); setLeaving(false); }
  }

  const brand = onLeave ? <span className="wordmark">Edaptive</span> : <Link className="wordmark" href="/">Edaptive</Link>;
  const leaveControls = onLeave && <>
    <button className="btn" onClick={() => void askToLeave()}>Leave class</button>
    <LeaveClassDialog open={leaving} busy={leaveBusy} onConfirm={() => void confirmLeave()} onStay={() => void stay()} />
  </>;

  async function navigate(next: number) {
    stop();
    if (delivery) { try { await deliveryAction(delivery, "position", next); } catch (e) { setError(shown(true, e)); return; } } setIndex(next); setCaption(-1); setPhase("ready"); setError("");
  }

  if (!lesson) return <div className="stack">
    <header className="row spread">{brand}{leaveControls}</header>
    <h1>Your lesson</h1>
    {error ? <><p className="error" role="alert">{error}</p><button className="btn" onClick={() => { setError(""); setReload(x => x + 1); }}>Try again</button></> : <p>Getting the lesson ready…</p>}
  </div>;

  const part = lesson.segments[index];
  const last = index === lesson.segments.length - 1;
  const label = phase === "playing" ? "Pause" : phase === "paused" ? "Keep listening" : phase === "preparing" ? "Getting ready…" : phase === "complete" ? (last ? "Listen again" : "Continue") : "Listen";
  const percent = Math.round(((index + (phase === "complete" ? 1 : 0)) / lesson.segments.length) * 100);

  return <div className={`stack ${styles.player}`}>
    <header className="row spread">
      {brand}
      {leaveControls ?? <span className={styles.preview}>{delivery ? "Scheduled lesson" : "Draft lesson preview"}</span>}
    </header>
    <div className={styles.heading}>
      <div className="eyebrow">{lesson.subject === "math" ? "Maths" : lesson.subject} · Grade {lesson.grade}</div>
      <h1>{lesson.title}</h1>
      <p>Listen, explore, and take time to think.</p>
    </div>
    <div className={`row spread ${styles.settings}`}>
      <label className={styles.voiceLabel}>Teacher voice
        <select className="input" value={voice} onChange={e => { stop(); setVoice(e.target.value); setPhase("ready"); setCaption(-1); }}>
          {lesson.voices.map(v => <option key={v.id} value={v.id}>{v.label}</option>)}
        </select>
      </label>
      <div className={styles.progressWrap}>
        <span>Part {index + 1} of {lesson.segments.length}</span>
        <progress value={percent} max="100" aria-label="Lesson progress" />
      </div>
    </div>
    <div className={styles.stage}>
    <TeacherAvatar phase={phase} analyser={analyser} voice={voice} onVoice={sink => { voiceSink.current = sink; }} onReady={setTeacherReady} />
    <section className={`card ${styles.lessonCard}`} aria-label="Current lesson part">
      <div className={styles.partLabel}>{LABELS[part.kind] ?? "Learn together"}</div>
      <div className={styles.lessonText}>
        {part.utterances.map((u, i) => <span key={`${part.id}-${i}`} className={caption === i ? styles.activeSentence : ""}>{u.caption} </span>)}
      </div>
      {part.cues.length > 0 && <aside className={styles.cue} aria-label="Visual cue caption">
        <strong>Picture cue</strong>
        {part.cues.map(cue => <p key={cue}>{cue}</p>)}
      </aside>}
      {part.checkpoint && phase === "complete" && <p className={styles.thinking} role="status">Take a moment to think. Continue when you’re ready.</p>}
      {last && phase === "complete" && <p className={styles.thinking} role="status">You’ve reached the end of this lesson.</p>}
    </section>
    </div>
    <div className={styles.controls}>
      <button className="btn" disabled={index === 0} onClick={() => navigate(index - 1)}>Previous</button>
      <button ref={startButton} className="btn btn-primary" disabled={!teacherReady || phase === "preparing"} onClick={() => void primary()}><PlayIcon paused={phase === "playing"} />{label}</button>
      <button className="btn" disabled={!teacherReady || phase === "preparing"} onClick={() => start(index)}>Replay this part</button>
      <button className="btn" disabled={last || (!!delivery && phase !== "complete")} onClick={() => void navigate(index + 1)}>Next</button>
    </div>
    {interruption && <Slot render={interruption} lesson={{ phase, partId: part.id, partKind: part.kind, lessonTitle: lesson.title, leaving, controls: {
      isPlaying: () => phase === "playing",
      // Hold the lesson for a question: stop the teacher and any automatic move to the next part.
      pause: async () => { holdAdvance(); if (phase === "playing") { await narrator.current?.pause(); holdAdvance(); setPhase(p => p === "playing" ? "paused" : p); } },
      resume: async () => { if (phase === "paused") { await narrator.current?.resume(); setPhase("playing"); } },
      replay: () => start(index),
    } }} />}
    <p className={styles.status} role="status">{phase === "preparing" ? "The teacher is getting ready to speak." : phase === "paused" ? "Paused. Keep listening when you’re ready." : phase === "playing" ? "Listen and follow the highlighted sentence." : "You can listen, replay or move through the lesson."}</p>
    {error && <p className="error" role="alert">{error}</p>}
    <p className={styles.draftNote}>{delivery ? (lesson.preview_only ? "Your place is saved. This lesson is still a draft." : "Your place is saved.") : "Review preview: the lesson content is still a draft. Answers and progress are not recorded here."}</p>
  </div>;
}
