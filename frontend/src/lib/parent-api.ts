import { request } from './api';

export type PermissionKind = 'camera' | 'microphone' | 'lesson_alarm' | 'attention_monitoring' | 'attention_calibration';
export type Permission = { kind: PermissionKind; granted: boolean; decided_at: string | null; policy_version: string };
export type Permissions = { student_id: string; permissions: Permission[]; input_available: boolean };
export const getPermissions = (studentId: string) => request<Permissions>(`/api/consent/${studentId}`);
export const setPermission = (studentId: string, kind: PermissionKind, granted: boolean) => request<Permissions>(`/api/consent/${studentId}/${kind}`, { method: 'PUT', body: JSON.stringify({ granted }) });

export type AttendanceRecord = {
  school_date: string; lesson_title: string; concept_id: string; subject: 'math' | 'english' | 'science' | 'other'; status: 'present' | 'absent';
  reason: 'completed' | 'left_after_threshold' | 'left_early' | 'did_not_join'; attended_percent: number; recorded_at: string;
};
export type Attendance = { student_id: string; threshold_percent: number; summary: { present: number; absent: number }; records: AttendanceRecord[] };
export const getAttendance = (studentId: string) => request<Attendance>(`/api/attendance/${studentId}`);

export type Participation = {
  questions: number; lessons: number;
  topics: { title: string; subject: string; topic: string; questions: number; clarifications: number; answered: number }[];
};
export const getParticipation = (studentId: string, signal?: AbortSignal) =>
  request<Participation>(`/api/lesson_delivery/participation/${studentId}`, { signal });

export type LessonHeadline = 'doing_well' | 'getting_there' | 'needs_practice' | 'not_enough';
export type LessonFindings = {
  headline: LessonHeadline;
  summary: string;
  mistakes: { text: string; times: number }[];
  next_step: string | null;
};
/** Attention during one lesson: a point per minute window (share of judged time attentive) and one verdict. */
export type LessonAttention = {
  verdict: 'attentive_most' | 'not_attentive_most' | null;
  mode: 'simple' | 'calibrated';
  attentive_s: number; inattentive_s: number; unknown_s: number;
  points: { minute: number; engagement: number | null }[];
};
export type LessonEvaluation = {
  slot_id: string; title: string; subject: 'math' | 'science' | 'english';
  school_date: string | null; attendance: 'completed' | 'unfinished';
  report: (LessonFindings & { revisions: (LessonFindings & { title: string })[] }) | null;
  /** Null when attention monitoring was off or sent nothing for this lesson. */
  attention: LessonAttention | null;
};
export type LessonEvaluationPage = { evaluations: LessonEvaluation[]; next_page: number | null };
export const getLessonEvaluations = (studentId: string, page: number, signal?: AbortSignal) =>
  request<LessonEvaluationPage>(`/api/lesson_delivery/evaluations/${studentId}?page=${page}`, { signal });
