import { request } from './api';

export type DeliveryContext = { timetableId: string; slotId: string };
export type PreparedSlot = {
  id: string; kind: 'lesson' | 'break' | 'unavailable'; subject: string; title: string;
  module?: number; lesson?: number; concept_id?: string; start_ms: number; end_ms: number; class_phase: string; status?: string; ended_at_ms?: number; position?: number;
  borrowed_minutes?: number; prepare_at_ms?: number;
  delay_minutes?: number; delayed_from_ms?: number; delay_notice?: string;
  exit_count?: number; exit_reason?: 'child' | 'timeout'; exited_at_ms?: number; teaching_total?: number;
  runtime?: { phase: TurnPhase | null; heard: number; waiting: 'adult_review' | null };
  preparation?: { status: string; percent: number; message: string; completed?: number; total?: number; failure_kind?: string };
  timing?: { minutes: number; basis: string; spoken_words?: number; buffer_seconds: number };
};
export type SavedTimetable = { id: string; student_id: string; status: string; school_date?: string; current_slot_id: string | null; server_now_ms: number; slots: PreparedSlot[] };
export type DeliveryCard = { id: string; title: string; subject?: string; grade: number; module: number; lesson?: number; ready_for_delivery: boolean; deliverable?: boolean; recommended_prepare_minutes: number };
export type SchoolRoutine = { student_id: string; start_time: string; timezone: string; status: string; message: string };
export const getDeliveryCatalog = (studentId: string) => request<{ cards: DeliveryCard[]; subjects: { id: string; status: string }[] }>(`/api/lesson_delivery/catalog/${studentId}`);
export type MathsModule = { module: number; title: string };
export type MathsModulesByGrade = Record<number, MathsModule[]>;
/** One subject's saved progress: its modules (Science: units) and the next lesson it will plan. */
export type SubjectProgress = { next_required?: { module: number; lesson: number; matched: boolean } | null; modules: { module: number; expected_lessons: number | null; delivered_lessons: number; unfinished_lessons?: number; status: string }[] };
export type LearningProgress = SubjectProgress & { grade: number; mastery_assessed: false; subjects?: { science?: SubjectProgress; english?: SubjectProgress } };
type StudentDelivery = { timetables: SavedTimetable[]; routine: SchoolRoutine | null; learning_progress: LearningProgress | null };
const pendingTimetables = new Map<string, Promise<StudentDelivery>>();
export function getTimetables(studentId: string): Promise<StudentDelivery> {
  const pending = pendingTimetables.get(studentId);
  if (pending) return pending;
  const loading = request<StudentDelivery>(`/api/lesson_delivery/student/${studentId}`).then(result => {
    if (result.timetables.some(day => day.student_id !== studentId) || (result.routine && result.routine.student_id !== studentId)) {
      throw new Error('Lesson data does not match the selected profile.');
    }
    return result;
  }).finally(() => { if (pendingTimetables.get(studentId) === loading) pendingTimetables.delete(studentId); });
  pendingTimetables.set(studentId, loading);
  return loading;
}
export const getSchoolRoutine = (studentId: string) => request<{ routine: SchoolRoutine | null }>(`/api/lesson_delivery/routine/${studentId}`);
export const saveSchoolStartTime = (studentId: string, start_time: string) => request<{ routine: SchoolRoutine; timetable: SavedTimetable | null }>(`/api/lesson_delivery/routine/${studentId}`, { method: 'PUT', body: JSON.stringify({ start_time }) });
export const deliveryAction = (context: DeliveryContext, action: string) => request<SavedTimetable>(`/api/lesson_delivery/${context.timetableId}/action`, { method: 'POST', body: JSON.stringify({ slot_id: context.slotId, action }) });

/* ---- One turn at a time, decided and scored by the local lesson runtime. ---- */
export type TurnPhase = 'active' | 'waiting_review' | 'paused' | 'blocked' | 'finished';
export type TurnLine = { caption: string; spoken: string };
export type TurnOption = { id: string; label: string; audio_label: string };
export type TurnControl = { capture_method: string; methods: string[]; response_type: string; prompt: string; options: TurnOption[] };
export type PublicTurn = {
  subject: 'math' | 'science' | 'english'; kind: string; turn_id: string; revision: boolean; teaching: boolean; preview: true;
  lines: TurnLine[];
  visual: { placeholder: true; title?: string; facts: string[]; steps: string[]; images: string[] };
  needs: { visual: boolean; actions: boolean };
  control: TurnControl | null; waiting: 'adult_review' | null;
};
export type TurnResult = { outcome?: string; status?: string; ignored?: string; input_issue?: string; [key: string]: unknown } | null;
export type TurnView = {
  slot_id: string; subject: string; title: string; phase: TurnPhase | null; turn: PublicTurn | null; result: TurnResult;
  progress: { heard: number; total: number }; waiting: 'adult_review' | null; voice: string; preview_only: true;
  completion?: 'finished' | 'practice_again' | null;
};
export type Answer = number | string | number[] | string[] | { addends: number[]; total: number } | null;
export type LessonResponse =
  | { type: 'submit'; capture_method: string; payload: Answer; submitted: true }
  | { type: 'tick'; seconds: number; idle_seconds?: number; child_busy: boolean }
  | { type: 'help' | 'show_me' | 'repeat' | 'another_way' | 'skip' | 'pause' | 'more_time' | 'unclear' | 'resume'; capture_method?: string };
const base = (context: DeliveryContext) => `/api/lesson_delivery/${context.timetableId}`;
export const getTurn = (context: DeliveryContext, signal?: AbortSignal) => request<TurnView>(`${base(context)}/turn/${context.slotId}`, { signal });
export const sendReceipt = (context: DeliveryContext, turnId: string, flags: { audio_finished: boolean; visual_ready: boolean; actions_finished: boolean }) =>
  request<TurnView>(`${base(context)}/receipt`, { method: 'POST', body: JSON.stringify({ slot_id: context.slotId, turn_id: turnId, ...flags }) });
export const respond = (context: DeliveryContext, turnId: string, response: LessonResponse) =>
  request<TurnView>(`${base(context)}/respond`, { method: 'POST', body: JSON.stringify({ slot_id: context.slotId, turn_id: turnId, ...response }) });
/** A mid-lesson question, answered from the running lesson's own cards. The question is not stored. */
export type LessonQuestionPurpose = 'question' | 'quiet_reminder' | 'noise_reminder';
export const askLessonQuestion = (
  context: DeliveryContext, question: string, signal?: AbortSignal,
  conversation: { question: string; answer: string }[] = [], purpose: LessonQuestionPurpose = 'question',
) =>
  request<{ kind: string; text: string; check: boolean; speech: string }>(`${base(context)}/question`, {
    method: 'POST', body: JSON.stringify({ slot_id: context.slotId, question, conversation, purpose }), signal,
  });
export const pictureUrl = (context: DeliveryContext, token: string) => `${base(context)}/media/${context.slotId}/${token}`;

/* ---- A grown-up judges some English answers; no recording of the child is kept. ---- */
export type PendingReview = {
  timetable_id: string; slot_id: string; student_id: string; subject: string; title: string;
  review: { turn_id: string; item_id: string; review_method: string; prompt: string; criteria: string[]; error_signature?: string | null; allowed_outcomes: string[] };
};
export const getReviews = (studentId: string) => request<{ reviews: PendingReview[] }>(`/api/lesson_delivery/reviews/${studentId}`);
export type ParentNotification = {
  id: string;
  occurred_at: string;
  category: 'safety_concern' | 'abusive_language' | 'possible_identity_mismatch';
};
export const getParentNotifications = (studentId: string, signal?: AbortSignal) =>
  request<{ notifications: ParentNotification[] }>(`/api/lesson_delivery/notifications/${studentId}`, { signal });
export const recordReview = (review: PendingReview, outcome: string, signatureObserved = false) =>
  request<TurnView>(`/api/lesson_delivery/${review.timetable_id}/review`, { method: 'POST', body: JSON.stringify({ slot_id: review.slot_id, turn_id: review.review.turn_id, outcome, signature_observed: signatureObserved }) });
/** One device: a grown-up checks the answer in class with the parent PIN; the child stays signed in. */
export const openGrownUpCheck = (context: DeliveryContext, pin: string) =>
  request<PendingReview>(`${base(context)}/grown-up-check`, { method: 'POST', body: JSON.stringify({ slot_id: context.slotId, pin }) });
export const recordGrownUpReview = (context: DeliveryContext, turnId: string, outcome: string, signatureObserved: boolean, pin: string) =>
  request<TurnView>(`${base(context)}/grown-up-review`, { method: 'POST', body: JSON.stringify({ slot_id: context.slotId, turn_id: turnId, outcome, signature_observed: signatureObserved, pin }) });
export const getLessonAlarmSetting = (studentId: string) => request<{ granted: boolean }>(`/api/consent/${studentId}/lesson-alarm`);
