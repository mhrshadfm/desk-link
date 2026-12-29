"""What ends up on the PC's clipboard. The real clipboard isn't touched: a stand-in takes its place."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import winctl  # noqa: E402


def copied(text):
    clipboard = mock.Mock()
    with mock.patch.dict(sys.modules, win32clipboard=clipboard):
        winctl.clipboard_set(text)
    return clipboard.SetClipboardData.call_args.args[1]


class ClipboardTest(unittest.TestCase):
    def test_line_breaks_from_a_phone(self):
        self.assertEqual(copied("milk\nbread\n\neggs"), "milk\r\nbread\r\n\r\neggs")

    def test_windows_line_breaks_stay(self):
        self.assertEqual(copied("milk\r\nbread\r\n"), "milk\r\nbread\r\n")

    def test_one_line_stays(self):
        self.assertEqual(copied("سلام €"), "سلام €")


if __name__ == "__main__":
    unittest.main()
