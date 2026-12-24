'use strict';
// The parts of discover.js with no page in them (security review 1, 2026-12-23, findings 13 and 25).
const test = require('node:test');
const assert = require('node:assert/strict');
const api = require('../../src/gambit/web/static/discover.js');

function worker() {
  const log = [], open = [];
  const line = api.line((job) => new Promise((done, fail) => {
    log.push('start ' + job.name);
    job.stop = () => { log.push('stop ' + job.name); fail(new Error('AbortError')); };
    open.push({ job, done: () => { log.push('done ' + job.name); done(); } });
  }));
  return { log, line, finish: (name) => open.find((o) => o.job.name === name).done() };
}
const later = () => new Promise((r) => setTimeout(r, 0));

test('a newer page takes the place of the one still loading', async () => {
  const w = worker();
  w.line.add({ name: 'a' });
  w.line.add({ name: 'b' });
  assert.deepEqual(w.log, ['start a', 'stop a', 'start b']);
  assert.equal(w.line.current({ name: 'a' }), false);
});

test('a change is never cut short: changes wait their turn and only the last page asked for is fetched', async () => {
  const w = worker();
  w.line.add({ name: 'save', change: true });
  w.line.add({ name: 'page 1' });
  w.line.add({ name: 'unsave', change: true });
  w.line.add({ name: 'page 2' });
  assert.deepEqual(w.log, ['start save']);
  w.finish('save'); await later();
  w.finish('unsave'); await later();
  assert.deepEqual(w.log, ['start save', 'done save', 'start unsave', 'done unsave', 'start page 2']);
});

test('a failed change does not block what waits behind it', async () => {
  const log = [];
  const line = api.line((job) => { log.push(job.name); return job.name === 'save' ? Promise.reject(new Error('offline')) : Promise.resolve(); });
  line.add({ name: 'save', change: true });
  line.add({ name: 'page' });
  await later(); await later();
  assert.deepEqual(log, ['save', 'page']);
});

test('a form that changes something returns to where the person is now, not where the page was drawn', () => {
  const body = new URLSearchParams('csrf=x&back=type%3Dgrant&op=on');
  api.fromHere(body, '?type=grant&n=75&id=abc');
  assert.equal(body.get('back'), 'type=grant&n=75&id=abc');
  const other = new URLSearchParams('csrf=x');
  api.fromHere(other, '?a=1');
  assert.equal(other.has('back'), false);
});
