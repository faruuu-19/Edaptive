"use client";

import { useEffect, useState, type FormEvent } from 'react';
import { getBreakLibrary, getBreakSettings, saveBreakSettings, type BreakSettings, type LibraryActivity } from '@/lib/break-activities-api';
import styles from './break-activities.module.css';

type ListSetting = 'allowed' | 'favourites' | 'grown_up';

export function BreakSettingsCard({ studentId }: { studentId: string }) {
  const [library, setLibrary] = useState<LibraryActivity[]>([]);
  const [settings, setSettings] = useState<BreakSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  useEffect(() => {
    let active = true;
    Promise.all([getBreakLibrary(), getBreakSettings(studentId)]).then(([catalog, saved]) => {
      if (active) { setLibrary(catalog.activities); setSettings(saved.settings); }
    }, () => { if (active) setMessage('Break settings could not be loaded. Reload this page to try again.'); });
    return () => { active = false; };
  }, [studentId]);

  function toggle(key: ListSetting, id: string, checked: boolean) {
    setSettings(current => current && ({
      ...current,
      [key]: checked ? [...current[key], id] : current[key].filter(value => value !== id),
    }));
    setMessage('');
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!settings || busy) return;
    setBusy(true);
    setMessage('');
    const changes = { favourites: settings.favourites, allowed: settings.allowed,
      outdoor_allowed: settings.outdoor_allowed, grown_up: settings.grown_up, low_movement_only: settings.low_movement_only };
    try {
      setSettings((await saveBreakSettings(studentId, changes)).settings);
      setMessage('Break preferences saved.');
    } catch {
      setMessage('Break preferences could not be saved. Please try again.');
    } finally {
      setBusy(false);
    }
  }

  return <section className="card stack" aria-label="Break activities">
    <p className="muted">Favourites are suggested more often.</p>
    {settings && <form className="stack" onSubmit={save}>
      <fieldset className="stack" disabled={busy}>
        <legend>Options</legend>
        <label><input type="checkbox" checked={settings.outdoor_allowed}
          onChange={e => { setSettings({ ...settings, outdoor_allowed: e.target.checked }); setMessage(''); }} /> Allow outdoor activities</label>
        <label><input type="checkbox" checked={settings.low_movement_only}
          onChange={e => { setSettings({ ...settings, low_movement_only: e.target.checked }); setMessage(''); }} /> Gentle activities only</label>
      </fieldset>
      <div className={styles.settingsGrid}>
        {library.map(activity => <fieldset key={activity.id} className={styles.activitySetting} disabled={busy}>
          <legend>{activity.title}</legend>
          <small>{activity.minutes} min · {activity.space === 'outdoor' ? 'Outdoors' : 'Indoors'}</small>
          <label><input type="checkbox" checked={settings.allowed.includes(activity.id)}
            onChange={e => toggle('allowed', activity.id, e.target.checked)} /> Allow</label>
          <label><input type="checkbox" checked={settings.favourites.includes(activity.id)}
            onChange={e => toggle('favourites', activity.id, e.target.checked)} /> Favourite</label>
          <label><input type="checkbox" checked={activity.grown_up || settings.grown_up.includes(activity.id)}
            disabled={activity.grown_up} onChange={e => toggle('grown_up', activity.id, e.target.checked)} /> With a grown-up</label>
        </fieldset>)}
      </div>
      <button className="btn btn-primary" disabled={busy}>{busy ? 'Saving…' : 'Save'}</button>
    </form>}
    {message && <p role="status">{message}</p>}
    {!message && !settings && <p role="status">Loading break preferences…</p>}
  </section>;
}
