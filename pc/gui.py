"""Desk Link PC window + system tray icon."""
import ctypes
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
import winreg
from tkinter import ttk, messagebox

from config import APP_NAME, APP_TITLE, VERSION, DISCOVERY_PORT, new_pin, resource_path
from remote import RemoteAccess
from server import local_ipv4s

log = logging.getLogger("desklink.gui")

BG = "#0f1222"
CARD = "#181c33"
CARD2 = "#20254a"
FG = "#e8eaf6"
MUTED = "#9aa0c3"
ACCENT = "#6c8cff"
GOOD = "#3ddc97"
WARN = "#ffb547"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def exe_command():
    if getattr(sys, "frozen", False):
        return '"%s" --minimized' % sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return '"%s" "%s" --minimized' % (pyw, os.path.abspath(sys.argv[0]))


def get_autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(on):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, exe_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except OSError:
                pass


def update_autostart():
    """Start with Windows was switched on for a DeskLink.exe in another folder: from now on it starts this one."""
    if getattr(sys, "frozen", False) and get_autostart():
        try:
            set_autostart(True)
        except OSError as e:
            log.warning("Could not update the startup setting: %s", e)


def firewall_status():
    """Returns 'ok', 'blocked' or 'missing' for inbound connections to Desk Link."""
    prog = sys.executable if getattr(sys, "frozen", False) else ""
    ps = (
        "$p = '%s'; $allow = 0; $block = 0;"
        "if ($p) { Get-NetFirewallApplicationFilter -ErrorAction SilentlyContinue | Where-Object { $_.Program -eq $p } |"
        " Get-NetFirewallRule | Where-Object { $_.Enabled -eq 'True' -and $_.Direction -eq 'Inbound' } |"
        " ForEach-Object { if ($_.Action -eq 'Allow') { $allow++ } else { $block++ } } };"
        "$allow += @(Get-NetFirewallRule -DisplayName 'DeskLink TCP' -ErrorAction SilentlyContinue).Count;"
        "Write-Output \"$allow $block\"" % prog.replace("'", "''"))
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, text=True, timeout=40,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        allow, block = (int(x) for x in r.stdout.split()[-2:])
    except Exception:
        return "missing"
    if block:
        return "blocked"
    return "ok" if allow else "missing"


def add_firewall_rule(port):
    """Opens a UAC prompt; the user approves replacing Desk Link's firewall rules
    with ones that allow only the local network and Tailscale (100.64.0.0/10)."""
    cmds = ['netsh advfirewall firewall delete rule name="DeskLink TCP"',
            'netsh advfirewall firewall delete rule name="DeskLink UDP"']
    if getattr(sys, "frozen", False):
        # Also removes "block" rules Windows creates when its own prompt is dismissed.
        cmds.append('netsh advfirewall firewall delete rule name=all dir=in program="%s"' % sys.executable)
    cmds += ['netsh advfirewall firewall add rule name="DeskLink TCP" dir=in action=allow '
             'protocol=TCP localport=%d remoteip=localsubnet,100.64.0.0/10 profile=any' % port,
             'netsh advfirewall firewall add rule name="DeskLink UDP" dir=in action=allow '
             'protocol=UDP localport=%d remoteip=localsubnet profile=any' % DISCOVERY_PORT]
    ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", "/c " + " & ".join(cmds), None, 0)


class QueueLogHandler(logging.Handler):
    def __init__(self, q):
        super().__init__()
        self.q = q

    def emit(self, record):
        try:
            self.q.put(("log", "%s  %s" % (time.strftime("%H:%M:%S"), record.getMessage())))
        except Exception:
            pass


class App:
    def __init__(self, cfg, server_factory, start_minimized=False):
        self.cfg = cfg
        self.events = queue.Queue()
        self.server = server_factory(lambda kind, data=None: self.events.put((kind, data)))
        logging.getLogger("desklink").addHandler(QueueLogHandler(self.events))
        self.tray = None
        self.quitting = False
        update_autostart()

        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        self.root.configure(bg=BG)
        k = self.k = max(1.0, self.root.winfo_fpixels("1i") / 96.0)  # follow Windows display scaling
        self.root.geometry("%dx%d" % (480 * k, min(900 * k, self.root.winfo_screenheight() - 90)))
        self.root.minsize(int(420 * k), int(600 * k))
        try:
            self.root.iconbitmap(resource_path("assets", "desklink.ico"))
        except Exception:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self._style()
        self._build()
        self.root.after(150, self._pump)
        self.root.after(400, self._start_server)
        self.root.after(200, self._start_tray)
        self.remote = RemoteAccess(lambda st: self.events.put(("remote", st)))
        if start_minimized:
            self.root.withdraw()

    # ---- UI ------------------------------------------------------------
    def _style(self):
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure("TCheckbutton", background=CARD, foreground=FG, font=("Segoe UI", 10))
        s.map("TCheckbutton", background=[("active", CARD)], indicatorcolor=[("selected", ACCENT)])

    def _label(self, parent, text, size=10, color=FG, bold=False, **kw):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=color,
                        font=("Segoe UI", size, "bold" if bold else "normal"), **kw)

    def _button(self, parent, text, cmd, primary=False):
        b = tk.Button(parent, text=text, command=cmd, relief="flat", bd=0, cursor="hand2",
                      bg=ACCENT if primary else CARD2, fg="white", activebackground="#8aa2ff",
                      activeforeground="white", font=("Segoe UI", 10, "bold"), padx=12, pady=6)
        return b

    def _card(self, parent):
        f = tk.Frame(parent, bg=CARD, padx=16, pady=12)
        f.pack(fill="x", padx=16, pady=(0, 12))
        return f

    def _build(self):
        r = self.root
        head = tk.Frame(r, bg=BG, padx=16, pady=14)
        head.pack(fill="x")
        self._label(head, "Desk Link", 20, bold=True).pack(side="left")
        self.status = self._label(head, "●  Starting…", 10, WARN)
        self.status.pack(side="right")

        c = self._card(r)
        self._label(c, "Connect from your phone", 11, bold=True).pack(anchor="w")
        self._label(c, "Open the Desk Link app on your phone — it finds this PC automatically.\n"
                       "Or type this address and PIN:", 9, MUTED, justify="left").pack(anchor="w", pady=(2, 8))
        self.ip_label = self._label(c, "…", 16, ACCENT, bold=True, justify="left")
        self.ip_label.pack(anchor="w")
        self.other_ips = self._label(c, "", 9, MUTED, justify="left")
        self.other_ips.pack(anchor="w")
        row = tk.Frame(c, bg=CARD)
        row.pack(fill="x", pady=(10, 0))
        self._label(row, "PIN", 10, MUTED).pack(side="left")
        self.pin_label = self._label(row, self._fmt_pin(), 22, FG, bold=True)
        self.pin_label.pack(side="left", padx=(10, 0))
        self._button(row, "New PIN", self.new_pin).pack(side="right")
        self._label(c, "PC name: %s" % self.cfg["name"], 9, MUTED).pack(anchor="w", pady=(8, 0))

        cr = self._card(r)
        row = tk.Frame(cr, bg=CARD)
        row.pack(fill="x")
        self._label(row, "Use from anywhere", 11, bold=True).pack(side="left")
        self.remote_btn = self._button(row, "Set up", self._remote_setup, primary=True)
        self.remote_ip = self._label(cr, "", 13, ACCENT, bold=True)
        self.remote_label = self._label(cr, "Checking Tailscale…", 9, MUTED, justify="left",
                                        wraplength=int(400 * self.k))
        self.remote_label.pack(anchor="w", pady=(4, 0))

        c2 = self._card(r)
        top = tk.Frame(c2, bg=CARD)
        top.pack(fill="x")
        self._label(top, "Connected phones", 11, bold=True).pack(side="left")
        self._button(top, "Disconnect all", self.server.disconnect_all).pack(side="right")
        self.clients_label = self._label(c2, "No phone connected yet", 10, MUTED, justify="left")
        self.clients_label.pack(anchor="w", pady=(8, 0))

        c3 = self._card(r)
        self._label(c3, "Options", 11, bold=True).pack(anchor="w", pady=(0, 6))
        self.v_auto = tk.BooleanVar(value=get_autostart())
        self.v_awake = tk.BooleanVar(value=bool(self.cfg.get("keep_awake", True)))
        ttk.Checkbutton(c3, text="Start Desk Link when Windows starts", variable=self.v_auto,
                        command=self._toggle_auto).pack(anchor="w")
        ttk.Checkbutton(c3, text="Keep this PC awake while a phone is connected",
                        variable=self.v_awake, command=self._toggle_awake).pack(anchor="w", pady=(4, 0))
        fw = tk.Frame(c3, bg=CARD)
        fw.pack(fill="x", pady=(10, 0))
        self.fw_label = self._label(fw, "Checking Windows Firewall…", 9, MUTED, justify="left",
                                    wraplength=260)
        self.fw_label.pack(side="left")
        self.fw_btn = self._button(fw, "Allow in Firewall", self._firewall)
        self.fw_btn.pack(side="right")

        foot = tk.Frame(r, bg=BG, padx=16, pady=(0))
        foot.pack(fill="x", side="bottom", pady=(0, 12))  # packed first so the log shrinks, not Quit
        c4 = tk.Frame(r, bg=BG, padx=16)
        c4.pack(fill="both", expand=True, pady=(0, 12))
        self._label(c4, "Activity", 9, MUTED).pack(anchor="w")
        self.logbox = tk.Text(c4, height=6, bg=CARD, fg=MUTED, relief="flat", bd=0,
                              font=("Consolas", 9), wrap="word", padx=8, pady=6)
        self.logbox.pack(fill="both", expand=True)
        self.logbox.configure(state="disabled")
        self._label(foot, "v%s · closing this window keeps Desk Link running in the tray" % VERSION,
                    8, MUTED).pack(side="left")
        self._button(foot, "Quit", self.quit).pack(side="right")
        self.refresh_ips()
        threading.Thread(target=self._check_firewall, daemon=True).start()

    def _fmt_pin(self):
        p = self.cfg["pin"]
        return p[:3] + " " + p[3:]

    def refresh_ips(self):
        ips = local_ipv4s()
        port = self.cfg["port"]
        if ips:
            self.ip_label.configure(text="%s : %d" % (ips[0], port))
            self.other_ips.configure(text=("Other addresses: " + ", ".join(ips[1:])) if len(ips) > 1 else "")
        else:
            self.ip_label.configure(text="No network connection")
        self.root.after(15000, self.refresh_ips)

    def _check_firewall(self):
        self.events.put(("firewall", firewall_status()))

    def _firewall(self):
        add_firewall_rule(int(self.cfg["port"]))
        self.root.after(4000, lambda: threading.Thread(target=self._check_firewall, daemon=True).start())

    # What the "Use from anywhere" card says: (text, colour, button)
    REMOTE_TEXT = {
        "missing": ("To use this PC on mobile data or another Wi-Fi, install the free Tailscale app here "
                    "and on your phone, with the same account.", MUTED, "Get Tailscale"),
        "login": ("Tailscale is installed but not signed in. Sign in here, then use the same account in the "
                  "Tailscale app on your phone.", WARN, "Sign in"),
        "off": ("Tailscale is switched off, so this PC can only be reached at home.", WARN, "Turn on"),
        "approve": ("Tailscale is waiting for you to approve this PC in its admin page.", WARN, None),
        "starting": ("Tailscale is connecting…", MUTED, None),
        "error": ("Tailscale isn't answering. Open the Tailscale app from the Start menu.", WARN, None),
    }

    def _remote_setup(self):
        if (self.remote.status or {}).get("state") == "login":
            self.remote_label.configure(text="Finish signing in in your browser. This updates by itself.", fg=WARN)
        self.remote.set_up()

    def _show_remote(self, st):
        self.server.set_remote_ip(st["ip"])
        if st["state"] == "on":
            text, color, button = "Ready ✓  Turn on Tailscale on your phone when you're away from home.", GOOD, None
            if not st["phone"]:
                text, color = ("This PC is ready. Next: install Tailscale on your phone and sign in with the "
                               "same account."), WARN
            elif st["days"] is not None and st["days"] <= 21:
                text, color = ("Tailscale signs this PC out in %d days. Sign in again before then, or turn on "
                               "“Disable key expiry” for it in Tailscale's admin page." % max(0, st["days"])), WARN
            self.remote_ip.configure(text="%s : %d" % (st["ip"], self.cfg["port"]))
            self.remote_ip.pack(anchor="w", before=self.remote_label)
        else:
            text, color, button = self.REMOTE_TEXT[st["state"]]
            self.remote_ip.pack_forget()
        self.remote_label.configure(text=text, fg=color)
        if button:
            self.remote_btn.configure(text=button)
            self.remote_btn.pack(side="right")
        else:
            self.remote_btn.pack_forget()

    def _toggle_auto(self):
        try:
            set_autostart(self.v_auto.get())
        except OSError as e:
            messagebox.showerror(APP_TITLE, "Could not change startup setting:\n%s" % e)

    def _toggle_awake(self):
        self.cfg["keep_awake"] = bool(self.v_awake.get())
        self.cfg.save()
        self.server.refresh_keep_awake()

    def new_pin(self):
        if self.server.sessions and not messagebox.askyesno(
                APP_TITLE, "Changing the PIN disconnects connected phones. Continue?"):
            return
        self.server.set_pin(new_pin())
        self.pin_label.configure(text=self._fmt_pin())

    def _append_log(self, line):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", line + "\n")
        lines = int(self.logbox.index("end-1c").split(".")[0])
        if lines > 200:
            self.logbox.delete("1.0", "%d.0" % (lines - 200))
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    # ---- server / events ----------------------------------------------
    def _start_server(self):
        try:
            self.server.start()
            self.status.configure(text="●  Running", fg=GOOD)
            self.remote.start()
        except OSError as e:
            self.status.configure(text="●  Not running", fg="#ff6b6b")
            messagebox.showerror(APP_TITLE, "Desk Link could not start on port %s.\n\n%s\n\n"
                                 "Is another copy already running?" % (self.cfg["port"], e))
        except Exception as e:
            self.status.configure(text="●  Not running", fg="#ff6b6b")
            messagebox.showerror(APP_TITLE, "Desk Link could not start:\n%s" % e)

    def _pump(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "log":
                    self._append_log(data)
                elif kind == "clients":
                    self._show_clients(data)
                elif kind == "show":
                    self.show()
                elif kind == "remote":
                    self._show_remote(data)
                elif kind == "firewall":
                    if data == "ok":
                        self.fw_label.configure(text="Firewall: phones on your network are allowed ✓", fg=GOOD)
                        self.fw_btn.configure(text="Repair")
                    elif data == "blocked":
                        self.fw_label.configure(
                            text="Windows Firewall is blocking Desk Link. Click “Allow in Firewall” "
                                 "(asks for admin) so your phone can connect.", fg="#ff6b6b")
                    else:
                        self.fw_label.configure(
                            text="No firewall rule found. If your phone can't connect, click "
                                 "“Allow in Firewall” (asks for admin).", fg=WARN)
        except queue.Empty:
            pass
        self.root.after(150, self._pump)

    def _show_clients(self, clients):
        if not clients:
            self.clients_label.configure(text="No phone connected yet", fg=MUTED)
        else:
            lines = ["📱  %s   (%s)   since %s" % (c["device"], c["ip"],
                                                   time.strftime("%H:%M", time.localtime(c["since"])))
                     for c in clients]
            self.clients_label.configure(text="\n".join(lines), fg=GOOD)
        if self.tray:
            try:
                self.tray.title = "Desk Link — %d phone(s) connected" % len(clients) if clients else "Desk Link — waiting for phone"
            except Exception:
                pass

    # ---- tray ----------------------------------------------------------
    def _start_tray(self):
        try:
            import pystray
            from PIL import Image
            img = Image.open(resource_path("assets", "desklink.png"))
            menu = pystray.Menu(
                pystray.MenuItem("Open Desk Link", lambda *a: self.events.put(("show", None)), default=True),
                pystray.MenuItem("Quit", lambda *a: self.root.after(0, self.quit)),
            )
            self.tray = pystray.Icon(APP_NAME, img, "Desk Link — waiting for phone", menu)
            self.tray.run_detached()
        except Exception as e:
            log.warning("Tray icon unavailable: %s", e)

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def hide_to_tray(self):
        if not self.tray:
            self.root.iconify()
            return
        self.root.withdraw()
        if not self.cfg.get("tray_hint_shown"):
            self.cfg["tray_hint_shown"] = True
            self.cfg.save()
            try:
                self.tray.notify("Desk Link is still running in the tray so your phone stays connected.",
                                 "Desk Link")
            except Exception:
                pass

    def quit(self):
        if self.server.sessions and not messagebox.askyesno(
                APP_TITLE, "A phone is connected. Quit Desk Link and disconnect it?"):
            return
        self.quitting = True
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()
        self.server.release_held()
