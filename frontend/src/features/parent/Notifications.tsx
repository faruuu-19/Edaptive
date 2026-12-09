"use client";

import { useEffect, useState } from 'react';
import { getParentNotifications, type ParentNotification } from '@/lib/lesson-delivery-api';
import { ActiveClassConcern } from './ClassStatus';

const MESSAGES: Record<ParentNotification['category'], string> = {
  abusive_language: 'Possible abusive language was detected during class. Please check what happened.',
  safety_concern: 'Your child may need support. Please check in with them privately.',
  possible_identity_mismatch: 'Edaptive could not confirm who was taking class. Please check who was at the computer.',
};
const date = new Intl.DateTimeFormat('en-PK', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Karachi' });

export function Notifications({ studentId, name }: { studentId: string; name: string }) {
  const [items, setItems] = useState<ParentNotification[] | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    const request = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const result = await getParentNotifications(studentId, request.signal);
        if (!request.signal.aborted) { setItems(result.notifications); setError(false); }
      } catch {
        if (!request.signal.aborted) setError(true);
      } finally {
        if (!request.signal.aborted) timer = setTimeout(poll, 5000);
      }
    }
    void poll();
    return () => { request.abort(); clearTimeout(timer); };
  }, [studentId]);

  return <div className="card stack">
    <ActiveClassConcern studentId={studentId} name={name} />
    {error && <p role="status">Couldn’t refresh notifications. Edaptive will try again.</p>}
    {items?.length ? <ul className="stack">
      {items.map(item => <li key={item.id}>
        <strong>{MESSAGES[item.category]}</strong>{' '}
        <time dateTime={item.occurred_at}>{date.format(new Date(item.occurred_at))}</time>
      </li>)}
    </ul> : !error && <p role="status">{items ? 'No notifications yet.' : 'Loading notifications…'}</p>}
  </div>;
}
