"use client";

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState, type FormEvent } from 'react';
import { askBrowserPermission, type BrowserPermission } from '@/features/device-input';
import { BreakParticipation, BreakSettingsCard } from '@/features/break-activities';
import { Avatar } from '@/features/home-profile';
import { lessonAlarm } from '@/features/voice';
import { getProfile, signOut, type Profile } from '@/lib/api';
import { getSchoolRoutine, saveSchoolStartTime, type SchoolRoutine } from '@/lib/lesson-delivery-api';
import { getPermissions, setPermission, type PermissionKind, type Permissions } from '@/lib/parent-api';
import { AttentionChoice, FaceIdentitySettings, type AttentionMode } from '@/features/attention';
import { AttendanceLog } from './AttendanceLog';
import { ClassStatus } from './ClassStatus';
import { LessonEvaluations } from './LessonEvaluations';
import { Notifications } from './Notifications';
import { Reviews } from './Reviews';
import styles from './parent.module.css';

const DEVICES = ['camera', 'microphone'] as const;
const isDevice = (kind: PermissionKind): kind is (typeof DEVICES)[number] => kind === 'camera' || kind === 'microphone';
const BROWSER_PROBLEM: Record<Exclude<BrowserPermission, 'granted'>, string> = {
  blocked: 'Blocked by the browser. Allow it in site settings, then try again.',
  no_device: 'No camera or mic found.',
  unavailable: 'Allow this on the child’s computer.',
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

  const granted = (kind: PermissionKind) => permissions.permissions.some(p => p.kind === kind && p.granted);
  const devices = permissions.permissions.filter(p => isDevice(p.kind));
  const devicesAllowed = devices.length === DEVICES.length && devices.every(p => p.granted);
  const devicesPartly = !devicesAllowed && devices.some(p => p.granted);
  const attentionMode: AttentionMode = !granted('attention_monitoring') ? 'off' : granted('attention_calibration') ? 'calibrated' : 'simple';
  const name = profile.display_name;

  return <div className={`stack ${styles.dashboard}`}>
    <header className="row spread">
      <div><p className="eyebrow">Parent area</p><h1>{name}’s dashboard</h1></div>
      <div className="row"><Link className="btn" href="/parent">Children</Link><button className="btn btn-dark" onClick={() => void lock()}>Lock</button></div>
    </header>
    <div className={`card row spread ${styles.childSummary}`}>
      <div className="row"><Avatar name={name} avatarKey={profile.avatar_key} size={58} /><div><strong>{name}</strong><p className="muted">Grade {profile.grade}</p></div></div>
      <div><span className="eyebrow">Daily school time</span><p className={styles.schoolTime}>{routine?.start_time ?? 'Not set yet'}</p><small className="muted">Pakistan time</small></div>
    </div>
    {actionError && <p className="error" role="alert">{actionError}</p>}

    <section className={styles.group} aria-labelledby="today-title">
      <h2 id="today-title" className={styles.groupTitle}>Today</h2>
      <ClassStatus studentId={studentId} name={name} />
    </section>

    <section className={styles.group} aria-labelledby="notifications-title">
      <h2 id="notifications-title" className={styles.groupTitle}>Notifications</h2>
      <Notifications key={studentId} studentId={studentId} name={name} />
      <Reviews studentId={studentId} name={name} />
    </section>

    <section className={styles.group} aria-labelledby="setup-title">
      <h2 id="setup-title" className={styles.groupTitle}>Set up</h2>
      <section className="card stack" aria-labelledby="school-time-title">
        <h3 id="school-time-title">School start time</h3>
        <form className={styles.timeForm} onSubmit={saveTime}>
          <label className="field">Daily start (Pakistan time)<input className="input" type="time" required value={startTime} onChange={event => { setStartTime(event.target.value); setTimeSaved(false); }} /></label>
          <button className="btn btn-primary" disabled={saving || !startTime}>{saving ? 'Saving…' : 'Save'}</button>
          <Link className="btn" href={`/timetable?student=${studentId}`}>See {name}’s day</Link>
        </form>
        {timeSaved && <p className="notice" role="status">Saved.</p>}
      </section>
      <details className={styles.fold}>
        <summary><strong>Break activities</strong></summary>
        <BreakSettingsCard key={`break-settings-${studentId}`} studentId={studentId} />
      </details>
    </section>

    <section className={styles.group} aria-labelledby="progress-title">
      <h2 id="progress-title" className={styles.groupTitle}>Progress</h2>
      <details className={styles.fold}>
        <summary><strong>Attendance</strong></summary>
        <AttendanceLog studentId={studentId} name={name} />
      </details>
      <details className={styles.fold}>
        <summary><strong>Break choices</strong></summary>
        <BreakParticipation key={`break-participation-${studentId}`} studentId={studentId} />
      </details>
    </section>

    <section className={styles.group} aria-labelledby="evaluations-group-title">
      <h2 id="evaluations-group-title" className={styles.groupTitle}>Evaluations</h2>
      <LessonEvaluations key={studentId} studentId={studentId} />
    </section>

    <section className={styles.group} aria-labelledby="permissions-title">
      <h2 id="permissions-title" className={styles.groupTitle}>Permissions</h2>
      <div className={styles.permissionGrid}>
        <div className={`card ${styles.permissionBox}`}>
          <div className="row spread"><h3>Camera and mic</h3><span className={styles.permissionStatus}>{devicesAllowed ? 'Allowed' : devicesPartly ? 'Partly' : 'Off'}</span></div>
          <p className="muted">Used in class. Never recorded.</p>
          <button className={devicesAllowed ? 'btn' : 'btn btn-primary'} disabled={savingPermission !== null} onClick={() => void decideDevices(!devicesAllowed)}>
            {savingPermission === 'camera' ? 'Saving…' : devicesAllowed ? 'Turn off' : 'Allow'}</button>
          {browserNote && <p className="notice" role="alert">{browserNote}</p>}
        </div>
        {permissions.permissions.filter(p => p.kind === 'lesson_alarm').map(permission => <div className={`card ${styles.permissionBox}`} key={permission.kind}>
          <div className="row spread"><h3>Lesson alarm</h3><span className={styles.permissionStatus}>{permission.granted ? 'Allowed' : 'Off'}</span></div>
          <p className="muted">A chime when class starts.</p>
          <button className="btn" disabled={savingPermission !== null} onClick={() => void decide(permission.kind, !permission.granted)}>{savingPermission === permission.kind ? 'Saving…' : permission.granted ? 'Turn off' : 'Allow'}</button>
        </div>)}
        <div className={`card ${styles.permissionBox}`}>
          <AttentionChoice childName={name} studentId={studentId} mode={attentionMode} cameraAllowed={granted('camera')}
            saving={savingPermission !== null} onChoose={choice => void decideAttention(choice)} />
        </div>
        <div className={`card ${styles.permissionBox}`}>
          <FaceIdentitySettings key={studentId} studentId={studentId} cameraAllowed={granted('camera')}
            version={permissions.permissions.find(p => p.kind === 'face_verification' && p.granted)?.decided_at ?? null}
            saving={savingPermission !== null} onChoose={choice => void decide('face_verification', choice)} />
        </div>
      </div>
    </section>
  </div>;
}
