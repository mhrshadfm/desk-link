"""Use from anywhere: finds this PC's Tailscale address and helps set Tailscale up.

Tailscale gives the PC one fixed private address that only the user's own
signed-in devices can reach, from any network, over an encrypted link. Desk Link
only reads its status and starts its sign-in; it never handles the account."""
import calendar
import ipaddress
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import webbrowser

log = logging.getLogger("desklink.remote")

DOWNLOAD_URL = "https://tailscale.com/download/windows"
TAILNET = ipaddress.ip_network("100.64.0.0/10")
_HOME_NETS = [ipaddress.ip_network(n) for n in
              ("127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16")]
_LOGIN_URL = re.compile(r"https://login\.tailscale\.com/\S+")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def address_allowed(peer, local, remote_ip):
    """True for this PC, the home network, and devices coming in over Tailscale."""
    try:
        p = ipaddress.ip_address(peer)
    except ValueError:
        return False
    if any(p in n for n in _HOME_NETS):
        return True
    # Other VPNs use 100.64.0.0/10 too, so it must also have arrived on the Tailscale address.
    return bool(remote_ip) and local == remote_ip and p in TAILNET


def find_exe():
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramW6432")):
        p = os.path.join(base or "", "Tailscale", "tailscale.exe")
        if base and os.path.isfile(p):
            return p
    return shutil.which("tailscale")


def _key_days_left(expiry):
    try:
        t = calendar.timegm(time.strptime(expiry[:19], "%Y-%m-%dT%H:%M:%S"))
        return int((t - time.time()) // 86400)
    except (TypeError, ValueError):
        return None


def parse_status(j):
    """Turns `tailscale status --json` into what Desk Link needs."""
    me = j.get("Self") or {}
    out = {"state": "off", "ip": "", "phone": False, "days": None}
    backend = j.get("BackendState")
    if backend in ("NeedsLogin", "NoState"):
        out["state"] = "login"
    elif backend == "NeedsMachineAuth":
        out["state"] = "approve"
    elif backend == "Starting":
        out["state"] = "starting"
    elif backend == "Running":
        ip = next((i for i in me.get("TailscaleIPs") or [] if ":" not in i), "")
        out.update(state="on" if ip else "starting", ip=ip, days=_key_days_left(me.get("KeyExpiry")),
                   phone=any((p or {}).get("OS") in ("android", "iOS") for p in (j.get("Peer") or {}).values()))
    return out


def query(exe=None):
    exe = exe or find_exe()
    blank = {"state": "missing", "ip": "", "phone": False, "days": None}
    if not exe:
        return blank
    try:
        r = subprocess.run([exe, "status", "--json"], capture_output=True, timeout=10,
                           creationflags=_NO_WINDOW)
        return parse_status(json.loads(r.stdout.decode("utf-8", "replace")))
    except Exception:
        return dict(blank, state="error")  # the Tailscale service isn't running


_LOG_TEXT = {"missing": "Tailscale isn't installed", "login": "not signed in to Tailscale yet",
             "off": "Tailscale is switched off", "approve": "waiting for approval in Tailscale",
             "starting": "Tailscale is connecting", "error": "Tailscale isn't answering"}


class RemoteAccess:
    """Watches Tailscale in the background and reports every change."""

    def __init__(self, on_change, open_url=webbrowser.open, exe=None):
        self.on_change, self.open_url, self.exe = on_change, open_url, exe
        self.status = None
        self._fast_until = 0.0
        self._wake = threading.Event()
        self._busy = threading.Lock()

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="tailscale").start()

    def _run(self):
        while True:
            st = query(self.exe)
            if st != self.status:
                if (self.status or {}).get("state") != st["state"]:
                    log.info("Use from anywhere: %s", _LOG_TEXT.get(st["state"]) or "ready at " + st["ip"])
                self.status = st
                self.on_change(st)
            self._wake.wait(2 if time.monotonic() < self._fast_until else 15)
            self._wake.clear()

    def set_up(self):
        """The one button: install, sign in or switch on, whichever is needed next."""
        state = (self.status or {}).get("state")
        if state == "missing":
            self.open_url(DOWNLOAD_URL)
        elif state in ("login", "off"):
            threading.Thread(target=self._tailscale, args=("login" if state == "login" else "up",),
                             daemon=True, name="tailscale-setup").start()
        self._fast_until = time.monotonic() + 600
        self._wake.set()

    def _tailscale(self, verb):
        if not self._busy.acquire(blocking=False):
            return  # a sign-in is already waiting in the browser
        try:
            p = subprocess.Popen([self.exe or find_exe(), verb], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
            killer = threading.Timer(600, p.kill)
            killer.start()
            opened = False
            for raw in p.stdout:
                m = _LOGIN_URL.search(raw.decode("utf-8", "replace"))
                if m and not opened:
                    opened = True
                    log.info("Finish the Tailscale sign-in in your browser")
                    self.open_url(m.group(0))
            killer.cancel()
            if p.wait() != 0:
                log.warning("Tailscale didn't finish. Open the Tailscale app near the clock and connect there.")
        except OSError as e:
            log.warning("Could not start Tailscale: %s", e)
        finally:
            self._busy.release()
            self._wake.set()
