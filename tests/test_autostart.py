"""Tests for "Start with Windows" after DeskLink.exe was moved or replaced. A dictionary stands in for the Windows registry."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pc"))
import gui  # noqa: E402

NEW = r"C:\New folder\DeskLink.exe"


class FakeRegistry(dict):
    HKEY_CURRENT_USER = KEY_SET_VALUE = REG_SZ = 1

    def OpenKey(self, *args):
        return mock.MagicMock()

    def QueryValueEx(self, key, name):
        if name not in self:
            raise FileNotFoundError(name)
        return self[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, kind, value):
        self[name] = value


class AutostartTest(unittest.TestCase):
    def start(self, saved, frozen=True):
        """Starts the copy in the new folder and returns what Windows will start next time."""
        registry = FakeRegistry(saved)
        with mock.patch.object(gui, "winreg", registry), mock.patch.object(sys, "frozen", frozen, create=True), \
                mock.patch.object(sys, "executable", NEW):
            gui.update_autostart()
        return dict(registry)

    def test_moved_program(self):
        self.assertEqual(self.start({"DeskLink": r'"C:\Old folder\DeskLink.exe" --minimized'}),
                         {"DeskLink": '"%s" --minimized' % NEW})

    def test_switched_off_stays_off(self):
        self.assertEqual(self.start({}), {})

    def test_run_from_source_leaves_the_installed_program_alone(self):
        saved = {"DeskLink": r'"C:\Old folder\DeskLink.exe" --minimized'}
        self.assertEqual(self.start(saved, frozen=False), saved)


if __name__ == "__main__":
    unittest.main()
