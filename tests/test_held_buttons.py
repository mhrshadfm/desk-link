"""Mouse buttons and keys that a phone holds down while its connection ends. The real mouse and keyboard stay out of it."""
import asyncio
import json
import os
import sys
import unittest
from unittest import mock

from aiohttp import WSMessage, WSMsgType

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import server  # noqa: E402
from capture import Monitor  # noqa: E402


class PhoneSocket:
    """The PC's end of one connection: yields what the phone sends until it hangs up."""
    closed = False

    def __init__(self):
        self.queue = asyncio.Queue()

    def __aiter__(self):
        return self

    async def __anext__(self):
        message = await self.queue.get()
        if message is None:
            raise StopAsyncIteration
        return WSMessage(WSMsgType.TEXT, json.dumps(message), None)

    async def send_str(self, text):
        pass


class HeldButtonsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.done = []  # what happened on the PC, for example "left down"
        note = lambda name, down: self.done.append("%s %s" % (name, "down" if down else "up"))  # noqa: E731
        stand_ins = {"server.winctl": mock.Mock(mouse_button=note, key_event=note),
                     "server.FrameStreamer": mock.Mock(), "server.log": mock.Mock(),
                     "server.Session.cursor_loop": mock.AsyncMock(), "server.Session.windows_loop": mock.AsyncMock()}
        for target, stand_in in stand_ins.items():
            patcher = mock.patch(target, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)
        # Releasing everything, as version 1.1.0 did, also ends what somebody at the PC is doing.
        server.winctl.release_all = lambda: self.done.append("everything up")
        self.pc = server.DeskLinkServer({"port": 47800, "pin": "123456", "server_id": "abc", "name": "PC"})
        self.pc.hub = mock.Mock(monitors=lambda: [Monitor(0, "A", 0, 0, 1920, 1080, True, 1)])

    async def connect(self, ip="192.168.1.30", device="Phone"):
        phone = PhoneSocket()
        session = server.Session(self.pc, phone, ip, device)
        self.pc.sessions.add(session)
        phone.task = asyncio.create_task(session.run({}))
        await asyncio.sleep(0.01)
        return phone

    async def send(self, phone, *messages):
        for m in messages:
            phone.queue.put_nowait(m)
        await asyncio.sleep(0.01)

    async def hang_up(self, phone):
        phone.queue.put_nowait(None)
        await phone.task

    async def test_a_drag_is_let_go_when_the_connection_ends(self):
        phone = await self.connect()
        await self.send(phone, {"t": "md", "b": "left"}, {"t": "kd", "k": "shift"})
        await self.hang_up(phone)
        self.assertEqual(self.done, ["left down", "shift down", "left up", "shift up"])

    async def test_a_phone_that_holds_nothing_changes_nothing(self):
        phone = await self.connect()
        await self.send(phone, {"t": "md", "b": "left"}, {"t": "mu", "b": "left"})
        await self.hang_up(phone)
        self.assertEqual(self.done, ["left down", "left up"])

    async def test_another_phone_keeps_its_drag(self):
        first, second = await self.connect(), await self.connect("192.168.1.31", "Tablet")
        await self.send(first, {"t": "md", "b": "right"})
        await self.send(second, {"t": "md", "b": "left"})
        await self.hang_up(first)
        self.assertEqual(self.done, ["right down", "left down", "right up"])

    async def test_a_phone_that_lost_its_connection_during_a_drag(self):
        old = await self.connect()
        await self.send(old, {"t": "md", "b": "left"})
        new = await self.connect()  # the PC has not noticed yet that the old connection is dead
        self.assertEqual(self.done, ["left down", "left up"])
        await self.send(new, {"t": "md", "b": "left"})
        await self.hang_up(old)  # noticed now, in the middle of the next drag
        self.assertEqual(self.done, ["left down", "left up", "left down"])

    async def test_quitting_on_the_pc_during_a_drag(self):
        self.pc.loop = asyncio.get_running_loop()
        first, second = await self.connect(), await self.connect("192.168.1.31", "Tablet")
        await self.send(first, {"t": "md", "b": "left"}, {"t": "kd", "k": "shift"})
        await self.send(second, {"t": "md", "b": "right"})
        await asyncio.to_thread(self.pc.release_held)  # the window runs in another thread than the server
        self.assertEqual(self.done[:3], ["left down", "shift down", "right down"])
        self.assertEqual(sorted(self.done[3:]), ["left up", "right up", "shift up"])
        await self.send(first, {"t": "md", "b": "left"})  # still on its way when the program ends
        self.assertEqual(len(self.done), 6)

    async def test_quitting_when_the_server_never_started(self):
        self.pc.release_held()
        self.assertEqual(self.done, [])


if __name__ == "__main__":
    unittest.main()
