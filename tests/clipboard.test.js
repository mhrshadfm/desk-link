'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { openPage } = require('./page.js');

test('PC clipboard to phone', () => {
  const page = openPage({ clipboard: 'copied on the phone' });
  page.connect();
  page.pc({ t: 'clip', s: 'copied on the PC' });
  assert.strictEqual(page.phone.clipboard, 'copied on the PC');
});

test('a PC clipboard without text leaves the phone clipboard alone', () => {
  const page = openPage({ clipboard: 'copied on the phone' });
  page.connect();
  page.pc({ t: 'clip', s: '' });
  assert.strictEqual(page.phone.clipboard, 'copied on the phone');
  assert.match(page.$('#toast').textContent, /no text/i);
});
