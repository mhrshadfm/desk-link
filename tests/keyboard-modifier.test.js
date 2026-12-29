'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { openPage } = require('./page.js');

/** Taps a modifier key such as Shift and then enters text in one go, as a word suggestion does. */
function tapThenEnter(modifier, text) {
  const page = openPage();
  page.connect();
  page.$('#kbBtn').click();
  page.$('#keysRow').children.find((key) => key.dataset.mod === modifier).click();
  page.heard();
  page.$('#kbInput').value += text;
  page.$('#kbInput').fire('input');
  return page.heard().map((m) => (m.t === 'text' ? m.s : [...(m.mods || []), m.k].join('+')));
}

test('a modifier goes with one key', () => {
  assert.deepStrictEqual(tapThenEnter('ctrl', 'c'), ['ctrl+c']);
  assert.deepStrictEqual(tapThenEnter('ctrl', 'C'), ['ctrl+c']);
});

test('the rest of a word arrives as it was typed', () => {
  assert.deepStrictEqual(tapThenEnter('shift', 'new York'), ['shift+n', 'ew York']);
  assert.deepStrictEqual(tapThenEnter('shift', 'a سلام €5'), ['shift+a', ' سلام €5']);
  assert.deepStrictEqual(tapThenEnter('shift', 'a\nB'), ['shift+a', 'enter', 'B']);
});
