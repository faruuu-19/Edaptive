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
  '@/features/lesson-player': { ...preparation, ...time, ...status },
  '@/lib/lesson-delivery-api': {},
});
const { ChildClass } = load('src/features/lesson-player/ChildClass.tsx', {
  'next/link': ({ children }) => React.createElement('a', null, children),
  './preparation-message': preparation,
  './slot-status': status,
  './ModuleRoadmap': { ModuleRoadmap: ({ subject }) => React.createElement('section', null, `PATH:${subject}`), pathModules: () => [] },
  '@/features/theme': { Pip: () => null },
});
const start = Date.parse('2026-10-19T15:45:00+05:00');
const slot = { id: 'maths', kind: 'lesson', subject: 'math', class_phase: 'waiting', start_ms: start, end_ms: start + 20 * 60000, delay_notice: 'Old delay: 4:30 pm; still preparing', preparation: { status: 'ready', percent: 100, message: 'Lesson ready' } };
const day = { status: 'active', current_slot_id: 'maths', server_now_ms: start - 60000, slots: [slot] };

test('a ready child lesson says it is ready and hides stale preparation delays', () => {
  const html = renderToStaticMarkup(React.createElement(ChildClass, { loaded: true, schedule: day, slot, mathsModules: {}, progress: null, busy: false, error: '', onJoin() {}, onSnooze() {}, onRejoin() {} }));
  assert.ok(html.includes('Your lesson is ready.'));
  assert.ok(!html.includes('Old delay'));
});

test('the parent sees the actual start time and readiness after a delayed job finishes', () => {
  const summary = describeClass('Ali', day);
  assert.ok(summary.headline.includes('03:45'));
  assert.equal(summary.detail, 'The lesson is prepared and ready for class.');
  assert.equal(summary.attention, false);
});

test('a paused status cannot be presented as ready merely because the counter is 100', () => {
  const paused = { ...slot, preparation: { status: 'paused', percent: 100, message: 'Memory pressure' } };
  const summary = describeClass('Ali', { ...day, slots: [paused] });
  assert.ok(summary.headline.includes('paused'));
  assert.equal(summary.attention, true);
});

test('each class shows its own subject\'s learning path', () => {
  for (const subject of ['math', 'science', 'english']) {
    const lesson = { ...slot, id: subject, subject };
    const html = renderToStaticMarkup(React.createElement(ChildClass, { grade: 1, loaded: true, schedule: { ...day, current_slot_id: subject, slots: [lesson] }, slot: lesson, mathsModules: {}, progress: null, busy: false, error: '', onJoin() {}, onSnooze() {}, onRejoin() {} }));
    assert.ok(html.includes(`PATH:${subject}`), subject);
    for (const other of ['math', 'science', 'english'].filter(s => s !== subject)) assert.ok(!html.includes(`PATH:${other}`), `${subject} page shows ${other}`);
  }
});

const units = JSON.parse(fs.readFileSync(new URL('../src/lib/subject-units.json', import.meta.url), 'utf8'));
const roadmap = load('src/features/lesson-player/ModuleRoadmap.tsx', { './module-roadmap.module.css': {}, '@/lib/subject-units.json': units });
const sub = (status, delivered) => ({ module: 1, expected_lessons: 6, delivered_lessons: delivered, status });
const progress = {
  grade: 1, mastery_assessed: false, next_required: { module: 4, lesson: 1, matched: true }, modules: [],
  subjects: { science: { modules: [sub('in_progress', 1)], next_required: { module: 1, lesson: 2, matched: true } }, english: { modules: [sub('yet_to_learn', 0)], next_required: { module: 1, lesson: 1, matched: true } } },
};
const draw = (subject, grade, modules = []) => renderToStaticMarkup(React.createElement(roadmap.ModuleRoadmap, { subject, grade, progress, modules: roadmap.pathModules(subject, grade, modules) }));

test('each subject path lists every unit of the grade, with the ones ahead locked', () => {
  const science = draw('science', 1, [{ module: 4, title: 'Tens & ones' }]);
  assert.ok(science.includes('GRADE 1 · SCIENCE') && science.includes('Sun, Moon, and Stars') && science.includes('You are here'));
  for (const later of ['Plant and Animal Survival', 'Simple Machines', 'Science for Everyone']) assert.ok(science.includes(later), later);
  assert.ok(science.includes('0 of 7') && science.includes('Locked'));
  assert.ok(!science.includes('Tens &amp; ones') && !science.includes('MATHS'));
  const english = draw('english', 1);
  assert.ok(english.includes('GRADE 1 · ENGLISH') && english.includes('Time to Recall') && english.includes('Unit 1'));
  assert.ok(english.includes('Fun Time') && english.includes('Colours') && english.includes('Unit 11'));
  assert.equal(english.split('>Unit 11<').length - 1, 1, 'an unnamed unit is shown by its number once');
  const maths = draw('math', 1, [{ module: 4, title: 'Tens & ones' }]);
  assert.ok(maths.includes('GRADE 1 · MATHS') && maths.includes('Tens &amp; ones') && !maths.includes('Simple Machines'));
});

test('the path counter shows lessons taken, so progress shows before a whole unit is done', () => {
  const science = draw('science', 1);
  assert.ok(science.includes('1 lesson taken'), 'one Science lesson delivered');
  assert.ok(science.includes('0 of 7 units complete'));
  assert.ok(draw('english', 1).includes('0 lessons taken'));
});

test('a grade with no units of a subject says its path is coming', () => {
  assert.ok(draw('english', 6).includes('will appear here'));
});

test('a subject page shows only that subject, even while another class is on', () => {
  const at = (subject, start) => ({ ...slot, id: subject, subject, start_ms: start, end_ms: start + 20 * 60000 });
  const maths = { ...at('math', start), class_phase: 'ringing' };
  const science = at('science', start + 25 * 60000);
  const schedule = { ...day, current_slot_id: 'math', slots: [maths, science] };
  const html = renderToStaticMarkup(React.createElement(ChildClass, { subjectFilter: 'science', grade: 1, loaded: true, schedule, slot: science, mathsModules: {}, progress: null, busy: false, error: '', onJoin() {}, onSnooze() {}, onRejoin() {} }));
  assert.ok(html.includes('Science starts at') && html.includes('PATH:science'));
  assert.ok(!html.includes('Maths') && !html.includes('PATH:math'));
  const none = renderToStaticMarkup(React.createElement(ChildClass, { subjectFilter: 'english', grade: 1, loaded: true, schedule, slot: undefined, mathsModules: {}, progress: null, busy: false, error: '', onJoin() {}, onSnooze() {}, onRejoin() {} }));
  assert.ok(none.includes('There is no English class today.') && !none.includes('Maths'));
});

test('a subject page says when that subject\'s class is already finished today', () => {
  const done = { ...slot, id: 'science', subject: 'science', class_phase: 'completed' };
  const html = renderToStaticMarkup(React.createElement(ChildClass, { subjectFilter: 'science', grade: 1, loaded: true, schedule: { ...day, slots: [done] }, slot: done, mathsModules: {}, progress: null, busy: false, error: '', onJoin() {}, onSnooze() {}, onRejoin() {} }));
  assert.ok(html.includes('You finished Science today') && !html.includes('starts at'));
});

test('on the child\'s own device a grown-up can check the answer, and the PIN box only opens when asked', () => {
  const calls = [];
  const { GrownUpCheck } = load('src/features/lesson-player/GrownUpCheck.tsx', {
    '@/features/auth': { useAuthStatus: () => ({ status: { parent_pin_required: true } }) },
    '@/lib/api': { ApiError: class extends Error {} },
    '@/lib/lesson-delivery-api': { openGrownUpCheck: (...a) => calls.push(a), recordGrownUpReview: (...a) => calls.push(a) },
    './lesson-player.module.css': {},
  });
  const html = renderToStaticMarkup(React.createElement(GrownUpCheck, { delivery: { timetableId: 't', slotId: 's' }, onDone() {} }));
  assert.ok(html.includes('Grown-up: check here') && !html.includes('type="password"'));
  assert.equal(calls.length, 0);
});

test('a Grade 4 or 5 English path shows Unit 1, and a grade with no unit list falls back to saved progress', () => {
  assert.equal(roadmap.pathModules('english', 5, []).length, 1);
  const saved = { grade: 6, subjects: { english: { modules: [{ module: 1 }, { module: 2 }] } } };
  assert.equal(roadmap.pathModules('english', 6, [], saved).map(m => m.module).join(','), '1,2');
  assert.equal(roadmap.pathModules('english', 6, [], { ...saved, grade: 5 }).length, 0);
});
