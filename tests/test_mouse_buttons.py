"""Which button events the PC gets, with and without "swap mouse buttons" in Windows. Nothing is really clicked."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import winctl  # noqa: E402

SM_SWAPBUTTON = 23
NAMES = {winctl.MOUSEEVENTF_LEFTDOWN: "left down", winctl.MOUSEEVENTF_LEFTUP: "left up",
         winctl.MOUSEEVENTF_RIGHTDOWN: "right down", winctl.MOUSEEVENTF_RIGHTUP: "right up",
         winctl.MOUSEEVENTF_MIDDLEDOWN: "middle down", winctl.MOUSEEVENTF_MIDDLEUP: "middle up"}


def pressed(swapped, action, *args):
    """The physical buttons that `action` presses."""
    user32 = mock.Mock(GetSystemMetrics=lambda what: int(swapped and what == SM_SWAPBUTTON))
    sent = []
    with mock.patch.object(winctl, "user32", user32), mock.patch.object(winctl, "_send", sent.extend):
        action(*args)
    return [NAMES[i.mi.dwFlags] for i in sent]


class MouseButtonTest(unittest.TestCase):
    def test_usual_buttons(self):
        self.assertEqual(pressed(False, winctl.mouse_click, "left"), ["left down", "left up"])
        self.assertEqual(pressed(False, winctl.mouse_click, "right"), ["right down", "right up"])
        self.assertEqual(pressed(False, winctl.mouse_click, "something else"), ["left down", "left up"])

    def test_swapped_buttons(self):
        self.assertEqual(pressed(True, winctl.mouse_click, "left"), ["right down", "right up"])
        self.assertEqual(pressed(True, winctl.mouse_click, "right"), ["left down", "left up"])
        self.assertEqual(pressed(True, winctl.mouse_click, "middle"), ["middle down", "middle up"])

    def test_dragging_with_swapped_buttons(self):
        self.assertEqual(pressed(True, winctl.mouse_button, "left", True), ["right down"])
        self.assertEqual(pressed(True, winctl.mouse_button, "left", False), ["right up"])


if __name__ == "__main__":
    unittest.main()
