"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { useAuthStatus } from "@/features/auth";
import { SubjectProgress, TodaysTimetable, chooseDay, useSchoolDay } from "@/features/lesson-player";
import { ChildHome } from "@/features/home-profile";
import { Meadow } from "@/features/theme";
import { getProfile, type Profile } from "@/lib/api";

export default function Home() {
  const router = useRouter();
  const { status } = useAuthStatus();
  const [profile, setProfile] = useState<Profile | null>(null);

  useEffect(() => {
    let active = true;
    if (!status) return;
    const studentId = status.actor?.role === "student" ? status.actor.student_id : null;
    if (!studentId) router.replace("/");
    else getProfile(studentId).then(p => { if (active) setProfile(p); }, () => { if (active) router.replace("/"); });
    return () => { active = false; };
  }, [status, router]);

  const currentProfile = status?.actor?.role === 'student' && profile?.id === status.actor.student_id ? profile : null;
  // Every card reads the same shared school day as the timetable and class pages.
  const school = useSchoolDay(currentProfile?.id);
  const day = chooseDay(school.timetables);
  const next = day?.slots.find(s => s.id === day.current_slot_id && s.kind === 'lesson');
  const subjects = ["math", "science", "english"];
  // The subject cards follow today's class order (Maths, then Science, then English by default).
  const order = [...new Set((day?.slots ?? []).filter(s => subjects.includes(s.subject)).sort((a, b) => a.start_ms - b.start_ms).map(s => s.subject))];
  const notes = currentProfile ? Object.fromEntries(subjects.map(key => [key, <SubjectProgress key={key} studentId={currentProfile.id} subject={key} />])) : {};
  // Each subject opens its own page: its class and its learning path, nothing about the others.
  const hrefs = Object.fromEntries(subjects.map(key => [key, `/timetable?subject=${key}`]));
  return <main className="page">{currentProfile && <ChildHome key={currentProfile.id} profile={currentProfile} notes={notes} hrefs={hrefs} currentSubject={next?.subject ?? "math"} order={order} aside={<TodaysTimetable studentId={currentProfile.id} />} />}{currentProfile && <Meadow />}</main>;
}
