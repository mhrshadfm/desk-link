'use strict';
const test = require('node:test');
const assert = require('node:assert');
const { openPage } = require('./page.js');

test('after a PIN change the newly typed PIN is used, not the remembered one', () => {
  const page = openPage({
    store: {
      settings: { helpSeen: true },
      conn: { host: '192.168.1.20', port: 47800, pin: '111111', id: 'pc1', name: 'My PC' },
      pins: { pc1: '111111', pc2: '999999' },
      pcs: { pc1: { name: 'My PC', host: '192.168.1.20', port: 47800 } },
    },
  });
  page.wait(1);
  page.pc({ t: 'hello', id: 'pc1' });
  assert.strictEqual(page.heard()[0].pin, '111111');
  page.pc({ t: 'auth_fail', reason: 'pin' });

  page.$('#pinInput').value = '222222';
  page.window.__deskLink.onDiscover([{ id: 'pc1', name: 'My PC', host: '192.168.1.20', port: 47800 }]);
  page.$('#found').children.pop().click();
  page.wait(1);
  page.pc({ t: 'hello', id: 'pc1' });
  assert.strictEqual(page.heard()[0].pin, '222222');
  assert.strictEqual(page.phone.store.pins.pc2, '999999');
});

test('being blocked does not forget the PIN', () => {
  const page = openPage({ store: { pins: { pc1: '111111' } } });
  page.dial('333333');
  page.pc({ t: 'auth_fail', reason: 'blocked' });
  assert.strictEqual(page.phone.store.pins.pc1, '111111');
});
