"""Network side of Desk Link: HTTP + WebSocket server, LAN discovery and the
per-phone session (input, window list, cursor, screen stream)."""
import asyncio
import hmac
import json
import logging
import os
import re
import socket
import threading
import time

from aiohttp import web, WSMsgType

import winctl
from capture import CaptureHub, FrameStreamer
from config import APP_NAME, VERSION, DISCOVERY_PORT, resource_path
from remote import address_allowed

log = logging.getLogger("desklink.server")

DISCOVER_MAGIC = b"DESKLINK_DISCOVER"
WEB_DIR = resource_path("web")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

QUICK_ACTIONS = {
    "start": ("win", ()),
    "desktop": ("d", ("win",)),
    "taskview": ("tab", ("win",)),
    "explorer": ("e", ("win",)),
    "settings": ("i", ("win",)),
    "taskmgr": ("esc", ("ctrl", "shift")),
    "alttab": ("tab", ("alt",)),
    "snapleft": ("left", ("win",)),
    "snapright": ("right", ("win",)),
    "volup": ("volumeup", ()),
    "voldown": ("volumedown", ()),
    "mute": ("volumemute", ()),
    "playpause": ("playpause", ()),
}


def _dumps(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def local_ipv4s():
    """Best-effort list of this PC's LAN addresses, most likely first."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    ips = [ip for ip in ips if not ip.startswith(("127.", "169.254."))]

    def rank(ip):
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        if ip.startswith("172."):
            return 2
        return 3  # VPN / CGNAT ranges such as 100.x last

    return sorted(ips, key=lambda ip: (rank(ip), ip))


class _Discovery(asyncio.DatagramProtocol):
    def __init__(self, server):
        self.server = server
        self.transport = None

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        # Phones search with a broadcast, which stays in the home network, so nobody else needs an answer.
        if not data.startswith(DISCOVER_MAGIC) or not address_allowed(addr[0], "", ""):
            return
        reply = _dumps({"app": APP_NAME, "v": VERSION, "name": self.server.cfg["name"],
                        "id": self.server.cfg["server_id"], "port": self.server.port})
        try:
            self.transport.sendto(reply.encode("utf-8"), addr)
        except OSError:
            pass


class Session:
    def __init__(self, server, ws, ip, device):
        self.server, self.ws, self.ip, self.device = server, ws, ip, device
        self.loop = asyncio.get_running_loop()
        self.since = time.time()
        self.send_lock = asyncio.Lock()
        self.sent_icons = set()
        self.tasks = []
        self.closed = False
        self.wins_evt = asyncio.Event()
        self.mons = server.hub.monitors()
        self.mon = self.mons[0]
        self.screens = [dict(vars(m)) for m in self.mons]  # as last seen; the capture changes its own Monitor by itself
        self.streamer = FrameStreamer(self._send_bytes_blocking, self._stream_error)

    # ---- sending -------------------------------------------------------
    async def send_json(self, obj):
        if self.ws.closed:
            return
        async with self.send_lock:
            await self.ws.send_str(_dumps(obj))

    async def _send_bytes(self, data):
        async with self.send_lock:
            await self.ws.send_bytes(data)

    def _send_bytes_blocking(self, data):
        if self.closed or self.ws.closed:
            raise ConnectionError("closed")
        asyncio.run_coroutine_threadsafe(self._send_bytes(data), self.loop).result(20)

    def _stream_error(self, exc):
        self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.close()))

    async def close(self):
        if not self.ws.closed:
            await self.ws.close()

    async def send_remote(self):
        try:
            await self.send_json({"t": "remote", "host": self.server.remote_ip})
        except (ConnectionError, RuntimeError):
            pass

    # ---- helpers -------------------------------------------------------
    def info(self):
        return {"device": self.device, "ip": self.ip, "since": self.since}

    def to_screen(self, nx, ny):
        m = self.mon
        nx = min(max(float(nx), 0.0), 0.99999)
        ny = min(max(float(ny), 0.0), 0.99999)
        return m.left + nx * m.width, m.top + ny * m.height

    def mons_json(self):
        return [m.to_json() for m in self.mons]

    async def set_monitor(self, index):
        self.mons = self.server.hub.monitors()
        if not (0 <= index < len(self.mons)):
            index = 0
        self.mon = self.mons[index]
        self.streamer.set_capturer(self.server.hub.get(self.mon))
        await self.send_json({"t": "mon", "i": index, "list": self.mons_json()})

    async def follow_screens(self):
        """A screen got another size or place, or was plugged in or out: click in the right spot and tell the phone."""
        mons = self.server.hub.monitors()
        now = [dict(vars(m)) for m in mons]
        if not mons or now == self.screens:
            return
        self.screens = now
        await self.set_monitor(next((m.index for m in mons if m.device == self.mon.device), 0))

    def mon_index_for(self, hmon):
        for m in self.mons:
            if m.hmon == hmon:
                return m.index
        return self.mon.index

    def hold(self, kind, name, down):
        """Presses or releases a mouse button or a key, and remembers which phone holds it."""
        if down and self.closed:  # nobody would release it any more
            return
        (winctl.mouse_button if kind == "button" else winctl.key_event)(name, down)
        if down:
            self.server.held[kind, name] = self
        else:
            self.server.held.pop((kind, name), None)

    def let_go(self):
        """Releases what this phone still holds. Whoever sits at the PC or uses another phone keeps theirs."""
        for (kind, name), owner in list(self.server.held.items()):
            if owner is self:
                self.hold(kind, name, False)

    # ---- main ----------------------------------------------------------
    async def run(self, first):
        for old in set(self.server.held.values()):
            if (old.ip, old.device) == (self.ip, self.device):
                old.let_go()  # this phone is back before its lost connection timed out
        cfg = first.get("cfg") or {}
        self.streamer.configure(**{k: cfg.get(k) for k in ("maxw", "maxh", "q", "fps")})
        await self.send_json({"t": "auth_ok", "name": self.server.cfg["name"],
                              "id": self.server.cfg["server_id"], "v": VERSION,
                              "remote": self.server.remote_ip,
                              "mons": self.mons_json(), "mon": 0})
        idx = cfg.get("mon")
        if isinstance(idx, int) and 0 < idx < len(self.mons):
            self.mon = self.mons[idx]
            await self.send_json({"t": "mon", "i": idx, "list": self.mons_json()})
        self.streamer.start(self.server.hub.get(self.mon))
        self.tasks = [asyncio.ensure_future(self.cursor_loop()),
                      asyncio.ensure_future(self.windows_loop())]
        log.info("Phone connected: %s (%s)", self.device, self.ip)
        try:
            async for msg in self.ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        await self.handle(json.loads(msg.data))
                    except Exception:
                        log.exception("bad message")
                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE, WSMsgType.CLOSING):
                    break
        finally:
            await self.cleanup()

    async def cleanup(self):
        if self.closed:
            return
        self.closed = True
        self.streamer.stop()
        for t in self.tasks:
            t.cancel()
        self.let_go()
        log.info("Phone disconnected: %s (%s)", self.device, self.ip)

    async def handle(self, m):
        t = m.get("t")
        if t == "ack":
            self.streamer.ack()
        elif t == "ping":
            await self.send_json({"t": "pong", "ts": m.get("ts")})
        elif t == "mm":
            winctl.mouse_move(*self.to_screen(m["x"], m["y"]))
        elif t == "mr":
            winctl.mouse_move_rel(int(m.get("dx", 0)), int(m.get("dy", 0)))
        elif t == "md":
            if "x" in m:
                winctl.mouse_move(*self.to_screen(m["x"], m["y"]))
            self.hold("button", str(m.get("b", "left")), True)
        elif t == "mu":
            if "x" in m:
                winctl.mouse_move(*self.to_screen(m["x"], m["y"]))
            self.hold("button", str(m.get("b", "left")), False)
        elif t == "click":
            if "x" in m:
                winctl.mouse_move(*self.to_screen(m["x"], m["y"]))
            winctl.mouse_click(m.get("b", "left"), int(m.get("n", 1)))
        elif t == "wheel":
            winctl.mouse_wheel(int(m.get("dy", 0)), int(m.get("dx", 0)))
        elif t == "key":
            winctl.key_tap(str(m.get("k", "")), tuple(m.get("mods") or ()))
        elif t == "kd":
            self.hold("key", str(m.get("k", "")), True)
        elif t == "ku":
            self.hold("key", str(m.get("k", "")), False)
        elif t == "text":
            winctl.type_text(str(m.get("s", ""))[:4000])
        elif t == "act":
            a = QUICK_ACTIONS.get(m.get("a"))
            if a:
                winctl.key_tap(a[0], a[1])
                self.poke_windows()
        elif t == "win":
            await self.window_action(int(m["h"]), str(m.get("a", "focus")))
        elif t == "wins":
            self.poke_windows()
        elif t == "cfg":
            self.streamer.configure(**{k: m.get(k) for k in ("maxw", "maxh", "q", "fps")})
            if "mon" in m and m["mon"] != self.mon.index:
                await self.set_monitor(int(m["mon"]))
        elif t == "refresh":
            self.streamer.refresh()
        elif t == "clip_set":
            ok = await asyncio.to_thread(winctl.clipboard_set, str(m.get("s", ""))[:200000])
            await self.send_json({"t": "toast", "s": "Copied to PC clipboard" if ok else "Clipboard busy"})
        elif t == "clip_get":
            s = await asyncio.to_thread(winctl.clipboard_get)
            await self.send_json({"t": "clip", "s": s or ""})

    async def window_action(self, hwnd, action):
        ok = await asyncio.to_thread(winctl.window_action, hwnd, action)
        if ok and action in ("focus", "max", "restore"):
            # Follow the app to the screen it lives on.
            hmon = int(winctl.user32.MonitorFromWindow(hwnd, 2) or 0)
            idx = self.mon_index_for(hmon)
            if idx != self.mon.index:
                await self.set_monitor(idx)
        self.poke_windows(0.25)

    def poke_windows(self, delay=0.2):
        self.loop.call_later(delay, self.wins_evt.set)

    async def cursor_loop(self):
        last = None
        while not self.closed:
            try:
                x, y, vis, shape = winctl.cursor_info()
                m = self.mon
                nx, ny = (x - m.left) / m.width, (y - m.top) / m.height
                inside = 0 <= nx < 1 and 0 <= ny < 1
                cur = (round(nx, 4), round(ny, 4), bool(vis and inside), shape)
                if cur != last:
                    last = cur
                    await self.send_json({"t": "c", "x": cur[0], "y": cur[1], "v": cur[2], "s": shape})
            except (ConnectionError, RuntimeError):
                return
            except Exception:
                log.exception("cursor loop")
            await asyncio.sleep(0.025)

    async def windows_loop(self):
        last_sig = None
        while not self.closed:
            try:
                await self.follow_screens()
                wins = await asyncio.to_thread(winctl.list_windows)
                out = []
                for w in wins:
                    if w["own"]:
                        continue
                    k = winctl.icon_key(w)
                    if k not in self.sent_icons:
                        self.sent_icons.add(k)
                        data = await asyncio.to_thread(winctl.get_icon, w)
                        if data:
                            await self.send_json({"t": "icon", "k": k, "d": data})
                    out.append({"h": w["h"], "title": w["title"], "app": w["app"], "ik": k,
                                "min": w["min"], "max": w["max"], "act": w["act"],
                                "m": self.mon_index_for(w["mon"])})
                sig = _dumps(out)
                if sig != last_sig:
                    last_sig = sig
                    await self.send_json({"t": "wins", "list": out})
            except (ConnectionError, RuntimeError):
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("window list")
            try:
                await asyncio.wait_for(self.wins_evt.wait(), 1.5)
            except asyncio.TimeoutError:
                pass
            self.wins_evt.clear()


class DeskLinkServer:
    def __init__(self, cfg, on_event=None):
        self.cfg = cfg
        self.on_event = on_event or (lambda kind, data=None: None)
        self.port = int(cfg["port"])
        self.hub = CaptureHub()
        self.sessions = set()
        self.held = {}  # mouse buttons and keys that phones hold down now, and whose they are
        self.keep_awake = winctl.KeepAwake()
        self.fails = {}
        self.remote_ip = ""  # this PC's Tailscale address, when it has one
        self.loop = None
        self.start_error = None
        self._started = threading.Event()

    # ---- lifecycle (called from GUI thread) ----------------------------
    def start(self):
        threading.Thread(target=self._thread_main, daemon=True, name="server").start()
        self._started.wait(15)
        if self.start_error:
            raise self.start_error

    def _thread_main(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.loop = loop
        try:
            loop.run_until_complete(self._start())
        except Exception as e:
            self.start_error = e
            self._started.set()
            return
        self._started.set()
        loop.run_forever()

    async def _start(self):
        app = web.Application(middlewares=[self.guard])
        app.router.add_get("/ws", self.ws_handler)
        app.router.add_get("/api/info", self.info_handler)
        app.router.add_get("/api/show", self.show_handler)
        app.router.add_get("/", self.file_handler)
        app.router.add_get("/{name}", self.file_handler)
        self.runner = web.AppRunner(app, access_log=None, handle_signals=False)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "0.0.0.0", self.port, backlog=16)
        await site.start()
        try:
            loop = asyncio.get_running_loop()
            await loop.create_datagram_endpoint(lambda: _Discovery(self),
                                                local_addr=("0.0.0.0", DISCOVERY_PORT))
        except OSError as e:
            log.warning("Discovery port %d unavailable: %s", DISCOVERY_PORT, e)
        log.info("Listening on port %d (discovery UDP %d)", self.port, DISCOVERY_PORT)

    def call(self, fn):
        if self.loop:
            self.loop.call_soon_threadsafe(fn)

    def disconnect_all(self):
        def go():
            for s in list(self.sessions):
                asyncio.ensure_future(s.close())
        self.call(go)

    def release_held(self):
        """Lets go of what phones hold down, because the program is about to end. Waits until that is done."""
        async def go():
            for s in list(self.sessions):
                await s.cleanup()
        if self.loop and self.loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(go(), self.loop).result(3)
            except Exception:
                log.exception("could not release the mouse and keyboard")

    def set_pin(self, pin):
        self.cfg["pin"] = pin
        self.cfg.save()
        self.disconnect_all()

    def set_remote_ip(self, ip):
        """Tells connected phones where to find this PC when they leave home."""
        def go():
            self.remote_ip = ip
            for s in list(self.sessions) if ip else ():
                asyncio.ensure_future(s.send_remote())
        self.call(go)

    def refresh_keep_awake(self):
        self.keep_awake.set(bool(self.sessions) and bool(self.cfg.get("keep_awake", True)))

    def _sessions_changed(self):
        self.refresh_keep_awake()
        self.on_event("clients", [s.info() for s in self.sessions])

    # ---- HTTP ----------------------------------------------------------
    @web.middleware
    async def guard(self, request, handler):
        """Home network and Tailscale only, even if the firewall or router lets more in."""
        local = (request.transport.get_extra_info("sockname") or ("",))[0] if request.transport else ""
        if not address_allowed(request.remote or "", local, self.remote_ip):
            log.warning("Refused a connection from outside: %s", request.remote)
            raise web.HTTPForbidden()
        return await handler(request)

    async def file_handler(self, request):
        name = request.match_info.get("name") or "index.html"
        if not _SAFE_NAME.match(name):
            raise web.HTTPNotFound()
        path = os.path.join(WEB_DIR, name)
        if not os.path.isfile(path):
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-cache"})

    async def info_handler(self, request):
        return web.json_response({"app": APP_NAME, "v": VERSION, "name": self.cfg["name"],
                                  "id": self.cfg["server_id"], "port": self.port})

    async def show_handler(self, request):
        if request.remote not in ("127.0.0.1", "::1"):
            raise web.HTTPForbidden()
        self.on_event("show")
        return web.Response(text="ok")

    # ---- WebSocket -----------------------------------------------------
    def _blocked(self, ip):
        rec = self.fails.get(ip)
        return bool(rec and rec["until"] > time.monotonic())

    def _failed(self, ip):
        rec = self.fails.setdefault(ip, {"n": 0, "until": 0})
        rec["n"] += 1
        if rec["n"] >= 5:
            rec["n"] = 0
            rec["until"] = time.monotonic() + 120
            log.warning("Too many wrong PINs from %s, blocked for 2 minutes", ip)

    async def ws_handler(self, request):
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20, compress=False)
        await ws.prepare(request)
        ip = request.remote or "?"
        # The phone checks this ID before it sends the PIN, so other networks never see it.
        await ws.send_str(_dumps({"t": "hello", "id": self.cfg["server_id"], "v": VERSION}))
        if self._blocked(ip):
            await ws.send_str(_dumps({"t": "auth_fail", "reason": "blocked"}))
            await ws.close()
            return ws
        try:
            msg = await asyncio.wait_for(ws.receive(), 15)
            if msg.type != WSMsgType.TEXT:  # phone picked its other route; not a wrong PIN
                await ws.close()
                return ws
            first = json.loads(msg.data)
            if not isinstance(first, dict):
                first = {}
        except (asyncio.TimeoutError, ValueError):
            await ws.close()
            return ws
        if self._blocked(ip):  # by other connections, since this one was opened
            await ws.send_str(_dumps({"t": "auth_fail", "reason": "blocked"}))
            await ws.close()
            return ws
        pin = str(first.get("pin", ""))
        if first.get("t") != "auth" or not hmac.compare_digest(pin.encode(), self.cfg["pin"].encode()):
            self._failed(ip)
            log.warning("Wrong PIN from %s", ip)
            await ws.send_str(_dumps({"t": "auth_fail", "reason": "pin"}))
            await ws.close()
            return ws
        self.fails.pop(ip, None)
        sess = Session(self, ws, ip, str(first.get("device") or "Phone")[:60])
        self.sessions.add(sess)
        self._sessions_changed()
        try:
            await sess.run(first)
        finally:
            self.sessions.discard(sess)
            self._sessions_changed()
        return ws
