'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { openPage } = require('./page.js');

const list = (title) => ({ t: 'wins', list: [{ h: 1, title, app: 'Player' }, { h: 2, title: 'Notes', app: 'Notes' }] });
const finger = { pointerType: 'touch', pointerId: 1, clientX: 100, clientY: 100 };

function press(page, index) {
  page.$('#dock').children[index].fire('pointerdown', finger);
  page.$('#dock').fire('pointerdown', finger);
}
/** Lifts the finger from whatever element is on the screen at that place now. */
function lift(page, index) {
  page.$('#dock').children[index].fire('pointerup', finger);
  page.window.fire('pointerup', finger);
}

test('a window title that changes during a tap does not lose the tap', () => {
  const page = openPage();
  page.connect();
  page.pc(list('0:01'));
  page.$('#winMenu').classList.add('hidden');
  press(page, 1);
  page.wait(50);
  page.pc(list('0:02'));
  page.wait(50);
  lift(page, 1);
  assert.deepStrictEqual(page.heard(), [{ t: 'win', h: 2, a: 'focus' }]);
  page.wait(1000);
  assert.ok(page.$('#winMenu').classList.contains('hidden'), 'the menu for holding an app must stay closed');
  assert.strictEqual(page.$('#dock').children[0].title, '0:02', 'the change shows up after the tap');
});

test('holding an app still opens its menu', () => {
  const page = openPage();
  page.connect();
  page.pc(list('0:01'));
  page.$('#winMenu').classList.add('hidden');
  press(page, 1);
  page.wait(500);
  assert.ok(!page.$('#winMenu').classList.contains('hidden'));
  lift(page, 1);
  assert.deepStrictEqual(page.heard(), []);
});
