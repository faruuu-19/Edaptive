import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

function load(file, imports = {}, globals = {}) {
  const code = ts.transpileModule(fs.readFileSync(file, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(code, { module: loaded, exports: loaded.exports, require: id => imports[id], ...globals });
  return loaded.exports;
}
const plain = value => JSON.parse(JSON.stringify(value));

test('each way of answering sends the shape the lesson runtime scores', () => {
  const { answerFor } = load('src/features/lesson-player/answers.ts');
  assert.deepEqual(plain(answerFor('sequence_tiles', '3, 4 and 5')), [3, 4, 5]);
  assert.equal(answerFor('spoken_number_sequence', 'three? 3 4 5'), 'three? 3 4 5');
  assert.equal(answerFor('spoken_number_pair', '6 and 4'), '6 and 4');
  assert.equal(answerFor('spoken_number_pair', ' nine and one '), 'nine and one');
  assert.deepEqual(plain(answerFor('enter_repeated_addition', '2 + 2 + 2', { total: '6' })), { addends: [2, 2, 2], total: 6 });
  assert.equal(answerFor('enter_repeated_addition', '2 + 2', { total: '' }), undefined);
  assert.equal(answerFor('spoken_or_typed_number', ' 14 '), '14');
  assert.equal(answerFor('typed_text', 'cat'), 'cat');
  assert.equal(answerFor('typed_text', '   '), undefined);
  assert.equal(answerFor('sequence_tiles', 'none'), undefined);
});

test('turn calls carry only the slot, the turn and the child’s action', async () => {
  const sent = [];
  const api = load('src/lib/lesson-delivery-api.ts', { './api': { request: (url, init = {}) => { sent.push({ url, init }); return Promise.resolve({}); } } });
  const context = { timetableId: 'tt', slotId: 'slot' };
  await api.getTurn(context);
  await api.sendReceipt(context, 't1', { audio_finished: true, visual_ready: true, actions_finished: true });
  await api.respond(context, 'q1', { type: 'submit', capture_method: 'number_tiles', payload: 'opt_7', submitted: true });
  await api.respond(context, 'q1', { type: 'tick', seconds: 5, child_busy: false });
  assert.deepEqual(sent.map(s => s.url), ['/api/lesson_delivery/tt/turn/slot', '/api/lesson_delivery/tt/receipt', '/api/lesson_delivery/tt/respond', '/api/lesson_delivery/tt/respond']);
  assert.deepEqual(JSON.parse(sent[1].init.body), { slot_id: 'slot', turn_id: 't1', audio_finished: true, visual_ready: true, actions_finished: true });
  assert.deepEqual(JSON.parse(sent[2].init.body), { slot_id: 'slot', turn_id: 'q1', type: 'submit', capture_method: 'number_tiles', payload: 'opt_7', submitted: true });
  assert.deepEqual(JSON.parse(sent[3].init.body), { slot_id: 'slot', turn_id: 'q1', type: 'tick', seconds: 5, child_busy: false });
  assert.equal(api.pictureUrl(context, 'abc'), '/api/lesson_delivery/tt/media/slot/abc');
});

test('narration of a scheduled turn names the turn, not a script segment', async () => {
  const calls = [];
  const fetch = async (url, init) => { calls.push({ url, body: JSON.parse(init.body) }); return { ok: false, json: async () => ({ detail: 'stop' }) }; };
  const { streamPreviewSpeech } = load('src/lib/voice-preview-api.ts', {}, { fetch, JSON });
  await assert.rejects(streamPreviewSpeech('t1', 'af_heart', new AbortController().signal, () => {}, { timetableId: 'tt', slotId: 'slot' }));
  assert.deepEqual(calls, [{ url: '/api/lesson_delivery/tt/narrate', body: { slot_id: 'slot', turn_id: 't1', voice: 'af_heart' } }]);
});

test('the turn player stores nothing and records nothing of the child', () => {
  for (const file of ['TurnPlayer.tsx', 'AnswerPanel.tsx', 'PlaceholderVisual.tsx', 'answers.ts']) {
    const source = fs.readFileSync(`src/features/lesson-player/${file}`, 'utf8');
    for (const banned of ['localStorage', 'sessionStorage', 'indexedDB', 'MediaRecorder', 'getUserMedia', 'appendEvent', 'console.']) {
      assert.ok(!source.includes(banned), `${file} must not use ${banned}`);
    }
  }
  const panel = fs.readFileSync('src/features/lesson-player/AnswerPanel.tsx', 'utf8');
  assert.match(panel, /onAnswer\(method, null\)/, 'a grown-up-judged answer sends no content; the backend makes the observation id');
});

test('every lesson step is labelled as a preview with a picture placeholder', () => {
  const visual = fs.readFileSync('src/features/lesson-player/PlaceholderVisual.tsx', 'utf8');
  assert.match(visual, /Picture coming later/);
  assert.match(visual, />Preview</);
});
