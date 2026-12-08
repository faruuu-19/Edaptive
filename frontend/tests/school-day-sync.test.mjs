import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { createRequire } from 'node:module';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import ts from 'typescript';

const nodeRequire = createRequire(import.meta.url);
function load(file, overrides = {}) {
  const source = ts.transpileModule(fs.readFileSync(new URL('../' + file, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(source, {
    module: loaded, exports: loaded.exports,
    require: id => id in overrides ? overrides[id] : id.endsWith('.css') ? { default: {} } : nodeRequire(id),
  });
  return loaded.exports;
}

const preparation = load('src/features/lesson-player/preparation-message.ts');
const time = load('src/features/lesson-player/prepare-time.ts');
const status = load('src/features/lesson-player/slot-status.ts', { './preparation-message': preparation, './prepare-time': time });
const { describeClass } = load('src/features/parent/ClassStatus.tsx', {
  '@/features/lesson-player': { ...preparation, ...time, ...status, useSchoolDay: () => ({}) },
  '@/lib/lesson-delivery-api': {},
});
const { DayPlan } = load('src/features/lesson-player/DayPlan.tsx', {
  '@/features/theme': { SubjectBadge: () => null },
  './prepare-time': time, './preparation-message': preparation, './slot-status': status,
});

const at = (clock) => Date.parse(`2026-12-05T${clock}:00+05:00`);
const lesson = (subject, start, extra = {}) => ({
  id: subject, kind: 'lesson', subject, title: subject + ' lesson', class_phase: 'waiting',
  start_ms: at(start), end_ms: at(start) + 20 * 60000, preparation: { status: 'waiting', percent: 0, message: 'Coming soon' },
  prepare_at_ms: at(start) - 5 * 60000, ...extra,
});
// Maths has finished; Science is the next class and has not started preparing.
const day = {
  id: 'd', student_id: 's', status: 'active', school_date: '2026-12-05', current_slot_id: 'science', server_now_ms: at('02:10'),
  slots: [
    lesson('math', '01:55', { class_phase: 'completed', preparation: { status: 'ready', percent: 100, message: 'Lesson ready' } }),
    { id: 'b1', kind: 'break', subject: 'break', title: 'Break', class_phase: 'waiting', start_ms: at('02:15'), end_ms: at('02:20') },
    lesson('science', '02:20'),
    lesson('english', '02:45'),
  ],
};

test('each subject card describes its own lesson, never the next lesson of another subject', () => {
  assert.equal(status.subjectStatus(day, 'math').text, 'Finished today');
  assert.equal(status.subjectStatus(day, 'science').text, 'Lesson prepares at 02:15 am');
  assert.equal(status.subjectStatus(day, 'english').text, 'Lesson prepares at 02:40 am');
});

test('a subject with no lesson today is coming soon, and no timetable shows nothing', () => {
  const mathsOnly = { ...day, slots: day.slots.filter(s => s.subject !== 'english') };
  assert.equal(status.subjectStatus(mathsOnly, 'english').text, 'Coming soon');
  assert.equal(status.subjectStatus(null, 'math'), null);
});

test('every class phase has one wording', () => {
  const now = at('02:30');
  const cases = [
    [{ class_phase: 'waiting', preparation: { status: 'running', percent: 42, message: '' } }, 'Preparing · 42%'],
    [{ class_phase: 'waiting', preparation: { status: 'ready', percent: 100, message: '' } }, 'Ready · starts at 02:20 am'],
    [{ class_phase: 'ringing', preparation: { status: 'ready', percent: 100, message: '' } }, 'Class time now'],
    [{ class_phase: 'started' }, 'In class now'],
    [{ class_phase: 'exited' }, 'Left class · can rejoin until 02:40 am'],
    [{ class_phase: 'unfinished' }, 'Ended for today'],
    [{ class_phase: 'waiting', preparation: { status: 'paused', percent: 60, message: 'Memory pressure' } }, 'Paused · needs more memory'],
    [{ class_phase: 'waiting', preparation: { status: 'failed', percent: 60, message: 'checks', failure_kind: 'validation' } }, 'Needs a check'],
  ];
  for (const [extra, text] of cases) assert.equal(status.slotStatus(lesson('science', '02:20', extra), now).text, text);
});

test('the parent is told which subject is paused', () => {
  const paused = { ...day, slots: day.slots.map(s => s.id === 'science' ? { ...s, preparation: { status: 'paused', percent: 50, message: 'Memory' } } : s) };
  const summary = describeClass('Ali', paused);
  assert.ok(summary.headline.includes('Science'), summary.headline);
  assert.ok(!summary.headline.includes('Maths'));
});

test('the timetable rows use the same wording as the home cards', () => {
  for (const simple of [true, false]) {
    const html = renderToStaticMarkup(React.createElement(DayPlan, { timetable: day, simple }));
    for (const subject of ['math', 'science', 'english']) assert.ok(html.includes(status.subjectStatus(day, subject).text), `${subject} (${simple ? 'child' : 'parent'})`);
    assert.ok(!html.includes('Physical'), 'movement happens in the breaks; there is no Physical class row');
    // A subject with no lesson today still shows its place in the day as Coming soon.
    const noEnglish = { ...day, slots: day.slots.map(s => s.subject === 'english' ? { id: 'e', kind: 'unavailable', subject: 'english', title: 'English', class_phase: 'coming_soon', start_ms: s.start_ms, end_ms: s.end_ms } : s) };
    assert.ok(renderToStaticMarkup(React.createElement(DayPlan, { timetable: noEnglish, simple })).includes('Coming soon'));
  }
});
