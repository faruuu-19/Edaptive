"use client";

import { chooseDay } from './DayPlan';
import { useSchoolDay } from './school-day';
import { SUBJECT_NAMES, subjectStatus } from './slot-status';
import styles from './timetable.module.css';

/** One subject card's line on the child's home screen: that subject's own lesson today. */
export function SubjectProgress({ studentId, subject }: { studentId: string; subject: string }) {
  const school = useSchoolDay(studentId);
  const status = subjectStatus(school.loaded ? chooseDay(school.timetables) : null, subject);
  if (!status) return null;
  if (status.state === 'preparing') return <span className={styles.tileProgress}>
    <progress max="100" value={status.percent} aria-label={`${SUBJECT_NAMES[subject] ?? subject} lesson preparation`} />
    <span>{status.percent}%</span>
  </span>;
  return <span className={styles.tileProgress}><span>{status.text}</span></span>;
}
