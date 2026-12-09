"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { LiveNarrator, type NarrationSink } from "@/features/voice";
import type { LessonSlot } from "@/features/lesson-interruption";
import { TeacherAvatar } from "@/features/avatar";
import { IconButton } from "@/features/theme";
import { childMessage } from "@/lib/friendly-error";
import {
  getTurn, respond, sendReceipt,
  type Answer, type DeliveryContext, type LessonResponse, type PublicTurn, type TurnView,
} from "@/lib/lesson-delivery-api";
import { AnswerPanel } from "./AnswerPanel";
import { spokenAnswer } from "./answers";
import { LeaveClassDialog } from "./LeaveClassDialog";
import { PlaceholderVisual } from "./PlaceholderVisual";
import { revealMode, revealPlan } from "./word-reveal";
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
  /** The child's camera tile, shown at the top of the left column like a video-call self view. */
  selfView?: ReactNode;
};

const Slot = ({ render, lesson }: { render: (lesson: LessonSlot) => ReactNode; lesson: LessonSlot }) => render(lesson);

/**
 * The turn's spoken text, appearing word by word as the teacher speaks. Earlier words stay on screen and the
 * sentence being said is highlighted. Once the turn has been spoken (or there is no voice), everything shows.
 */
/** The answer box, brought into view by itself: a seven-year-old should never have to scroll to find it. */
function AnswerArea({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const still = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    ref.current?.scrollIntoView({ block: "nearest", behavior: still ? "auto" : "smooth" });
  }, []);
  return <div ref={ref} className={styles.answerArea}>{children}</div>;
}

function LessonStep({ compact, children }: { compact: boolean; children: ReactNode }) {
  const pane = useRef<HTMLElement>(null);
  const body = useRef<HTMLDivElement>(null);
  const [pages, setPages] = useState({ previous: false, next: false });
  const measure = useCallback(() => {
    const box = pane.current;
    if (!box) return;
    const next = { previous: box.scrollTop > 1, next: box.scrollTop + box.clientHeight < box.scrollHeight - 1 };
    setPages(old => old.previous === next.previous && old.next === next.next ? old : next);
  }, []);
  useEffect(() => {
    if (!pane.current || !body.current) return;
    const observer = new ResizeObserver(measure);
    observer.observe(pane.current);
    observer.observe(body.current);
    measure();
    return () => observer.disconnect();
  }, [measure]);
  function move(direction: number) {
    const box = pane.current;
    if (box) box.scrollBy({ top: direction * (box.clientHeight - 36) });
  }
  return <>
    <section ref={pane} onScroll={measure} tabIndex={0} className={`card ${styles.lessonCard} ${compact ? styles.answering : ""}`} aria-label="Current lesson step">
      <div ref={body}>{children}</div>
    </section>
    {(pages.previous || pages.next) && <div className="row" role="group" aria-label="Lesson text pages">
      <button type="button" className="btn" disabled={!pages.previous} onClick={() => move(-1)}>Earlier text</button>
      <button type="button" className="btn" disabled={!pages.next} onClick={() => move(1)}>More text</button>
    </div>}
  </>;
}

function Lines({ turn, caption, status, presented }: { turn: PublicTurn; caption: number; status: TurnStatus; presented: boolean }) {
  const speaking = status === "speaking";
  const mode = revealMode(status, presented);
  const [clock, setClock] = useState({ caption: -1, elapsed: 0 });
  const activeText = useRef<HTMLSpanElement>(null);
  const elapsed = clock.caption === caption ? clock.elapsed : 0;
  useEffect(() => {
    if (!speaking || caption < 0) return;
    let last = performance.now();
    const id = setInterval(() => {
      const now = performance.now();
      const step = (now - last) / 1000; last = now;
      setClock(prev => ({ caption, elapsed: (prev.caption === caption ? prev.elapsed : 0) + step }));
    }, 80);
    return () => clearInterval(id);
  }, [speaking, caption]);
  const captions = turn.lines.map(line => line.caption);
  const plan = mode === "hidden" ? { full: 0, partialWords: 0 } : revealPlan(captions, caption, elapsed, mode === "full");
  useEffect(() => {
    const active = activeText.current;
    const panel = active?.closest('section');
    if (!speaking || !active || !panel) return;
    const overflow = active.getBoundingClientRect().bottom - panel.getBoundingClientRect().bottom;
    if (overflow > -12) panel.scrollTop += overflow + 24;
  }, [speaking, plan.full, plan.partialWords]);
  if (!turn.lines.length) return null;
  return <div className={styles.lessonText} aria-live="off">
    <span className={styles.srOnly}>{captions.join(" ")}</span>
    <span aria-hidden="true">
      {captions.map((text, i) => {
        if (i < plan.full) return <span key={`${turn.turn_id}-${i}`}>{text} </span>;
        if (i > plan.full || plan.partialWords === 0) return null;
        const words = text.split(/\s+/).filter(Boolean).slice(0, plan.partialWords).join(" ");
        return <span ref={activeText} key={`${turn.turn_id}-${i}`} className={styles.activeSentence}>{words}</span>;
      })}
    </span>
  </div>;
}

export function TurnPlayer({ delivery: given, studentId, autoStart = false, onFinished, onLeave, interruption, selfView }: Props) {
  // The timetable re-renders on every poll with a fresh `delivery` object. Only a different lesson counts as new;
  // otherwise the turn was reloaded every few seconds and the child's typed answer was wiped.
  const { timetableId, slotId } = given;
  const delivery = useMemo(() => ({ timetableId, slotId }), [timetableId, slotId]);
  const [view, setView] = useState<TurnView | null>(null);
  const [status, setStatus] = useState<TurnStatus>("loading");
  const [error, setError] = useState("");
  const [caption, setCaption] = useState(-1);
  const [presentedId, setPresentedId] = useState<string | null>(null);
  const [started, setStarted] = useState(false);
  const [teacherReady, setTeacherReady] = useState(false);
  const [analyser, setAnalyser] = useState<AnalyserNode | null>(null);
  const [leaving, setLeaving] = useState(false);
  const [leaveBusy, setLeaveBusy] = useState(false);
  const [held, setHeld] = useState(false);
  const heldRef = useRef(false);
  const pendingCompletion = useRef<{ turn: PublicTurn; token: number } | null>(null);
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
    pendingCompletion.current = null;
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

  const fail = useCallback((e: unknown, retryStatus: TurnStatus = "idle") => {
    setError(childMessage(e));
    setStatus(s => (s === "sending" || s === "preparing" ? retryStatus : s));
  }, []);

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
    if (heldRef.current) return;
    stop();
    presented.current = current.turn_id; setPresentedId(current.turn_id);
    setCaption(-1); setError("");
    const token = generation.current;
    if (!current.lines.length) { setStatus("sending"); void finishPresenting(current, token); return; }
    setStatus("preparing");
    voiceSink.current?.part?.(current.kind);
    const engine = new LiveNarrator(voiceSink.current ?? undefined);
    narrator.current = engine; setAnalyser(engine.analyser);
    void engine.speak(current.turn_id, voice, {
      onPlaying: () => { if (generation.current === token) setStatus(heldRef.current ? "paused" : "speaking"); },
      onCaption: index => { if (generation.current === token) setCaption(index); },
      onComplete: () => {
        if (generation.current !== token) return;
        if (heldRef.current) { pendingCompletion.current = { turn: current, token }; return; }
        setStatus("sending"); void finishPresenting(current, token);
      },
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
    if (status !== "answering" || !turn || held) return;
    const id = turn.turn_id;
    const token = generation.current;
    const timer = setInterval(() => {
      if (statusRef.current !== "answering" || heldRef.current) return;
      respond(delivery, id, { type: "tick", seconds: TICK_SECONDS, child_busy: childBusy.current })
        .then(next => { if (statusRef.current === "answering" && generation.current === token && !heldRef.current) settle(next); }, () => undefined);
    }, TICK_SECONDS * 1000);
    return () => clearInterval(timer);
  }, [status, turn, delivery, settle, held]);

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
    if (heldRef.current) return;
    if (!turn && response.type !== "resume") return;
    const replay = response.type === "repeat";
    stop();
    setStatus("sending"); setError("");
    try {
      const next = await respond(delivery, turn?.turn_id ?? "paused", response);
      if (replay && next.turn && next.turn.turn_id === presented.current && next.phase === "active") { setView(next); present(next.turn); return; }
      if (response.type === "resume") presented.current = null;
      settle(next);
    } catch (e) { fail(e, status === "answering" ? "answering" : "idle"); }
  }

  const answer = (method: string, payload: Answer) => void act({ type: "submit", capture_method: method, payload, submitted: true });

  async function pauseOrResume() {
    if (heldRef.current) return;
    if (status === "speaking") { await narrator.current?.pause(); setStatus("paused"); }
    else if (status === "paused") { await narrator.current?.resume(); setStatus("speaking"); }
  }

  async function releaseHold(resume: boolean) {
    heldRef.current = false;
    setHeld(false);
    const finished = pendingCompletion.current;
    pendingCompletion.current = null;
    if (finished) {
      setStatus("sending");
      await finishPresenting(finished.turn, finished.token);
    } else if (resume && statusRef.current === "paused") {
      await narrator.current?.resume(); setStatus("speaking");
    }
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
    <IconButton icon="leave" label="Leave class" bare onClick={() => void askToLeave()} />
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

  // One main action at a time, chosen by what the lesson is doing now.
  type Main = "start" | "pause" | "listen" | "resume" | "retry" | "replay" | "next";
  const main: Main | null = !started && status !== "finished" && status !== "waiting" && status !== "blocked" ? "start"
    : started && status === "speaking" ? "pause"
      : started && status === "paused" ? "listen"
        : status === "resting" ? "resume"
          : status === "blocked" ? "retry"
            : started && status === "idle" && turn ? (turn.control ? "replay" : "next")
              : null;
  const MAIN = {
    start: { icon: "play", label: "Start" }, pause: { icon: "pause", label: "Pause" }, listen: { icon: "play", label: "Keep listening" },
    resume: { icon: "play", label: "Keep going" }, retry: { icon: "retry", label: "Try again" },
    replay: { icon: "again", label: "Listen again" }, next: { icon: "next", label: "Next" },
  } as const;
  function runMain(kind: Main) {
    if (kind === "start") setStarted(true);
    else if (kind === "pause" || kind === "listen") void pauseOrResume();
    else if (kind === "resume" || kind === "retry") void act({ type: "resume" });
    else if (turn) present(turn);
  }

  return <div className={styles.player}>
    <header className={styles.topBar}>
      <span className="wordmark">Edaptive</span>
      <div className={styles.topLesson}>
        <div className={styles.topRow}>
          <span className={styles.topTitle}><span className={styles.topSubject}>{subject}</span> {view.title}</span>
          <span className={styles.topTag} title="This lesson is a draft preview: its pictures are still being made.">Preview</span>
          <span className={styles.topStep}>{progressLabel}</span>
        </div>
        <progress className={styles.topBarFill} value={view.progress.total ? Math.min(view.progress.heard, view.progress.total) : 0} max={view.progress.total || 1} aria-label="Lesson progress" />
      </div>
      <div className={styles.topEnd}>{leaveControls ?? <span className={styles.preview}>Scheduled lesson</span>}</div>
    </header>
    <div className={`${styles.stage} ${selfView ? styles.withSelf : ""}`}>
      <div className={styles.side}>
        {selfView && <div className={styles.self}>{selfView}</div>}
        <div className={styles.teacher}>
          <TeacherAvatar framing="tile" phase={avatarPhase} analyser={analyser} voice={voice} onVoice={sink => { voiceSink.current = sink; }} onReady={setTeacherReady} />
        </div>
      </div>
      <div className={styles.main}>
        <LessonStep key={turn?.turn_id} compact={!!turn?.control && status === "answering"}>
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
            <Lines turn={turn} caption={caption} status={status} presented={turn.turn_id === presentedId} />
            <PlaceholderVisual turn={turn} delivery={delivery} activeStep={caption} />
          </> : <p>Getting the next part ready…</p>}
        </LessonStep>
        {turn?.control && status === "answering" && typeof view.result?.clarify === "string" &&
          <p className="notice" role="status">{view.result.clarify}</p>}
        {status === "waiting" && <GrownUpCheck delivery={delivery} onDone={settle} />}
        {turn?.control && status === "answering" && !held && <AnswerArea key={turn.turn_id}><AnswerPanel control={turn.control} studentId={studentId} busy={busy}
          onAnswer={answer} onBusy={value => { childBusy.current = value; }} /></AnswerArea>}
        {error && <p className="error" role="alert">{error}</p>}
      </div>
    </div>
    <nav className={styles.dock} aria-label="Lesson controls">
    {interruption && turn && <Slot render={interruption} lesson={{
      phase: avatarPhase, partId: turn.turn_id, partKind: turn.kind, lessonTitle: view.title, leaving,
      spokenAnswer: turn.control && status === "answering" ? said => {
        const control = turn.control!;
        const methods = [control.capture_method, ...control.methods.filter(method => method !== control.capture_method)];
        const found = spokenAnswer(methods, said, control.options);
        return found ? () => answer(found.method, found.payload) : undefined;
      } : undefined,
      controls: {
        isPlaying: () => statusRef.current === "speaking" || statusRef.current === "preparing",
        // Hold the lesson for a question: the teacher stops and no new turn starts until it is closed.
        pause: async () => {
          heldRef.current = true; setHeld(true);
          if (gapTimer.current) clearTimeout(gapTimer.current);
          if (["speaking", "preparing"].includes(statusRef.current)) { await narrator.current?.pause(); setStatus("paused"); }
        },
        resume: () => releaseHold(true),
        replay: () => { heldRef.current = false; setHeld(false); present(turn); },
        release: () => { void releaseHold(false); },
      },
    }} />}
      {main && <IconButton icon={MAIN[main].icon} label={MAIN[main].label} primary disabled={main === "start" && (!teacherReady || !turn)} onClick={() => runMain(main)} />}
      {started && turn && (status === "answering" || (status === "idle" && !turn.control)) && <IconButton icon="again" label="Say again" onClick={() => void act({ type: "repeat" })} />}
      {canHelp && <>
        <IconButton icon="help" label="Help" onClick={() => void act({ type: "help" })} />
        {turn!.control!.methods.length > 1 && <IconButton icon="anotherWay" label="Another way" onClick={() => void act({ type: "another_way" })} />}
        <IconButton icon="showMe" label="Show me" onClick={() => void act({ type: "show_me" })} />
        <IconButton icon="skip" label="Skip" onClick={() => void act({ type: "skip" })} />
      </>}
      {started && turn && status !== "finished" && status !== "resting" && status !== "waiting" && <IconButton icon="rest" label="Break" disabled={busy} onClick={() => void act({ type: "pause" })} />}
    </nav>
    <p className={styles.srOnly} role="status">{
      status === "preparing" ? "The teacher is getting ready to speak."
        : status === "speaking" ? "Listen. The words appear as the teacher speaks."
          : status === "answering" ? "Take your time. There is no rush."
            : status === "paused" ? "Paused. Keep listening when you are ready." : ""}</p>
  </div>;
}
