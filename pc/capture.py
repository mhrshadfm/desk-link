"""Screen capture (DXGI desktop duplication with GDI fallback) and the
per-phone tile encoder that only sends the parts of the screen that changed."""
import ctypes
import ctypes.wintypes as wt
import logging
import struct
import threading
import time
from collections import deque

import numpy as np

log = logging.getLogger("desklink.capture")

# --------------------------------------------------------------------------
# Monitors
# --------------------------------------------------------------------------
_user32 = ctypes.WinDLL("user32")


class _RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG), ("right", wt.LONG), ("bottom", wt.LONG)]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", _RECT), ("rcWork", _RECT),
                ("dwFlags", wt.DWORD), ("szDevice", wt.WCHAR * 32)]


_MONENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HANDLE, wt.HDC, ctypes.POINTER(_RECT), wt.LPARAM)
_user32.EnumDisplayMonitors.argtypes = [wt.HDC, ctypes.c_void_p, _MONENUMPROC, wt.LPARAM]
_user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(_MONITORINFOEXW)]


class Monitor:
    def __init__(self, index, device, left, top, width, height, primary, hmon):
        self.index, self.device = index, device
        self.left, self.top, self.width, self.height = left, top, width, height
        self.primary, self.hmon = primary, hmon

    def to_json(self):
        return {"i": self.index, "name": "Screen %d" % (self.index + 1), "w": self.width,
                "h": self.height, "primary": self.primary}

    def __repr__(self):
        return "Monitor(%d %s %dx%d@%d,%d%s)" % (self.index, self.device, self.width, self.height,
                                               self.left, self.top, " primary" if self.primary else "")


def list_monitors():
    mons = []

    def cb(hmon, hdc, rect, lp):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if _user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            mons.append((info.szDevice, r.left, r.top, r.right - r.left, r.bottom - r.top,
                         bool(info.dwFlags & 1), int(hmon)))
        return True

    _user32.EnumDisplayMonitors(None, None, _MONENUMPROC(cb), 0)
    # Primary first, then left-to-right.
    mons.sort(key=lambda m: (not m[5], m[1], m[2]))
    return [Monitor(i, *m) for i, m in enumerate(mons)]


# --------------------------------------------------------------------------
# Capture backends
# --------------------------------------------------------------------------
_dx_lock = threading.Lock()


def _dx_create(device_name):
    import dxcam
    factory = getattr(dxcam, "__factory", None) or dxcam.DXFactory()
    for di, outs in enumerate(factory.outputs):
        for oi, out in enumerate(outs):
            if out.devicename == device_name:
                return dxcam.create(device_idx=di, output_idx=oi, output_color="BGRA")
    raise RuntimeError("No DXGI output for %s" % device_name)


class _GdiGrabber:
    def __init__(self, mon):
        import mss
        self.mon = mon
        self.sct = mss.MSS() if hasattr(mss, "MSS") else mss.mss()
        self.last = None

    def grab(self, force=False):
        m = self.mon
        s = self.sct.grab({"left": m.left, "top": m.top, "width": m.width, "height": m.height})
        raw = s.bgra
        if not force and self.last is not None and raw == self.last:
            return None
        self.last = raw
        return np.frombuffer(raw, dtype=np.uint8).reshape(s.height, s.width, 4).copy()

    def release(self):
        try:
            self.sct.close()
        except Exception:
            pass


class Capturer:
    """One per monitor, shared by every connected phone. Keeps the latest
    full-resolution BGRA frame and a version counter."""

    IDLE_RELEASE = 20.0

    def __init__(self, mon):
        self.mon = mon
        self.cond = threading.Condition()
        self.frame = None
        self.version = 0
        self.refs = 0
        self.backend = "starting"
        self.alive = True
        self._last_used = time.monotonic()
        threading.Thread(target=self._run, daemon=True, name="capture-%d" % mon.index).start()

    def acquire(self):
        with self.cond:
            self.refs += 1
            self.cond.notify_all()

    def release(self):
        with self.cond:
            self.refs = max(0, self.refs - 1)
            self._last_used = time.monotonic()

    def _publish(self, f):
        with self.cond:
            self.frame = f
            self.version += 1
            self.cond.notify_all()

    def _run(self):
        try:
            import comtypes
            comtypes.CoInitializeEx(0)
        except Exception:
            pass
        cam = gdi = None
        dx_failures = 0
        dx_retry_at = 0.0
        while self.alive:
            with self.cond:
                if self.refs == 0:
                    if (cam or gdi) and time.monotonic() - self._last_used > self.IDLE_RELEASE:
                        cam, gdi = self._close(cam, gdi)
                        self.frame = None
                        self.backend = "idle"
                    self.cond.wait(1.0)
                    continue
            now = time.monotonic()
            if cam is None and now >= dx_retry_at:
                try:
                    with _dx_lock:
                        cam = _dx_create(self.mon.device)
                    self.backend = "dxgi"
                    log.info("DXGI capture started on %s", self.mon)
                except Exception as e:
                    log.warning("DXGI capture unavailable (%s); using GDI", e)
                    cam = None
                    dx_retry_at = now + 30
            f = None
            if cam is not None:
                try:
                    f = cam.grab()
                    dx_failures = 0
                    if f is None and self.frame is None:
                        # Nothing changed since start: take one GDI shot as the first frame.
                        if gdi is None:
                            gdi = _GdiGrabber(self.mon)
                        f = gdi.grab(force=True)
                except Exception as e:
                    dx_failures += 1
                    log.warning("DXGI grab failed (%s); recreating", e)
                    try:
                        cam.release()
                    except Exception:
                        pass
                    cam = None
                    if dx_failures >= 3:
                        dx_retry_at = time.monotonic() + 5
                    time.sleep(0.3)
                    continue
                if f is not None and (f.shape[1] != self.mon.width or f.shape[0] != self.mon.height):
                    self._refresh_geometry()
                if f is not None:
                    self._publish(f)
                time.sleep(1 / 60)
            else:
                try:
                    if gdi is None:
                        gdi = _GdiGrabber(self.mon)
                    self.backend = "gdi"
                    f = gdi.grab(force=self.frame is None)
                    if f is not None:
                        self._publish(f)
                except Exception as e:
                    log.warning("GDI grab failed: %s", e)
                    time.sleep(1.0)
                time.sleep(1 / 15)
        self._close(cam, gdi)

    def _refresh_geometry(self):
        for m in list_monitors():
            if m.device == self.mon.device:
                self.mon.left, self.mon.top = m.left, m.top
                self.mon.width, self.mon.height = m.width, m.height

    @staticmethod
    def _close(cam, gdi):
        if cam is not None:
            try:
                cam.release()
            except Exception:
                pass
        if gdi is not None:
            gdi.release()
        return None, None


class CaptureHub:
    def __init__(self):
        self._lock = threading.Lock()
        self._caps = {}

    def monitors(self):
        return list_monitors()

    def get(self, mon):
        with self._lock:
            cap = self._caps.get(mon.device)
            if cap is None:
                cap = Capturer(mon)
                self._caps[mon.device] = cap
            else:
                cap.mon.left, cap.mon.top = mon.left, mon.top
                cap.mon.width, cap.mon.height = mon.width, mon.height
            return cap


# --------------------------------------------------------------------------
# Per-phone encoder
# --------------------------------------------------------------------------
TILE = 64
MAX_INFLIGHT = 2
# Small updates (typing, menus) may overlap more, so a long round trip away from home stays smooth.
SMALL_INFLIGHT = 6
SMALL_BYTES = 48 * 1024
MSG_FRAME = 1


def _tile_mask(a, b, tile=TILE):
    ne = a.view(np.uint32)[:, :, 0] != b.view(np.uint32)[:, :, 0]
    h, w = ne.shape
    th, tw = -(-h // tile), -(-w // tile)
    if th * tile != h or tw * tile != w:
        pad = np.zeros((th * tile, tw * tile), dtype=bool)
        pad[:h, :w] = ne
        ne = pad
    return ne.reshape(th, tile, tw, tile).any(axis=(1, 3))


def _rects_from_mask(mask, w, h, tile=TILE):
    rects, open_runs = [], {}
    for r in range(mask.shape[0]):
        row = mask[r]
        runs, c, n = [], 0, row.shape[0]
        while c < n:
            if row[c]:
                c0 = c
                while c < n and row[c]:
                    c += 1
                runs.append((c0, c - 1))
            else:
                c += 1
        new_open = {}
        for run in runs:
            if run in open_runs:
                span = open_runs.pop(run)
                span[1] = r
                new_open[run] = span
            else:
                new_open[run] = [r, r]
        for run, span in open_runs.items():
            rects.append((run, span))
        open_runs = new_open
    rects.extend(open_runs.items())
    out = []
    for (c0, c1), (r0, r1) in rects:
        x, y = c0 * tile, r0 * tile
        out.append((x, y, min((c1 + 1) * tile, w) - x, min((r1 + 1) * tile, h) - y))
    return out


class FrameStreamer:
    """Runs in its own thread for one connected phone. Waits for new frames,
    scales them, diffs 64px tiles against what the phone already has and sends
    only changed regions as JPEG. Flow control: at most MAX_INFLIGHT frames
    (or SMALL_INFLIGHT small ones) are un-acknowledged, so a slow link never
    builds up lag."""

    def __init__(self, send_bytes, on_error):
        self._send = send_bytes          # callable(bytes) -> blocks until queued
        self._on_error = on_error
        self.cfg = {"maxw": 1920, "maxh": 1080, "q": 70, "fps": 30}
        self.capturer = None
        self.alive = True
        self.force = True
        self._inflight = deque()  # sizes of un-acknowledged frames, oldest first
        self._flow = threading.Condition()
        self._fid = 0
        self.stats = {"frames": 0, "bytes": 0}
        self._thread = threading.Thread(target=self._run, daemon=True, name="streamer")

    def start(self, capturer):
        self.set_capturer(capturer)
        self._thread.start()

    def set_capturer(self, capturer):
        old = self.capturer
        if old is capturer:
            return
        capturer.acquire()
        self.capturer = capturer
        self.force = True
        if old is not None:
            old.release()
            with old.cond:
                old.cond.notify_all()

    def configure(self, **kw):
        changed = False
        for k in ("maxw", "maxh", "q", "fps"):
            if k in kw and kw[k] is not None:
                v = int(kw[k])
                if k == "q":
                    v = max(20, min(95, v))
                elif k == "fps":
                    v = max(5, min(60, v))
                else:
                    v = max(320, min(7680, v))
                if self.cfg.get(k) != v:
                    self.cfg[k] = v
                    changed = True
        if changed:
            self.refresh()

    def refresh(self):
        self.force = True
        cap = self.capturer
        if cap is not None:
            with cap.cond:
                cap.cond.notify_all()

    def _may_send(self):
        n = len(self._inflight)
        return n < MAX_INFLIGHT or (n < SMALL_INFLIGHT and sum(self._inflight) < SMALL_BYTES)

    def ack(self):
        with self._flow:
            if self._inflight:
                self._inflight.popleft()
            self._flow.notify_all()

    def stop(self):
        self.alive = False
        with self._flow:
            self._flow.notify_all()
        cap = self.capturer
        if cap is not None:
            cap.release()
            with cap.cond:
                cap.cond.notify_all()

    # ------------------------------------------------------------------
    def _scale(self, frame):
        import cv2
        h, w = frame.shape[:2]
        s = min(1.0, self.cfg["maxw"] / w, self.cfg["maxh"] / h)
        if s >= 0.999:
            return frame
        tw, th = max(2, int(round(w * s))), max(2, int(round(h * s)))
        return cv2.resize(frame, (tw, th), interpolation=cv2.INTER_AREA)

    def _encode_send(self, img, rects, q):
        import simplejpeg
        h, w = img.shape[:2]
        sub = "444" if q >= 88 else "420"
        parts = []
        for (x, y, rw, rh) in rects:
            if rw <= 0 or rh <= 0:
                continue
            tile = np.ascontiguousarray(img[y:y + rh, x:x + rw])
            jpg = simplejpeg.encode_jpeg(tile, quality=q, colorspace="BGRA", colorsubsampling=sub)
            parts.append(struct.pack("<HHHHI", x, y, rw, rh, len(jpg)))
            parts.append(jpg)
        if not parts:
            return
        self._fid = (self._fid + 1) & 0xFFFFFFFF
        header = struct.pack("<BIHHH", MSG_FRAME, self._fid, w, h, len(parts) // 2)
        data = header + b"".join(parts)
        with self._flow:
            self._inflight.append(len(data))
        self.stats["frames"] += 1
        self.stats["bytes"] += len(data)
        self._send(data)

    def _run(self):
        prev = None
        lowq = None
        last_v = -1
        last_send = 0.0
        motion = 0
        try:
            while self.alive:
                with self._flow:
                    self._flow.wait_for(lambda: self._may_send() or not self.alive, 1.0)
                    if not self._may_send():
                        continue
                if not self.alive:
                    break
                cap = self.capturer
                with cap.cond:
                    got = cap.cond.wait_for(
                        lambda: not self.alive or cap is not self.capturer or (
                            cap.frame is not None and (cap.version != last_v or self.force)), 0.35)
                if not self.alive:
                    break
                if cap is not self.capturer:
                    prev, lowq, last_v = None, None, -1
                    continue
                if not got:
                    # Screen is still: sharpen anything we sent at low quality.
                    if lowq is not None and prev is not None and lowq.any():
                        h, w = prev.shape[:2]
                        self._encode_send(prev, _rects_from_mask(lowq, w, h), self.cfg["q"])
                        lowq[:] = False
                    continue
                gap = 1.0 / self.cfg["fps"] - (time.monotonic() - last_send)
                if gap > 0:
                    time.sleep(gap)
                with cap.cond:
                    frame, v = cap.frame, cap.version
                if frame is None:
                    continue
                last_v = v
                img = self._scale(frame)
                h, w = img.shape[:2]
                full = self.force or prev is None or prev.shape != img.shape
                self.force = False
                if full:
                    mask = np.ones((-(-h // TILE), -(-w // TILE)), dtype=bool)
                    lowq = np.zeros_like(mask)
                else:
                    mask = _tile_mask(prev, img)
                    if not mask.any():
                        continue
                frac = float(mask.mean())
                motion = motion + 1 if frac > 0.25 else 0
                q = self.cfg["q"]
                if motion >= 2 and not full:
                    q = max(30, q - 25)
                rects = _rects_from_mask(mask, w, h)
                if frac > 0.55 or len(rects) > 48:
                    rects = [(0, 0, w, h)]
                    mask = np.ones_like(mask)
                self._encode_send(img, rects, q)
                last_send = time.monotonic()
                if q < self.cfg["q"]:
                    lowq |= mask
                else:
                    lowq &= ~mask
                prev = img
        except Exception as e:  # pragma: no cover - reported to the session
            if self.alive:
                log.exception("streamer crashed")
                self._on_error(e)
