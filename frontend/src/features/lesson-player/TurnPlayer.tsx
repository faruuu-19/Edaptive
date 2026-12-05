"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { LiveNarrator, type NarrationSink } from "@/features/voice";
import type { LessonSlot } from "@/features/lesson-interruption";
import { TeacherAvatar } from "@/features/avatar";
import { childMessage } from "@/lib/friendly-error";
import {
  getTurn, respond, sendReceipt,
  type Answer, type DeliveryContext, type LessonResponse, type PublicTurn, type TurnView,
} from "@/lib/lesson-delivery-api";
import { AnswerPanel } from "./AnswerPanel";
import { LeaveClassDialog } from "./LeaveClassDialog";
import { PlaceholderVisual } from "./PlaceholderVisual";
import { GrownUpCheck } from "./GrownUpCheck";
import styles from "./lesson-player.module.css";

/** What the child is doing now. The lesson runtime decides what comes next; this only presents it. */
export type TurnStatus = "loading" | "idle" | "preparing" | "speaking" | "paused" | "answering" | "sending" | "waiting" | "resting" | "blocked" | "finished";
const TICK_SECONDS = 5;
const GAP_MS = 600;
const SUBJECTS: Record<string, string> = { math: "Maths", science: "Science", english: "English" };
const KIND_LABELS: Record<string, string> = {
  teaching: "Learn together", question: "Your turn", feedback: "Let’s look at that", support: "A little help",
  reveal: "Here is how", recap: "What we learned", closing: "Well done", waiting: "Waiting for a grown-up",
};

type Props = {
  delivery: DeliveryContext;
  studentId?: string;
  autoStart?: boolean;
  onFinished?: () => void;
  onLeave?: () => Promise<void>;
  interruption?: (lesson: LessonSlot) => ReactNode;
};

const Slot = ({ render, lesson }: { render: (lesson: LessonSlot) => ReactNode; lesson: LessonSlot }) => render(lesson);

/** The turn's spoken text with the sentence being said highlighted. */
function Lines({ turn, caption }: { turn: PublicTurn; caption: number }) {
  if (!turn.lines.length) return null;
  return <div className={styles.lessonText}>
    {turn.lines.map((line, i) => <span key={`${turn.turn_id}-${i}`} className={caption === i ? styles.activeSentence : ""}>{line.caption} </span>)}
  </div>;
}

export function TurnPlayer({ delivery: given, studentId, autoStart = false, onFinished, onLeave, interruption }: Props) {
  // The timetable re-renders on every poll with a fresh `delivery` object. Only a different lesson counts as new;
  // otherwise the turn was reloaded every few seconds and the child's typed answer was wiped.
  const { timetableId, slotId } = given;
  const delivery = useMemo(() => ({ timetableId, slotId }), [timetableId, slotId]);
  const [view, setView] = useState<TurnView | null>(null);
  const [status, setStatus] = useState<TurnStatus>("loading");
  const [error, setError] = useState("");
  const [caption, setCaption] = useState(-1);
  const [started, setStarted] = useState(false);
  const [teacherReady, setTeacherReady] = useState(false);
  const [analyser, setAnalyser] = useState<AnalyserNode | null>(null);
  const [leaving, setLeaving] = useState(false);
  const [leaveBusy, setLeaveBusy] = useState(false);
  const [held, setHeld] = useState(false);
  const narrator = useRef<LiveNarrator | null>(null);
  const voiceSink = useRef<NarrationSink | null>(null);
  const generation = useRef(0);
  const presented = useRef<string | null>(null);
  const gapTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const childBusy = useRef(false);
  const statusRef = useRef(status);
  useEffect(() => { statusRef.current = status; }, [status]);
  const finishedOnce = useRef(false);
  const wasSpeaking = useRef(false);

  const turn = view?.turn ?? null;
  const voice = view?.voice ?? "af_heart";

  const stop = useCallback(() => {
    generation.current++;
    if (gapTimer.current) clearTimeout(gapTimer.current);
    gapTimer.current = null;
    narrator.current?.cancel(); narrator.current = null;
    voiceSink.current?.stop();
  }, []);

  /** Show what the runtime returned and settle what the child can do next. */
  const settle = useCallback((next: TurnView) => {
    setView(next);
    if (next.phase === "finished" || next.phase === "blocked") { setStatus(next.phase); return; }
    if (next.phase === "waiting_review") { setStatus("waiting"); return; }
    if (next.phase === "paused") { setStatus("resting"); return; }
    if (next.turn && next.turn.turn_id === presented.current) setStatus(next.turn.control ? "answering" : "idle");
  }, []);

  const fail = useCallback((e: unknown) => { setError(childMessage(e)); setStatus(s => (s === "sending" || s === "preparing" ? "idle" : s)); }, []);

  useEffect(() => {
    const controller = new AbortController();
    getTurn(delivery, controller.signal).then(next => { setStatus(s => (s === "loading" ? "idle" : s)); settle(next); }, e => { if (!controller.signal.aborted) fail(e); });
    return () => controller.abort();
  }, [delivery, settle, fail]);

  useEffect(() => () => stop(), [stop]);

  /** Tell the runtime the turn was fully presented: spoken all the way through, picture shown, steps shown. */
  const finishPresenting = useCallback(async (current: PublicTurn, token: number) => {
    if (generation.current !== token) return;
    try {
      const response = await sendReceipt(delivery, current.turn_id, { audio_finished: true, visual_ready: true, actions_finished: true });
      if (generation.current === token) settle(response);
    } catch (e) { if (generation.current === token) fail(e); }
  }, [delivery, settle, fail]);

  const present = useCallback((current: PublicTurn) => {
    stop();
    presented.current = current.turn_id;
    setCaption(-1); setError("");
    const token = generation.current;
    if (!current.lines.length) { setStatus("sending"); void finishPresenting(current, token); return; }
    setStatus("preparing");
    voiceSink.current?.part?.(current.kind);
    const engine = new LiveNarrator(voiceSink.current ?? undefined);
    narrator.current = engine; setAnalyser(engine.analyser);
    void engine.speak(current.turn_id, voice, {
      onPlaying: () => { if (generation.current === token) setStatus("speaking"); },
      onCaption: index => { if (generation.current === token) setCaption(index); },
      onComplete: () => { if (generation.current === token) { setStatus("sending"); void finishPresenting(current, token); } },
    }, delivery).catch(e => { if (generation.current === token) fail(e); });
  }, [delivery, voice, stop, finishPresenting, fail]);

  // Each new turn from the runtime is presented once, after a short breath, unless a question holds the lesson.
  useEffect(() => {
    if (!started || held || !turn || view?.phase !== "active" || turn.turn_id === presented.current) return;
    gapTimer.current = setTimeout(() => present(turn), presented.current ? GAP_MS : 0);
    return () => { if (gapTimer.current) clearTimeout(gapTimer.current); };
  }, [started, held, turn, view?.phase, present]);

  useEffect(() => {
    if (!teacherReady || !autoStart || started || !turn) return;
    const timer = setTimeout(() => setStarted(true), 0);
    return () => clearTimeout(timer);
  }, [teacherReady, autoStart, started, turn]);

  // While a question waits, the runtime is told how long it has been; it decides when to offer help.
  useEffect(() => {
    if (status !== "answering" || !turn) return;
    const id = turn.turn_id;
    const token = generation.current;
    const timer = setInterval(() => {
      if (statusRef.current !== "answering") return;
      respond(delivery, id, { type: "tick", seconds: TICK_SECONDS, child_busy: childBusy.current })
        .then(next => { if (statusRef.current === "answering" && generation.current === token) settle(next); }, () => undefined);
    }, TICK_SECONDS * 1000);
    return () => clearInterval(timer);
  }, [status, turn, delivery, settle]);

  // A grown-up's review happens on the parent screen; check now and then whether the lesson can go on.
  useEffect(() => {
    if (status !== "waiting") return;
    const timer = setInterval(() => { getTurn(delivery).then(next => { if (next.phase !== "waiting_review") settle(next); }, () => undefined); }, 3000);
    return () => clearInterval(timer);
  }, [status, delivery, settle]);

  useEffect(() => {
    if (status === "finished" && !finishedOnce.current) { finishedOnce.current = true; stop(); onFinished?.(); }
  }, [status, stop, onFinished]);

  async function act(response: LessonResponse) {
    if (!turn && response.type !== "resume") return;
    const replay = response.type === "repeat";
    stop();
    setStatus("sending"); setError("");
    try {
      const next = await respond(delivery, turn?.turn_id ?? "paused", response);
      if (replay && next.turn && next.turn.turn_id === presented.current && next.phase === "active") { setView(next); present(next.turn); return; }
      if (response.type === "resume") presented.current = null;
      settle(next);
    } catch (e) { fail(e); }
  }

  const answer = (method: string, payload: Answer) => void act({ type: "submit", capture_method: method, payload, submitted: true });

  async function pauseOrResume() {
    if (status === "speaking") { await narrator.current?.pause(); setStatus("paused"); }
    else if (status === "paused") { await narrator.current?.resume(); setStatus("speaking"); }
  }

  async function askToLeave() {
    wasSpeaking.current = status === "speaking";
    if (wasSpeaking.current) { await narrator.current?.pause(); setStatus("paused"); }
    setLeaving(true);
  }
  async function stay() {
    setLeaving(false);
    if (wasSpeaking.current) { await narrator.current?.resume(); setStatus("speaking"); }
  }
  async function confirmLeave() {
    if (!onLeave) return;
    setLeaveBusy(true); stop();
    try { await onLeave(); }
    catch (e) { fail(e); setLeaveBusy(false); setLeaving(false); }
  }

  const leaveControls = onLeave && <>
    <button className="btn" onClick={() => void askToLeave()}>Leave class</button>
    <LeaveClassDialog open={leaving} busy={leaveBusy} onConfirm={() => void confirmLeave()} onStay={() => void stay()} />
  </>;
  const subject = SUBJECTS[view?.subject ?? ""] ?? "Lesson";

  if (!view) return <div className="stack">
    <header className="row spread"><span className="wordmark">Edaptive</span>{leaveControls}</header>
    <h1>Your lesson</h1>
    {error ? <p className="error" role="alert">{error}</p> : <p>Getting the lesson ready…</p>}
  </div>;

  const busy = status === "sending" || status === "preparing";
  const teaching = turn?.teaching && !turn.revision;
  const progressLabel = turn?.revision ? "Remembering last time" : turn?.control ? "Your turn" : teaching || view.progress.heard < view.progress.total
    ? `Learning ${Math.min(view.progress.heard + (teaching ? 1 : 0), view.progress.total)} of ${view.progress.total}` : "Questions";
  const avatarPhase = status === "speaking" ? "playing" : status === "paused" ? "paused" : status === "preparing" ? "preparing" : status === "finished" ? "complete" : "ready";
  const canHelp = !!turn?.control && (status === "answering" || status === "idle");

  return <div className={`stack ${styles.player}`}>
    <header className="row spread">
      <span className="wordmark">Edaptive</span>
      {leaveControls ?? <span className={styles.preview}>Scheduled lesson</span>}
    </header>
    <div className={styles.heading}>
      <div className="eyebrow">{subject} · <span className={styles.previewBadge}>Preview</span></div>
      <h1>{view.title}</h1>
      <p>Listen, think, and answer in your own time.</p>
    </div>
    <div className={`row spread ${styles.settings}`}>
      <div className={styles.progressWrap}>
        <span>{progressLabel}</span>
        <progress value={view.progress.total ? Math.min(view.progress.heard, view.progress.total) : 0} max={view.progress.total || 1} aria-label="Lesson progress" />
      </div>
    </div>
    <div className={styles.stage}>
      <TeacherAvatar phase={avatarPhase} analyser={analyser} voice={voice} onVoice={sink => { voiceSink.current = sink; }} onReady={setTeacherReady} />
      <section className={`card ${styles.lessonCard}`} aria-label="Current lesson step">
        {status === "finished" ? <>
          <div className={styles.partLabel}>Practice finished</div>
          <p className={styles.lessonText}>{view.completion === "practice_again" ? "We’ll practise some of this again next time." : "You have finished this lesson."}</p>
        </> : status === "blocked" ? <>
          <div className={styles.partLabel}>We need something first</div>
          <p className={styles.lessonText}>This part needs something we don’t have ready yet. Ask a grown-up for help.</p>
        </> : status === "waiting" ? <>
          <div className={styles.partLabel}>Waiting for a grown-up</div>
          <p className={styles.lessonText}>Ask a grown-up to check your answer. They can do it right here. We will carry on after that.</p>
        </> : status === "resting" ? <>
          <div className={styles.partLabel}>Taking a break</div>
          <p className={styles.lessonText}>Rest for a moment. Press Keep going when you are ready.</p>
        </> : turn ? <>
          <div className={styles.partLabel}>{turn.revision ? "Remember last time" : KIND_LABELS[turn.kind] ?? "Learn together"}</div>
          <Lines turn={turn} caption={caption} />
          <PlaceholderVisual turn={turn} delivery={delivery} activeStep={caption} />
        </> : <p>Getting the next part ready…</p>}
      </section>
    </div>
    {turn?.control && status === "answering" && typeof view.result?.clarify === "string" &&
      <p className="notice" role="status">{view.result.clarify}</p>}
    {status === "waiting" && <GrownUpCheck delivery={delivery} onDone={settle} />}
    {turn?.control && status === "answering" && <AnswerPanel key={turn.turn_id} control={turn.control} studentId={studentId} busy={busy}
      onAnswer={answer} onBusy={value => { childBusy.current = value; }} />}
    <div className={styles.controls}>
      {!started && status !== "finished" && status !== "waiting" && status !== "blocked" && <button className="btn btn-primary" disabled={!teacherReady || !turn} onClick={() => setStarted(true)}>Start listening</button>}
      {started && (status === "speaking" || status === "paused") && <button className="btn btn-primary" onClick={() => void pauseOrResume()}>{status === "speaking" ? "Pause" : "Keep listening"}</button>}
      {status === "resting" && <button className="btn btn-primary" onClick={() => void act({ type: "resume" })}>Keep going</button>}
      {status === "blocked" && <button className="btn btn-primary" onClick={() => void act({ type: "resume" })}>Try again</button>}
      {started && status === "idle" && turn && <button className="btn btn-primary" onClick={() => present(turn)}>{turn.control ? "Listen again" : "Continue"}</button>}
      {started && turn && (status === "answering" || status === "idle") && <button className="btn" onClick={() => void act({ type: "repeat" })}>Say it again</button>}
      {canHelp && <>
        <button className="btn" onClick={() => void act({ type: "help" })}>Help</button>
        {turn!.control!.methods.length > 1 && <button className="btn" onClick={() => void act({ type: "another_way" })}>Another way</button>}
        <button className="btn" onClick={() => void act({ type: "show_me" })}>Show me</button>
        <button className="btn" onClick={() => void act({ type: "skip" })}>Skip for now</button>
      </>}
      {started && turn && status !== "finished" && status !== "resting" && status !== "waiting" && <button className="btn" disabled={busy} onClick={() => void act({ type: "pause" })}>Break</button>}
    </div>
    {interruption && turn && <Slot render={interruption} lesson={{
      phase: avatarPhase, partId: turn.turn_id, partKind: turn.kind, lessonTitle: view.title, leaving,
      controls: {
        isPlaying: () => statusRef.current === "speaking",
        // Hold the lesson for a question: the teacher stops and no new turn starts until it is closed.
        pause: async () => { setHeld(true); if (statusRef.current === "speaking") { await narrator.current?.pause(); setStatus("paused"); } },
        resume: async () => { setHeld(false); if (statusRef.current === "paused") { await narrator.current?.resume(); setStatus("speaking"); } },
        replay: () => { setHeld(false); present(turn); },
      },
    }} />}
    <p className={styles.status} role="status">{
      status === "preparing" ? "The teacher is getting ready to speak."
        : status === "speaking" ? "Listen and follow the highlighted sentence."
          : status === "answering" ? "Take your time. There is no rush."
            : status === "paused" ? "Paused. Keep listening when you are ready." : ""}</p>
    {error && <p className="error" role="alert">{error}</p>}
    <p className={styles.draftNote}>Your place is saved. This lesson is a preview: its pictures are still being made and its content is a draft.</p>
  </div>;
}
