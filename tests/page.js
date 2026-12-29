// Runs web/app.js with a pretend page, phone and PC, so that its logic can be tested without a browser.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SOURCE = path.join(__dirname, '..', 'web', 'app.js');

class Element {
  constructor() {
    this.listeners = {};
    this.dataset = {};
    this.style = { setProperty() {} };
    this.value = this.textContent = this.innerHTML = this.className = '';
    this.clientWidth = 800;
    this.clientHeight = 400;
    const names = new Set();
    this.classList = {
      add: (c) => names.add(c),
      remove: (c) => names.delete(c),
      contains: (c) => names.has(c),
      toggle: (c, on) => ((on === undefined ? !names.has(c) : on) ? names.add(c) : names.delete(c)),
    };
  }
  get innerHTML() { return this.html; }
  set innerHTML(html) { this.html = html; this.children = []; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  fire(type, event) {
    const e = Object.assign({ target: this, prevented: false, stopPropagation() {}, preventDefault() { this.prevented = true; } }, event);
    (this.listeners[type] || []).forEach((fn) => fn(e));
    return e;
  }
  click() { this.fire('click'); }
  appendChild(el) { this.children.push(el); return el; }
  remove() {}
  closest() { return null; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 800, height: 400 }; }
  getContext() { return { drawImage() {} }; }
  focus() {}
  blur() {}
  setSelectionRange() {}
  setPointerCapture() {}
}

/** Opens the page as the Android app does. `store` is what the phone has saved, `clipboard` what it has copied. */
function openPage({ store = {}, clipboard = '' } = {}) {
  const elements = {};
  const $ = (id) => (elements[id] = elements[id] || new Element());
  const sockets = [];
  const phone = { clipboard, store };
  let timers = [];
  let time = 0;

  class FakeSocket {
    constructor(url) { this.url = url; this.readyState = 1; this.sent = []; sockets.push(this); }
    send(text) { this.sent.push(JSON.parse(text)); }
    close() { this.readyState = 3; }
  }
  const document = Object.assign(new Element(), {
    hidden: false,
    body: new Element(),
    documentElement: new Element(),
    querySelector: $,
    createElement: () => new Element(),
  });
  const window = Object.assign(new Element(), {
    innerWidth: 800,
    innerHeight: 400,
    devicePixelRatio: 2,
    DeskLinkNative: {
      storageGet: () => JSON.stringify(phone.store),
      storageSet: (json) => { phone.store = JSON.parse(json); },
      getClipboard: () => phone.clipboard,
      setClipboard: (text) => { phone.clipboard = text; },
      deviceName: () => 'Test phone',
      setConnected() {},
      setOrientation() {},
      vibrate() {},
      discover() {},
    },
  });
  vm.runInNewContext(fs.readFileSync(SOURCE, 'utf8'), {
    window,
    document,
    location: { protocol: 'file:', hostname: '' },
    navigator: { userAgent: 'test' },
    screen: { width: 800, height: 400 },
    performance: { now: () => time },
    WebSocket: FakeSocket,
    ResizeObserver: class { observe() {} },
    requestAnimationFrame() {},
    setInterval() {},
    setTimeout: (fn, ms) => { const id = {}; timers.push({ id, fn, at: time + (ms || 0) }); return id; },
    clearTimeout: (id) => { timers = timers.filter((t) => t.id !== id); },
    console,
  });

  const page = {
    $,
    phone,
    window,
    /** Lets time pass and runs what was due. */
    wait(ms) {
      const end = time + ms;
      for (;;) {
        const next = timers.filter((t) => t.at <= end).sort((a, b) => a.at - b.at)[0];
        if (!next) break;
        timers = timers.filter((t) => t !== next);
        time = next.at;
        next.fn();
      }
      time = end;
    },
    get socket() { return sockets[sockets.length - 1]; },
    /** What the PC says to the phone. */
    pc(message) { page.socket.onmessage({ data: JSON.stringify(message) }); },
    /** What the phone said to the PC since the last call. */
    heard() { return page.socket.sent.splice(0); },
    /** Types an address and a PIN and taps Connect; the PC with this ID answers. */
    dial(pin, id = 'pc1') {
      $('#hostInput').value = '192.168.1.20';
      $('#pinInput').value = pin;
      $('#connectBtn').click();
      page.wait(1);
      page.pc({ t: 'hello', id });
    },
    connect() {
      page.dial('123456');
      page.pc({ t: 'auth_ok', id: 'pc1', name: 'My PC', mons: [{ i: 0, w: 1920, h: 1080 }], mon: 0 });
      page.heard();
    },
  };
  return page;
}

module.exports = { openPage };
