"""Starting Desk Link while it is already running, with a proxy set in Windows. A small stand-in plays the running copy."""
import http.server
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import main  # noqa: E402


class RunningCopy(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append(self.path)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


class SecondStartTest(unittest.TestCase):
    def setUp(self):
        self.copy = http.server.HTTPServer(("127.0.0.1", 0), RunningCopy)
        self.copy.asked = []
        self.addCleanup(self.copy.server_close)
        threading.Thread(target=self.copy.serve_forever, daemon=True).start()
        self.addCleanup(self.copy.shutdown)

    def test_running_copy_shows_its_window(self):
        with mock.patch("urllib.request.getproxies", return_value={}):
            self.assertTrue(main.already_running(self.copy.server_port))
        self.assertEqual(self.copy.asked, ["/api/show"])

    def test_with_a_proxy(self):
        # Port 9 takes no connections. A real proxy would look for "127.0.0.1" on its own side, which fails as well.
        with mock.patch("urllib.request.getproxies", return_value={"http": "http://127.0.0.1:9"}), \
                mock.patch("urllib.request.proxy_bypass", return_value=False), \
                mock.patch("urllib.request._opener", None):  # or urllib keeps the settings of an earlier test
            self.assertTrue(main.already_running(self.copy.server_port))
        self.assertEqual(self.copy.asked, ["/api/show"])

    def test_nothing_running(self):
        self.assertFalse(main.already_running(9))


if __name__ == "__main__":
    unittest.main()
