// Unit tests for the visitor-preference logic in src/gambit/web/static/public.js.
// Run with Node's built-in runner (no packages): node --test tests/js/
// tests/test_js_units.py runs this file as part of `python -m pytest -q`.
'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const api = require(path.join(__dirname, '..', '..', 'src', 'gambit', 'web', 'static', 'public.js'));

function memoryStorage(initial) {
  const data = new Map(Object.entries(initial || {}));
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => { data.set(k, String(v)); },
    removeItem: (k) => { data.delete(k); },
    dump: () => Object.fromEntries(data),
  };
}

const blockedStorage = {
  getItem() { throw new Error('SecurityError'); },
  setItem() { throw new Error('SecurityError'); },
  removeItem() { throw new Error('SecurityError'); },
};

test('a valid stored preference is read back as role and goal', () => {
  const storage = memoryStorage({ 'gambit.visitor': JSON.stringify({ v: 1, role: 'owner', goal: 'opportunities' }) });
  assert.deepEqual(api.read(storage), { available: true, pref: { v: 1, role: 'owner', goal: 'opportunities', skipped: false } });
});

test('absent, malformed, unknown or mismatched preferences are treated as no preference', () => {
  const cases = [
    null, 'not json', '[]', '42', JSON.stringify({ v: 2, role: 'owner' }), JSON.stringify({ v: 1, role: 'admin' }),
    JSON.stringify({ v: 1, role: '__proto__' }),
  ];
  for (const raw of cases) {
    const storage = memoryStorage(raw === null ? {} : { 'gambit.visitor': raw });
    assert.deepEqual(api.read(storage), { available: true, pref: null }, String(raw));
  }
  // a goal that belongs to the other role is dropped, the role is kept
  const crossed = memoryStorage({ 'gambit.visitor': JSON.stringify({ v: 1, role: 'owner', goal: 'research' }) });
  assert.equal(api.read(crossed).pref.goal, null);
});

test('blocked storage is reported as unavailable and never throws', () => {
  assert.deepEqual(api.read(blockedStorage), { available: false, pref: null });
  assert.equal(api.write(blockedStorage, { role: 'owner' }), false);
  assert.equal(api.read(undefined).available, false);
});

test('only the role, goal and skip flag are written: nothing else is stored', () => {
  const storage = memoryStorage();
  assert.equal(api.write(storage, { role: 'analyst', goal: 'platform', email: 'x@y.z', token: 'abc' }), true);
  const stored = JSON.parse(storage.dump()['gambit.visitor']);
  assert.deepEqual(Object.keys(stored).sort(), ['goal', 'role', 'skipped', 'v']);
  assert.deepEqual(stored, { v: 1, role: 'analyst', goal: 'platform', skipped: false });
  assert.equal(api.write(storage, { role: 'owner', goal: 'not-a-goal' }), true);
  assert.equal(JSON.parse(storage.dump()['gambit.visitor']).goal, null);
});

test('a returning visitor is offered their page, but never redirected', () => {
  assert.equal(typeof api.landingFor, 'undefined');  // no silent redirects from stored answers
  assert.equal(typeof api.shouldAutoOpen, 'undefined');  // the questionnaire never opens by itself
  assert.deepEqual(api.resumeFor({ role: 'owner', goal: null }), { url: '/for/owners', label: 'Continue as a business owner' });
  assert.deepEqual(api.resumeFor({ role: 'owner', goal: 'opportunities' }), { url: '/for/owners?goal=opportunities', label: 'Continue as a business owner' });
  assert.deepEqual(api.resumeFor({ role: 'analyst', goal: 'platform' }), { url: '/for/analysts?goal=platform', label: 'Continue as an analyst' });
  assert.deepEqual(api.resumeFor({ role: 'explorer', goal: null }), { url: '/demo/apple', label: 'Continue the Apple example' });
});

test('nothing is offered without a usable stored role', () => {
  assert.equal(api.resumeFor(null), null);
  assert.equal(api.resumeFor({ role: null, skipped: true }), null);
  assert.equal(api.resumeFor({ role: 'admin' }), null);
  assert.equal(api.resumeFor(api.read(blockedStorage).pref), null);
});

test('a skipped role question stores no role, a skipped goal keeps the role', () => {
  const storage = memoryStorage();
  assert.equal(api.write(storage, { role: null, skipped: true }), true);
  assert.deepEqual(api.read(storage).pref, { v: 1, role: null, goal: null, skipped: true });
  assert.equal(api.write(storage, { role: 'analyst', goal: null, skipped: true }), true);
  assert.deepEqual(api.read(storage).pref, { v: 1, role: 'analyst', goal: null, skipped: true });
});

test('answers saved before this version keep their role and drop retired goals', () => {
  const storage = memoryStorage({ 'gambit.visitor': JSON.stringify({ v: 1, role: 'owner', goal: 'held_back' }) });
  assert.deepEqual(api.read(storage).pref, { v: 1, role: 'owner', goal: null, skipped: false });
});

test('finishing the questionnaire picks the matching page', () => {
  assert.equal(api.urlFor('owner', 'understand'), '/for/owners?goal=understand');
  assert.equal(api.urlFor('analyst', null), '/for/analysts');
  assert.equal(api.urlFor('explorer', null), '/demo/apple');
  assert.equal(api.urlFor('owner', 'research'), '/for/owners');  // a mismatched goal is dropped
  assert.equal(api.urlFor('nobody', null), '/start');
});

test('the goal lists match the questionnaire', () => {
  assert.deepEqual(api.GOALS.owner, ['understand', 'opportunities', 'example']);
  assert.deepEqual(api.GOALS.analyst, ['research', 'platform', 'example']);
  assert.deepEqual(api.ROLES, ['owner', 'analyst', 'explorer']);
});
