'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { openPage } = require('./page.js');

/**
 * Plays what a desktop browser reports for a real mouse and lists what the PC gets. Browsers call only the first
 * button pressed "down" and the last one released "up"; anything in between is a "move" with other `buttons`.
 */
function mouse(...events) {
  const page = openPage();
  page.connect();
  for (const [type, button, buttons] of events) {
    page.$('#stage').fire('pointer' + type, { pointerType: 'mouse', pointerId: 1, button, buttons, clientX: 400, clientY: 200 });
  }
  return page.heard().filter((m) => m.t !== 'mm').map((m) => m.t + ' ' + m.b);
}

test('left, middle and right click', () => {
  assert.deepStrictEqual(mouse(['down', 0, 1], ['move', -1, 1], ['up', 0, 0]), ['md left', 'mu left']);
  assert.deepStrictEqual(mouse(['down', 1, 4], ['up', 1, 0]), ['md middle', 'mu middle']);
  assert.deepStrictEqual(mouse(['down', 2, 2], ['up', 2, 0]), ['md right', 'mu right']);
});

test('two buttons that overlap are both released', () => {
  assert.deepStrictEqual(mouse(['down', 0, 1], ['move', 2, 3], ['move', 0, 2], ['up', 2, 0]), ['md left', 'md right', 'mu left', 'mu right']);
});

test('the Back and Forward buttons are not a left click', () => {
  assert.deepStrictEqual(mouse(['down', 3, 8], ['up', 3, 0]), []);
  assert.deepStrictEqual(mouse(['down', 4, 16], ['up', 4, 0]), []);
});

test('a button held down before the pointer came in does nothing', () => {
  assert.deepStrictEqual(mouse(['move', -1, 1], ['up', 0, 0]), []);
});
