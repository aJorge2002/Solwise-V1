'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const api = require(path.join(__dirname, '..', '..', 'src', 'gambit', 'web', 'static', 'dashboard.js'));

test('arrow keys wrap, Home and End jump, other keys do nothing', () => {
  assert.equal(api.nextIndex(0, 'ArrowRight', 7), 1);
  assert.equal(api.nextIndex(6, 'ArrowRight', 7), 0);
  assert.equal(api.nextIndex(0, 'ArrowLeft', 7), 6);
  assert.equal(api.nextIndex(3, 'Home', 7), 0);
  assert.equal(api.nextIndex(3, 'End', 7), 6);
  assert.equal(api.nextIndex(3, 'a', 7), -1);
  assert.equal(api.nextIndex(0, 'ArrowRight', 0), -1);
});
