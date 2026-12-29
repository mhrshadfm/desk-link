"""PIN check and the block after five wrong PINs, with pretend connections. No server is started."""
import asyncio
import json
import os
import sys
import unittest
from unittest import mock

from aiohttp import WSMessage, WSMsgType

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import server  # noqa: E402


class PhoneSocket:
    """The PC's end of one connection. `say` is what the phone sends."""

    def __init__(self):
        self.closed = False
        self.heard = []
        self._said = asyncio.get_running_loop().create_future()

    async def prepare(self, request):
        pass

    async def send_str(self, text):
        self.heard.append(json.loads(text))

    async def receive(self):
        return await self._said

    async def close(self):
        self.closed = True

    def say(self, message):
        self._said.set_result(WSMessage(WSMsgType.TEXT, json.dumps(message), None))


class PinBlockTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for target in ("server.winctl.KeepAwake", "server.Session", "server.log"):
            patcher = mock.patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        server.Session.return_value.run = mock.AsyncMock()
        self.pc = server.DeskLinkServer({"port": 47800, "pin": "123456", "server_id": "abc", "name": "PC"})

    async def open(self, ip="192.168.1.30"):
        socket = PhoneSocket()
        with mock.patch("server.web.WebSocketResponse", return_value=socket):
            socket.task = asyncio.create_task(self.pc.ws_handler(mock.Mock(remote=ip)))
            await asyncio.sleep(0)
        return socket

    async def answer(self, socket, pin):
        """Sends a PIN; returns the reason for the refusal, or None when the phone is let in."""
        if not socket.closed:
            socket.say({"t": "auth", "pin": pin})
        await socket.task
        return socket.heard[-1].get("reason")

    async def test_right_pin_and_wrong_pin(self):
        self.assertEqual(await self.answer(await self.open(), "000000"), "pin")
        self.assertIsNone(await self.answer(await self.open(), "123456"))

    async def test_five_wrong_pins_block_new_connections(self):
        for _ in range(5):
            self.assertEqual(await self.answer(await self.open(), "000000"), "pin")
        self.assertEqual(await self.answer(await self.open(), "123456"), "blocked")
        self.assertIsNone(await self.answer(await self.open("192.168.1.31"), "123456"))

    async def test_connections_opened_before_the_block_get_no_more_tries(self):
        sockets = [await self.open() for _ in range(40)]
        answers = [await self.answer(s, "%06d" % i) for i, s in enumerate(sockets[:-1])]
        answers.append(await self.answer(sockets[-1], "123456"))
        self.assertEqual(answers, ["pin"] * 5 + ["blocked"] * 35)
        self.assertTrue(all(s.closed for s in sockets))


if __name__ == "__main__":
    unittest.main()
