'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { openPage } = require('./page.js');

/** Changes the phone keyboard's text field step by step and lists what the PC gets: '<' for Backspace, or the text. */
function typing(...values) {
  const page = openPage();
  page.connect();
  page.$('#kbBtn').click();
  const field = page.$('#kbInput');
  const empty = field.value;
  return values.map((text) => {
    page.heard();
    field.value = empty + text;
    field.fire('input');
    return page.heard().map((m) => (m.t === 'text' ? m.s : m.k === 'backspace' ? '<' : m.k)).join('');
  });
}

test('letters', () => assert.deepStrictEqual(typing('a', 'ab', 'a', 'the'), ['a', 'b', '<', '<the']));

test('deleting one emoji is one Backspace, as browsers on the PC delete it whole', () => {
  for (const emoji of ['😀', '👍🏽', '❤️', '👨‍👩‍👧', '🇮🇷', '1️⃣']) {
    assert.deepStrictEqual(typing('x' + emoji, 'x'), ['x' + emoji, '<'], emoji);
  }
});

test('changing one emoji for a similar one sends the whole new one', () => {
  assert.deepStrictEqual(typing('😀', '😁'), ['😀', '<😁']);
  assert.deepStrictEqual(typing('👍', '👍🏽', '👍'), ['👍', '<👍🏽', '<👍']);
});

test('a letter with a separate vowel mark is deleted in two steps', () => {
  assert.deepStrictEqual(typing('سَ', 'س', ''), ['سَ', '<', '<']);
});
