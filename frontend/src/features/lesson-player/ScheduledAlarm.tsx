"use client";

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useEffect, useState } from 'react';
import { getAuthStatus } from '@/lib/api';
import { getLessonAlarmSetting } from '@/lib/lesson-delivery-api';
import { chooseDay } from './DayPlan';
import { useSchoolDay } from './school-day';
import { SUBJECT_NAMES } from './slot-status';
import { lessonAlarm } from '@/features/voice';

/**
 * Class time is noticed on every page. Parent permission controls whether the chime plays;
 * the child's first tap unlocks browser audio, with an explicit retry if that tap was missed.
 */
export function ScheduledAlarm() {
  const pathname = usePathname();
  const [studentId, setStudentId] = useState<string | null>(null);
  const [sound, setSound] = useState(false);
  const [audioReady, setAudioReady] = useState(false);
  useEffect(() => {
    let active = true; let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const status = await getAuthStatus();
        const id = status.actor?.role === 'student' ? status.actor.student_id ?? null : null;
        const alarm = id ? await getLessonAlarmSetting(id).catch(() => ({ granted: false })) : { granted: false };
        if (active) { setStudentId(id); setSound(alarm.granted); }
      } catch { if (active) setStudentId(null); }
      if (active) timer = setTimeout(poll, 1500);
    }
    void poll();
    return () => { active = false; clearTimeout(timer); };
  }, []);
  // The same shared timetable every other page reads, so the notice appears and clears with them.
  const school = useSchoolDay(studentId);
  const day = chooseDay(school.timetables);
  const timetable = day?.status === 'active' ? day : undefined;
  const ringing = timetable?.slots.find(s => s.id === timetable.current_slot_id && s.class_phase === 'ringing');
  const student = !!studentId;
  const due = student && !!ringing;
  const subject = SUBJECT_NAMES[ringing?.subject ?? ''] ?? 'your';
  useEffect(() => {
    if (!student) return;
    let active = true;
    const unlock = () => { void lessonAlarm().unlock().then(ready => { if (active) setAudioReady(ready); }); };
    window.addEventListener('pointerdown', unlock);
    window.addEventListener('keydown', unlock);
    return () => { active = false; window.removeEventListener('pointerdown', unlock); window.removeEventListener('keydown', unlock); };
  }, [student]);
  useEffect(() => {
    let active = true;
    let ready = false;
    if (due && sound) ready = lessonAlarm().ring();
    else lessonAlarm().stop();
    queueMicrotask(() => { if (active) setAudioReady(ready); });
    return () => { active = false; lessonAlarm().stop(); };
  }, [due, sound]);
  const needsTap = student && due && sound && !audioReady;
  // On the class screen the class card already says it is time; a second notice there is noise.
  if (!student || !due || (pathname.startsWith('/timetable') && !needsTap)) return null;
  return <aside className="page" aria-label="Scheduled class notification">
    <div className="card row spread" role="alert">
      <p>{needsTap ? 'Tap to hear your class chime.' : `It’s time for your ${subject} class.`}</p>
      {needsTap && <button className="btn" onClick={() => { void lessonAlarm().unlock().then(setAudioReady); }}>Enable sound</button>}
      {!pathname.startsWith('/timetable') && <Link className="btn btn-primary" href="/timetable">Open class</Link>}
    </div>
  </aside>;
}
