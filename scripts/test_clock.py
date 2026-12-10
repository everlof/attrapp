"""A clock of its own for an app (experiments/clock_device.py, TODO T51): the words, the moved clock's arithmetic, and what
reaches the device: its state file, its notifyutil and its launchd.

The device's tools are never run: xctest_device.simctl is replaced by a recorder, the device's folder by a temporary one.
"""
import datetime
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
import zoneinfo
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import clock_device

UNSET = clock_device.UNSET
REAL = 1_796_768_543.25                              # a real time, in Unix seconds, for the arithmetic


def answered(stdout="", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout, "")


class Words(unittest.TestCase):
    def test_reads_each_kind_in_order(self):
        self.assertEqual(clock_device.parse(["zone", "Europe/Stockholm", "now", "2027-03-28T01:59:50", "shift", "+1h30m", "rate", "60", "zone", "mac",
                                             "reset"]),
                         [("zone", "Europe/Stockholm"), ("now", datetime.datetime(2027, 3, 28, 1, 59, 50)), ("shift", 5400.0), ("rate", 60.0),
                          ("zone", None), ("reset", None)])

    def test_shifts_in_every_unit(self):
        self.assertEqual([clock_device.seconds(text) for text in ("+1d", "-90m", "45s", "+1w", "-1h30m", "+0.5h")],
                         [86400, -5400, 45, 7 * 86400, -5400, 1800])

    def test_a_time_with_an_offset_or_z(self):
        self.assertEqual(clock_device.parse(["now", "2027-03-28T01:59:50Z"])[0][1].timestamp(),
                         datetime.datetime(2027, 3, 28, 1, 59, 50, tzinfo=datetime.timezone.utc).timestamp())
        self.assertEqual(clock_device.parse(["now", "2027-03-28T01:59:50+01:00"])[0][1].utcoffset(), datetime.timedelta(hours=1))

    def test_refuses_what_it_does_not_know(self):
        for words in (["rate", "-1"], ["rate", "fast"], ["rate"], ["shift", "1x"], ["shift"], ["now", "tomorrow"], ["now"],
                      ["zone", "Nowhere/Land"], ["zone"], ["battery", "12"]):
            with self.assertRaises(ValueError, msg=words):
                clock_device.parse(words)


class Arithmetic(unittest.TestCase):
    def test_now_is_read_in_the_zone_the_command_leaves(self):
        state = clock_device.apply(UNSET, clock_device.parse(["now", "2027-03-28T01:59:50", "zone", "Europe/Stockholm"]), REAL)
        shown = datetime.datetime.fromtimestamp(clock_device.moved(state, REAL), zoneinfo.ZoneInfo("Europe/Stockholm"))
        self.assertEqual(shown.replace(microsecond=0).isoformat(), "2027-03-28T01:59:50+01:00")
        self.assertEqual(state["zone"], "Europe/Stockholm")
        self.assertEqual(state["anchor"], int(REAL))

    def test_the_clock_keeps_running_across_a_shift_and_a_rate(self):
        state = clock_device.apply(UNSET, [("shift", 86400.0)], REAL)
        self.assertAlmostEqual(clock_device.moved(state, REAL + 10) - (REAL + 10), 86400, places=2)
        faster = clock_device.apply(state, [("rate", 60.0)], REAL + 10)
        self.assertAlmostEqual(clock_device.moved(faster, REAL + 10), clock_device.moved(state, REAL + 10), places=2)
        self.assertAlmostEqual(clock_device.moved(faster, REAL + 11) - clock_device.moved(faster, REAL + 10), 60, places=2)
        stopped = clock_device.apply(faster, [("rate", 0.0)], REAL + 20)
        self.assertAlmostEqual(clock_device.moved(stopped, REAL + 20), clock_device.moved(stopped, REAL + 500), places=2)
        again = clock_device.apply(stopped, [("rate", 1.0)], REAL + 500)
        self.assertAlmostEqual(clock_device.moved(again, REAL + 501) - clock_device.moved(stopped, REAL + 20), 1, places=2)

    def test_reset_and_a_clock_back_where_it_was_are_nothing_set(self):
        state = clock_device.apply(UNSET, clock_device.parse(["shift", "+1d", "zone", "Asia/Tokyo"]), REAL)
        self.assertEqual(clock_device.apply(state, [("reset", None)], REAL), UNSET)
        self.assertEqual(clock_device.apply(UNSET, [("shift", 60.0), ("shift", -60.0)], REAL), UNSET)
        self.assertEqual(clock_device.apply(state, [("reset", None), ("zone", "Asia/Tokyo")], REAL)["zone"], "Asia/Tokyo")

    def test_says_what_it_holds(self):
        state = clock_device.apply(UNSET, clock_device.parse(["zone", "America/New_York", "now", "2027-03-14T03:00:00"]), REAL)
        said = clock_device.describe(state, REAL)
        self.assertEqual((said["clock"], said["now"], said["zone"], said["rate"]), ("moved", "2027-03-14T03:00:00-04:00", "America/New_York", 1.0))
        self.assertEqual(clock_device.describe(UNSET, REAL)["clock"], "the Mac's")


class StatusBar(unittest.TestCase):
    def test_the_bars_time_is_the_apps_minute_or_the_one_before_in_either_way_of_writing_hours(self):
        shows = clock_device.bar_shows
        self.assertTrue(shows({"time": "1:59"}, {"date": "2027-03-14 01:59:52"}))
        self.assertTrue(shows({"time": "13:59"}, {"date": "2027-03-14 13:59:52"}))
        self.assertTrue(shows({"time": "11:59"}, {"date": "2027-03-29 00:00:01"}))     # given a moment before midnight
        self.assertTrue(shows({"time": "12:00"}, {"date": "2027-03-29 00:00:01"}))
        self.assertFalse(shows({"time": "7:59"}, {"date": "2027-03-14 01:59:52"}))     # the Mac's time zone's
        self.assertFalse(shows({"time": "2:01"}, {"date": "2027-03-14 01:59:52"}))
        self.assertFalse(shows(None, {"date": "2027-03-14 01:59:52"}))
        self.assertFalse(shows({"time": "1:59 PM"}, {"date": "2027-03-14 13:59:52"}))


class Device(unittest.TestCase):
    def setUp(self):
        self.calls = []
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = pathlib.Path(folder.name)
        for target, value in ((clock_device.xctest, dict(simctl=mock.DEFAULT, SIMULATORS=self.folder)),
                              (clock_device, dict(booted=mock.DEFAULT, newest=mock.DEFAULT))):
            patcher = mock.patch.multiple(target, **value)
            patched = patcher.start()
            self.addCleanup(patcher.stop)
            if "simctl" in patched:
                patched["simctl"].side_effect = self.simctl
            if "booted" in patched:
                patched["booted"].side_effect = lambda device: "UDID"
                patched["newest"].return_value = self.folder / "build/clock-9/attrapp-clock.dylib"

    def simctl(self, *arguments, limit=300):
        self.calls.append(arguments)
        return answered()

    def file(self):
        return json.loads((self.folder / "UDID/data/Library/attrapp/clock.json").read_text())

    def test_writes_the_state_then_posts_it_then_the_devices_own_notifications(self):
        done = clock_device.change("SIMULACRUM CLOCK", ["zone", "Europe/Stockholm", "shift", "+1d"])
        self.assertEqual(self.file()["device"]["zone"], "Europe/Stockholm")
        self.assertAlmostEqual(self.file()["device"]["offset"] + self.file()["device"]["anchor"], done["now"]["offsetSeconds"] + self.file()["device"]["anchor"], delta=1)
        self.assertEqual(self.calls, [("spawn", "UDID", "notifyutil", "-p", "dev.attrapp.clock"),
                                      ("spawn", "UDID", "launchctl", "setenv", "TZ", "Europe/Stockholm"),
                                      ("spawn", "UDID", "notifyutil", "-p", "com.apple.system.clock_set", "-p", "com.apple.system.timezone", "-p",
                                       "SignificantTimeChangeNotification")])
        self.assertEqual(done["posted"], ["clock", "zone", "significant"])

    def test_a_recording_of_the_networks_is_dated_again_to_reach_a_clock_moved_ahead(self):
        recording = self.folder / "UDID/data/Library/attrapp/network/recording.json"
        recording.parent.mkdir(parents=True)
        recording.write_text(json.dumps(dict(until=time.time() + 3600)) + "\n")
        clock_device.change("UDID", ["shift", "+1d"], app="dev.example.app")
        written = [call for call in self.calls if call[2:6] == ("defaults", "write", "com.apple.CFNetwork", "har-capture-global")]
        self.assertEqual(len(written), 1)
        self.assertAlmostEqual(datetime.datetime.strptime(written[0][7], "%Y-%m-%d %H:%M:%S %z").timestamp() - time.time(), 86400 + 3600, delta=5)
        self.assertEqual(self.calls[-1], ("spawn", "UDID", "notifyutil", "-p", "com.apple.CFNetwork.har-capture-update"))
        self.assertAlmostEqual(clock_device.latest("UDID", 1000.0) - 1000.0, 86400, delta=2)

    def test_a_rate_alone_is_a_clock_change(self):
        clock_device.change("UDID", ["rate", "60"])
        self.assertEqual(self.calls[-1], ("spawn", "UDID", "notifyutil", "-p", "com.apple.system.clock_set", "-p", "SignificantTimeChangeNotification"))

    def test_one_apps_clock_leaves_the_device_and_its_launchd_alone(self):
        clock_device.change("UDID", ["shift", "+1h"])
        self.calls.clear()
        clock_device.change("UDID", ["zone", "Asia/Tokyo", "shift", "+1d"], app="dev.example.app")
        whole = self.file()
        self.assertEqual(whole["apps"]["dev.example.app"]["zone"], "Asia/Tokyo")
        self.assertIsNone(whole["device"]["zone"])
        self.assertNotIn("launchctl", [call[2] for call in self.calls])
        # The app's clock went on from the device's: an hour, then a day.
        self.assertAlmostEqual(clock_device.held("UDID", "dev.example.app")["offset"] + clock_device.held("UDID", "dev.example.app")["anchor"]
                               - clock_device.held("UDID")["offset"] - clock_device.held("UDID")["anchor"], 86400, delta=2)
        self.assertTrue(clock_device.held("UDID", "dev.example.app")["perApp"])
        self.assertFalse(clock_device.held("UDID", "dev.other.app")["perApp"])
        clock_device.change("UDID", ["reset"], app="dev.example.app")
        self.assertEqual(self.file()["apps"], {})
        self.assertIn("device", self.file())

    def test_reset_takes_the_zone_out_of_launchd_and_the_state_out_of_the_file(self):
        clock_device.change("UDID", ["zone", "Asia/Tokyo"])
        clock_device.change("UDID", ["reset"])
        self.assertNotIn("device", self.file())
        self.assertIn(("spawn", "UDID", "launchctl", "unsetenv", "TZ"), self.calls)

    def test_puts_the_library_where_the_home_screen_puts_it_into_apps(self):
        self.assertTrue(clock_device.change("UDID", ["shift", "+1d"])["library"]["inApps"].startswith("none by itself"))
        insert = self.folder / "UDID/data/Library/attrapp/insert"
        insert.mkdir(parents=True)
        done = clock_device.change("UDID", ["shift", "+1d"])
        self.assertEqual(done["library"]["inApps"], "those opened from now on in this device")
        self.assertEqual(os.readlink(insert / "attrapp-clock.dylib"), str(self.folder.resolve() / "build/clock-9/attrapp-clock.dylib"))
        self.assertEqual(clock_device.placed("UDID"), insert / "attrapp-clock.dylib")
        given = self.folder / "build/clock-3/attrapp-clock.dylib"
        clock_device.change("UDID", ["rate", "2"], library=given)
        self.assertEqual(os.readlink(insert / "attrapp-clock.dylib"), str(given.resolve()))
        self.assertNotIn("library", clock_device.change("UDID", ["rate", "1"], place=False))

    def test_without_words_it_only_says(self):
        self.assertEqual(clock_device.change("UDID", [])["now"]["clock"], "the Mac's")
        self.assertEqual(self.calls, [])

    def test_a_failing_notifyutil_is_said(self):
        clock_device.xctest.simctl.side_effect = lambda *arguments, limit=300: answered("no notifyd", 1)
        with self.assertRaises(RuntimeError):
            clock_device.change("UDID", ["shift", "+1d"])


class Reading(unittest.TestCase):
    def test_skews_are_by_the_files_own_time_and_the_macs_monotonic_clocks(self):
        written = time.time() - 2
        uptime = time.clock_gettime(time.CLOCK_UPTIME_RAW) - 2
        with tempfile.TemporaryDirectory() as folder:
            documents = pathlib.Path(folder) / "Documents"
            documents.mkdir()
            path = documents / "clock.json"
            path.write_text(json.dumps(dict(readers={"Date()": written + 86400, "time": written, "systemUptime": uptime,
                                                     "CACurrentMediaTime": uptime - 3600}, counts={})))
            os.utime(path, (written, written))
            with mock.patch.object(clock_device.xctest, "simctl", return_value=answered(folder + "\n")):
                found = clock_device.said("UDID", "dev.example.app")
        self.assertAlmostEqual(found["skew"]["Date()"], 86400, delta=0.05)
        self.assertAlmostEqual(found["skew"]["time"], 0, delta=0.05)
        self.assertAlmostEqual(found["skew"]["systemUptime"], 0, delta=0.5)
        self.assertAlmostEqual(found["skew"]["CACurrentMediaTime"], -3600, delta=0.5)

    def test_counts_are_what_a_step_added(self):
        now = dict(counts=dict(day=2, clock=3), timeZone=dict(identifier="Europe/Stockholm", secondsFromGMT=7200, summer=True), date="2027-03-29 00:00:01")
        self.assertTrue(clock_device.checked(now, dict(counts=dict(day=1), zone="Europe/Stockholm", offset=7200, summer=True, date="2027-03-29"),
                                             dict(day=1, clock=3)))
        self.assertFalse(clock_device.checked(now, dict(counts=dict(day=1)), dict(day=2)))
        self.assertFalse(clock_device.checked(now, dict(zone="Europe/Paris")))
        self.assertFalse(clock_device.checked(None, {}))


if __name__ == "__main__":
    unittest.main()
