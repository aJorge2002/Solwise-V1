'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const api = require('../../src/gambit/web/static/sol.js');

test('rendered answers retain calculation working and operand names as text', () => {
  const blocks = api.blocksFor({text: '<script>bad</script>', figures: [{label: 'Expense category total', subject: 'Payroll',
    period: '2025', value: '$61,000.00', formula: 'sum of source lines'}], next_step: 'Inspect payroll.'});
  assert.equal(blocks[0].text, '<script>bad</script>');
  assert.equal(blocks[1].items[0].label, 'Payroll');
  assert.equal(blocks[1].items[0].how, 'sum of source lines');
  assert.equal(blocks[2].kind, 'next');
});

test('answer links must remain within the application', () => {
  for (const url of ['https://evil.test', '//evil.test', '/\\evil.test', '/%5cevil.test', '/%2fevil.test', '/\nevil.test']) {
    assert.equal(api.blocksFor({links: [{url}]}).length, 0, url);
  }
  assert.deepEqual(api.blocksFor({links: [{url: '/areas?report=rep_1', label: 'Source report'}]})[0],
                   {kind: 'link', label: 'Source report', url: '/areas?report=rep_1'});
});

test('the current report and sales route override unrelated picker hints', () => {
  assert.deepEqual(api.pageHints({pathname: '/financials/reports/rep_1', search: '?report=other&tab=revenue'}),
                   {path: '/financials/reports/rep_1', report: 'rep_1', tab: 'revenue'});
  assert.equal(api.pageHints({pathname: '/financials/sales/sale_1', search: '?sales=other'}).sales, 'sale_1');
});

test('malformed identifiers do not become hints', () => {
  assert.deepEqual(api.pageHints({pathname: '/help', search: '?report=../../other&sales=<x>&tab=bad%20tab'}), {path: '/help'});
});

test('suggestions show only for an empty box before anything is asked (tester feedback 2026-10-15)', () => {
  assert.equal(api.chipsVisible('', false), true);
  assert.equal(api.chipsVisible('   ', false), true);
  assert.equal(api.chipsVisible('w', false), false);          // hidden as soon as the owner types
  assert.equal(api.chipsVisible('', true), false);            // hidden once a question was asked
  assert.equal(api.chipsVisible(undefined, false), true);
});
