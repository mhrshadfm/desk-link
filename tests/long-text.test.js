'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { openPage } = require('./page.js');

const PC_TYPES_AT_MOST = 4000; // characters in one message, see "text" in pc/server.py
const PC_COPIES_AT_MOST = 200000; // see "clip_set"

function sendClipboard(text) {
  const page = openPage({ clipboard: text });
  page.connect();
  page.$('#keysRow').children.find((key) => key.textContent === 'Phone clipboard → PC').click();
  return new Promise((done) => { setImmediate(() => done({ sent: page.heard(), said: page.$('#toast').textContent })); });
}

test('a long text pasted into the keyboard field arrives whole', () => {
  const page = openPage();
  page.connect();
  page.$('#kbBtn').click();
  page.heard();
  const text = 'first line\n' + '😀b'.repeat(5000);
  page.$('#kbInput').value += text;
  page.$('#kbInput').fire('input');
  const sent = page.heard();
  assert.strictEqual(sent.map((m) => (m.t === 'text' ? m.s : '\n')).join(''), text);
  for (const m of sent.filter((x) => x.t === 'text')) {
    assert.ok([...m.s].length <= PC_TYPES_AT_MOST);
    assert.ok(m.s.isWellFormed(), 'an emoji was cut in half');
  }
});

test('a clipboard the PC would cut off is not sent, and the phone says so', async () => {
  const fits = 'x'.repeat(PC_COPIES_AT_MOST);
  assert.deepStrictEqual((await sendClipboard(fits)).sent, [{ t: 'clip_set', s: fits }]);
  const { sent, said } = await sendClipboard(fits + 'x');
  assert.deepStrictEqual(sent, []);
  assert.match(said, /too long/i);
});
