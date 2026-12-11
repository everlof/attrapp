"""The phone's motion (experiments/motion_device.py, TODO T50): the words, the motion file they make, and what reaches
the device.

The device's tools are never run: the device is found by a stand-in for `find`, xctest_device.simctl is replaced by a
recorder, and the library's build and its link into the device's folder of libraries are stand-ins too. The motion is
written into a temporary folder.
"""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import motion_device


def answered(stdout="", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout, "")


class Words(unittest.TestCase):
    def test_reads_each_kind_in_order(self):
        self.assertEqual(motion_device.parse(["flat", "tilt", "30", "-10", "heading", "450", "turn", "-45", "walk", "--pace", "120", "run",
                                              "cycle", "drive", "still", "steps", "12", "floors", "2", "1", "height", "10", "ground", "120",
                                              "shake", "none"]),
                         [("pose", (0.0, 0.0)), ("pose", (30.0, -10.0)), ("heading", 90.0), ("turn", -45.0), ("gait", ("walk", 120.0, 0.75)),
                          ("gait", ("run", 165, 1.15)), ("gait", ("cycle", 80, 0.0)), ("gait", ("drive", 0, 0.0)), ("gait", ("still", 0, 0.0)),
                          ("steps", 12), ("floors", (2, 1)), ("height", 10.0), ("ground", 120.0), ("shake", motion_device.SHAKE_SECONDS),
                          ("none", None)])

    def test_a_roll_and_floors_down_may_be_left_out(self):
        self.assertEqual(motion_device.parse(["tilt", "20", "floors", "3", "walk", "--pace=90"]),
                         [("pose", (20.0, 0.0)), ("floors", (3, 0)), ("gait", ("walk", 90.0, 0.75))])

    def test_play_takes_a_file_and_may_loop(self):
        self.assertEqual(motion_device.parse(["play", "walk.json", "--loop", "still"]), [("play", ("walk.json", True)), ("gait", ("still", 0, 0.0))])

    def test_the_headphones_words(self):
        self.assertEqual(motion_device.parse(["headphones", "headphones", "right", "headphones", "off", "head", "20", "head", "-10", "5", "30",
                                              "nod", "head-shake", "still"]),
                         [("headphones", "left"), ("headphones", "right"), ("headphones", "off"), ("head", (20.0, 0.0, 0.0)), ("head", (-10.0, 5.0, 30.0)),
                          ("gesture", "nod"), ("gesture", "shake"), ("gait", ("still", 0, 0.0))])

    def test_refuses_what_it_does_not_know(self):
        for words in (["tilt"], ["tilt", "95"], ["tilt", "x"], ["turn"], ["steps", "-1"], ["steps", "2.5"], ["floors", "-1"], ["drive", "--pace", "50"],
                      ["walk", "--pace", "0"], ["play"], ["jump"], ["height", "nan"], ["head"], ["head", "100"], ["head", "0", "0", "200"]):
            with self.assertRaises(ValueError, msg=words):
                motion_device.parse(words)


class Motion(unittest.TestCase):
    """The motion file, step by step, and what the library would work out of it at a later time."""

    def apply(self, motion, words, at, home=None):
        for step in motion_device.parse(words):
            motion = motion_device.apply(motion, step, at, home)
        return motion

    def test_a_first_change_starts_still_and_flat(self):
        motion = self.apply(None, ["tilt", "30"], 1000)
        self.assertEqual(motion["pose"], dict(pitch=30.0, roll=0.0))
        self.assertEqual(motion["gait"]["kind"], "still")
        self.assertEqual(motion["began"], 1000)

    def test_a_turn_keeps_the_yaw_it_has_reached(self):
        motion = self.apply(None, ["turn", "90"], 1000)
        motion = self.apply(motion, ["turn", "0"], 1002)
        self.assertEqual(motion["heading"], dict(yaw=90.0, rate=0.0, at=1002))
        self.assertEqual(motion_device.describe(motion, 1010)["heading"], 180.0)

    def test_a_new_motion_has_the_top_to_magnetic_north(self):
        motion = self.apply(None, ["flat"], 1000)
        self.assertEqual(motion["heading"]["yaw"], 270.0)
        self.assertEqual(motion_device.describe(motion, 1000)["heading"], 0.0)

    def test_the_heading_is_the_tops_and_the_yaw_coremotions_from_north_to_the_x_axis(self):
        motion = self.apply(None, ["heading", "90"], 1000)
        self.assertEqual(motion["heading"]["yaw"], 180.0)
        self.assertEqual(motion_device.describe(motion, 1000)["heading"], 90.0)

    def test_steps_come_at_the_cadence_and_from_events(self):
        motion = self.apply(None, ["walk", "--pace", "120"], 1000)
        motion = self.apply(motion, ["still", "steps", "5"], 1060)
        motion = self.apply(motion, ["run"], 1100)
        self.assertEqual(motion_device.walked(motion, 1000, 1059.9)["steps"], 119)
        self.assertEqual(motion_device.walked(motion, 1000, 1060)["steps"], 125)
        self.assertEqual(motion_device.walked(motion, 1000, 1100)["steps"], 125)
        self.assertEqual(motion_device.walked(motion, 1000, 1120)["steps"], 125 + 55)
        self.assertEqual([each["kind"] for each in motion["history"]], ["still", "walk", "still", "run"])

    def test_floors_climb_by_the_stairs_and_a_lift_counts_none(self):
        motion = self.apply(None, ["floors", "2"], 1000)
        self.assertEqual(motion_device.height_at(motion, 1000), 0)
        self.assertAlmostEqual(motion_device.height_at(motion, 1000 + 3 / motion_device.STAIRS), 3)
        self.assertEqual(motion_device.height_at(motion, 2000), 6)
        motion = self.apply(motion, ["height", "1"], 2000)
        self.assertEqual(motion_device.height_at(motion, 2003), 3)
        self.assertEqual(motion_device.height_at(motion, 2010), 1)
        self.assertEqual(motion_device.walked(motion, 0, 3000)["floorsUp"], 2)

    def test_a_shake_alone_sets_nothing(self):
        self.assertIsNone(self.apply(None, ["shake"], 1000))
        motion = self.apply(self.apply(None, ["flat"], 1000), ["shake"], 1001)
        self.assertEqual(motion["shake"], dict(at=1001, seconds=motion_device.SHAKE_SECONDS))

    def test_headphones_are_put_on_and_taken_off_with_the_heads_pose_kept(self):
        motion = self.apply(None, ["head", "10", "0", "-20"], 1000)
        self.assertEqual(motion["headphones"], dict(connected=False, location="left", pose=dict(pitch=10.0, roll=0.0, yaw=-20.0)))
        motion = self.apply(motion, ["headphones", "right"], 1001)
        self.assertEqual((motion["headphones"]["connected"], motion["headphones"]["location"], motion["headphones"]["since"]), (True, "right", 1001))
        motion = self.apply(motion, ["nod"], 1002)
        self.assertEqual(motion["headphones"]["gesture"], dict(kind="nod", at=1002, seconds=motion_device.GESTURE_SECONDS))
        motion = self.apply(motion, ["headphones", "off"], 1003)
        self.assertEqual((motion["headphones"]["connected"], motion["headphones"]["location"], motion["headphones"]["pose"]["yaw"]), (False, "right", -20.0))
        self.assertEqual(motion_device.describe(motion, 1004)["headphones"], dict(on=False, sensors="right", head=dict(pitch=10.0, roll=0.0, yaw=-20.0)))
        later = motion_device.shifted(motion, 100)
        self.assertEqual((later["headphones"]["since"], later["headphones"]["gesture"]["at"]), (1103, 1102))     # taken off at 1003
        self.assertNotIn("headphones", motion_device.describe(self.apply(None, ["flat"], 1000), 1000))

    def test_none_takes_the_motion_away(self):
        self.assertIsNone(self.apply(None, ["walk", "none"], 1000))

    def test_a_recording_is_copied_beside_the_motion_and_checked(self):
        with tempfile.TemporaryDirectory() as scratch:
            scratch = pathlib.Path(scratch)
            (scratch / "walk.json").write_text(json.dumps([dict(t=0, attitude=[0, 0, 0]), dict(t=2.5, attitude=[10, 0, 0])]))
            motion = self.apply(None, ["play", str(scratch / "walk.json")], 1000, scratch / "home")
            self.assertEqual(motion["play"], dict(file="recording-1000000.json", at=1000, loop=False, samples=2, seconds=2.5))
            self.assertTrue((scratch / "home" / "recording-1000000.json").exists())
            (scratch / "bad.json").write_text(json.dumps([dict(attitude=[0, 0, 0])]))
            with self.assertRaises(ValueError):
                self.apply(None, ["play", str(scratch / "bad.json")], 1000, scratch / "home")

    def test_a_motion_shifted_is_the_same_motion_later(self):
        with tempfile.TemporaryDirectory() as scratch:
            scratch = pathlib.Path(scratch)
            (scratch / "sway.json").write_text(json.dumps([dict(t=0, attitude=[0, 0, 0]), dict(t=1, attitude=[5, 0, 0])]))
            motion = self.apply(None, ["walk", "turn", "10", "floors", "1"], 1000)
            motion = self.apply(motion, ["steps", "7", "shake", "play", str(scratch / "sway.json")], 1050, scratch / "home")
            later = motion_device.shifted(motion, 500.5)
        self.assertEqual(motion["gait"]["since"], 1000)                   # the motion given is left as it was
        self.assertEqual((later["began"], later["gait"]["since"], later["heading"]["at"], later["height"]["at"], later["shake"]["at"],
                          later["play"]["at"]), (1500.5, 1500.5, 1500.5, 1500.5, 1550.5, 1550.5))
        self.assertEqual([each["since"] for each in later["history"]], [1500.5, 1500.5])
        self.assertEqual([each["at"] for each in later["events"]], [1500.5, 1550.5])
        self.assertEqual(later["play"]["file"], motion["play"]["file"])
        for at in (1000, 1020, 1060, 1200):
            self.assertEqual(motion_device.walked(later, 1500.5, at + 500.5), motion_device.walked(motion, 1000, at))
            self.assertEqual(motion_device.height_at(later, at + 500.5), motion_device.height_at(motion, at))
            self.assertEqual(motion_device.yaw_at(later, at + 500.5), motion_device.yaw_at(motion, at))
        self.assertIsNone(motion_device.shifted(None, 10))

    def test_gravity_follows_coremotions_pitch_and_roll(self):
        self.assertEqual([round(value, 4) for value in motion_device.gravity_of(0, 0)], [0, 0, -1])
        self.assertEqual([round(value, 4) for value in motion_device.gravity_of(30, 0)], [0, -0.5, -0.866])
        self.assertEqual([round(value, 4) for value in motion_device.gravity_of(0, 90)], [1, 0, 0])


class MagneticModel(unittest.TestCase):
    """The World Magnetic Model as the journey reckons it, which says what the library's true north is to be."""

    DIPOLE = "    2025.0            WMM-TEST        01/01/2025\r\n  1  0  -30000.0       0.0       12.0        0.0\r\n" + "9" * 48 + "\r\n"

    def test_reads_the_epoch_and_the_coefficients_up_to_the_end_mark(self):
        self.assertEqual(motion_device.magnetic_model(self.DIPOLE + "  1  1  1.0  2.0  3.0  4.0\r\n"), (2025.0, {(1, 0): (-30000.0, 0.0, 12.0, 0.0)}))

    def test_an_axial_dipole_points_to_geographic_north_at_the_equator(self):
        north, east, down, declination = motion_device.field_of_the_earth(motion_device.magnetic_model(self.DIPOLE), 0, 0, 0, 2025.0)
        self.assertAlmostEqual(north, 30000 * (6371.2 / 6378.137) ** 3, places=6)
        self.assertAlmostEqual(east, 0, places=9)
        self.assertAlmostEqual(down, 0, places=6)
        self.assertAlmostEqual(declination, 0, places=9)

    def test_a_year_on_the_coefficients_change_by_a_years_worth(self):
        later = motion_device.field_of_the_earth(motion_device.magnetic_model(self.DIPOLE), 0, 0, 0, 2027.0)[0]
        self.assertAlmostEqual(later, (30000 - 2 * 12) * (6371.2 / 6378.137) ** 3, places=6)

    def test_the_runtimes_model_gives_noaas_test_values(self):
        try:
            model = motion_device.magnetic_model(motion_device.runtime_model())
        except AssertionError:
            self.skipTest("no Simulator runtime with CoreLocation's World Magnetic Model on this Mac")
        if model[0] != 2025.0:
            self.skipTest(f"the runtime carries the model of {model[0]}, not WMM-2025's whose test values these are")
        for year, kilometres, latitude, longitude, *published in motion_device.WMM_TEST_VALUES:
            reckoned = motion_device.field_of_the_earth(model, latitude, longitude, kilometres, year)
            for value, wanted in zip(reckoned[:3], published[:3]):
                self.assertLess(abs(value - wanted), 0.1, (year, kilometres, latitude, longitude))
            self.assertLess(abs(reckoned[3] - published[3]), 0.01, (year, kilometres, latitude, longitude))


class Device(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.state = "Booted"
        for name, value in (("simctl", mock.Mock(side_effect=self.simctl)),):
            patcher = mock.patch.object(motion_device.xctest, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("find", lambda device: ("UDID", self.state)), ("folder", lambda udid: pathlib.Path(self.scratch.name) / udid),
                            ("in_apps", lambda udid: dict(path="attrapp-motion.dylib", inApps="those opened from now on in this device")),
                            ("linked", lambda udid: False)):
            patcher = mock.patch.object(motion_device, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def simctl(self, *arguments, limit=300):
        self.calls.append(arguments)
        return answered()

    def held(self):
        return motion_device.held(pathlib.Path(self.scratch.name) / "UDID")

    def test_a_shake_is_uikits_notification_posted_in_the_device(self):
        result = motion_device.change("UDID", ["shake"])
        self.assertEqual(self.calls, [("spawn", "UDID", "notifyutil", "-p", "com.apple.UIKit.SimulatorShake")])
        self.assertEqual(result["changed"], [dict(what="shake", value=motion_device.SHAKE_SECONDS, posted=motion_device.SHAKE, inTheAccelerometer=False)])
        self.assertIsNone(self.held())
        self.assertNotIn("library", result)

    def test_a_shake_needs_the_device_running(self):
        self.state = "Shutdown"
        with self.assertRaises(ValueError):
            motion_device.change("UDID", ["shake"])
        self.assertEqual(self.calls, [])

    def test_a_motion_is_a_file_and_puts_the_library_into_apps(self):
        result = motion_device.change("UDID", ["tilt", "30", "walk"])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.held()["pose"], dict(pitch=30.0, roll=0.0))
        self.assertEqual(self.held()["gait"]["kind"], "walk")
        self.assertEqual(result["library"]["inApps"], "those opened from now on in this device")
        self.assertEqual(result["now"]["gait"], "walk")

    def test_with_no_words_it_only_says(self):
        motion_device.change("UDID", ["flat"])
        before = (pathlib.Path(self.scratch.name) / "UDID" / "motion.json").read_text()
        result = motion_device.change("UDID", [])
        self.assertEqual((pathlib.Path(self.scratch.name) / "UDID" / "motion.json").read_text(), before)
        self.assertEqual(result["changed"], [])
        self.assertIn("libraryInApps", result)

    def test_none_takes_the_file_away(self):
        motion_device.change("UDID", ["walk"])
        result = motion_device.change("UDID", ["none"])
        self.assertIsNone(self.held())
        self.assertTrue(result["now"]["motion"].startswith("none"))
        self.assertNotIn("library", result)


class Command(unittest.TestCase):
    def test_attrapp_motion_hands_on_the_words_that_begin_with_a_dash(self):
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import simulacrum
        given = ["walk", "--pace", "120", "tilt", "0", "-45", "play", "walk.json", "--loop"]
        self.assertEqual(simulacrum.arguments(["motion", "SIMULACRUM MOTION", *given]).what, given)
        self.assertEqual(simulacrum.arguments(["motion", "SIMULACRUM MOTION"]).what, [])


if __name__ == "__main__":
    unittest.main()
