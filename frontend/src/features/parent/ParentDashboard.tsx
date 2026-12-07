"use client";

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type FormEvent } from 'react';
import { askBrowserPermission, type BrowserPermission } from '@/features/device-input';
import { Avatar } from '@/features/home-profile';
import { lessonAlarm } from '@/features/voice';
import { getProfile, signOut, type Profile } from '@/lib/api';
import { getSchoolRoutine, saveSchoolStartTime, type SchoolRoutine } from '@/lib/lesson-delivery-api';
import { getPermissions, setPermission, type PermissionKind, type Permissions } from '@/lib/parent-api';
import { AttentionChoice, type AttentionMode } from '@/features/attention';
import { AttendanceLog } from './AttendanceLog';
import { ClassStatus } from './ClassStatus';
import { LessonEvaluations } from './LessonEvaluations';
import { Reviews } from './Reviews';
import { ProgressCard } from './ProgressCard';
import styles from './parent.module.css';

const DEVICES = ['camera', 'microphone'] as const;
const isDevice = (kind: PermissionKind): kind is (typeof DEVICES)[number] => kind === 'camera' || kind === 'microphone';
const BROWSER_PROBLEM: Record<Exclude<BrowserPermission, 'granted'>, string> = {
  blocked: 'This browser has blocked the camera or microphone for Edaptive. Allow them in the browser’s site settings (the icon left of the address), then press Allow again.',
  no_device: 'No camera or microphone was found on this computer. Plug one in, then press Allow again.',
  unavailable: 'The browser could not be asked here. Open Edaptive at localhost on the child’s computer and allow it there.',
};

export function ParentDashboard({ studentId }: { studentId: string }) {
  const router = useRouter();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [routine, setRoutine] = useState<SchoolRoutine | null>(null);
  const [permissions, setPermissions] = useState<Permissions | null>(null);
  const [startTime, setStartTime] = useState('');
  const [loadError, setLoadError] = useState('');
  const [actionError, setActionError] = useState('');
  const [timeSaved, setTimeSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savingPermission, setSavingPermission] = useState<PermissionKind | null>(null);
  const [browserNote, setBrowserNote] = useState('');

  useEffect(() => {
    let active = true;
    Promise.all([getProfile(studentId), getSchoolRoutine(studentId), getPermissions(studentId)]).then(([child, school, consent]) => {
      if (active) { setProfile(child); setRoutine(school.routine); setStartTime(school.routine?.start_time ?? ''); setPermissions(consent); }
    }, () => { if (active) setLoadError('We couldn’t load this dashboard. Return to Children and try again.'); });
    return () => { active = false; };
  }, [studentId]);

  async function saveTime(event: FormEvent) {
    event.preventDefault(); setSaving(true); setActionError(''); setTimeSaved(false);
    try { const result = await saveSchoolStartTime(studentId, startTime); setRoutine(result.routine); setTimeSaved(true); }
    catch (error) { setActionError((error as Error).message); }
    finally { setSaving(false); }
  }
  /**
   * Camera and microphone are one choice. Allowing also answers the browser's own question now, on this
   * computer, so the child is never asked in class: the camera then opens by itself and the child only
   * switches the microphone on and off.
   */
  async function decideDevices(granted: boolean) {
    setSavingPermission('camera'); setActionError(''); setBrowserNote('');
    try {
      if (granted) {
        for (const kind of DEVICES) {
          const answer = await askBrowserPermission(kind);
          if (answer !== 'granted') { setBrowserNote(BROWSER_PROBLEM[answer]); break; }
        }
      }
      let latest: Permissions | null = null;
      for (const kind of DEVICES) latest = await setPermission(studentId, kind, granted);
      if (latest) setPermissions(latest);
    } catch (error) { setActionError((error as Error).message); }
    finally { setSavingPermission(null); }
  }
  async function decide(kind: PermissionKind, granted: boolean) {
    // Clicking Allow is the browser gesture that lets this device play the chime later.
    if (kind === 'lesson_alarm' && granted) void lessonAlarm().unlock();
    setSavingPermission(kind); setActionError('');
    try { setPermissions(await setPermission(studentId, kind, granted)); }
    catch (error) { setActionError((error as Error).message); }
    finally { setSavingPermission(null); }
  }
  /** Attention is one choice with three answers, saved as two permissions (monitoring, calibration). */
  async function decideAttention(mode: AttentionMode) {
    setSavingPermission('attention_monitoring'); setActionError('');
    try {
      // Turning off saves monitoring first, so there is never a moment with only calibration on.
      const steps: [PermissionKind, boolean][] = mode === 'off'
        ? [['attention_monitoring', false], ['attention_calibration', false]]
        : [['attention_calibration', mode === 'calibrated'], ['attention_monitoring', true]];
      let latest: Permissions | null = null;
      for (const [kind, granted] of steps) latest = await setPermission(studentId, kind, granted);
      if (latest) setPermissions(latest);
    } catch (error) { setActionError((error as Error).message); }
    finally { setSavingPermission(null); }
  }
  async function lock() {
    try { await signOut(); router.push('/'); }
    catch { setActionError('Couldn’t lock the parent area. Please try again.'); }
  }

  if (loadError) return <div className="stack"><p className="error" role="alert">{loadError}</p><Link className="btn" href="/parent">Back to Children</Link></div>;
  if (!profile || !permissions) return <p role="status">Loading your child’s dashboard…</p>;

  return <div className={`stack ${styles.dashboard}`}>
    <header className="row spread">
      <div><p className="eyebrow">Parent area</p><h1>{profile.display_name}’s dashboard</h1></div>
      <div className="row"><Link className="btn" href="/parent">Children</Link><button className="btn btn-dark" onClick={() => void lock()}>Lock</button></div>
    </header>
    <div className={`card row spread ${styles.childSummary}`}>
      <div className="row"><Avatar name={profile.display_name} avatarKey={profile.avatar_key} size={58} /><div><strong>{profile.display_name}</strong><p className="muted">Grade {profile.grade}</p></div></div>
      <div><span className="eyebrow">Daily school time</span><p className={styles.schoolTime}>{routine?.start_time ?? 'Not set yet'}</p><small className="muted">Pakistan time</small></div>
    </div>
    {actionError && <p className="error" role="alert">{actionError}</p>}
    <ClassStatus studentId={studentId} name={profile.display_name} />
    <Reviews studentId={studentId} name={profile.display_name} />
    <AttendanceLog studentId={studentId} name={profile.display_name} />
    <LessonEvaluations key={studentId} studentId={studentId} />
    <div className={styles.grid}>
      <ProgressCard studentId={studentId} name={profile.display_name} />
      <section className="card stack" aria-labelledby="school-time-title">
        <h2 id="school-time-title">School start time</h2>
        <p>Choose the daily time that suits {profile.display_name}. The system organises lessons, class length, breaks and preparation.</p>
        <form className="stack" onSubmit={saveTime}>
          <label className="field">Daily start · Pakistan time<input className="input" type="time" required value={startTime} onChange={event => { setStartTime(event.target.value); setTimeSaved(false); }} /></label>
          <button className="btn btn-primary" disabled={saving || !startTime}>{saving ? 'Saving…' : 'Save start time'}</button>
          {timeSaved && <p className="notice" role="status">Daily start time saved.</p>}
          {routine && <p className="muted">{routine.message}</p>}
        </form>
        <Link className="btn" href={`/timetable?student=${studentId}`}>See {profile.display_name}’s day</Link>
      </section>
      <section className="card stack" aria-labelledby="permissions-title">
        <h2 id="permissions-title">Permissions</h2>
        <p>Your choices are saved for this child and apply only here, in the parent area.</p>
        {(() => {
          const devices = permissions.permissions.filter(p => isDevice(p.kind));
          const allowed = devices.length === DEVICES.length && devices.every(p => p.granted);
          const partly = !allowed && devices.some(p => p.granted);
          return <div className={styles.permission}>
            <div className="row spread"><h3>Camera and microphone</h3><span className={styles.permissionStatus}>{allowed ? 'Allowed' : partly ? 'Partly allowed' : 'Not allowed'}</span></div>
            <p>When class starts, {profile.display_name}’s camera turns on by itself to help with attention, and {profile.display_name} can switch the microphone on and off to speak to the teacher. Pictures and sound stay on this computer and are never recorded, stored or sent anywhere.</p>
            <p className="muted">Allow on {profile.display_name}’s computer: the browser will ask you once, so {profile.display_name} is never asked during class.</p>
            <button className={allowed ? 'btn' : 'btn btn-primary'} disabled={savingPermission !== null} onClick={() => void decideDevices(!allowed)}>
              {savingPermission === 'camera' ? 'Saving…' : allowed ? 'Turn off camera and microphone' : 'Allow camera and microphone'}</button>
            {browserNote && <p className="notice" role="alert">{browserNote}</p>}
          </div>;
        })()}
        {permissions.permissions.filter(p => p.kind === 'lesson_alarm').map(permission => <div className={styles.permission} key={permission.kind}>
          <div className="row spread"><h3>Lesson alarm sound</h3><span className={styles.permissionStatus}>{permission.granted ? 'Allowed' : 'Not allowed'}</span></div>
          <p>Plays a short chime on {profile.display_name}’s device when class time starts. {profile.display_name} can’t turn this on or off.</p>
          <button className="btn" disabled={savingPermission !== null} onClick={() => void decide(permission.kind, !permission.granted)}>{savingPermission === permission.kind ? 'Saving…' : permission.granted ? 'Turn off lesson alarm' : 'Allow lesson alarm'}</button>
        </div>)}
        {(() => {
          const granted = (kind: PermissionKind) => permissions.permissions.some(p => p.kind === kind && p.granted);
          const cameraAllowed = granted('camera');
          const mode: AttentionMode = !granted('attention_monitoring') ? 'off' : granted('attention_calibration') ? 'calibrated' : 'simple';
          return <AttentionChoice childName={profile.display_name} mode={mode} cameraAllowed={cameraAllowed}
            saving={savingPermission !== null} onChoose={choice => void decideAttention(choice)} />;
        })()}
        <p className="muted">Turning camera and microphone off closes them within a few seconds, and at once if you unlock the parent area on this computer. The teacher’s voice works either way.</p>
      </section>
    </div>
  </div>;
}
