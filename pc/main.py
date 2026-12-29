"""Desk Link PC server entry point."""
import logging
import logging.handlers
import os
import sys
import urllib.request

import winctl

winctl.set_dpi_aware()  # before any window / capture is created

from config import Config, LOG_PATH, APP_NAME  # noqa: E402


def setup_logging():
    root = logging.getLogger("desklink")
    root.setLevel(logging.INFO)
    try:
        fh = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2,
                                                  encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
        root.addHandler(fh)
    except OSError:
        pass
    if sys.stderr is not None and not getattr(sys, "frozen", False):
        root.addHandler(logging.StreamHandler())


def already_running(port):
    """If another copy is running, ask it to show its window and return True."""
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # a proxy can't reach this PC's own address
    try:
        with direct.open("http://127.0.0.1:%d/api/show" % port, timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def main():
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("DeskLink.Server")
    setup_logging()
    cfg = Config()
    port = int(cfg["port"])
    if already_running(port):
        return
    from server import DeskLinkServer
    from gui import App
    minimized = "--minimized" in sys.argv or bool(cfg.get("start_minimized"))
    app = App(cfg, lambda cb: DeskLinkServer(cfg, cb), start_minimized=minimized)
    app.run()
    os._exit(0)


if __name__ == "__main__":
    main()
