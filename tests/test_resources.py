import ctypes
import unittest
from unittest.mock import Mock, patch

from idle_intelligence.resources import resource_advice, session_status


class Resources(unittest.TestCase):
    def test_only_confirmed_idle_and_mains_qualify_for_higher_budget(self):
        for idle, ac, relaxed, hold in (
            (None, True, False, True),
            (900, None, False, True),
            (900, False, False, True),
            (299, True, False, False),
            (300, True, True, False),
        ):
            with self.subTest(idle=idle, ac=ac), patch(
                "idle_intelligence.resources.session_status", return_value=(idle, ac)
            ):
                view = resource_advice()
                self.assertIn("75%" if relaxed else "15%", view)
                self.assertEqual("暂停重计算" in view, hold)

    def test_tick_wrap_and_independent_failures(self):
        dll = Mock()

        def last_input(pointer):
            self.assertEqual(pointer._obj.size, 8)
            pointer._obj.tick = 0xFFFFFFFF - 999
            return 1

        def power(pointer):
            self.assertEqual(ctypes.sizeof(pointer._obj), 12)
            pointer._obj.ac = 1
            return 1

        dll.user32.GetLastInputInfo.side_effect = last_input
        dll.kernel32.GetTickCount.return_value = 1000
        dll.kernel32.GetSystemPowerStatus.side_effect = power
        with patch("sys.platform", "win32"), patch.object(ctypes, "windll", dll, create=True):
            self.assertEqual(session_status(), (2, True))
            dll.kernel32.GetSystemPowerStatus.side_effect = OSError()
            self.assertEqual(session_status(), (2, None))
            dll.kernel32.GetSystemPowerStatus.side_effect = power
            dll.user32.GetLastInputInfo.side_effect = OSError()
            self.assertEqual(session_status(), (None, True))
