import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

const loaded = { exports: {} };
vm.runInNewContext(ts.transpileModule(fs.readFileSync(new URL('../src/features/break-activities/activity-scenes.ts', import.meta.url), 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS },
}).outputText, { exports: loaded.exports, module: loaded });
const { ACTIVITY_SCENES, nextCount, stepTool } = loaded.exports;
const library = JSON.parse(fs.readFileSync(new URL('../src/features/break-activities/activity-preview-data.json', import.meta.url)));

test('every reviewed activity has local background, animated media and a reduced-motion still', () => {
  assert.equal(library.length, 13);
  for (const activity of library) {
    const scene = ACTIVITY_SCENES[activity.id];
    assert.ok(scene, activity.id);
    for (const file of [scene.background, ...scene.characters.flatMap(c => [c.file, c.file.replace('.gif', '-still.png')])]) {
      assert.ok(fs.statSync(new URL(`../public/break-activities/${scene.folder}/assets/${file}`, import.meta.url)).size > 0, file);
    }
  }
});

test('jump counts require each tap in order, reject duplicates and stop at ten', () => {
  let count = 0;
  assert.equal(nextCount(count, 10, 10), 0);
  for (let i = 1; i <= 10; i++) {
    count = nextCount(count, i, 10);
    assert.equal(count, i);
    assert.equal(nextCount(count, i, 10), count);
  }
  assert.equal(nextCount(count, 11, 10), 10);
});

test('interactive counts and timers match the reviewed instructions, with no invented hobby deadlines', () => {
  assert.equal(stepTool('ten_jumps', 1).target, 10);
  assert.equal(stepTool('ten_jumps', 2), null);
  assert.equal(stepTool('star_stretch', 2).target, 5);
  assert.equal(stepTool('star_stretch', 2).kind, 'count');
  assert.equal(stepTool('march', 2), null);
  assert.equal(stepTool('breathing', 1), null);
  assert.equal(stepTool('breathing', 2).target, 5);
  assert.equal(stepTool('look_far', 2).target, 20);
  for (const id of ['colouring', 'drawing', 'puzzle', 'cycling', 'dancing', 'outdoor_play', 'drink_water', 'animal_walk']) {
    for (let step = 0; step < 3; step++) assert.equal(stepTool(id, step), null);
  }
});
