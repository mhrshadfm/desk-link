"""Which keys are pressed for a shortcut. Nothing is really typed; the keyboard is a small US layout."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import winctl  # noqa: E402

# As VkKeyScanW answers: the key, plus 0x100 when it needs Shift; -1 when the layout doesn't have the character.
US_LAYOUT = {"%": 0x135, "$": 0x134, ":": 0x1BA, ";": 0xBA, "/": 0xBF}
NAMES = {0x10: "shift", 0x11: "ctrl", 0x12: "alt", 0x5B: "win", 0xBA: ";", 0xBF: "/"}


def tap(key, *mods):
    user32 = mock.Mock(VkKeyScanW=lambda ch: US_LAYOUT.get(ch, -1), MapVirtualKeyW=lambda vk, kind: 0)
    sent = []
    with mock.patch.object(winctl, "user32", user32), mock.patch.object(winctl, "_send", sent.extend):
        winctl.key_tap(key, mods)
    return " ".join(("-" if i.ki.dwFlags & winctl.KEYEVENTF_KEYUP else "+") + NAMES.get(i.ki.wVk, chr(i.ki.wVk).lower())
                    for i in sent)


class ShortcutTest(unittest.TestCase):
    def test_letters_digits_and_plain_signs(self):
        self.assertEqual(tap("c", "ctrl"), "+ctrl +c -c -ctrl")
        self.assertEqual(tap("5", "ctrl"), "+ctrl +5 -5 -ctrl")
        self.assertEqual(tap("/", "ctrl"), "+ctrl +/ -/ -ctrl")
        self.assertEqual(tap("t", "shift", "ctrl"), "+ctrl +shift +t -t -shift -ctrl")

    def test_signs_that_need_shift(self):
        self.assertEqual(tap("%", "ctrl"), "+ctrl +shift +5 -5 -shift -ctrl")  # Excel: percent, not strikethrough
        self.assertEqual(tap(":", "ctrl"), "+ctrl +shift +; -; -shift -ctrl")  # Excel: the time, not the date
        self.assertEqual(tap("%", "ctrl", "shift"), "+ctrl +shift +5 -5 -shift -ctrl")

    def test_a_character_the_pc_does_not_have(self):
        self.assertEqual(tap("ж", "ctrl"), "")


if __name__ == "__main__":
    unittest.main()
