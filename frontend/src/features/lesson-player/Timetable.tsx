"use client";

import Link from 'next/link';
import { useEffect, useState } from 'react';
import { BreakTime, breakWindow } from '@/features/break-activities';
import { useAuthStatus } from '@/features/auth';
import { SelfView, useDeviceInput } from '@/features/device-input';
import { useAttention, useFaceVerification } from '@/features/attention';
import { getProfile, listProfiles, type Profile } from '@/lib/api';
import { deliveryAction, getSchoolRoutine, saveSchoolStartTime, type SchoolRoutine, type MathsModulesByGrade } from '@/lib/lesson-delivery-api';
import { applyTimetable, useSchoolDay } from './school-day';
import { SUBJECT_NAMES, subjectSlot } from './slot-status';
import { childMessage } from '@/lib/friendly-error';
import { LessonPlayer } from './LessonPlayer';
import { AskQuestion } from '@/features/lesson-interruption';
import { askAndSpeak } from './spoken-answer';
import styles from './timetable.module.css';
import { ChildClass } from './ChildClass';
import { DayPlan, chooseDay } from './DayPlan';
import type { PathSubject } from './ModuleRoadmap';
import { isWaitingToPrepare, prepareTimeText } from './prepare-time';
import { needsMemoryHelp, preparationMessage } from './preparation-message';
import { useRouter } from 'next/navigation';

const timeText = (ms: number) => new Intl.DateTimeFormat('en-PK', { timeZone: 'Asia/Karachi', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' }).format(ms);

/** With `subject`, the child sees only that subject: its class and its learning path. */
export function Timetable({ autoStart = false, studentId, mathsModules = {}, subject }: { autoStart?: boolean; studentId?: string; mathsModules?: MathsModulesByGrade; subject?: PathSubject } = {}) {
  const router = useRouter();
  const { status, error: authError, refresh } = useAuthStatus();
  const [profiles, setProfiles] = useState<Profile[]>([]);
  const [student, setStudent] = useState('');
  const [savedRoutine, setRoutine] = useState<SchoolRoutine | null>(null);
  // The shared, synchronised school day (also read by the home screen, class notice and parent pages).
  const school = useSchoolDay(student || null);
  const schedule = chooseDay(school.timetables.filter(day => day.student_id === student));
  const learningProgress = school.learning_progress;
  const routine = school.routine ?? savedRoutine;
  const [startTime, setStartTime] = useState('');
  const [error, setError] = useState('');
  const loaded = school.loaded;
  const [busy, setBusy] = useState(false);
  const [playOnStart, setPlayOnStart] = useState(autoStart);
  const parent = status?.actor?.role === 'parent';
  const pollError = school.error ? (parent ? school.error.message : childMessage(school.error)) : '';

  useEffect(() => {
    let active = true;
    const actor = status?.actor;
    if (!actor) return;
    (actor.role === 'parent' ? listProfiles() : getProfile(actor.student_id!).then(p => [p])).then(p => {
      if (active) { setProfiles(p); setStudent(current => p.find(x => x.id === studentId)?.id ?? p.find(x => x.id === current)?.id ?? p[0]?.id ?? ''); }
    }, e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [status, studentId]);

  useEffect(() => {
    let active = true;
    if (!student) return;
    getSchoolRoutine(student).then(r => { if (active) { setRoutine(r.routine); setStartTime(r.routine?.start_time ?? ''); } }, e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [student]);

  const current = schedule?.slots.find(s => s.id === schedule.current_slot_id);
  const subjectLesson = subject ? subjectSlot(schedule, subject) : undefined;
  const slot = subject ? (subjectLesson?.kind === 'lesson' ? subjectLesson : undefined) : current;
  const timetableId = schedule?.id; const currentSlotId = slot?.id; const isStarted = slot?.class_phase === 'started';
  // The camera belongs to the class itself: it opens by itself once class has started (if a parent
  // allowed it in the parent area) and closes when the child leaves. The child has no camera switch.
  const inClass = status?.actor?.role === 'student' && status.actor.student_id === student &&
    schedule?.status === 'active' && slot?.kind === 'lesson' && slot.class_phase === 'started';
  const camera = useDeviceInput('camera', inClass ? student : null);
  const { status: cameraState, start: startCamera } = camera;
  // Attention runs in the background on this same camera, only if the parent chose it; it only colours the picture's edge.
  // A fresh object each render is fine: useAttention keeps only the latest one in a ref.
  const attentionContext = inClass && timetableId && currentSlotId ? { timetableId, slotId: currentSlotId, conceptId: slot?.concept_id } : null;
  const attention = useAttention(camera, inClass ? student : null, attentionContext);
  useFaceVerification(inClass ? camera.stream : null, student, timetableId, currentSlotId);
  useEffect(() => { if (inClass && cameraState === 'idle') startCamera(); }, [inClass, cameraState, startCamera]);
  useEffect(() => {
    if (!timetableId || !currentSlotId || !isStarted || parent) return;
    const timer = setInterval(() => { void deliveryAction({ timetableId, slotId: currentSlotId }, 'heartbeat').catch(() => undefined); }, 15000);
    return () => clearInterval(timer);
  }, [timetableId, currentSlotId, isStarted, parent]);
  useEffect(() => { if (autoStart && isStarted) router.replace(subject ? `/timetable?subject=${subject}` : '/timetable'); }, [autoStart, isStarted, router, subject]);
  async function action(kind: string, rethrow = false, target = slot) {
    if (!schedule || !target) return;
    setBusy(true); setError('');
    try {
      if (kind === 'start' || kind === 'rejoin') setPlayOnStart(true);
      applyTimetable(student, await deliveryAction({ timetableId: schedule.id, slotId: target.id }, kind));
      if (kind === 'start' && subject && target.subject !== subject) router.replace('/timetable');
    }
    catch (e) { setError(parent ? (e as Error).message : childMessage(e)); if (rethrow) throw e; }
    finally { setBusy(false); }
  }
  async function saveTime(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    try { const result = await saveSchoolStartTime(student, startTime); setRoutine(result.routine); if (result.timetable) applyTimetable(student, result.timetable); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }

  if (authError) return <div className="stack"><p className="error">The local application backend is unavailable.</p><button className="btn" onClick={() => void refresh()}>Try again</button></div>;
  if (!status) return <p>Loading your timetable…</p>;
  if (!status.setup_complete) return <div className="stack"><h1>Set up your household</h1><p>Create your parent PIN and child profile to set a daily school start time.</p><Link className="btn btn-primary" href="/setup">Set up Edaptive</Link></div>;
  if (!status.actor) return <div className="stack"><h1>Your timetable</h1><p>Select a child profile or unlock the parent area.</p><Link className="btn btn-primary" href="/">Choose a profile</Link><Link className="btn" href="/parent">Parent area</Link></div>;
  if (!parent && status.actor.student_id !== student) return <p>Loading your learning day…</p>;

  if (!parent && slot?.class_phase === 'started') return <div className="stack">
    <LessonPlayer key={slot.id} selfView={inClass ? <SelfView state={camera} onRetry={camera.retry} attention={attention.level} /> : undefined} delivery={{ timetableId: schedule!.id, slotId: slot.id }} studentId={student} autoStart={playOnStart} onLeave={async () => { await action('exit', true); }} interruption={lesson => <AskQuestion studentId={student} lesson={lesson} answer={(question, context, signal) => askAndSpeak({ timetableId: schedule!.id, slotId: slot.id }, question, signal, context.conversation)} notice={(signal, reason) => askAndSpeak({ timetableId: schedule!.id, slotId: slot.id }, "reminder", signal, [], reason)} />} />
    {(error || pollError) && <p className="error" role="alert">{error || pollError}</p>}
  </div>;

  const currentBreak = schedule && breakWindow(schedule, schedule.server_now_ms);
  if (!parent && schedule && currentBreak) return <div className="stack">
    <header className="row spread"><span className="wordmark">Edaptive</span><Link className="btn" href="/home">Home</Link></header>
    <BreakTime key={currentBreak.key} studentId={student} schedule={schedule} busy={busy}
      onJoin={() => {
        const next = schedule.slots.find(candidate => candidate.id === currentBreak.nextSlotId);
        if (next) void action('start', false, next);
      }} />
    {(error || pollError) && <p className="error" role="alert">{error || pollError}</p>}
  </div>;

  if (!parent) return <ChildClass key={student} subjectFilter={subject} grade={profiles.find(p => p.id === student)?.grade} mathsModules={mathsModules} progress={learningProgress} loaded={loaded} schedule={schedule} slot={slot} busy={busy} error={error || pollError} onJoin={() => void action('start')} onSnooze={() => void action('borrow')} onRejoin={() => void action('rejoin')} />;

  const active = schedule?.status === 'active';
  const remaining = slot ? Math.max(0, Math.ceil((slot.start_ms - schedule!.server_now_ms) / 1000)) : 0;
  return <div className={`stack ${styles.demo}`}>
    <header className="row spread"><Link className="wordmark" href="/parent">Edaptive</Link><span className="eyebrow">Your learning day</span></header>
    <div><h1>A day of learning</h1><p>Maths, Science and English lessons prepared for you, with time to think and take breaks.</p></div>
    {parent && <label className="field">Child profile<select className="input" value={student} onChange={e => { setStudent(e.target.value); setRoutine(null); setStartTime(''); }}>{profiles.map(p => <option key={p.id} value={p.id}>{p.display_name} · Grade {p.grade}</option>)}</select></label>}
    {!profiles.length && <p>Add a child profile in the <Link href="/parent">parent area</Link>.</p>}
    {parent && student && <form className="card stack" onSubmit={saveTime}>
      <h2>Daily school start time</h2>
      <label className="field">What time suits your child? · Pakistan time<input className="input" type="time" required value={startTime} onChange={e => setStartTime(e.target.value)} /></label>
      <p>This time applies each day. The system chooses the lessons and organises preparation, class length and breaks.</p>
      <button className="btn btn-primary" disabled={busy || !startTime}>{busy ? 'Saving…' : 'Save start time'}</button>
    </form>}
    {routine && <p className="notice" role="status">School starts at {routine.start_time} each day. {routine.message}</p>}
    {active && slot && <section className="card stack" aria-label="Lesson preparation">
      {isWaitingToPrepare(slot.preparation)
        ? <div className="row spread"><h2>{SUBJECT_NAMES[slot.subject] ?? 'Lesson'}: will be prepared</h2></div>
        : <><div className="row spread"><h2>{SUBJECT_NAMES[slot.subject] ?? 'Lesson'}: {slot.preparation?.status === 'ready' ? 'ready' : 'preparing'}</h2><strong className={styles.percent}>{slot.preparation?.percent ?? 0}%</strong></div>
          <progress max="100" value={slot.preparation?.percent ?? 0} aria-label="Lesson preparation progress" /></>}
      {isWaitingToPrepare(slot.preparation) && <p role="status">Preparation starts {prepareTimeText(slot.prepare_at_ms, schedule!.server_now_ms)}, so the lesson is ready before class.</p>}
      {!isWaitingToPrepare(slot.preparation) && <p className={needsMemoryHelp(slot.preparation) ? "notice" : undefined} role={needsMemoryHelp(slot.preparation) ? "alert" : "status"}>{preparationMessage(slot.preparation)}{!needsMemoryHelp(slot.preparation) && slot.preparation?.total ? ` · ${slot.preparation.completed} of ${slot.preparation.total} script sections` : ''}</p>}
      <p>Class time: <strong>{timeText(slot.start_ms)}</strong> · {Math.floor(remaining / 60)}m {remaining % 60}s remaining</p>
      <p>{slot.timing?.minutes} minutes reserved, including a three-minute buffer. The lesson length depends on the learner’s answers.</p>
      {!!slot.borrowed_minutes && <p>You snoozed for {slot.borrowed_minutes} minutes. Later lessons and breaks moved too.</p>}
    </section>}
    {schedule && <DayPlan timetable={schedule} />}
    {schedule?.status === 'completed' && <p className="notice">You’ve finished today’s planned lessons.</p>}

    {(error || pollError) && <p className="error" role="alert">{error || pollError}</p>}
  </div>;
}
