/* Desk Link phone client — runs inside the Android app (WebView) and in any
   browser opened at http://<pc-ip>:47800 */
(() => {
'use strict';

const $ = (s) => document.querySelector(s);
const native = window.DeskLinkNative || null;
if (native) document.body.classList.add('native');
const DEFAULT_PORT = 47800;
const VERSION = '1.1.0';
const servedByPC = /^https?:$/.test(location.protocol) && !!location.hostname;

// ------------------------------------------------------------------ storage
function loadStore() {
  try {
    const raw = native && native.storageGet ? native.storageGet() : localStorage.getItem('desklink');
    return JSON.parse(raw || '{}');
  } catch (e) { return {}; }
}
const saved = loadStore();
const settings = Object.assign({
  mode: 'touch', quality: 'high', res: 'auto', fps: '30', orient: 'auto',
  stats: 'off', speed: 1.0, helpSeen: false, away: 'save',
}, saved.settings || {});
// host = home address, remote = the PC's Tailscale address (works from any network)
const conn = Object.assign({ host: '', port: DEFAULT_PORT, pin: '', id: '', name: '', remote: '' }, saved.conn || {});
const pins = Object.assign({}, saved.pins || {});
const pcs = Object.assign({}, saved.pcs || {}); // PCs used before, by ID
function persist() {
  const data = JSON.stringify({ settings, conn, pins, pcs });
  try {
    if (native && native.storageSet) native.storageSet(data);
    else localStorage.setItem('desklink', data);
  } catch (e) { /* private mode */ }
}

// ------------------------------------------------------------------ helpers
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const now = () => performance.now();
function buzz(ms) {
  try { if (native) native.vibrate(ms); else if (navigator.vibrate) navigator.vibrate(ms); } catch (e) { /* ignore */ }
}
let toastTimer = 0;
function toast(text, ms) {
  const t = $('#toast');
  t.textContent = text;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), ms || 2200);
}
function deviceName() {
  try { if (native) return native.deviceName(); } catch (e) { /* ignore */ }
  const ua = navigator.userAgent;
  const m = ua.match(/Android [\d.]+; ([^;)]+)/);
  return m ? m[1].trim() : (/(Windows|Mac|Linux)/.exec(ua) || ['Browser'])[0];
}
function hashColor(s) {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return 'hsl(' + (Math.abs(h) % 360) + ' 55% 48%)';
}
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// ------------------------------------------------------------------ elements
const stage = $('#stage');
const view = $('#view');
const canvas = $('#screen');
const ctx = canvas.getContext('2d', { alpha: false });
const cursorEl = $('#cursor');
const dock = $('#dock');
const kb = $('#kbInput');

// ================================================================== CONNECTION
let ws = null;
let gen = 0;            // increments on every new socket, guards stale callbacks
let want = false;       // user wants to be connected
let authed = false;
let everAuthed = false; // at least once since the user pressed connect
let attempts = 0;
let lastMsg = 0;
let reconnectTimer = 0;
let rtt = 0;
let mons = [];
let curMon = 0;
let racing = [];        // sockets still trying to reach the PC
let raceTimers = [];
let away = false;       // connected through Tailscale instead of the home network
let toldAway = false;
let wrongPc = false;    // a different PC answered at the saved address
let pcId = '';          // the PC that is checking the PIN

const isRemote = (h) => /^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./.test(h) || /\.ts\.net$/i.test(h);

function wsUrl(h) {
  const host = h.includes(':') && !h.startsWith('[') ? '[' + h + ']' : h;
  return 'ws://' + host + ':' + (conn.port || DEFAULT_PORT) + '/ws';
}

function startSession() {
  want = true;
  everAuthed = false;
  attempts = 0;
  wrongPc = false;
  showRemote();
  setStatus('Connecting to ' + (conn.name || conn.host) + '…');
  connect();
}

function drop(s) {
  if (!s) return;
  s.onopen = s.onclose = s.onmessage = s.onerror = null;
  try { s.close(); } catch (e) { /* ignore */ }
}
function dropRace(keep) {
  raceTimers.forEach(clearTimeout);
  raceTimers = [];
  racing.forEach((s) => { if (s !== keep) drop(s); });
  racing = [];
}

// Tries the home address and the Tailscale address together; the first one where our PC answers is used.
function connect() {
  clearTimeout(reconnectTimer);
  dropRace();
  drop(ws);
  ws = null;
  authed = false;
  const myGen = ++gen;
  const hosts = [conn.host];
  if (!servedByPC && conn.remote && conn.remote !== conn.host) hosts.push(conn.remote);
  let left = hosts.length;
  let strangers = 0;
  const lost = (stranger) => {
    if (myGen !== gen) return;
    if (stranger) strangers++;
    if (--left) return;
    wrongPc = strangers === hosts.length;
    scheduleReconnect();
  };
  hosts.forEach((h, i) => raceTimers.push(setTimeout(() => dial(h, myGen, lost), i * 600))); // home gets a head start
}

function dial(host, myGen, lost) {
  let sock;
  try { sock = new WebSocket(wsUrl(host)); } catch (e) { lost(); return; }
  racing.push(sock);
  sock.binaryType = 'arraybuffer';
  const fail = (stranger) => {
    clearTimeout(giveUp);
    drop(sock);
    racing = racing.filter((s) => s !== sock);
    lost(stranger);
  };
  const giveUp = setTimeout(() => fail(false), isRemote(host) ? 9000 : 4500);
  raceTimers.push(giveUp);
  sock.onclose = () => fail(false);
  sock.onmessage = (e) => {
    // The PC introduces itself first. Another network can have a device at the same address, and it must not get the PIN.
    let m = null;
    try { m = JSON.parse(e.data); } catch (err) { /* not Desk Link */ }
    if (!m || m.t !== 'hello') { fail(false); return; }
    if (conn.id && m.id !== conn.id) { fail(true); return; }
    dropRace(sock);
    pcId = m.id;
    use(sock, host, myGen);
  };
}

function use(sock, host, myGen) {
  ws = sock;
  lastMsg = now();
  away = isRemote(host);
  sock.send(JSON.stringify({ t: 'auth', pin: conn.pin, device: deviceName(), v: VERSION, cfg: streamCfg() }));
  sock.onmessage = (e) => {
    if (myGen !== gen) return;
    lastMsg = now();
    if (typeof e.data === 'string') {
      let m;
      try { m = JSON.parse(e.data); } catch (err) { return; }
      onJson(m);
    } else {
      onFrame(e.data, myGen);
    }
  };
  sock.onclose = () => {
    if (myGen !== gen) return;
    authed = false;
    if (native) native.setConnected(false);
    if (want) scheduleReconnect();
  };
  sock.onerror = () => { /* onclose follows */ };
}

function scheduleReconnect() {
  clearTimeout(reconnectTimer);
  attempts++;
  if (!everAuthed && attempts >= (conn.remote ? 3 : 4)) {
    want = false;
    const pc = conn.name || conn.host;
    if (wrongPc) {
      conn.id = '';
      conn.remote = '';
      showConnect('A different PC answered at ' + conn.host + '. To use that one, enter its PIN and tap Connect.');
    } else if (conn.remote) {
      showConnect("Can't reach " + pc + '. Make sure Desk Link is running on the PC. If you are away from home, also turn on Tailscale on this phone.', true);
    } else {
      showConnect("Can't reach " + pc + '. Make sure Desk Link is running on the PC. At home, use the same Wi-Fi. To connect from other networks, set up "Use from anywhere" in the PC window first.', isRemote(conn.host));
    }
    return;
  }
  setStatus('Reconnecting…' + (attempts > 2 ? ' (try ' + attempts + ')' : ''), true);
  if (attempts % 3 === 0) discover(true); // the PC's IP may have changed
  const delay = [250, 500, 900, 1500, 2500, 4000][Math.min(attempts - 1, 5)];
  reconnectTimer = setTimeout(connect, delay);
}

function disconnect() {
  want = false;
  clearTimeout(reconnectTimer);
  gen++;
  dropRace();
  drop(ws);
  ws = null;
  authed = false;
  if (native) native.setConnected(false);
}

function send(o) {
  if (ws && authed && ws.readyState === 1) ws.send(JSON.stringify(o));
}

// heartbeat + watchdog
setInterval(() => {
  if (!want || !ws) return;
  if (authed) {
    send({ t: 'ping', ts: now() });
    if (now() - lastMsg > (away ? 15000 : 7000)) connect(); // link is dead; mobile data gets longer, big pictures take a while
  } else if (now() - lastMsg > 12000) {
    connect(); // the PC never answered the login
  }
}, 2000);

function resumeCheck() {
  if (!want) return;
  if (!ws && racing.length) return; // already connecting
  if (!ws || ws.readyState > 1 || (authed && now() - lastMsg > (away ? 6000 : 3500))) {
    attempts = 0;
    connect();
  } else {
    send({ t: 'refresh' });
  }
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) resumeCheck(); });

function rememberPc() {
  pcs[conn.id] = { name: conn.name, host: conn.host, port: conn.port, remote: conn.remote };
  persist();
}

function onJson(m) {
  switch (m.t) {
    case 'auth_ok':
      authed = true;
      everAuthed = true;
      attempts = 0;
      conn.id = m.id;
      conn.name = m.name;
      pins[m.id] = conn.pin;
      if (m.remote) conn.remote = m.remote;
      rememberPc();
      mons = m.mons || [];
      curMon = m.mon || 0;
      buildMonitors();
      setStatus(null);
      if (away !== toldAway && !servedByPC) toast(away ? 'Connected through Tailscale' : 'Connected on your home network');
      toldAway = away;
      $('#menuTitle').textContent = m.name || 'Settings';
      if (native) native.setConnected(true);
      if (!settings.helpSeen) showHelp();
      break;
    case 'remote':
      conn.remote = m.host;
      rememberPc();
      break;
    case 'auth_fail':
      want = false;
      if (m.reason === 'blocked') {
        showConnect('Too many wrong PINs. Wait 2 minutes, then try again.');
      } else {
        conn.pin = '';
        delete pins[pcId]; // it has a new one, so the old one must not be tried again
        persist();
        showConnect('Wrong PIN. Use the PIN shown in the Desk Link window on your PC.');
      }
      break;
    case 'c':
      cur.x = m.x; cur.y = m.y; cur.v = m.v; cur.s = m.s || 'arrow';
      drawCursor();
      if (zoomState.s > 1.01 && (settings.mode === 'trackpad' || (G && G.drag))) ensureVisible(cur.x, cur.y);
      break;
    case 'wins':
      wins = m.list || [];
      renderWindows();
      break;
    case 'icon':
      icons[m.k] = m.d;
      renderWindows();
      break;
    case 'mon':
      mons = m.list || mons;
      curMon = m.i || 0;
      buildMonitors();
      break;
    case 'pong':
      rtt = Math.round(now() - m.ts);
      break;
    case 'clip':
      setPhoneClipboard(m.s || '');
      break;
    case 'toast':
      toast(m.s);
      break;
  }
}

// ================================================================== FRAMES
let drawChain = Promise.resolve();
let statFrames = 0;
let statBytes = 0;
let frameW = 0;
let frameH = 0;

function onFrame(buf, myGen) {
  statBytes += buf.byteLength;
  const dv = new DataView(buf);
  if (dv.getUint8(0) !== 1) return;
  const W = dv.getUint16(5, true);
  const H = dv.getUint16(7, true);
  const n = dv.getUint16(9, true);
  let off = 11;
  const rects = [];
  for (let i = 0; i < n; i++) {
    const x = dv.getUint16(off, true);
    const y = dv.getUint16(off + 2, true);
    const len = dv.getUint32(off + 8, true);
    off += 12;
    rects.push({ x, y, blob: new Blob([new Uint8Array(buf, off, len)], { type: 'image/jpeg' }) });
    off += len;
  }
  const decoded = Promise.all(rects.map((r) => createImageBitmap(r.blob).catch(() => null)));
  drawChain = drawChain.then(() => decoded).then((bitmaps) => {
    if (W !== frameW || H !== frameH) {
      frameW = W; frameH = H;
      canvas.width = W; canvas.height = H;
      layout();
    }
    for (let i = 0; i < bitmaps.length; i++) {
      const b = bitmaps[i];
      if (!b) continue;
      ctx.drawImage(b, rects[i].x, rects[i].y);
      if (b.close) b.close();
    }
    statFrames++;
  }).catch(() => {}).then(() => {
    if (myGen === gen) send({ t: 'ack' });
  });
}

setInterval(() => {
  if (settings.stats === 'on' && authed) {
    $('#stats').textContent = rtt + ' ms · ' + statFrames + ' fps · ' + (statBytes / 1048576).toFixed(2) + ' MB/s · ' + frameW + '×' + frameH + (away ? ' · away' : '');
  }
  statFrames = 0;
  statBytes = 0;
}, 1000);

function streamCfg() {
  const dpr = window.devicePixelRatio || 1;
  const a = Math.round(Math.max(screen.width, screen.height) * dpr);
  const b = Math.round(Math.min(screen.width, screen.height) * dpr);
  let maxw = a;
  let maxh = b;
  if (settings.res === 'full') { maxw = 7680; maxh = 4320; }
  else if (settings.res === 'saver') { maxw = Math.round(a / 2); maxh = Math.round(b / 2); }
  let q = { low: 45, medium: 62, high: 78, best: 90 }[settings.quality] || 78;
  let fps = +settings.fps || 30;
  if (away && settings.away === 'save') { // smaller pictures for mobile data and slow home upload
    maxw = Math.min(maxw, Math.round(a / 1.5));
    maxh = Math.min(maxh, Math.round(b / 1.5));
    q = Math.min(q, 50);
    fps = Math.min(fps, 20);
  }
  return { maxw: Math.max(640, maxw), maxh: Math.max(360, maxh), q, fps, mon: curMon };
}
function sendCfg() { send(Object.assign({ t: 'cfg' }, streamCfg())); }

// ================================================================== VIEW / ZOOM
const base = { x: 0, y: 0, w: 0, h: 0 };
const zoomState = { s: 1, tx: 0, ty: 0 };

function sizeRail(ar) {
  // In landscape a 16:9 PC screen leaves spare width on a 20:9 phone: give it to the app bar.
  const remote = $('#remote');
  if (window.innerWidth > window.innerHeight) {
    const spare = window.innerWidth - stage.clientHeight * ar;
    const rail = clamp(Math.floor(spare), 64, 132);
    document.documentElement.style.setProperty('--rail', rail + 'px');
    remote.classList.toggle('wide-rail', rail >= 116);
  } else {
    document.documentElement.style.setProperty('--rail', '64px');
    remote.classList.remove('wide-rail');
  }
}
function layout() {
  const ar = (frameW || 16) / (frameH || 9);
  sizeRail(ar);
  const sw = stage.clientWidth;
  const sh = stage.clientHeight;
  if (!sw || !sh) return;
  let w = sw;
  let h = sw / ar;
  if (h > sh) { h = sh; w = sh * ar; }
  base.w = w; base.h = h;
  view.style.width = w + 'px';
  view.style.height = h + 'px';
  clampZoom();
  applyView();
}
function clampZoom() {
  const sw = stage.clientWidth;
  const sh = stage.clientHeight;
  const cw = base.w * zoomState.s;
  const ch = base.h * zoomState.s;
  zoomState.tx = cw <= sw ? (sw - cw) / 2 : clamp(zoomState.tx, sw - cw, 0);
  zoomState.ty = ch <= sh ? (sh - ch) / 2 : clamp(zoomState.ty, sh - ch, 0);
}
function applyView() {
  view.style.transform = 'translate(' + zoomState.tx + 'px,' + zoomState.ty + 'px) scale(' + zoomState.s + ')';
  $('#zoomReset').classList.toggle('hidden', zoomState.s <= 1.01);
  drawCursor();
}
function resetZoom() { zoomState.s = 1; clampZoom(); applyView(); }
function ensureVisible(nx, ny) {
  const px = zoomState.tx + nx * base.w * zoomState.s;
  const py = zoomState.ty + ny * base.h * zoomState.s;
  const sw = stage.clientWidth;
  const sh = stage.clientHeight;
  const m = 48;
  if (px < m) zoomState.tx += m - px; else if (px > sw - m) zoomState.tx -= px - (sw - m);
  if (py < m) zoomState.ty += m - py; else if (py > sh - m) zoomState.ty -= py - (sh - m);
  clampZoom();
  applyView();
}
new ResizeObserver(layout).observe(stage);
window.addEventListener('resize', layout);

// ------------------------------------------------------------------ cursor
const cur = { x: 0.5, y: 0.5, v: false, s: 'arrow' };
const HOT = { arrow: [2, 1.5], wait: [2, 1.5], progress: [2, 1.5], text: [11, 11], hand: [8, 2] };
function drawCursor() {
  const cls = cur.v ? cur.s : 'hide';
  if (cursorEl.className !== cls) cursorEl.className = cls;
  if (!cur.v) return;
  const hot = HOT[cur.s] || (cur.s === 'cross' || cur.s === 'move' || cur.s === 'no' ? [2, 1.5] : [11, 11]);
  cursorEl.style.left = (cur.x * 100) + '%';
  cursorEl.style.top = (cur.y * 100) + '%';
  cursorEl.style.transform = 'scale(' + (1 / zoomState.s) + ') translate(' + (-hot[0]) + 'px,' + (-hot[1]) + 'px)';
}

// ================================================================== INPUT
const out = { mm: null, mr: { dx: 0, dy: 0 }, wh: { dx: 0, dy: 0 } };
function flush() {
  if (out.mm) { send({ t: 'mm', x: out.mm.x, y: out.mm.y }); out.mm = null; }
  const rx = Math.trunc(out.mr.dx);
  const ry = Math.trunc(out.mr.dy);
  if (rx || ry) { send({ t: 'mr', dx: rx, dy: ry }); out.mr.dx -= rx; out.mr.dy -= ry; }
  const wy = Math.trunc(out.wh.dy);
  const wx = Math.trunc(out.wh.dx);
  if (wy || wx) { send({ t: 'wheel', dy: wy, dx: wx }); out.wh.dy -= wy; out.wh.dx -= wx; }
}
function sendNow(o) { flush(); send(o); }
(function tick() { flush(); requestAnimationFrame(tick); })();

function toNorm(cx, cy) {
  const r = canvas.getBoundingClientRect();
  return { x: clamp((cx - r.left) / r.width, 0, 0.9999), y: clamp((cy - r.top) / r.height, 0, 0.9999) };
}
function pcWidth() { const m = mons[curMon]; return m ? m.w : 1920; }
function trackGain() { return settings.speed * 1.15 * pcWidth() / Math.max(1, stage.clientWidth) / zoomState.s; }

const P = new Map();
let G = null;
let lastTap = null;
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });

// Keeps the phone keyboard open and stops ghost mouse events — but let real buttons on the stage get their taps.
stage.addEventListener('touchstart', (e) => { if (!e.target.closest('button, .status')) e.preventDefault(); }, { passive: false });
stage.addEventListener('contextmenu', (e) => e.preventDefault());
stage.addEventListener('pointerdown', onDown);
stage.addEventListener('pointermove', onMove);
stage.addEventListener('pointerup', onUp);
stage.addEventListener('pointercancel', onCancel);
stage.addEventListener('wheel', onWheel, { passive: false });

function onDown(e) {
  if (e.target.closest('button, .status')) return;
  if (e.pointerType === 'mouse') { mouseDown(e); return; }
  P.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (P.size === 1) startOne(e.clientX, e.clientY);
  else if (P.size === 2) startTwo();
  else { abortGesture(); G = { kind: 'ignore' }; }
}
function onMove(e) {
  if (e.pointerType === 'mouse') { mouseMove(e); return; }
  const p = P.get(e.pointerId);
  if (!p) return;
  p.x = e.clientX; p.y = e.clientY;
  if (!G) return;
  if (G.kind === 'one') moveOne(p);
  else if (G.kind === 'two' && P.size === 2) moveTwo();
}
function onUp(e) {
  if (e.pointerType === 'mouse') { mouseUp(e); return; }
  if (!P.has(e.pointerId)) return;
  P.delete(e.pointerId);
  if (G && G.kind === 'one') upOne();
  else if (G && G.kind === 'two') upTwo();
  if (P.size === 0) G = null;
}
function onCancel(e) {
  if (e.pointerType === 'mouse') return;
  P.delete(e.pointerId);
  abortGesture();
  G = P.size ? { kind: 'ignore' } : null;
}
function abortGesture() {
  if (G && G.timer) clearTimeout(G.timer);
  if (G && G.drag) { flush(); send({ t: 'mu', b: 'left' }); }
}

// ---- one finger
function startOne(x, y) {
  const t = now();
  G = { kind: 'one', sx: x, sy: y, lx: x, ly: y, t0: t, lt: t, moved: false, drag: false, consumed: false, hold: false };
  G.timer = setTimeout(onLongPress, settings.mode === 'touch' ? 550 : 420);
}
function onLongPress() {
  if (!G || G.kind !== 'one' || G.moved) return;
  buzz(25);
  if (settings.mode === 'touch') {
    const n = toNorm(G.sx, G.sy);
    sendNow({ t: 'click', b: 'right', x: n.x, y: n.y });
    G.consumed = true;
  } else {
    G.hold = true; // trackpad: hold + slide = drag, hold + release = right click
  }
}
function moveOne(p) {
  const t = now();
  const dx = p.x - G.lx;
  const dy = p.y - G.ly;
  const dt = Math.max(1, t - G.lt);
  if (!G.moved && Math.hypot(p.x - G.sx, p.y - G.sy) > (settings.mode === 'touch' ? 9 : 5)) {
    G.moved = true;
    clearTimeout(G.timer);
    if (settings.mode === 'touch' && !G.consumed) {
      const n = toNorm(G.sx, G.sy);
      sendNow({ t: 'md', b: 'left', x: n.x, y: n.y });
      G.drag = true;
    } else if (settings.mode === 'trackpad' && G.hold) {
      sendNow({ t: 'md', b: 'left' });
      G.drag = true;
    }
  }
  if (G.moved && !G.consumed) {
    if (settings.mode === 'touch') {
      if (G.drag) out.mm = toNorm(p.x, p.y);
    } else {
      const v = Math.hypot(dx, dy) / dt;
      const gain = trackGain() * (0.65 + Math.min(v, 3) * 0.6);
      out.mr.dx += dx * gain;
      out.mr.dy += dy * gain;
    }
  }
  G.lx = p.x; G.ly = p.y; G.lt = t;
}
function upOne() {
  clearTimeout(G.timer);
  if (G.drag) {
    flush();
    if (settings.mode === 'touch') {
      const n = toNorm(G.lx, G.ly);
      send({ t: 'mu', b: 'left', x: n.x, y: n.y });
    } else {
      send({ t: 'mu', b: 'left' });
    }
  } else if (!G.moved && !G.consumed) {
    if (settings.mode === 'trackpad') {
      sendNow({ t: 'click', b: G.hold ? 'right' : 'left' });
      buzz(8);
    } else if (now() - G.t0 < 550) {
      tapAt(G.sx, G.sy);
    }
  }
}
function tapAt(x, y) {
  const t = now();
  let n = toNorm(x, y);
  // Fingers never land twice on the same pixel; reuse the first tap's spot so Windows sees a double click.
  if (lastTap && t - lastTap.t < 450 && Math.hypot(x - lastTap.x, y - lastTap.y) < 30) n = lastTap.n;
  sendNow({ t: 'click', b: 'left', x: n.x, y: n.y });
  lastTap = { x, y, t, n };
  buzz(8);
}

// ---- two fingers: pinch-zoom or scroll, quick tap = right click
function startTwo() {
  if (G && G.kind === 'one') {
    clearTimeout(G.timer);
    if (G.drag) { flush(); send({ t: 'mu', b: 'left' }); }
  }
  const [a, b] = [...P.values()];
  const c = mid(a, b);
  G = { kind: 'two', t0: now(), d0: dist(a, b), c0: c, cl: c, mode: null, s0: zoomState.s, tx0: zoomState.tx, ty0: zoomState.ty };
}
function moveTwo() {
  const [a, b] = [...P.values()];
  const d = dist(a, b);
  const c = mid(a, b);
  if (!G.mode) {
    if (Math.abs(d - G.d0) > 28) {
      G.mode = 'pinch';
      G.d0 = d; G.c0 = c; G.s0 = zoomState.s; G.tx0 = zoomState.tx; G.ty0 = zoomState.ty;
    } else if (Math.hypot(c.x - G.c0.x, c.y - G.c0.y) > 12) {
      G.mode = 'scroll';
      G.cl = c;
    }
  }
  if (G.mode === 'pinch') {
    const sr = stage.getBoundingClientRect();
    const s = clamp(G.s0 * d / G.d0, 1, 6);
    const px = (G.c0.x - sr.left - G.tx0) / G.s0;
    const py = (G.c0.y - sr.top - G.ty0) / G.s0;
    zoomState.s = s;
    zoomState.tx = (c.x - sr.left) - px * s;
    zoomState.ty = (c.y - sr.top) - py * s;
    clampZoom();
    applyView();
  } else if (G.mode === 'scroll') {
    out.wh.dy += (c.y - G.cl.y) * 4;
    out.wh.dx -= (c.x - G.cl.x) * 4;
    G.cl = c;
  }
}
function upTwo() {
  if (!G.mode && now() - G.t0 < 350) {
    buzz(20);
    if (settings.mode === 'touch') {
      const n = toNorm(G.c0.x, G.c0.y);
      sendNow({ t: 'click', b: 'right', x: n.x, y: n.y });
    } else {
      sendNow({ t: 'click', b: 'right' });
    }
  }
  G = { kind: 'ignore' };
}

// ---- real mouse (when the client is opened in a desktop browser)
// Browsers report only the first button pressed as "down" and the last one released as "up", so compare which are held.
const MB = [[1, 'left'], [2, 'right'], [4, 'middle']]; // Back and Forward stay with the browser
let held = 0;
function mouseButtons(e) {
  const n = toNorm(e.clientX, e.clientY);
  for (const [bit, b] of MB) {
    if ((e.buttons ^ held) & bit) sendNow({ t: e.buttons & bit ? 'md' : 'mu', b, x: n.x, y: n.y });
  }
  held = e.buttons & 7;
}
function mouseDown(e) {
  stage.setPointerCapture(e.pointerId);
  mouseButtons(e);
}
function mouseMove(e) {
  out.mm = toNorm(e.clientX, e.clientY);
  if (held) mouseButtons(e);
}
function mouseUp(e) { if (held) mouseButtons(e); }
function onWheel(e) {
  e.preventDefault();
  const k = e.deltaMode === 1 ? 40 : 1.2;
  out.wh.dy -= e.deltaY * k;
  out.wh.dx += e.deltaX * k;
}

$('#zoomReset').addEventListener('click', resetZoom);

// ================================================================== KEYBOARD
const SENTINEL = '        ';
let prevVal = SENTINEL;
let composing = false;
let kbOpen = false;
const sticky = new Set();

function keysWithMods(k, extra) {
  const mods = new Set(extra || []);
  sticky.forEach((m) => mods.add(m));
  send({ t: 'key', k, mods: [...mods] });
  if (sticky.size) { sticky.clear(); renderSticky(); }
}
function typeText(s) {
  if (!s) return;
  if (sticky.size) { // goes with the first character only
    const [ch] = s;
    keysWithMods(ch === '\n' ? 'enter' : ch === ' ' ? 'space' : ch.toLowerCase());
    typeText(s.slice(ch.length));
    return;
  }
  const parts = s.split('\n');
  parts.forEach((part, i) => {
    for (const piece of part.match(/.{1,4000}/gsu) || []) send({ t: 'text', s: piece }); // the PC types at most 4000 characters per message
    if (i < parts.length - 1) send({ t: 'key', k: 'enter' });
  });
}
function resetKb() { kb.value = SENTINEL; prevVal = SENTINEL; try { kb.setSelectionRange(SENTINEL.length, SENTINEL.length); } catch (e) { /* ignore */ } }
// What one Backspace deletes on the PC: an emoji goes as a whole, however many characters it is made of.
const STEPS = /\p{RI}\p{RI}|\p{Emoji}(?:\p{EMod}|\uFE0F\u20E3?)?(?:\u200D\p{Emoji}(?:\p{EMod}|\uFE0F)?)*|[^]/gu;
function syncKb() {
  const v = kb.value;
  if (v === prevVal) return;
  const was = prevVal.match(STEPS) || [];
  const is = v.match(STEPS) || [];
  let i = 0;
  while (i < is.length && i < was.length && is[i] === was[i]) i++;
  for (let k = i; k < was.length; k++) keysWithMods('backspace');
  typeText(is.slice(i).join(''));
  prevVal = v;
  if (!composing && (v.length < 4 || v.length > 80 || v.endsWith('\n'))) resetKb();
}
kb.addEventListener('compositionstart', () => { composing = true; });
kb.addEventListener('compositionend', () => { composing = false; syncKb(); });
kb.addEventListener('input', syncKb);
const KEYMAP = {
  ArrowLeft: 'left', ArrowRight: 'right', ArrowUp: 'up', ArrowDown: 'down', Escape: 'esc', Tab: 'tab',
  Delete: 'delete', Home: 'home', End: 'end', PageUp: 'pageup', PageDown: 'pagedown', Insert: 'insert',
};
kb.addEventListener('keydown', (e) => {
  let k = KEYMAP[e.key] || (/^F\d{1,2}$/.test(e.key) ? e.key.toLowerCase() : null);
  const mods = [];
  if (e.ctrlKey) mods.push('ctrl');
  if (e.altKey) mods.push('alt');
  if (e.metaKey) mods.push('win');
  if (!k && mods.length && e.key && e.key.length === 1) k = e.key.toLowerCase();
  if (!k && mods.length && (e.key === 'Backspace' || e.key === 'Enter')) k = e.key.toLowerCase();
  if (k) {
    if (e.shiftKey) mods.push('shift');
    e.preventDefault();
    keysWithMods(k, mods);
  }
});

function openKeyboard() {
  kbOpen = true;
  $('#keys').classList.remove('hidden');
  $('#kbBtn').classList.add('on');
  resetKb();
  kb.blur();
  kb.focus();
  layout();
}
function closeKeyboard() {
  kbOpen = false;
  $('#keys').classList.add('hidden');
  $('#kbBtn').classList.remove('on');
  kb.blur();
  layout();
}
$('#kbBtn').addEventListener('click', () => (kbOpen ? closeKeyboard() : openKeyboard()));

const FKEYS = Array.from({ length: 12 }, (_, i) => ({ l: 'F' + (i + 1), k: 'f' + (i + 1) }));
const KEYS = [
  { l: 'Esc', k: 'esc' }, { l: 'Tab', k: 'tab' },
  { l: 'Ctrl', mod: 'ctrl' }, { l: 'Alt', mod: 'alt' }, { l: 'Shift', mod: 'shift' }, { l: '⊞ Win', mod: 'win' }, '|',
  { l: '←', k: 'left' }, { l: '↑', k: 'up' }, { l: '↓', k: 'down' }, { l: '→', k: 'right' }, '|',
  { l: '⌫', k: 'backspace' }, { l: 'Del', k: 'delete' }, { l: 'Enter ↵', k: 'enter' }, '|',
  { l: 'Copy', k: 'c', m: ['ctrl'] }, { l: 'Paste', k: 'v', m: ['ctrl'] }, { l: 'Cut', k: 'x', m: ['ctrl'] },
  { l: 'Undo', k: 'z', m: ['ctrl'] }, { l: 'Redo', k: 'y', m: ['ctrl'] }, { l: 'Select all', k: 'a', m: ['ctrl'] },
  { l: 'Find', k: 'f', m: ['ctrl'] }, { l: 'Save', k: 's', m: ['ctrl'] }, '|',
  { l: 'Home', k: 'home' }, { l: 'End', k: 'end' }, { l: 'PgUp', k: 'pageup' }, { l: 'PgDn', k: 'pagedown' }, '|',
  { l: 'Alt+Tab', k: 'tab', m: ['alt'] }, { l: 'Alt+F4', k: 'f4', m: ['alt'] }, { l: 'Win+D', k: 'd', m: ['win'] },
  { l: 'PrtSc', k: 'printscreen' }, '|',
  ...FKEYS, '|',
  { l: 'Phone clipboard → PC', fn: sendClipboard, cls: 'accent' },
  { l: 'PC clipboard → Phone', fn: () => send({ t: 'clip_get' }), cls: 'accent' },
  { l: 'Show keyboard', fn: () => { kb.blur(); kb.focus(); }, cls: 'accent' },
];
function buildKeys() {
  const row = $('#keysRow');
  row.innerHTML = '';
  for (const d of KEYS) {
    if (d === '|') { const s = document.createElement('span'); s.className = 'k-sep'; row.appendChild(s); continue; }
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'k' + (d.mod ? ' mod' : '') + (d.cls ? ' ' + d.cls : '') + (d.l.length > 5 ? ' wide' : '');
    b.textContent = d.l;
    if (d.mod) b.dataset.mod = d.mod;
    b.addEventListener('click', () => {
      buzz(6);
      if (d.fn) d.fn();
      else if (d.mod) { if (sticky.has(d.mod)) sticky.delete(d.mod); else sticky.add(d.mod); renderSticky(); }
      else keysWithMods(d.k, d.m);
    });
    row.appendChild(b);
  }
  // Keep the phone keyboard open while tapping these buttons.
  $('#keys').addEventListener('mousedown', (e) => e.preventDefault());
}
function renderSticky() {
  document.querySelectorAll('.k.mod').forEach((b) => b.classList.toggle('on', sticky.has(b.dataset.mod)));
}

// ------------------------------------------------------------------ clipboard
async function readPhoneClipboard() {
  try { if (native) return native.getClipboard() || ''; } catch (e) { /* ignore */ }
  try { return await navigator.clipboard.readText(); } catch (e) { return null; }
}
async function sendClipboard() {
  const s = await readPhoneClipboard();
  if (s === null) { toast("Can't read the phone clipboard here"); return; }
  if (!s) { toast('Phone clipboard is empty'); return; }
  if (s.length > 200000) { toast('This text is too long to send. The limit is 200,000 characters.', 4000); return; }
  send({ t: 'clip_set', s });
}
async function setPhoneClipboard(s) {
  if (!s) { toast('There is no text on the PC clipboard'); return; } // a picture or a file: keep what the phone has
  let ok = false;
  try { if (native) { native.setClipboard(s); ok = true; } } catch (e) { /* ignore */ }
  if (!ok) { try { await navigator.clipboard.writeText(s); ok = true; } catch (e) { /* ignore */ } }
  toast(ok ? 'PC clipboard copied to phone' : "Couldn't access the phone clipboard");
}

// ================================================================== APPS (taskbar)
let wins = [];
const icons = {};
let menuWin = null;

function iconNode(w, size) {
  const src = icons[w.ik];
  if (src) {
    const img = document.createElement('img');
    img.src = src;
    img.alt = '';
    return img;
  }
  const d = document.createElement('div');
  d.className = 'letter';
  d.style.background = hashColor(w.app || w.title);
  d.textContent = (w.app || w.title || '?').trim().charAt(0).toUpperCase();
  if (size) d.style.fontSize = size;
  return d;
}

function bindTapHold(el, onTap, onHold) {
  let timer = 0;
  let held = false;
  let sx = 0;
  let sy = 0;
  let active = false;
  el.addEventListener('pointerdown', (e) => {
    active = true; held = false; sx = e.clientX; sy = e.clientY;
    timer = setTimeout(() => { if (active) { held = true; buzz(20); onHold(); } }, 480);
  });
  el.addEventListener('pointermove', (e) => {
    if (active && Math.hypot(e.clientX - sx, e.clientY - sy) > 10) { active = false; clearTimeout(timer); }
  });
  el.addEventListener('pointerup', () => {
    clearTimeout(timer);
    if (active && !held) { buzz(10); onTap(); }
    active = false;
  });
  el.addEventListener('pointercancel', () => { active = false; clearTimeout(timer); });
  el.addEventListener('contextmenu', (e) => e.preventDefault());
}

function winAction(w, a) {
  send({ t: 'win', h: w.h, a });
  if (a === 'focus' || a === 'max') {
    wins.forEach((x) => { x.act = x.h === w.h; if (x.h === w.h) x.min = false; });
    renderWindows();
  }
}

let onDock = false; // a finger is on the dock: drawing it again now would lose the tap
dock.addEventListener('pointerdown', () => { onDock = true; });
['pointerup', 'pointercancel'].forEach((type) => window.addEventListener(type, () => {
  if (!onDock) return;
  onDock = false;
  renderWindows();
}));

function renderWindows() {
  if (onDock) return;
  // dock
  dock.innerHTML = '';
  if (!wins.length) {
    const e = document.createElement('div');
    e.className = 'dock-empty';
    e.textContent = 'No open apps';
    dock.appendChild(e);
  }
  for (const w of wins) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'dock-app' + (w.act ? ' act' : '') + (w.min ? ' min' : '');
    b.title = w.title;
    b.appendChild(iconNode(w));
    const l = document.createElement('span');
    l.className = 'label';
    l.textContent = w.app;
    b.appendChild(l);
    bindTapHold(b, () => winAction(w, 'focus'), () => openWinMenu(w, b));
    dock.appendChild(b);
  }
  // full list in the Apps sheet
  const list = $('#winList');
  list.innerHTML = '';
  if (!wins.length) list.innerHTML = '<p class="muted small" style="padding:8px">No apps are open on the PC.</p>';
  for (const w of wins) {
    const row = document.createElement('div');
    row.className = 'win' + (w.act ? ' act' : '');
    row.appendChild(iconNode(w));
    const meta = document.createElement('div');
    meta.className = 'meta';
    meta.innerHTML = '<div class="title">' + esc(w.title) + '</div><div class="app">' + esc(w.app) + (w.min ? ' · minimized' : '') + '</div>';
    row.appendChild(meta);
    const acts = document.createElement('div');
    acts.className = 'acts';
    acts.innerHTML =
      '<button type="button" data-a="max" aria-label="Maximize"><svg viewBox="0 0 24 24"><rect x="5" y="5" width="14" height="14" rx="2"/></svg></button>' +
      '<button type="button" data-a="min" aria-label="Minimize"><svg viewBox="0 0 24 24"><path d="M6 17h12"/></svg></button>' +
      '<button type="button" data-a="close" class="x" aria-label="Close"><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg></button>';
    acts.addEventListener('click', (e) => {
      const btn = e.target.closest('button');
      if (!btn) return;
      e.stopPropagation();
      buzz(10);
      winAction(w, btn.dataset.a);
      if (btn.dataset.a === 'max') closeSheets();
    });
    row.appendChild(acts);
    row.addEventListener('click', () => { buzz(10); winAction(w, 'focus'); closeSheets(); });
    list.appendChild(row);
  }
}

function openWinMenu(w, anchor) {
  menuWin = w;
  const pop = $('#winMenu');
  $('#winMenuTitle').textContent = w.title;
  pop.classList.remove('hidden');
  $('#backdrop').classList.remove('hidden');
  const r = anchor.getBoundingClientRect();
  const pw = pop.offsetWidth;
  const ph = pop.offsetHeight;
  let left;
  let top;
  if (window.innerWidth > window.innerHeight) { left = r.left - pw - 8; top = r.top + r.height / 2 - ph / 2; }
  else { left = r.left + r.width / 2 - pw / 2; top = r.top - ph - 8; }
  pop.style.left = clamp(left, 8, window.innerWidth - pw - 8) + 'px';
  pop.style.top = clamp(top, 8, window.innerHeight - ph - 8) + 'px';
}
$('#winMenu').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b || !menuWin) return;
  buzz(10);
  winAction(menuWin, b.dataset.a);
  closeSheets();
});

const QUICK = [
  { a: 'start', l: 'Start', i: '<rect x="4" y="4" width="7" height="7"/><rect x="13" y="4" width="7" height="7"/><rect x="4" y="13" width="7" height="7"/><rect x="13" y="13" width="7" height="7"/>' },
  { a: 'desktop', l: 'Desktop', i: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>' },
  { a: 'taskview', l: 'Task view', i: '<rect x="3" y="6" width="8" height="12" rx="1.5"/><rect x="13" y="6" width="8" height="12" rx="1.5"/>' },
  { a: 'explorer', l: 'Files', i: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>' },
  { a: 'taskmgr', l: 'Task Manager', i: '<path d="M3 12h4l3-7 4 14 3-7h4"/>' },
  { a: 'settings', l: 'Settings', i: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"/>' },
  { a: 'voldown', l: 'Volume −', i: '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M17 12h4"/>' },
  { a: 'volup', l: 'Volume +', i: '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M17 12h4M19 10v4"/>' },
  { a: 'mute', l: 'Mute', i: '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M17 10l4 4M21 10l-4 4"/>' },
  { a: 'playpause', l: 'Play/Pause', i: '<path d="M6 5v14l8-7z"/><path d="M17 5v14M20 5v14"/>' },
];
function buildQuick() {
  const q = $('#quick');
  q.innerHTML = '';
  for (const d of QUICK) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'q';
    b.innerHTML = '<svg viewBox="0 0 24 24">' + d.i + '</svg><span>' + d.l + '</span>';
    b.addEventListener('click', () => {
      buzz(10);
      send({ t: 'act', a: d.a });
      if (!/^vol|mute|playpause/.test(d.a)) closeSheets();
    });
    q.appendChild(b);
  }
}

// ================================================================== SHEETS / SETTINGS
function openSheet(id) {
  closeSheets();
  if (kbOpen) closeKeyboard();
  $('#backdrop').classList.remove('hidden');
  $(id).classList.remove('hidden');
  if (id === '#appsSheet') send({ t: 'wins' });
}
function closeSheets() {
  ['#appsSheet', '#menuSheet', '#winMenu'].forEach((s) => $(s).classList.add('hidden'));
  $('#backdrop').classList.add('hidden');
  menuWin = null;
}
function anySheetOpen() {
  return ['#appsSheet', '#menuSheet', '#winMenu'].some((s) => !$(s).classList.contains('hidden'));
}
$('#backdrop').addEventListener('click', closeSheets);
document.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', closeSheets));
$('#appsBtn').addEventListener('click', () => openSheet('#appsSheet'));
$('#menuBtn').addEventListener('click', () => openSheet('#menuSheet'));
$('#modeBtn').addEventListener('click', () => {
  settings.mode = settings.mode === 'touch' ? 'trackpad' : 'touch';
  persist();
  applySettings();
  toast(settings.mode === 'touch' ? 'Touch screen mode — tap where you want to click' : 'Trackpad mode — slide to move the pointer');
});

function applySettings() {
  $('#modeBtn').classList.toggle('trackpad', settings.mode === 'trackpad');
  $('#stats').classList.toggle('hidden', settings.stats !== 'on');
  document.querySelectorAll('.seg[data-setting]').forEach((seg) => {
    const key = seg.dataset.setting;
    seg.querySelectorAll('button').forEach((b) => b.classList.toggle('sel', String(settings[key]) === b.dataset.v));
  });
  $('#speed').value = settings.speed;
  if (native && native.setOrientation) { try { native.setOrientation(settings.orient); } catch (e) { /* ignore */ } }
}
document.querySelectorAll('.seg[data-setting]').forEach((seg) => {
  seg.addEventListener('click', (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    const key = seg.dataset.setting;
    settings[key] = b.dataset.v;
    persist();
    applySettings();
    if (['quality', 'res', 'fps', 'away'].includes(key)) sendCfg();
  });
});
$('#speed').addEventListener('input', (e) => { settings.speed = +e.target.value; persist(); });
function buildMonitors() {
  const seg = $('#monSeg');
  $('#monSetting').classList.toggle('hidden', mons.length < 2);
  seg.innerHTML = '';
  mons.forEach((m, i) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = (m.name || 'Screen ' + (i + 1)) + (m.primary ? ' (main)' : '');
    b.classList.toggle('sel', i === curMon);
    b.addEventListener('click', () => { curMon = i; resetZoom(); sendCfg(); buildMonitors(); });
    seg.appendChild(b);
  });
}
$('#disconnectBtn').addEventListener('click', () => {
  closeSheets();
  disconnect();
  showConnect();
});
$('#helpBtn').addEventListener('click', () => { closeSheets(); showHelp(); });
function showHelp() { $('#help').classList.remove('hidden'); }
$('#helpClose').addEventListener('click', () => {
  $('#help').classList.add('hidden');
  settings.helpSeen = true;
  persist();
});
$('#aboutLine').textContent = 'Desk Link ' + VERSION;

// ================================================================== STATUS
function setStatus(text, reconnecting) {
  const s = $('#status');
  if (!text) { s.classList.add('hidden'); return; }
  $('#statusText').textContent = text + (reconnecting ? '  — tap to stop' : '');
  s.classList.remove('hidden');
}
$('#status').addEventListener('click', () => {
  if (authed) return;
  disconnect();
  showConnect();
});

// ================================================================== SCREENS
function showRemote() {
  $('#connect').classList.add('hidden');
  $('#remote').classList.remove('hidden');
  layout();
}
function showConnect(err, offerTailscale) {
  closeSheets();
  if (kbOpen) closeKeyboard();
  $('#remote').classList.add('hidden');
  $('#connect').classList.remove('hidden');
  const port = +conn.port || DEFAULT_PORT;
  $('#hostInput').value = conn.host ? conn.host + (port !== DEFAULT_PORT ? ':' + port : '') : '';
  $('#pinInput').value = conn.pin || '';
  $('#connectError').textContent = err || '';
  $('#tsBtn').classList.toggle('hidden', !offerTailscale);
  if (native) native.setConnected(false);
  discover(false);
}

function parseHost(text) {
  let t = (text || '').trim().replace(/^[a-z]+:\/\//i, '').replace(/\/.*$/, '');
  let port = DEFAULT_PORT;
  const m = t.match(/^(.*):(\d{2,5})$/);
  if (m && !m[1].includes(':')) { t = m[1]; port = +m[2]; }
  return { host: t, port };
}
$('#connectBtn').addEventListener('click', () => {
  const { host, port } = parseHost($('#hostInput').value);
  const pin = $('#pinInput').value.replace(/\D/g, '');
  if (!host) { $('#connectError').textContent = 'Enter the address shown on your PC.'; return; }
  if (pin.length !== 6) { $('#connectError').textContent = 'The PIN has 6 digits.'; return; }
  if (host !== conn.host && host !== conn.remote) { conn.id = ''; conn.name = ''; conn.remote = ''; }
  if (host !== conn.remote) conn.host = host;
  conn.host = conn.host || host; conn.port = port; conn.pin = pin;
  persist();
  startSession();
});
$('#tsBtn').addEventListener('click', () => { try { native.openTailscale(); } catch (e) { /* older app */ } });
$('#pinInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') $('#connectBtn').click(); });

// ------------------------------------------------------------------ discovery
let discoverySilent = false;
function discover(silent) {
  discoverySilent = silent;
  if (!silent) {
    $('#foundEmpty').textContent = 'Searching…';
    $('#foundEmpty').classList.remove('hidden');
  }
  if (native && native.discover) {
    try { native.discover(); } catch (e) { onDiscover([]); }
  } else if (servedByPC) {
    fetch('/api/info', { cache: 'no-store' }).then((r) => r.json())
      .then((i) => onDiscover([{ name: i.name, id: i.id, host: location.hostname, port: +location.port || 80 }]))
      .catch(() => onDiscover([]));
  } else {
    onDiscover([]);
  }
}
function onDiscover(list) {
  if (typeof list === 'string') { try { list = JSON.parse(list); } catch (e) { list = []; } }
  list = list || [];
  // Reconnect helper: the PC we were using may now have a different IP address.
  if (want && conn.id && !authed) {
    const same = list.find((p) => p.id === conn.id);
    if (same && (same.host !== conn.host || +same.port !== +conn.port)) {
      conn.host = same.host;
      conn.port = same.port;
      persist();
      attempts = 0;
      connect();
    }
  }
  if (discoverySilent) return;
  // Away from home nothing is found on the network, so list the PCs this phone already knows.
  if (!servedByPC) {
    for (const id of Object.keys(pcs)) {
      if (pins[id] && !list.some((p) => p.id === id)) list.push(Object.assign({ id, known: true }, pcs[id]));
    }
  }
  const box = $('#found');
  box.querySelectorAll('.pc').forEach((n) => n.remove());
  $('#foundEmpty').textContent = list.length ? '' : 'No PC found automatically. Type the address shown in the Desk Link window on your PC.';
  $('#foundEmpty').classList.toggle('hidden', !!list.length);
  for (const pc of list) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'pc';
    b.innerHTML = '<span class="pc-ico"><svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg></span>' +
      '<span><div class="pc-name">' + esc(pc.name) + '</div><div class="pc-ip">' + esc(pc.known ? (pc.remote ? 'Not on this network. Connects through Tailscale' : 'Not on this network') : pc.host) + '</div></span><span class="pc-go">' + (pins[pc.id] ? 'Connect' : 'Select') + '</span>';
    b.addEventListener('click', () => {
      conn.host = pc.host; conn.port = pc.port || DEFAULT_PORT; conn.id = pc.id; conn.name = pc.name;
      conn.remote = pc.remote || (pcs[pc.id] || {}).remote || '';
      const pin = pins[pc.id] || ($('#pinInput').value.replace(/\D/g, '').length === 6 ? $('#pinInput').value.replace(/\D/g, '') : '');
      $('#hostInput').value = pc.host + (+conn.port !== DEFAULT_PORT ? ':' + conn.port : '');
      if (pin) { conn.pin = pin; persist(); startSession(); }
      else { persist(); $('#pinInput').focus(); $('#connectError').textContent = 'Enter the PIN shown on ' + pc.name + '.'; }
    });
    box.appendChild(b);
  }
}
$('#scanBtn').addEventListener('click', () => discover(false));

// ================================================================== NATIVE BRIDGE
let backArmed = 0;
let netTimer = 0;
window.__deskLink = {
  onDiscover,
  onResume: resumeCheck,
  onNetwork: () => { // Wi-Fi <-> mobile data, or Tailscale switched on: find the best way again
    if (!want) return;
    clearTimeout(netTimer);
    netTimer = setTimeout(() => { if (want) { attempts = 0; connect(); } }, 600);
  },
  onBack: () => {
    if (!$('#help').classList.contains('hidden')) { $('#help').classList.add('hidden'); return true; }
    if (anySheetOpen()) { closeSheets(); return true; }
    if (kbOpen) { closeKeyboard(); return true; }
    if (!$('#remote').classList.contains('hidden')) {
      if (zoomState.s > 1.01) { resetZoom(); return true; }
      if (now() - backArmed < 2000) return false;
      backArmed = now();
      toast('Go back again to leave Desk Link (it stays connected for a while)');
      return true;
    }
    return false;
  },
};

// ================================================================== BOOT
buildKeys();
buildQuick();
applySettings();
renderWindows();
if (servedByPC) {
  if (conn.host !== location.hostname) { conn.host = location.hostname; conn.id = ''; conn.pin = ''; conn.remote = ''; }
  conn.port = +location.port || 80;
}
if (conn.host && conn.pin) startSession();
else showConnect();
})();
