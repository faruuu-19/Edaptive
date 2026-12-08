import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import ts from 'typescript';

function load(file, context) {
  const source = ts.transpileModule(fs.readFileSync(new URL('../' + file, import.meta.url), 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  const loaded = { exports: {} };
  vm.runInNewContext(source, { module: loaded, exports: loaded.exports, require: () => ({}), ...context });
  return loaded.exports;
}

const { shouldShowLoadError, nextAuthStatus } = load('src/features/auth/auth-status.ts');

// Placeholder ids only.
const parent = { setup_complete: true, actor: { household_id: 'h1', role: 'parent', student_id: null } };
const child = { setup_complete: true, actor: { household_id: 'h1', role: 'student', student_id: 's1' } };

test('a failed check shows an error only before any status has loaded', () => {
  assert.equal(shouldShowLoadError(null), true);
  assert.equal(shouldShowLoadError(parent), false);
  assert.equal(shouldShowLoadError({ setup_complete: false, actor: null }), false);
});

test('an unchanged status keeps the same object', () => {
  assert.equal(nextAuthStatus(parent, structuredClone(parent)), parent);
  assert.equal(nextAuthStatus(child, structuredClone(child)), child);
  const signedOut = { setup_complete: true, actor: null };
  assert.equal(nextAuthStatus(signedOut, { setup_complete: true, actor: null }), signedOut);
});

test('a changed status replaces the object', () => {
  const first = { setup_complete: false, actor: null };
  assert.equal(nextAuthStatus(null, first), first);
  assert.equal(nextAuthStatus(first, parent), parent);
  assert.equal(nextAuthStatus(parent, child), child);
  const other = { setup_complete: true, actor: { ...child.actor, student_id: 's2' } };
  assert.equal(nextAuthStatus(child, other), other);
  const out = { setup_complete: true, actor: null };
  assert.equal(nextAuthStatus(child, out), out);
});

test('authPost tells this tab and other tabs without crypto', async () => {
  const dispatched = [];
  const stored = [];
  const requests = [];
  const window = { dispatchEvent: event => dispatched.push(event.type) };
  const localStorage = { setItem: (key, value) => stored.push([key, value]) };
  const fetch = async (url, init) => {
    requests.push([url, init.method]);
    return { ok: true, status: 204, headers: { get: () => null } };
  };
  const api = load('src/lib/api.ts', { window, localStorage, fetch, Event, Date, Math });
  assert.equal(api.AUTH_CHANGED_EVENT, 'edaptive-auth-changed');
  // No `crypto` in this context: a plain-http LAN address has no crypto.randomUUID either.

  await api.signOut();
  await api.pickProfile('s1');

  assert.deepEqual(requests, [['/api/auth/logout', 'POST'], ['/api/auth/student', 'POST']]);
  assert.deepEqual(dispatched, [api.AUTH_CHANGED_EVENT, api.AUTH_CHANGED_EVENT]);
  assert.equal(stored.length, 2);
  for (const [key, value] of stored) {
    assert.equal(key, api.AUTH_CHANGED_EVENT);
    assert.match(value, /^\d+-\S+$/);
  }
  assert.notEqual(stored[0][1], stored[1][1], 'each signal must change the stored value');
});
