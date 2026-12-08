import { request } from './api';
import type { BreakLines, Offer } from '@/features/break-activities';

// Break activities pilot (lesson_delivery/breaks). Only activity ids and outcomes are sent; never pictures.
export type BreakSettings = {
  configured: boolean; favourites: string[]; allowed: string[]; outdoor_allowed: boolean; grown_up: string[]; low_movement_only: boolean;
};
export type LibraryActivity = Offer & { permission: boolean; default: boolean };
export type BreakPlan = { offers: Offer[]; lines: BreakLines; configured: boolean };
export type BreakOutcome = { activity_id: string | null; outcome: 'started' | 'done' | 'finished_early' | 'unfinished' | 'rested'; shared_picture: boolean };

const base = (studentId: string) => `/api/lesson_delivery/breaks/${studentId}`;
export const getBreakLibrary = () => request<{ activities: LibraryActivity[] }>('/api/lesson_delivery/breaks/library');
export const getBreakSettings = (studentId: string) => request<{ settings: BreakSettings }>(`${base(studentId)}/settings`);
export const saveBreakSettings = (studentId: string, settings: Omit<BreakSettings, 'configured'>) =>
  request<{ settings: BreakSettings }>(`${base(studentId)}/settings`, { method: 'PUT', body: JSON.stringify(settings) });
export const getBreakPlan = (studentId: string, minutesLeft: number, nextTitle: string | null, signal?: AbortSignal) =>
  request<BreakPlan>(`${base(studentId)}/plan`, { method: 'POST', body: JSON.stringify({ minutes_left: Math.round(minutesLeft * 10) / 10, next_title: nextTitle }), signal });
export const recordBreak = (studentId: string, breakKey: string, outcome: BreakOutcome) =>
  request<{ recorded: boolean }>(`${base(studentId)}/record`, { method: 'POST', body: JSON.stringify({ break_key: breakKey, ...outcome }) });
export const getBreakParticipation = (studentId: string, signal?: AbortSignal) =>
  request<{ lines: string[]; breaks: number }>(`${base(studentId)}/participation`, { signal });
