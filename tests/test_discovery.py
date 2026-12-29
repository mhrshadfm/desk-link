"""Who gets an answer to "is there a Desk Link PC here?". Nothing is sent: the network side is a stand-in."""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import server  # noqa: E402


def ask(address, question=server.DISCOVER_MAGIC):
    pc = mock.Mock(port=47800, cfg={"name": "My PC", "server_id": "abc"})
    discovery = server._Discovery(pc)
    discovery.connection_made(mock.Mock())
    discovery.datagram_received(question, (address, 50000))
    return [json.loads(call.args[0]) for call in discovery.transport.sendto.call_args_list]


class DiscoveryTest(unittest.TestCase):
    def test_home_network_gets_an_answer(self):
        for address in ("192.168.1.30", "10.0.0.7", "172.16.4.4", "169.254.8.8", "127.0.0.1"):
            answers = ask(address)
            self.assertEqual([a["name"] for a in answers], ["My PC"], address)

    def test_addresses_outside_get_none(self):
        for address in ("8.8.8.8", "172.32.0.1", "100.70.1.2"):
            self.assertEqual(ask(address), [], address)

    def test_other_messages_get_none(self):
        self.assertEqual(ask("192.168.1.30", b"hello"), [])


if __name__ == "__main__":
    unittest.main()
