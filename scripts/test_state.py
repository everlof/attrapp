"""The phone's state (experiments/state_device.py, TODO T47): what is asked for, and what reaches the device's notifyutil.

The device's tools are never run: xctest_device.simctl is replaced by a recorder.
"""
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import state_device


def answered(stdout="", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout, "")


class Words(unittest.TestCase):
    def test_reads_each_kind_in_order(self):
        self.assertEqual(state_device.parse(["battery", "12%", "charging", "lowpower", "on", "thermal", "serious", "memory-warning", "battery", "none"]),
                         [("battery", (12, "charging")), ("lowpower", True), ("thermal", "serious"), ("memory-warning", None), ("battery", None)])

    def test_a_battery_without_a_state_is_unplugged_or_full(self):
        self.assertEqual(state_device.parse(["battery", "40"]), [("battery", (40, "unplugged"))])
        self.assertEqual(state_device.parse(["battery", "100"]), [("battery", (100, "full"))])

    def test_refuses_what_it_does_not_know(self):
        for words in (["battery", "101"], ["battery"], ["lowpower"], ["lowpower", "maybe"], ["thermal", "hot"], ["wifi", "off"]):
            with self.assertRaises(ValueError, msg=words):
                state_device.parse(words)


class Device(unittest.TestCase):
    def setUp(self):
        self.calls = []
        patcher = mock.patch.object(state_device.xctest, "simctl", side_effect=self.simctl)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.held = {}

    def simctl(self, *arguments, limit=300):
        self.calls.append(arguments)
        if arguments[2:3] == ("notifyutil",) and "-g" in arguments:
            return answered("".join(f"{key} {self.held.get(key, 0)}\n" for key in arguments[4::2]))
        return answered()

    def test_low_power_and_heat_are_the_states_foundation_reads(self):
        state_device.apply("UDID", ("lowpower", True))
        state_device.apply("UDID", ("thermal", "critical"))
        self.assertEqual(self.calls, [("spawn", "UDID", "notifyutil", "-s", "com.apple.system.lowpowermode", "1", "-p", "com.apple.system.lowpowermode"),
                                      ("spawn", "UDID", "notifyutil", "-s", "com.apple.system.thermalpressurelevel", "30", "-p",
                                       "com.apple.system.thermalpressurelevel")])

    def test_the_battery_is_packed_as_iokit_reads_it_and_the_status_bar_follows(self):
        state_device.apply("UDID", ("battery", (12, "charging")))
        self.assertEqual(self.calls[0][3:6], ("-s", "com.apple.system.powersources.percent", str((1 << 19) | (1 << 17) | 12)))
        self.assertEqual(self.calls[1], ("status_bar", "UDID", "override", "--batteryState", "charging", "--batteryLevel", "12"))

    def test_reads_back_what_the_device_holds(self):
        self.held = {"com.apple.system.powersources.percent": (1 << 19) | (1 << 21) | 100, "com.apple.system.lowpowermode": 1,
                     "com.apple.system.thermalpressurelevel": 20}
        self.assertEqual(state_device.current("UDID"), dict(battery="100% full", lowpower="on", thermal="serious"))
        self.held = {}
        self.assertEqual(state_device.current("UDID"), dict(battery="none", lowpower="off", thermal="nominal"))

    def test_a_failing_notifyutil_is_said(self):
        state_device.xctest.simctl.side_effect = lambda *arguments, limit=300: answered("no notifyd", 1)
        with self.assertRaises(RuntimeError):
            state_device.apply("UDID", ("lowpower", False))


if __name__ == "__main__":
    unittest.main()
