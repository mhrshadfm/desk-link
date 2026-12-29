"""Settings that somebody changed by hand in config.json. A temporary folder stands in for the real one."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import config  # noqa: E402


class ConfigTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "config.json")
        for name, value in (("DATA_DIR", folder.name), ("CONFIG_PATH", self.path)):
            patcher = mock.patch.object(config, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def load(self, text):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)
        return config.Config()

    def saved(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_pin_without_quotes(self):
        cfg = self.load('{"pin": 482913, "server_id": "abc", "name": "PC"}')
        self.assertEqual(cfg["pin"], "482913")
        self.assertEqual(self.saved()["pin"], "482913")

    def test_pin_with_quotes_stays(self):
        self.assertEqual(self.load('{"pin": "012345", "server_id": "abc", "name": "PC"}')["pin"], "012345")

    def test_no_pin_gets_a_new_one(self):
        for text in ("{}", '{"pin": null}', '{"pin": ""}'):
            self.assertRegex(self.load(text)["pin"], r"^\d{6}$")


if __name__ == "__main__":
    unittest.main()
