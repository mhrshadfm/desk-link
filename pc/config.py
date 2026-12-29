import json
import os
import secrets
import socket
import sys
import uuid

APP_NAME = "DeskLink"  # settings folder, startup entry and network protocol: don't change
APP_TITLE = "Desk Link"  # the name people see
VERSION = "1.1.0"
DEFAULT_PORT = 47800
DISCOVERY_PORT = 47801

DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
LOG_PATH = os.path.join(DATA_DIR, "desklink.log")


def resource_path(*parts):
    """Path to bundled files (works from source and from the PyInstaller build)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for base in (getattr(sys, "_MEIPASS", here), here, os.path.dirname(here)):
        p = os.path.join(base, *parts)
        if os.path.exists(p):
            return p
    return os.path.join(here, *parts)


def new_pin():
    return "%06d" % secrets.randbelow(1000000)


DEFAULTS = {
    "pin": None,
    "server_id": None,
    "name": None,
    "port": DEFAULT_PORT,
    "keep_awake": True,
    "autostart": False,
    "start_minimized": False,
    "tray_hint_shown": False,
}


class Config(dict):
    def __init__(self):
        super().__init__(DEFAULTS)
        os.makedirs(DATA_DIR, exist_ok=True)
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                self.update(json.load(f))
        except (OSError, ValueError):
            pass
        changed = False
        if not self.get("pin"):
            self["pin"] = new_pin()
            changed = True
        elif not isinstance(self["pin"], str):  # typed into the file without quotes
            self["pin"] = str(self["pin"])
            changed = True
        if not self.get("server_id"):
            self["server_id"] = uuid.uuid4().hex[:12]
            changed = True
        if not self.get("name"):
            self["name"] = socket.gethostname()
            changed = True
        if changed:
            self.save()

    def save(self):
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(self), f, indent=2)
        os.replace(tmp, CONFIG_PATH)
