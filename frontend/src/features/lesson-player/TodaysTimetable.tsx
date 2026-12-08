"use client";

import { DayPlan, chooseDay } from './DayPlan';
import { useSchoolDay } from './school-day';

/** The child's timetable on the home screen: what and when. Preparation and the class card live elsewhere. */
export function TodaysTimetable({ studentId }: { studentId: string }) {
  const school = useSchoolDay(studentId);
  const day = chooseDay(school.timetables);
  const note = school.routine?.message ?? 'Your parent can set your daily school start time.';
  return <div className="stack" style={{ gap: 24 }}>
    {school.error && <p className="error" role="alert">Your timetable is temporarily unavailable. Trying again…</p>}
    {!school.loaded && !school.error && <p role="status">Loading your school day…</p>}
    {school.loaded && !day && <section className="card stack"><h2>Your school day</h2><p>{note}</p></section>}
    {day && <DayPlan timetable={day} simple />}
  </div>;
}
