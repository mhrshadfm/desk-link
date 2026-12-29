"""The PC's screens change while a phone is connected. The screens, the connection and the picture are stand-ins."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import server  # noqa: E402
from capture import CaptureHub, Monitor  # noqa: E402

LAPTOP = ("LAPTOP", 0, 0, 1920, 1080, True, 11)
DESK = ("DESK", 1920, 0, 2560, 1440, False, 22)


class ScreenChangeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.screens = [LAPTOP, DESK]
        self.sent = []
        self.windows = mock.AsyncMock(side_effect=[[], ConnectionError])  # one round of the window list, then stop
        for target, stand_in in {
                "capture.list_monitors": lambda: [Monitor(i, *s) for i, s in enumerate(self.screens)],
                "capture.Capturer": lambda mon: mock.Mock(mon=mon),
                "server.FrameStreamer": mock.Mock(), "server.winctl": mock.Mock()}.items():
            patcher = mock.patch(target, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)

    def connect(self, hub, screen=0):
        async def send_str(text):
            self.sent.append(json.loads(text))
        pc = mock.Mock(hub=hub, cfg={"name": "PC", "server_id": "abc"}, remote_ip="")
        session = server.Session(pc, mock.Mock(closed=False, send_str=send_str), "192.168.1.30", "Phone")
        session.mon = session.mons[screen]
        hub.get(session.mon)
        return session

    async def one_round(self, session):
        session.wins_evt.set()  # don't wait before the second round
        with mock.patch("server.asyncio.to_thread", self.windows):
            await session.windows_loop()

    async def test_new_resolution_after_a_reconnect(self):
        hub = CaptureHub()
        self.connect(hub)  # an earlier connection, since closed
        session = self.connect(hub)
        self.assertEqual(session.to_screen(0.5, 0.5), (960, 540))
        self.screens = [LAPTOP[:3] + (1280, 720) + LAPTOP[5:], ("DESK", 1280) + DESK[2:]]
        await self.one_round(session)
        self.assertEqual(session.to_screen(0.5, 0.5), (640, 360))
        self.assertEqual([m["list"][0]["w"] for m in self.sent if m["t"] == "mon"], [1280])

    async def test_phone_is_told_when_the_capture_noticed_first(self):
        hub = CaptureHub()
        session = self.connect(hub)
        self.screens = [LAPTOP[:3] + (1280, 720) + LAPTOP[5:], DESK]
        hub.get(session.mon).mon.width, hub.get(session.mon).mon.height = 1280, 720
        await self.one_round(session)
        self.assertEqual([m["list"][0]["w"] for m in self.sent if m["t"] == "mon"], [1280])

    async def test_screen_moved_to_the_other_side(self):
        session = self.connect(CaptureHub(), 1)
        self.screens = [LAPTOP, ("DESK", -2560) + DESK[2:]]
        await self.one_round(session)
        self.assertEqual(session.to_screen(0, 0), (-2560, 0))

    async def test_screen_unplugged(self):
        session = self.connect(CaptureHub(), 1)
        self.screens = [LAPTOP]
        await self.one_round(session)
        self.assertEqual(session.to_screen(0, 0), (0, 0))
        self.assertEqual([m["i"] for m in self.sent if m["t"] == "mon"], [0])

    async def test_nothing_changed(self):
        session = self.connect(CaptureHub(), 1)
        await self.one_round(session)
        self.assertEqual([m for m in self.sent if m["t"] == "mon"], [])

    async def test_window_on_a_screen_it_does_not_know_yet(self):
        session = self.connect(CaptureHub(), 1)
        server.winctl.user32.MonitorFromWindow.return_value = 33  # Windows has just renumbered its screens
        with mock.patch("server.asyncio.to_thread", mock.AsyncMock(return_value=True)):
            await session.window_action(5, "focus")
        self.assertEqual(session.mon.device, "DESK")


if __name__ == "__main__":
    unittest.main()
