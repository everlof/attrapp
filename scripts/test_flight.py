"""A flight recorder for an app (experiments/flight_device.py, TODO T55): how a flight's touches are timed and told
apart, how a replay is compared with the flight, the device's state file, and what the commands refuse. Nothing here
runs a Mac tool: whatever would ask the device is patched."""
import contextlib
import datetime
import importlib.util
import io
import json
import math
import os
import pathlib
import plistlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import flight_device


def touch(uptime, phase, finger=1, x=0.5, y=0.5, target=None, flight="F"):
    line = dict(flight=flight, kind="recording", pid=7, uptime=uptime, phase=phase, finger=finger, x=x, y=y)
    if target:
        line["target"] = target
    return line


class Steps(unittest.TestCase):
    def test_touches_are_timed_from_when_the_app_became_active(self):
        lines = [dict(flight="F", event="active", uptime=100.0), touch(99.9, "began", target=dict(identifier="next")), touch(101.25, "ended"),
                 dict(flight="F", event="active", uptime=105.0), touch(106.5, "began", finger=2)]
        active, steps = flight_device.steps_of(lines)
        self.assertEqual(active, 100.0)
        # A touch whose own time comes before the line that the app is active is sent at once.
        self.assertEqual([(each["at"], each["phase"], each["finger"]) for each in steps], [(0.0, "began", 1), (1.25, "ended", 1), (6.5, "began", 2)])
        self.assertEqual(steps[0]["target"], dict(identifier="next"))
        self.assertNotIn("target", steps[1])
        with self.assertRaises(ValueError):
            flight_device.steps_of([touch(1.0, "began")])

    def test_a_touch_runs_from_its_fingers_beginning_to_its_end(self):
        steps = [dict(at=0, phase="began", finger=1, x=0.1, y=0.1), dict(at=0.1, phase="began", finger=2, x=0.2, y=0.2),
                 dict(at=0.2, phase="moved", finger=1, x=0.15, y=0.1), dict(at=0.3, phase="ended", finger=2, x=0.2, y=0.2),
                 dict(at=0.4, phase="cancelled", finger=1, x=0.15, y=0.1), dict(at=0.5, phase="moved", finger=3, x=0, y=0)]
        touches = flight_device.touches_of(steps)
        self.assertEqual([(each["began"]["finger"], each["moves"], each["ended"]["phase"]) for each in touches], [(1, 1, "cancelled"), (2, 0, "ended")])

    def test_what_a_touch_began_on_is_its_identifier_then_its_label_then_its_class(self):
        self.assertEqual(flight_device.what(dict(identifier="next", label="Next", **{"class": "UIButtonLabel"})), "next")
        self.assertEqual(flight_device.what(dict(label="Next", **{"class": "UIButtonLabel"})), "Next")
        self.assertEqual(flight_device.what({"class": "_UIHostingView"}), "_UIHostingView")
        self.assertEqual(flight_device.what(None), "nothing")

    def test_what_the_device_was_given_is_timed_from_when_the_app_became_active(self):
        hand = dict(kind="hand", uptime=101.5, sender="ACEFADE00000007", mask=3, x=0.5, y=0.6, touch=1, range=1,
                    fingers=[dict(finger=1, identity=2, x=0.5, y=0.6, mask=3, touch=1, range=1)])
        text = dict(kind="text", uptime=102.5, sender="108AB34000006", encoding=0, quality=1.0, payload="Zg==", text="f")
        lines = [dict(event="watching", uptime=99.0), dict(hand, uptime=99.5), hand, dict(kind="key", uptime=102.0, sender="0", page=7, usage=4, down=1),
                 text, dict(kind="other", uptime=103.0, type=1), dict(event="done")]
        steps = flight_device.hands_of(lines, 100.0)
        self.assertEqual([each["at"] for each in steps], [1.5, 2.0, 2.5])
        self.assertEqual(steps[0]["hand"], hand["fingers"])
        self.assertEqual((steps[0]["mask"], steps[0]["sender"]), (3, "ACEFADE00000007"))
        self.assertEqual(steps[1], dict(at=2.0, key=4, page=7, down=True, sender="0"))
        self.assertEqual(steps[2], dict(at=2.5, text="f", payload="Zg==", encoding=0, quality=1.0, sender="108AB34000006"))

    def test_a_touch_begins_when_a_finger_comes_down(self):
        hands = [dict(at=0, hand=[dict(finger=1, touch=1)]), dict(at=0.1, hand=[dict(finger=1, touch=1)]),
                 dict(at=0.2, hand=[dict(finger=1, touch=1), dict(finger=2, touch=1)]), dict(at=0.3, key=4, down=True),
                 dict(at=0.4, hand=[dict(finger=1, touch=0), dict(finger=2, touch=1)]), dict(at=0.5, hand=[dict(finger=2, touch=0)]),
                 dict(at=0.6, hand=[dict(finger=1, touch=1)])]
        self.assertEqual(flight_device.begun_in(hands), 3)
        self.assertEqual(flight_device.begun_in([]), 0)

    def test_a_word_on_the_screens_keyboard(self):
        keyboard = [0, 0.6, 1, 0.4]
        # The keyboard's middle at the rows' heights, as flightwatch-probe-2 tapped it: g and v.
        self.assertEqual(tuple(round(each, 3) for each in flight_device.key_at("g", keyboard)), (0.5, 0.728))
        self.assertEqual(tuple(round(each, 3) for each in flight_device.key_at("v", keyboard)), (0.5, 0.792))
        self.assertEqual(tuple(round(each, 3) for each in flight_device.key_at("q", keyboard)), (0.05, 0.664))
        steps = flight_device.typing(keyboard, "ab")
        self.assertEqual([each["phase"] for each in steps], ["began", "ended", "began", "ended"])
        self.assertEqual([each["at"] for each in steps], [0.5, 0.56, 0.75, 0.81])
        with self.assertRaises(ValueError):
            flight_device.key_at("1", keyboard)

    def test_the_users_fingers_in_the_journey(self):
        said = dict(frames=dict(next=[0.4, 0.5, 0.2, 0.05], keep=[0.45, 0.6, 0.1, 0.04], level=[0.1, 0.7, 0.8, 0.04], levelThumb=[0.1, 0.705, 0.1, 0.03]))
        steps = flight_device.touching(said)
        began = [each for each in steps if each["phase"] == "began"]
        self.assertEqual([(round(each["x"], 3), round(each["y"], 3)) for each in began], [(0.5, 0.525)] * 3 + [(0.5, 0.62), (0.15, 0.72)])
        self.assertEqual(sum(1 for each in steps if each["phase"] == "moved"), 30)
        self.assertEqual(round(steps[-1]["x"], 3), round(0.1 + 0.8 * 0.7, 3))
        self.assertEqual([each["at"] for each in steps], sorted(each["at"] for each in steps))

    def test_keys_of_a_hardware_keyboard_by_their_usages(self):
        steps = flight_device.keys_of("ab z")
        self.assertEqual([(each["key"], each["down"]) for each in steps],
                         [(4, True), (4, False), (5, True), (5, False), (44, True), (44, False), (29, True), (29, False)])
        self.assertEqual({(each["page"], each["sender"]) for each in steps}, {(7, flight_device.KEYBOARD_SERVICE)})
        self.assertEqual([each["at"] for each in steps], [0.5, 0.55, 0.7, 0.75, 0.9, 0.95, 1.1, 1.15])
        with self.assertRaises(ValueError):
            flight_device.keys_of("A")

    def test_a_pinch_is_two_fingers_spreading_on_the_areas_middle_line(self):
        steps = flight_device.pinching([0.1, 0.2, 0.8, 0.1])
        self.assertEqual([(each["phase"], each["finger"]) for each in steps[:2]], [("began", 1), ("began", 2)])
        self.assertEqual([(each["phase"], each["finger"]) for each in steps[-2:]], [("ended", 1), ("ended", 2)])
        self.assertEqual({each["y"] for each in steps}, {0.25})
        self.assertEqual([round(each["x"], 3) for each in steps[:2] + steps[-2:]], [0.367, 0.633, 0.18, 0.82])
        self.assertEqual([each["at"] for each in steps], sorted(each["at"] for each in steps))
        self.assertTrue(all(left["at"] == right["at"] for left, right in zip(steps[::2], steps[1::2])))

    def test_what_the_fixture_was_told_of_a_pinch(self):
        said = dict(active=10.0, pinches=[[10.5, 1.02, 1], [10.52, 1.3, 2], [10.6, 2.1, 2], [10.7, 2.1, 3]])
        self.assertEqual(flight_device.told_pinch(said), (0.5, 2.1, 2))
        self.assertEqual(flight_device.told_pinch(dict(said, pinches=said["pinches"][:3])), (None, None, 0))   # never ended
        self.assertEqual(flight_device.told_pinch({}), (None, None, 0))


class Given(unittest.TestCase):
    """attrapp's commands written down in a flight being recorded, and given again."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.devices = pathlib.Path(folder.name) / "Devices"
        patcher = mock.patch.object(flight_device.xctest, "SIMULATORS", self.devices)
        patcher.start()
        self.addCleanup(patcher.stop)

    def device(self, udid, name, state=3, flight=None):
        (self.devices / udid / "data/Library/attrapp/flight").mkdir(parents=True)
        (self.devices / udid / "device.plist").write_bytes(plistlib.dumps(dict(UDID=udid, name=name, state=state)))
        if flight:
            flight_device.hold(udid, flight)

    def test_the_device_a_flight_is_recorded_in_is_found_by_its_udid_or_its_name(self):
        self.device("A", "PHONE", flight=dict(id="F", kind="recording", app="b"))
        self.device("B", "PLAYED", flight=dict(id="G", kind="playing", app="b"))
        self.device("C", "OFF", state=1, flight=dict(id="H", kind="recording", app="b"))
        self.assertEqual(flight_device.recording("A")[0], "A")
        self.assertEqual(flight_device.recording("PHONE")[1]["id"], "F")
        for device in ("PLAYED", "B", "OFF", "C", "NOBODY"):
            self.assertEqual(flight_device.recording(device), (None, None))

    def test_a_command_that_changes_something_is_written_down_with_the_files_it_read(self):
        self.device("A", "PHONE", flight=dict(id="F", kind="recording", app="b"))
        sound = self.devices.parent / "tone.wav"
        sound.write_bytes(b"RIFF")
        self.assertIsNone(flight_device.given("PHONE", "state", dict(what=[]), 5.0))           # only shows it
        self.assertIsNone(flight_device.given("PHONE", "nfc", dict(action="show", what=[]), 5.0))
        self.assertIsNone(flight_device.given("PHONE", "audio", dict(what=["played"]), 5.0))
        self.assertIsNone(flight_device.given("ELSEWHERE", "state", dict(what=["lowpower", "on"]), 5.0))
        flight_device.given("PHONE", "state", dict(what=["lowpower", "on"], action=None, app=None), 101.5)
        flight_device.given("PHONE", "audio", dict(what=["hear", "file", str(sound), "-20"]), 103.0)
        flight_device.given("PHONE", "clock", dict(what=["shift", "+1d"], app="b"), 99.0)
        flight_device.given("PHONE", "audio", dict(what=["interrupt", "end", "--resume"]), 104.0)
        flight_device.given("PHONE", "audio", dict(what=["silent", "on"]), 104.5)
        flight_device.given("PHONE", "audio", dict(what=["headphones", "on"]), 104.75)
        lines = flight_device.written("A", "F", "given.ndjson")
        self.assertEqual([each["operation"] for each in lines], ["state", "audio", "clock", "audio", "audio", "audio"])
        self.assertEqual(lines[4]["what"], ["silent", "on"])
        self.assertEqual(lines[5]["what"], ["headphones", "on"])
        self.assertEqual(lines[3]["what"], ["interrupt", "end", "--resume"])
        self.assertNotIn("action", lines[0])
        self.assertEqual(lines[1]["what"], ["hear", "file", "flight:given/1-tone.wav", "-20"])
        self.assertEqual((flight_device.folder("A") / "given/1-tone.wav").read_bytes(), b"RIFF")
        steps = flight_device.given_of(lines, 100.0)
        self.assertEqual([each["at"] for each in steps], [1.5, 3.0, 0.0, 4.0, 4.5, 4.75])
        # with the Mac's wall time when it began, which the uptime clock's 99.0 was
        wall = steps[2].pop("wall")
        self.assertAlmostEqual(wall, time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW) + 99.0, delta=1.0)
        self.assertEqual(steps[2], dict(at=0.0, operation="clock", what=["shift", "+1d"], app="b"))

    def test_a_command_is_given_again_with_the_flights_own_files(self):
        with mock.patch.object(flight_device.state_device, "change") as state, mock.patch.object(flight_device.clock, "change") as clock:
            flight_device.give("U", dict(operation="state", what=["lowpower", "on"]), pathlib.Path("/f"))
            flight_device.give("U", dict(operation="clock", what=["now", "2027-01-01T00:00:00"], app="b"), pathlib.Path("/f"))
        state.assert_called_once_with("U", ["lowpower", "on"])
        clock.assert_called_once_with("U", ["now", "2027-01-01T00:00:00"], app="b")
        import audio_device
        with mock.patch.object(audio_device, "change") as audio:
            flight_device.give("U", dict(operation="audio", what=["hear", "file", "flight:given/1-tone.wav"]), pathlib.Path("/f"))
        audio.assert_called_once_with("U", ["hear", "file", "/f/given/1-tone.wav"])
        with self.assertRaises(ValueError):
            flight_device.give("U", dict(operation="network", what=["on"]), pathlib.Path("/f"))

    def test_what_the_camera_shows_is_written_down_in_each_flight_whose_app_asks_its_host(self):
        self.device("A", "PHONE", flight=dict(id="F", kind="recording", app="b", camera=dict(address="127.0.0.1:5826", sources=None, files={})))
        self.device("B", "OTHER", flight=dict(id="G", kind="recording", app="b", camera=dict(address="127.0.0.1:5820", sources=None, files={})))
        self.device("C", "NONE", flight=dict(id="H", kind="recording", app="b"))
        picture = self.devices.parent / "poster.png"
        picture.write_bytes(b"PNG")
        lines = flight_device.given_camera(5826, dict(what=[f"image:{picture}"], position="back"), 50.0)
        self.assertEqual([each["flight"] for each in lines], ["F"])
        self.assertEqual((lines[0]["what"], lines[0]["position"], lines[0]["port"]), (["image:flight:given/1-poster.png"], "back", 5826))
        self.assertEqual((flight_device.folder("A") / "given/1-poster.png").read_bytes(), b"PNG")
        self.assertEqual(flight_device.given_camera(5826, dict(what=["qr:two"], position="both"), 51.0)[0]["what"], ["qr:two"])
        self.assertEqual([each["what"] for each in flight_device.given_of(flight_device.written("A", "F", "given.ndjson"), 40.0)],
                         [["image:flight:given/1-poster.png"], ["qr:two"]])
        self.assertEqual(flight_device.written("B", "G", "given.ndjson"), [])

    def test_the_cameras_command_is_given_again_with_the_flights_own_file(self):
        import camera_device
        with mock.patch.object(camera_device, "show", return_value=dict(ok=True)) as show:
            flight_device.give("U", dict(operation="camera", what=["image:flight:given/1-poster.png"], position="back", port=5826), pathlib.Path("/f"))
            flight_device.give("U", dict(operation="camera", what=["qr:flight:given/x"], position="both", port=5826), pathlib.Path("/f"))
        self.assertEqual(show.call_args_list, [mock.call("image:/f/given/1-poster.png", "back", 5826), mock.call("qr:flight:given/x", "both", 5826)])
        with mock.patch.object(camera_device, "show", return_value=dict(ok=False, problem="no such file")), self.assertRaises(RuntimeError):
            flight_device.give("U", dict(operation="camera", what=["image:/gone.png"], port=5826), pathlib.Path("/f"))

    def test_the_commands_are_given_at_their_times(self):
        done = []
        with mock.patch.object(flight_device, "give", side_effect=[None, RuntimeError("no device")]) as give:
            flight_device.giving("U", [dict(at=0.0, operation="state", what=["lowpower", "on"]), dict(at=0.0, operation="motion", what=["walk"]),
                                       dict(at=9.0, operation="clock", what=["shift", "+1d"])],
                                 lambda at: None if at > 5 else at, pathlib.Path("/f"), done)
        self.assertEqual([("error" in each, each["operation"]) for each in done], [(False, "state"), (True, "motion"), (True, "clock")])
        # One whose opening of the app did not come in the replay is not given.
        self.assertEqual(give.call_count, 2)
        self.assertIn("not opened again", done[2]["error"])

    def test_simctls_calls_for_the_device_come_from_the_journal(self):
        self.device("A", "PHONE")
        payload = self.devices.parent / "push.json"
        payload.write_text("{}")
        calls = [dict(at=90.0, asked=["simctl", "openurl", "A", "x://early"]),
                 dict(at=110.0, asked=["simctl", "openurl", "A", "x://one"], code=0),
                 dict(at=111.0, asked=["simctl", "location", "PHONE", "set", "59.3,18.0"]),
                 dict(at=112.0, asked=["simctl", "push", "booted", "b", "push.json"], folder=str(self.devices.parent)),
                 dict(at=113.0, asked=["simctl", "push", "A", "b", "-"]),
                 dict(at=114.0, asked=["simctl", "openurl", "A", "x://failed"], code=1),
                 dict(at=115.0, asked=["simctl", "launch", "A", "b"]), dict(at=116.0, asked=["simctl", "openurl", "OTHER", "x://two"]),
                 dict(at=117.0, asked=["simctl", "--set", "/s", "openurl", "A", "x://three"]),
                 dict(at=118.0, asked=["simctl", "launch", "--console", "--terminate-running-process", "-w", "A", "b", "-base", "h"],
                      environment=["SIMCTL_CHILD_MODE", "SIMCTL_CHILD_OTHER"])]
        out = self.devices.parent / "flight"
        out.mkdir()
        with mock.patch.object(flight_device, "journal_calls", return_value=calls), mock.patch.object(flight_device.time, "time", return_value=200.0), \
                mock.patch.object(flight_device.time, "clock_gettime", return_value=100.0):
            steps, left = flight_device.simctl_given("A", 100.0, 5.0, out)
        # The Mac's time is the monotonic clock plus 100 s here, and the app became active at 5 s of it: 105 s.
        self.assertEqual([(each["at"], each["command"], each["what"]) for each in steps],
                         [(5.0, "openurl", ["x://one"]), (6.0, "location", ["set", "59.3,18.0"]), (7.0, "push", ["b", "flight:given/simctl-1-push.json"]),
                          (10.0, "launch", ["b"]), (13.0, "launch", ["b", "-base", "h"])])
        # launch keeps the option that ends a running app, not those for its output or a debugger, and the names of
        # the variables it was given.
        self.assertEqual([(each["options"], each["variables"]) for each in steps[3:]], [([], []), (["--terminate-running-process"], ["MODE", "OTHER"])])
        self.assertEqual(steps[2]["device"], "booted")
        self.assertEqual((out / "given/simctl-1-push.json").read_text(), "{}")
        self.assertEqual([each["what"][-1] for each in left], ["-", "x://failed"])
        with mock.patch.object(flight_device.xctest, "simctl", return_value=subprocess.CompletedProcess([], 0, "", "")) as simctl:
            flight_device.give("U", steps[2], out)
        simctl.assert_called_once_with("push", "U", "b", str(out / "given/simctl-1-push.json"), limit=120)
        # An app opened again is opened with the flight's values of the variables named.
        (out / "flight.json").write_text(json.dumps(dict(app="b", environment=dict(MODE="demo"))))
        with mock.patch.object(flight_device, "launch", autospec=True) as launch:
            self.assertEqual(flight_device.give("U", steps[4], out), dict(exit=0, variablesNotKnown=["OTHER"]))
            flight_device.give("U", steps[3], out)
        self.assertEqual(launch.call_args_list, [mock.call("U", "b", ["-base", "h"], dict(MODE="demo"), terminate=True),
                                                 mock.call("U", "b", [], {}, terminate=False)])

    def test_the_answers_to_open_in_are_made_the_flights(self):
        held = {"bridge-->x": "b", "bridge-->y": "other", "bridge-->z": "b"}
        calls = []

        def simctl(*words, limit=None):
            calls.append(words)
            if words[3] == "export":
                return subprocess.CompletedProcess(words, 0, stdout=plistlib.dumps(held).decode(), stderr="")
            return subprocess.CompletedProcess(words, 0, stdout="", stderr="")
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=simctl):
            self.assertEqual(flight_device.approvals("U", "b"), {"bridge-->x": "b", "bridge-->z": "b"})
            calls.clear()
            self.assertEqual(flight_device.set_approvals("U", "b", {"bridge-->x": "b", "bridge-->w": "b"}), {"bridge-->x": "b", "bridge-->z": "b"})
        self.assertEqual([each[3:] for each in calls if each[3] != "export"],
                         [("delete", "com.apple.launchservices.schemeapproval", "bridge-->z"),
                          ("write", "com.apple.launchservices.schemeapproval", "bridge-->w", "-string", "b")])

    def test_how_often_the_system_asked_to_open_and_open_answered(self):
        out = self.devices.parent
        lines = [dict(step="alert shown", detail=dict(source="lsd", token=1)), dict(step="alert shown", detail=dict(source="tccd", token=2)),
                 dict(step="alert answered", detail=dict(token=1, button=0)), dict(step="alert answered", detail=dict(token=2, button=0)),
                 dict(step="alert shown", detail=dict(source="lsd", token=3)), dict(step="alert answered", detail=dict(token=3, button=1))]
        (out / "home.ndjson").write_text("\n".join([json.dumps(each) for each in lines] + ["not json"]) + "\n")
        self.assertEqual(flight_device.asked_to_open(out), (2, 1))

    def test_when_the_fixture_was_asked_to_open_a_url(self):
        self.assertEqual(flight_device.told_url(dict(active=100.0, urls=[dict(at=103.5, url="x://a"), dict(at=104.0, url="x://b")])), ("x://a", 3.5))
        self.assertEqual(flight_device.told_url(dict(active=100.0, urls=[])), (None, None))

    def test_the_phones_state_is_made_the_flights(self):
        now = dict(battery="none", lowpower="on", thermal="nominal")
        self.assertEqual(flight_device.phone_words(dict(battery="80% charging", lowpower="off", thermal="serious"), now),
                         ["battery", "80", "charging", "lowpower", "off", "thermal", "serious"])
        self.assertEqual(flight_device.phone_words(now, now), [])
        self.assertEqual(flight_device.phone_words(dict(battery="none", thermal="nominal (5)"), dict(battery="12% unplugged")), ["battery", "none"])

    def test_when_the_fixture_was_shaken_and_told_of_the_time(self):
        opened = datetime.datetime.fromisoformat("2026-12-09T11:40:00+01:00").timestamp()
        # told 35.25 s after it became active, with its clock a day and those 35.25 s on from its opening
        said = dict(active=100.0, shakes=[130.5, 140.0], clocks=[[135.25, opened + 86400 + 35.25]], opened="opened 2026-12-09T11:40:00+01:00")
        self.assertEqual(flight_device.told_shake(said), 30.5)
        self.assertEqual(flight_device.told_time(said), (35.25, 86400.0))
        self.assertEqual(flight_device.told_shake(dict(active=100.0)), None)
        self.assertEqual(flight_device.told_time(dict(active=100.0, opened="opened 2026-12-09T11:40:00+01:00")), (None, None))

    def test_the_stand_ins_libraries_go_in_before_the_app_is_opened(self):
        with mock.patch.object(flight_device.clock, "in_apps", return_value="clock in") as clock, \
                mock.patch.object(flight_device.motion, "in_apps", return_value="motion in") as motion:
            self.assertEqual(flight_device.stand_ins("U"), dict(clock="clock in", motion="motion in"))
        clock.assert_called_once_with("U")
        motion.assert_called_once_with("U")

    def test_when_the_fixture_was_told_of_low_power(self):
        said = dict(active=100.0, powers=[[101.0, 0, 0], [102.25, 1, 0]])
        self.assertEqual(flight_device.told_low_power(said), 2.25)
        self.assertIsNone(flight_device.told_low_power(dict(active=-1, powers=[[1.0, 1, 0]])))
        self.assertIsNone(flight_device.told_low_power(dict(active=1.0, powers=[])))

    def test_attrapp_state_tells_a_flight_being_recorded(self):
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import simulacrum
        with mock.patch.object(sys, "argv", ["attrapp", "state", "PHONE", "lowpower", "on"]), \
                mock.patch.object(flight_device.state_device, "change", return_value=dict(changed=[])), \
                mock.patch.object(flight_device, "given") as given, contextlib.redirect_stdout(io.StringIO()):
            simulacrum.main()
        given.assert_called_once_with("PHONE", "state", dict(what=["lowpower", "on"], action=None, app=None), mock.ANY)


class Launch(unittest.TestCase):
    def test_the_app_is_opened_with_its_environment_and_none_of_the_callers(self):
        with mock.patch.dict(flight_device.os.environ, {"SIMCTL_CHILD_MINE": "1", "PATH": "/bin"}, clear=True), \
                mock.patch.object(flight_device.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            flight_device.launch("U", "b", ["-x"], dict(DEMO="conversation"))
        self.assertEqual(run.call_args.args[0][-5:], ["launch", "--terminate-running-process", "U", "b", "-x"])
        self.assertEqual(run.call_args.kwargs["env"], {"PATH": "/bin", "SIMCTL_CHILD_DEMO": "conversation"})
        # An app opened again as a flight's launch opened it, which ended no process of it.
        with mock.patch.object(flight_device.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            flight_device.launch("U", "b", terminate=False)
        self.assertEqual(run.call_args.args[0][-3:], ["launch", "U", "b"])


class Keyboard(unittest.TestCase):
    def test_what_the_device_remembers_of_a_hardware_keyboard(self):
        held, calls = {"AutomaticMinimizationEnabled": "1"}, []

        def simctl(*words, limit=None):
            calls.append(words)
            if words[3] == "read":                     # spawn UDID defaults read DOMAIN KEY
                return subprocess.CompletedProcess(words, 0 if words[5] in held else 1, stdout=held.get(words[5], "") + "\n", stderr="")
            return subprocess.CompletedProcess(words, 0, stdout="", stderr="")
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=simctl):
            self.assertEqual(flight_device.keyboard_mode("U"), {"AutomaticMinimizationEnabled": True})
            calls.clear()
            self.assertEqual(flight_device.set_keyboard_mode("U", {"HardwareKeyboardLastSeen": False}), {"AutomaticMinimizationEnabled": True})
        # What MODE has not is taken away, what it has is written, and what is as MODE says is left alone.
        self.assertEqual([each[3:] for each in calls if each[3] != "read"],
                         [("delete", "com.apple.keyboard.preferences", "AutomaticMinimizationEnabled"),
                          ("write", "com.apple.keyboard.preferences", "HardwareKeyboardLastSeen", "-bool", "NO")])
        calls.clear()
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=simctl):
            flight_device.set_keyboard_mode("U", {"AutomaticMinimizationEnabled": True})
        self.assertEqual([each for each in calls if each[3] != "read"], [])


class Compare(unittest.TestCase):
    STEPS = [dict(at=0, phase="began", finger=1, x=0.5, y=0.5, target=dict(identifier="next")), dict(at=0.1, phase="ended", finger=1, x=0.5, y=0.5),
             dict(at=2, phase="began", finger=1, x=0.2, y=0.8, target=dict(identifier="keep")), dict(at=2.1, phase="ended", finger=1, x=0.2, y=0.8)]
    HAR = dict(log=dict(entries=[dict(request=dict(method="get", url="http://h/item/1"), _served="server"),
                                 dict(request=dict(method="GET", url="http://h/item/2"), _served="server")]))

    def test_the_slider_is_compared_where_the_flights_app_was_told_every_move(self):
        def compared(steps, again):
            return dict(touches=dict(steps=steps, stepsAgain=again))
        self.assertTrue(flight_device.slider_alike(dict(level=0.7193), dict(level=0.7196), compared(36, 36)))
        self.assertFalse(flight_device.slider_alike(dict(level=0.7193), dict(level=0.7301), compared(36, 31)))
        self.assertIsNone(flight_device.slider_alike(dict(level=0.7274), dict(level=0.7192), compared(34, 36)))
        # A slider nobody moved is at 0 in both, which is a level too (flight-again-5); a replay that wrote none is not.
        self.assertTrue(flight_device.slider_alike(dict(level=0), dict(level=0), compared(36, 36)))
        self.assertFalse(flight_device.slider_alike(dict(level=0.7106), dict(), compared(36, 36)))

    def test_a_flight_with_no_answer_has_nothing_to_answer_from(self):
        failed = dict(request=dict(method="GET", url="https://h/a"), response=dict(status=0, content=dict(size=0)))
        answered = dict(request=dict(method="GET", url="https://h/b"), response=dict(status=404, content=dict(size=0)))
        socket = dict(request=dict(method="GET", url="wss://h/s"), response=dict(status=101), _webSocketMessages=[dict(type="receive")])
        self.assertFalse(flight_device.answered_in(dict(log=dict(entries=[]))))
        self.assertFalse(flight_device.answered_in(dict(log=dict(entries=[failed, dict(failed, response=None)]))))
        self.assertTrue(flight_device.answered_in(dict(log=dict(entries=[failed, answered]))))
        self.assertTrue(flight_device.answered_in(dict(log=dict(entries=[socket]))))

    def test_a_replay_that_did_what_the_flight_did(self):
        replay = [dict(each) for each in self.STEPS]
        replay[1]["x"] = 0.5 + 1 / 400                 # one point to the right on a screen 400 points wide
        played = dict(log=dict(entries=[dict(each, _served="rule") for each in self.HAR["log"]["entries"]]))
        compared = flight_device.compare(self.STEPS, replay, flight_device.requests_of(self.HAR), flight_device.requests_of(played), [400, 800, 3])
        self.assertTrue(compared["same"])
        self.assertEqual(compared["touches"]["pointsApart"], 1.0)
        self.assertEqual(compared["requests"]["flight"], 2)

    def test_requests_begun_together_may_come_in_either_order(self):
        def archive(*entries):
            return dict(log=dict(entries=[dict(request=dict(method="GET", url=url), startedDateTime=at, _served="rule") for url, at in entries]))
        flight = archive(("https://h/a", "2026-12-09T10:43:11.259+01:00"), ("https://h/b", "2026-12-09T10:43:11.259+01:00"),
                         ("https://h/c", "2026-12-09T10:43:12.000+01:00"))
        together = archive(("https://h/b", "2026-12-09T10:50:00.010+01:00"), ("https://h/a", "2026-12-09T10:50:00.020+01:00"),
                           ("https://h/c", "2026-12-09T10:50:01.000+01:00"))
        apart = archive(("https://h/c", "2026-12-09T10:50:00.000+01:00"), ("https://h/a", "2026-12-09T10:50:01.000+01:00"),
                        ("https://h/b", "2026-12-09T10:50:01.000+01:00"))

        def same_order(played):
            return flight_device.compare([], [], flight_device.requests_of(flight), flight_device.requests_of(played))["requests"]["sameOrder"]
        self.assertTrue(same_order(together))
        self.assertFalse(same_order(apart))

    def test_a_replay_that_went_elsewhere(self):
        replay = [dict(each) for each in self.STEPS]
        replay[2] = dict(replay[2], target=dict(identifier="level"))
        played = dict(log=dict(entries=[dict(request=dict(method="GET", url="http://h/item/1"), _served="rule"),
                                        dict(request=dict(method="GET", url="http://h/item/9"), _served="nobody")]))
        compared = flight_device.compare(self.STEPS, replay, flight_device.requests_of(self.HAR), flight_device.requests_of(played))
        self.assertFalse(compared["same"])
        self.assertEqual(compared["touches"]["different"], [dict(touch=2, flight="keep", replay="level")])
        self.assertEqual(compared["requests"]["notInTheFlight"], ["GET http://h/item/9"])
        self.assertEqual(compared["requests"]["notAnsweredFromIt"], ["GET http://h/item/9"])
        self.assertIsNone(compared["touches"]["pointsApart"])


class Permissions(unittest.TestCase):
    """The app's answers in a device as `simctl privacy` gives them, read where TCC and locationd keep them."""
    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        data = self.home / "U/data"
        (data / "Library/TCC").mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(data / "Library/TCC/TCC.db")) as db:
            db.execute("create table access (service text, client text, client_type integer, auth_value integer)")
            db.executemany("insert into access values (?, ?, ?, ?)", [
                ("kTCCServiceAddressBook", "b", 0, 2), ("kTCCServiceCalendar", "b", 0, 0), ("kTCCServiceBluetoothAlways", "b", 0, 2),
                ("kTCCServicePhotos", "b", 0, 3), ("kTCCServiceAddressBook", "another", 0, 0)])
            db.commit()
        (data / "Library/Caches/locationd").mkdir(parents=True)
        (data / "Library/Caches/locationd/clients.plist").write_bytes(
            plistlib.dumps({"ib:": dict(Authorization=4, BundleId="b"), "ianother:": dict(Authorization=2)}))
        patcher = mock.patch.object(flight_device.xctest, "SIMULATORS", self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_apps_answers_are_read_as_simctl_privacy_gives_them(self):
        self.assertEqual(flight_device.permissions("U", "b"), {"contacts": "grant", "calendar": "revoke", "location-always": "grant",
                                                              "other": {"kTCCServiceBluetoothAlways": 2, "kTCCServicePhotos": 3}})
        self.assertEqual(flight_device.permissions("V", "b"), {})                # a device with neither

    def test_an_answer_the_flight_had_not_is_taken_away_first_tccs_others_too(self):
        with mock.patch.object(flight_device.xctest, "simctl") as simctl, mock.patch.object(flight_device, "access") as access:
            was = flight_device.set_permissions("U", "b", {"location": "grant", "contacts": "grant", "motion": "revoke"})
        self.assertEqual(was["location-always"], "grant")
        self.assertEqual(simctl.call_args_list, [mock.call("privacy", "U", "reset", "calendar", "b", limit=300),
                                                 mock.call("privacy", "U", "reset", "location-always", "b", limit=300),
                                                 mock.call("privacy", "U", "grant", "location", "b", limit=300),
                                                 mock.call("privacy", "U", "revoke", "motion", "b", limit=300)])
        self.assertEqual(access.call_args_list, [mock.call("U", "b", "kTCCServiceBluetoothAlways", "reset"),
                                                 mock.call("U", "b", "kTCCServicePhotos", "reset")])

    def test_tccs_other_answers_are_given_through_its_own_calls_and_one_of_another_kind_is_left(self):
        with mock.patch.object(flight_device.xctest, "simctl") as simctl, mock.patch.object(flight_device, "access") as access:
            flight_device.set_permissions("U", "b", {"contacts": "grant", "calendar": "revoke", "location-always": "grant", "other": {
                "kTCCServiceCamera": 2, "kTCCServicePhotos": 3, "kTCCServiceSpeechRecognition": 0}})
        # Bluetooth's, which the flight had not, taken away; the camera's and speech recognition's given; the limited
        # answer of photos, which the device has already, left as it is.
        self.assertEqual(access.call_args_list, [mock.call("U", "b", "kTCCServiceBluetoothAlways", "reset"),
                                                 mock.call("U", "b", "kTCCServiceCamera", "allow"),
                                                 mock.call("U", "b", "kTCCServiceSpeechRecognition", "deny")])
        self.assertEqual(simctl.call_args_list, [])
        # In a device with none: the photo library limited as TCC's call gives it, and an answer of a kind it cannot be
        # asked for, 1, left.
        with mock.patch.object(flight_device.xctest, "simctl") as simctl, mock.patch.object(flight_device, "access") as access:
            flight_device.set_permissions("V", "b", {"other": {"kTCCServicePhotos": 3, "kTCCServiceFocusStatus": 1}})
        self.assertEqual(access.call_args_list, [mock.call("V", "b", "kTCCServicePhotos", "limited")])
        self.assertEqual(simctl.call_args_list, [])

    def test_the_access_tool_says_what_tcc_took_and_a_refusal_stops_it(self):
        def ran(done, code):
            said = json.dumps(dict(app="b", service="kTCCServiceCamera", answer="allow", done=done)) + "\n"
            return mock.patch.object(flight_device.xctest, "simctl", return_value=subprocess.CompletedProcess([], code, said, ""))
        with mock.patch.object(flight_device, "newest", return_value=pathlib.Path("/built")):
            with ran(1, 0) as simctl:
                self.assertEqual(flight_device.access("U", "b", "kTCCServiceCamera", "allow")["done"], 1)
            simctl.assert_called_once_with("spawn", "U", "/built/flightaccess", "b", "kTCCServiceCamera", "allow", limit=60)
            with ran(0, 1), self.assertRaises(RuntimeError):
                flight_device.access("U", "b", "kTCCServiceCamera", "allow")


class Place(unittest.TestCase):
    """The device's place as the stand-in's journal tells it, since the device was booted."""
    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        run = self.home / "U/data/var/run"
        run.mkdir(parents=True)
        (run / "launchd_bootstrap.plist").write_bytes(plistlib.dumps({}))
        os.utime(run / "launchd_bootstrap.plist", (1000.0, 1000.0))          # booted at 1000
        (self.home / "U/device.plist").write_bytes(plistlib.dumps(dict(name="Lab")))
        patcher = mock.patch.object(flight_device.xctest, "SIMULATORS", self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def call(at, *words, code=0):
        return dict(at=at, asked=["xcrun", "simctl", *words], code=code)

    def test_the_last_place_given_since_the_boot_and_before_the_flight_is_the_devices(self):
        calls = [self.call(900, "location", "U", "set", "1,1"),               # before the boot, which forgot it
                 self.call(1100, "location", "Lab", "set", "2,2"),
                 self.call(1150, "location", "U", "set", "9,9", code=1),      # it failed
                 self.call(1200, "location", "V", "set", "3,3"),              # another device
                 self.call(1300, "location", "U", "set", "4,4")]              # after the flight began
        with mock.patch.object(flight_device, "journal_calls", return_value=calls):
            self.assertEqual(flight_device.placed_before("U", 1250), (["set", "2,2"], 1100))
            self.assertIsNone(flight_device.placed_before("U", 1050))
        with mock.patch.object(flight_device, "journal_calls", return_value=calls[:2] + [self.call(1120, "location", "booted", "clear")]):
            self.assertIsNone(flight_device.placed_before("U", 1250))
        # The scenarios listed after the place was given, which gives none.
        with mock.patch.object(flight_device, "journal_calls", return_value=calls[:2] + [self.call(1120, "location", "U", "list")]):
            self.assertEqual(flight_device.placed_before("U", 1250), (["set", "2,2"], 1100))
        self.assertIsNone(flight_device.placed_before("W", 1250))             # a device not here

    def test_a_place_was_given_when_its_call_ended(self):
        route = ["start", "--speed=5", "1,1", "1.001,1"]
        calls = [dict(self.call(1100, "location", "U", *route), lasted=0.25), self.call(1200, "location", "U", "set", "2,2")]
        with mock.patch.object(flight_device, "journal_calls", return_value=calls):
            self.assertEqual(flight_device.placed_before("U", 1150), (route, 1100.25))
            self.assertEqual(flight_device.placed_before("U", 1250), (["set", "2,2"], 1200))
            self.assertIsNone(flight_device.placed_before("U", 1050))

    def test_a_place_is_given_through_the_stand_in_so_that_its_journal_knows(self):
        with mock.patch.object(flight_device.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")) as run:
            self.assertEqual(flight_device.set_place("U", None), dict(exit=0))
            flight_device.give("U", dict(operation="simctl", command="location", what=["set", "2,2"]), pathlib.Path("/f"))
        self.assertEqual([each.args[0] for each in run.call_args_list],
                         [["xcrun", "simctl", "location", "U", "clear"], ["xcrun", "simctl", "location", "U", "set", "2,2"]])


class Route(unittest.TestCase):
    """A route of `simctl location start` begun before a flight, which a replay goes on with from where it had come."""
    ROUTE = ["start", "--speed=10", "--interval=1", "59.329380,18.068710", "59.338380,18.068710", "59.338380,18.088710"]

    @staticmethod
    def point(word):
        return tuple(float(each) for each in word.split(","))

    def test_a_route_goes_on_from_where_it_had_come_by_then(self):
        cut = flight_device.route_from(self.ROUTE, 30)                      # 300 m of the 1000 north
        self.assertEqual(cut[:3] + cut[4:], self.ROUTE[:3] + self.ROUTE[4:])
        self.assertAlmostEqual(flight_device.metres_between(self.point(self.ROUTE[3]), self.point(cut[3])), 300, delta=1)
        self.assertAlmostEqual(self.point(cut[3])[1], 18.06871, places=6)

    def test_past_a_waypoint_it_goes_on_along_the_next_leg(self):
        north = flight_device.metres_between(self.point(self.ROUTE[3]), self.point(self.ROUTE[4]))
        cut = flight_device.route_from(self.ROUTE, 150)                     # 1500 m: the leg north, then east
        self.assertEqual(cut[4:], self.ROUTE[5:])
        self.assertAlmostEqual(flight_device.metres_between(self.point(self.ROUTE[4]), self.point(cut[3])), 1500 - north, delta=1)

    def test_a_route_that_had_ended_leaves_the_device_at_its_last_waypoint(self):
        self.assertEqual(flight_device.route_from(self.ROUTE, 400), ["set", "59.338380,18.088710"])

    def test_without_a_speed_it_is_simctls(self):
        cut = flight_device.route_from(["start", "0,0", "0,1"], 10)
        self.assertAlmostEqual(flight_device.metres_between((0, 0), self.point(cut[1])), 200, delta=1)

    def test_anything_but_a_route_of_waypoints_stays_as_it_was(self):
        for words in (["set", "1,2"], ["run", "City Run"], ["start", "-"], ["start", "1,2"], ["start", "--speed", "5", "1,2", "3,4"],
                      ["start", "--speed=fast", "1,2", "3,4"], None, []):
            self.assertEqual(flight_device.route_from(words, 30), words)
        self.assertEqual(flight_device.route_from(self.ROUTE, 0), self.ROUTE)


class Look(unittest.TestCase):
    """The device's text size and contrast, as `simctl ui` says and gives them."""
    @staticmethod
    def simctl(held, calls):
        def run(*words, limit):
            calls.append(list(words))
            return subprocess.CompletedProcess(words, 0, held.get(words[2], "") + "\n" if len(words) == 3 else "", "")
        return run

    def test_the_look_is_what_simctl_says_with_unknown_and_unsupported_left_out(self):
        held = dict(content_size="extra-large", increase_contrast="unsupported")
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.simctl(held, [])):
            self.assertEqual(flight_device.look_of("U"), dict(content_size="extra-large"))

    def test_the_smallest_sizes_are_spelt_as_simctl_takes_them(self):
        for said, size in (("Small", "small"), ("extra-Small", "extra-small")):
            with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.simctl(dict(content_size=said), [])):
                self.assertEqual(flight_device.look_of("U"), dict(content_size=size))

    def test_only_what_differs_is_given_and_the_look_before_is_said(self):
        calls = []
        held = dict(content_size="large", increase_contrast="disabled")
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.simctl(held, calls)):
            was = flight_device.set_look("U", dict(content_size="extra-large", increase_contrast="disabled", appearance="dark"))
        self.assertEqual(was, held)
        self.assertEqual([each for each in calls if len(each) == 4], [["ui", "U", "content_size", "extra-large"]])


class Giving(unittest.TestCase):
    def test_a_slow_command_holds_back_only_the_next_of_its_own_kind(self):
        url_given, order, done = threading.Event(), [], []

        def give(udid, each, flight_folder):
            order.append((each["operation"], each["at"]))
            if each["operation"] == "state" and each["at"] == 0.0:
                url_given.wait(5)                    # Low Power Mode takes long to set, until the URL was given
            elif each["operation"] == "simctl":
                url_given.set()

        start = time.clock_gettime(time.CLOCK_UPTIME_RAW)
        steps = [dict(at=0.0, operation="state", what=["lowpower", "on"]), dict(at=0.05, operation="simctl", command="openurl", what=["x://"]),
                 dict(at=0.1, operation="state", what=["lowpower", "off"])]
        with mock.patch.object(flight_device, "give", side_effect=give):
            for each in flight_device.giving_each_kind("U", steps, lambda at: start + at, pathlib.Path("/f"), done):
                each.join(10)
        self.assertEqual(order, [("state", 0.0), ("simctl", 0.05), ("state", 0.1)])
        self.assertLess(next(each["late"] for each in done if each["operation"] == "simctl"), 1000)


class Learnt(unittest.TestCase):
    """What the keyboard learnt, kept by a flight and given by its replay, with its daemon started again."""
    LISTED = "PID\tStatus\tLabel\n-\t0\tcom.apple.TextInput.kbd.other\n4242\t0\tcom.apple.TextInput.kbd\n77\t0\tcom.apple.InputUI\n"

    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home)
        patcher = mock.patch.object(flight_device.xctest, "SIMULATORS", self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_daemon_is_found_by_its_label_and_ended(self):
        with mock.patch.object(flight_device.xctest, "simctl", return_value=subprocess.CompletedProcess([], 0, self.LISTED, "")):
            self.assertEqual(flight_device.keyboard_daemon("U"), 4242)
            with mock.patch.object(flight_device.os, "kill") as kill, mock.patch.object(flight_device, "until", return_value=True):
                self.assertEqual(flight_device.restart_keyboard("U"), 4242)
            kill.assert_called_once_with(4242, flight_device.signal.SIGTERM)
        with mock.patch.object(flight_device.xctest, "simctl", return_value=subprocess.CompletedProcess([], 0, "-\t0\tcom.apple.TextInput.kbd\n", "")), \
                mock.patch.object(flight_device.os, "kill") as kill:
            self.assertIsNone(flight_device.restart_keyboard("U"))  # none runs: nothing to end
        kill.assert_not_called()

    def test_the_flights_copy_is_given_and_the_devices_own_kept_aside_once(self):
        here, kept, aside = self.home / "U/data/Library/Keyboard", self.home / "kept", self.home / "aside"
        here.mkdir(parents=True)
        (here / "own.db").write_text("the device's")
        kept.mkdir()
        (kept / "flight.db").write_text("the flight's")
        with mock.patch.object(flight_device, "restart_keyboard", side_effect=[4242, None, None, None, 77, None]) as restart:
            self.assertEqual(flight_device.set_learnt("U", kept, aside), dict(ended=[4242, None]))
            self.assertEqual(sorted(each.name for each in here.iterdir()), ["flight.db"])
            self.assertEqual((aside / "own.db").read_text(), "the device's")
            # A second replay before `end` keeps the device's own, not the first replay's copy.
            self.assertEqual(flight_device.set_learnt("U", kept, aside), dict(ended=[None, None]))
            self.assertEqual(sorted(each.name for each in aside.iterdir()), ["own.db"])
            self.assertEqual(flight_device.set_learnt("U", aside, None), dict(ended=[77, None]))  # `end`
            self.assertEqual(sorted(each.name for each in here.iterdir()), ["own.db"])
            self.assertIsNone(flight_device.set_learnt("U", self.home / "none", None))  # a flight from before it was kept
        self.assertEqual(restart.call_count, 6)                # before and after each change


class Camera(unittest.TestCase):
    """attrapp's camera as a flight began, given to its replay, and given back by `end`."""

    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def test_the_apps_camera_is_found_by_its_library_and_asks_where_it_was_told(self):
        with mock.patch.object(flight_device, "home_environment", return_value={}):
            self.assertIsNone(flight_device.camera_address("U", {}, {"attrapp-network.dylib": "/b"}))
            self.assertEqual(flight_device.camera_address("U", {}, {"attrapp-camera.dylib": "/b"}), "127.0.0.1:5820")
            self.assertEqual(flight_device.camera_address("U", {"ATTRAPP_CAMERA": "127.0.0.1:5826"}, {"attrapp-camera.dylib": "/b"}), "127.0.0.1:5826")
            self.assertEqual(flight_device.camera_address("U", {"DYLD_INSERT_LIBRARIES": "/b/attrapp-camera.dylib"}, {}), "127.0.0.1:5820")
        home = {"HOMESCREEN_CAMERA": "127.0.0.1:5830", "HOMESCREEN_CAMERA_LIBRARY": "/b/attrapp-camera.dylib"}
        with mock.patch.object(flight_device, "home_environment", return_value=home):
            self.assertEqual(flight_device.camera_address("U", {}, {}), "127.0.0.1:5830")
            self.assertEqual(flight_device.camera_address("U", {"ATTRAPP_CAMERA": "127.0.0.1:5826"}, {}), "127.0.0.1:5826")

    def test_the_camera_journeys_allow_the_camera_through_tcc_as_simctl_has_no_camera(self):
        import camera_device
        with mock.patch.object(flight_device, "access", return_value={"done": 1}) as access, \
                mock.patch.object(camera_device.xctest, "simctl") as simctl:
            self.assertEqual(camera_device.allow_camera("U", "b"), {"done": 1})
        access.assert_called_once_with("U", "b", "kTCCServiceCamera", "allow")
        self.assertEqual(simctl.call_args_list, [])

    def test_what_the_host_showed_is_kept_with_the_files_it_showed(self):
        import camera_device
        picture = self.folder / "poster.png"
        picture.write_bytes(b"PNG")
        shown = dict(back=f"image:{picture}", front="qr:hello")
        with mock.patch.object(flight_device, "camera_address", return_value="127.0.0.1:5826"), \
                mock.patch.object(camera_device, "sources", return_value=shown) as sources:
            held = flight_device.camera_held("U", {}, {}, self.folder / "kept")
        sources.assert_called_once_with(5826)
        self.assertEqual(held, dict(address="127.0.0.1:5826", sources=shown, files={f"image:{picture}": "1-poster.png"}))
        self.assertEqual((self.folder / "kept/1-poster.png").read_bytes(), b"PNG")
        with mock.patch.object(flight_device, "camera_address", return_value=None):
            self.assertIsNone(flight_device.camera_held("U", {}, {}, self.folder / "kept"))
        with mock.patch.object(flight_device, "camera_address", return_value="127.0.0.1:5826"), mock.patch.object(camera_device, "sources", return_value=None):
            self.assertEqual(flight_device.camera_held("U", {}, {}, self.folder / "kept"), dict(address="127.0.0.1:5826", sources=None, files={}))

    def test_a_sources_file_is_read_from_the_flight(self):
        kept = pathlib.Path("/f/given")
        self.assertEqual(flight_device.kept_camera("video:flight:given/2-walk.mov", kept), "video:/f/given/2-walk.mov")
        self.assertEqual(flight_device.kept_camera("qr:flight:given/2", kept), "qr:flight:given/2")
        self.assertEqual(flight_device.kept_camera("image:/gone.png", kept, {"image:/gone.png": "1-gone.png"}), "image:/gone.png")  # no copy

    def test_a_replay_starts_a_host_where_none_answers_and_else_tells_the_one_that_does(self):
        import camera_device
        wanted = dict(address="127.0.0.1:5826", sources=dict(back="image:/old/poster.png", front="qr:hello"), files={"image:/old/poster.png": "1-poster.png"})
        kept = self.folder / "camera"
        kept.mkdir()
        (kept / "1-poster.png").write_bytes(b"PNG")
        with mock.patch.object(camera_device, "sources", return_value=None), mock.patch.object(camera_device, "start_newest", return_value=4321) as start:
            self.assertEqual(flight_device.set_camera(wanted, kept, self.folder / "log"), dict(address="127.0.0.1:5826", started=4321))
        start.assert_called_once_with(5826, f"image:{kept / '1-poster.png'}", "qr:hello", self.folder / "log")
        before = dict(back="pattern", front="pattern")
        with mock.patch.object(camera_device, "sources", return_value=before), mock.patch.object(camera_device, "show", return_value=dict(ok=True)) as show:
            self.assertEqual(flight_device.set_camera(wanted, kept, self.folder / "log"), dict(address="127.0.0.1:5826", before=before))
        self.assertEqual(show.call_args_list, [mock.call(f"image:{kept / '1-poster.png'}", "back", 5826), mock.call("qr:hello", "front", 5826)])
        self.assertIsNone(flight_device.set_camera(dict(address="127.0.0.1:5826", sources=None, files={}), kept, self.folder / "log"))
        with mock.patch.object(camera_device, "sources", return_value=None), mock.patch.object(camera_device, "start_newest", return_value=None), \
                self.assertRaises(RuntimeError):
            flight_device.set_camera(wanted, kept, self.folder / "log")

    def test_end_stops_the_host_play_started_and_gives_another_back_what_it_showed(self):
        import camera_device
        host = subprocess.CompletedProcess([], 0, "/lab/build/camera-3/attrapp-camera-host\n", "")
        with mock.patch.object(flight_device.subprocess, "run", return_value=host), mock.patch.object(flight_device.os, "kill") as kill, \
                mock.patch.object(flight_device, "gone", return_value=True):
            self.assertEqual(flight_device.camera_back(dict(address="127.0.0.1:5826", started=4321)), dict(stopped=4321))
        kill.assert_called_once_with(4321, flight_device.signal.SIGTERM)
        another = subprocess.CompletedProcess([], 0, "/usr/bin/somebody\n", "")      # the number is another process's now
        with mock.patch.object(flight_device.subprocess, "run", return_value=another), mock.patch.object(flight_device.os, "kill") as kill:
            self.assertEqual(flight_device.camera_back(dict(address="127.0.0.1:5826", started=4321)), dict(stopped=None))
        kill.assert_not_called()
        before = dict(back="text:hi", front="text:hi")
        with mock.patch.object(camera_device, "show", return_value=dict(ok=True)) as show:
            self.assertEqual(flight_device.camera_back(dict(address="127.0.0.1:5826", before=before)), dict(shown=before))
        show.assert_called_once_with("text:hi", "both", 5826)

    def test_a_host_that_does_not_answer_shows_nothing(self):
        import camera_device
        with mock.patch.object(camera_device.socket, "create_connection", side_effect=ConnectionRefusedError):
            self.assertIsNone(camera_device.sources(5826))
        with mock.patch.object(camera_device, "ROOT", self.folder):
            self.assertIsNone(camera_device.start_newest(5826, "pattern"))           # none built

    def test_the_codes_read_are_timed_from_when_the_app_became_active(self):
        self.assertEqual(flight_device.codes_told(dict(active=10.0, codes=[[12.5, "one"], [15.25, "two"]])), [(2.5, "one"), (5.25, "two")])
        self.assertEqual(flight_device.codes_told(dict(codes=[[12.5, "one"]])), [])
        self.assertEqual(flight_device.codes_told(None), [])


class RealApp(unittest.TestCase):
    """What `real` does in ThreadingMobile's demo, and how it tells that the keyboard came up."""
    def test_its_fingers_are_flight_real_1s(self):
        self.assertEqual(flight_device.tap(1.0, (0.4, 0.5)), [dict(at=1.0, phase="began", finger=1, x=0.4, y=0.5),
                                                               dict(at=1.08, phase="ended", finger=1, x=0.4, y=0.5)])
        scroll = flight_device.real_scroll(3.0)
        self.assertEqual((len(scroll), scroll[0]["y"], scroll[1], scroll[-1]),
                         (32, 0.78, dict(at=3.02, phase="moved", finger=1, x=0.5, y=0.76667), dict(at=3.65, phase="ended", finger=1, x=0.5, y=0.38)))
        # "flightflight" on an iPhone 18 Pro's keyboard in portrait, its rows from 0 to 1 of the screen
        keys = {(0.4006, 0.769): "f", (0.8916, 0.769): "l", (0.7454, 0.7067): "i", (0.4988, 0.769): "g", (0.597, 0.769): "h",
                (0.4508, 0.7067): "t"}
        self.assertEqual("".join(keys[each] for each in flight_device.REAL_KEYS), "flightflight")

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "Pillow is not installed")
    def test_a_change_is_measured_in_a_band_of_the_screen(self):
        from PIL import Image
        folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        before, after = Image.new("RGB", (10, 20), (10, 10, 10)), Image.new("RGB", (10, 20), (10, 10, 10))
        after.paste((60, 60, 60), (0, 15, 10, 20))   # the lowest quarter covered, as by a keyboard
        before.save(folder / "before.png")
        after.save(folder / "after.png")
        self.assertEqual(flight_device.changed(folder / "before.png", folder / "after.png", 0.75, 1.0), 1.0)
        self.assertEqual(flight_device.changed(folder / "before.png", folder / "after.png", 0.5, 1.0), 0.5)
        self.assertEqual(flight_device.changed(folder / "before.png", folder / "after.png", 0.0, 0.5), 0.0)


class Openings(unittest.TestCase):
    def test_an_opening_is_a_process_first_active(self):
        lines = [dict(event="active", uptime=10.0, pid=1), touch(11.0, "began"), dict(event="active", uptime=12.0, pid=1),
                 dict(event="ended", uptime=13.0, pid=1, signal=5), dict(event="active", uptime=20.5, pid=2)]
        self.assertEqual(flight_device.openings(lines), [(10.0, 1), (20.5, 2)])

    def test_a_replay_is_timed_afresh_where_a_given_command_opened_the_app(self):
        opened = [dict(at=0.0, pid=1), dict(at=4.0, pid=2), dict(at=20.0, pid=3)]
        # XCTest's opening at 4 s came with nothing given; the launch at 18 s brought the one at 20 s.
        given = [dict(at=1.0, operation="state"), dict(at=18.0, operation="simctl", command="launch", what=["b"])]
        cuts = flight_device.cuts_of(opened, given)
        self.assertEqual(cuts, [20.0])
        self.assertEqual(flight_device.cuts_of(opened, given[:1]), [])
        steps = [dict(at=0.5), dict(at=19.9), dict(at=20.0), dict(at=25.0)]
        self.assertEqual(flight_device.parts_of(steps, cuts), [[dict(at=0.5), dict(at=19.9)], [dict(at=20.0), dict(at=25.0)]])
        # The replay's second process became active 3 s later than in the flight, at 123 s of the clock.
        replay = [dict(flight="P", event="active", uptime=100.0, pid=7), dict(flight="P", event="active", uptime=123.0, pid=8)]
        timed = [(cut, flight_device.opening_came("U", "P", number)) for number, cut in enumerate(cuts, 1)]
        with mock.patch.object(flight_device, "written", return_value=replay):
            due = flight_device.timeline(100.0, timed, limit=0)
            self.assertEqual((due(19.9), due(20.0), due(25.0)), (119.9, 123.0, 128.0))
        with mock.patch.object(flight_device, "written", return_value=replay[:1]):
            self.assertIsNone(flight_device.timeline(100.0, timed, limit=0)(25.0))

    def test_an_opening_that_a_tap_on_the_apps_icon_brought_is_timed_afresh_too(self):
        # The home-screen process's wall time 450 is the uptime clock's 150 (as in Questions), and the app became active
        # at 140: its icon was tapped 15.5 s after, and an older tap, and another app's, do not count.
        lines = [dict(step="home screen tap", detail="b", at=300.0), dict(step="home screen tap", detail="other", at=455.0),
                 dict(step="home screen opened", detail=dict(bundle="b", opened=True), at=455.6), dict(step="home screen tap", detail="b", at=455.5)]
        with mock.patch.object(flight_device.time, "time", return_value=flight_device.REFERENCE_DATE + 500.0), \
                mock.patch.object(flight_device.time, "clock_gettime", return_value=200.0):
            taps = flight_device.icon_taps(lines, flight_device.REFERENCE_DATE + 400.0, 140.0, "b")
        self.assertEqual(taps, [15.5])
        opened = flight_device.by_icon([dict(at=0.0, pid=1), dict(at=17.0, pid=2), dict(at=30.0, pid=3)], taps)
        self.assertEqual(opened, [dict(at=0.0, pid=1), dict(at=17.0, pid=2, by=flight_device.ICON_TAP), dict(at=30.0, pid=3)])
        self.assertEqual(flight_device.cuts_of(opened, []), [17.0])
        # A tap before the app's first opening brought none of the others.
        self.assertEqual(flight_device.by_icon([dict(at=0.0, pid=1), dict(at=17.0, pid=2)], [-3.0]), [dict(at=0.0, pid=1), dict(at=17.0, pid=2)])

    def test_xcodes_launch_for_a_test_is_given_again_with_the_arguments_its_process_had(self):
        # The home-screen process's wall time 450 is the uptime clock's 150, and the app became active at 140. XCTest
        # ended its process at 11.4 s and Xcode's launch asked for it again at 15.5 s, waiting for a debugger, with a
        # variable of the test's own among Xcode's; record's launch did not wait, and the test's runner is another app.
        def request(bundle, at, debugging):
            return dict(step="open request", detail=dict(bundle=bundle, options=dict(__DebugOptions=debugging)), at=at)
        lines = [request("b", 439.5, {"__Arguments": {"count": 2}}),
                 request("b.xctrunner", 445.0, {"__WaitForDebugger": True, "__Environment": ["XCTestConfigurationFilePath"]}),
                 request("b", 455.5, {"__WaitForDebugger": True, "__Environment": ["DYLD_INSERT_LIBRARIES", "MODE", "TERM", "__XPC_DYLD_LIBRARY_PATH"]}),
                 request("b", 300.0, {"__WaitForDebugger": True})]
        with mock.patch.object(flight_device.time, "time", return_value=flight_device.REFERENCE_DATE + 500.0), \
                mock.patch.object(flight_device.time, "clock_gettime", return_value=200.0):
            requests = flight_device.xcode_opens(lines, flight_device.REFERENCE_DATE + 400.0, 140.0, "b")
        self.assertEqual(requests, [(15.5, ["MODE"])])
        library = [dict(event="active", uptime=140.0, pid=1, arguments=["-base", "u"]), touch(141.0, "began"),
                   dict(event="active", uptime=156.7, pid=2, arguments=["-base", "u", "-x"])]
        opened = flight_device.opened_of(library, 140.0)
        self.assertEqual(opened, [dict(at=0.0, pid=1, arguments=["-base", "u"]), dict(at=16.7, pid=2, arguments=["-base", "u", "-x"])])
        opened[0]["end"] = dict(at=11.4, how="with exit reason (namespace: 15 code: 0x0) - OS_REASON_RUNNINGBOARD | <RBSTerminateContext| "
                                              "explanation:Terminating for automation testing. reportType:None maxTerminationResistance:Absolute>")
        marked, steps = flight_device.by_xcode(opened, requests, [], "b")
        self.assertEqual([each.get("by") for each in marked], [None, flight_device.XCODE_LAUNCH])
        self.assertEqual(steps, [dict(at=11.4, operation="simctl", command="terminate", what=["b"], by=flight_device.XCODE_LAUNCH),
                                 dict(at=15.5, operation="simctl", command="launch", what=["b", "-base", "u", "-x"],
                                      options=["--terminate-running-process"], variables=["MODE"], by=flight_device.XCODE_LAUNCH)])
        self.assertEqual(flight_device.cuts_of(marked, steps), [16.7])
        # Where simctl's launch brought it, whatever it waited for, it is simctl's; XCTest's end is still given.
        marked, steps = flight_device.by_xcode(opened, requests, [dict(at=15.0, operation="simctl", command="launch", what=["b"])], "b")
        self.assertEqual(([each.get("by") for each in marked], [each["command"] for each in steps]), ([None, None], ["terminate"]))
        # A process that wrote no arguments, from a library of before them, is not opened again by the replay.
        marked, steps = flight_device.by_xcode([dict(at=0.0, pid=1), dict(at=16.7, pid=2)], requests, [], "b")
        self.assertEqual((marked, steps), ([dict(at=0.0, pid=1), dict(at=16.7, pid=2)], []))

    def test_the_apps_icon_is_found_where_the_home_screen_lays_it_out(self):
        said = [dict(step="home screen apps", detail=["a"]), dict(step="home screen icon view", detail=dict(picture="{{0, 0}, {64, 64}}")),
                dict(step="home screen apps", detail=["a", "b", "c", "d", "e"])]
        with mock.patch.object(flight_device, "home_said", return_value=said):
            # 402 points wide: gaps of 29.2, the first row's middle at 62 + 16 + 32 points, the second's 96 below.
            self.assertEqual(flight_device.icon_point("U", "a", (402, 874)), (round(61.2 / 402, 4), round(110 / 874, 4)))
            self.assertEqual(flight_device.icon_point("U", "d", (402, 874)), (round(340.8 / 402, 4), round(110 / 874, 4)))
            self.assertEqual(flight_device.icon_point("U", "e", (402, 874)), (round(61.2 / 402, 4), round(206 / 874, 4)))
            self.assertIsNone(flight_device.icon_point("U", "f", (402, 874)))
        with mock.patch.object(flight_device, "home_said", return_value=None):
            self.assertIsNone(flight_device.icon_point("U", "a", (402, 874)))

    def test_a_cut_is_asked_once_for_all_who_wait(self):
        asked = []
        due = flight_device.timeline(100.0, [(5.0, lambda limit: asked.append(limit) or 108.0)], limit=7)
        self.assertEqual((due(4.0), due(5.0), due(6.5)), (104.0, 108.0, 109.5))
        self.assertEqual(asked, [7])


class Questions(unittest.TestCase):
    """The questions of the system's that a flight's finger answered, which its replay waits for."""
    HEADER = "Open in “Flight”?"

    def setUp(self):
        # The Mac's wall clock at 500 s after NSDate's reference date and the uptime clock at 200 s: the home-screen
        # process's 450 is the uptime clock's 150.
        for name, value in (("time", flight_device.REFERENCE_DATE + 500.0), ("clock_gettime", 200.0)):
            patcher = mock.patch.object(flight_device.time, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def said(self, token, shown, answered=None, by="a tap", header=HEADER):
        lines = [dict(step="alert shown", detail=dict(token=token, source="lsd", header=header, buttons=["Cancel", "Open"]), at=shown - 0.4),
                 dict(step="alert on the screen", detail=dict(token=token), at=shown)]
        return lines + ([dict(step="alert answered", detail=dict(token=token, button=1, by=by), at=answered)] if answered else [])

    def test_each_question_is_timed_from_when_the_app_became_active(self):
        lines = (self.said(0, 100.0, 101.0) + [dict(step="alert on the screen", detail="not a token"), dict(step="noise")] +
                 self.said(1, 450.0, 452.5) + self.said(2, 460.4, 470.4, by="nobody in 10 s; allow"))
        asked = flight_device.questions_of(lines, flight_device.REFERENCE_DATE + 400.0, 140.0)
        self.assertEqual(asked, [dict(at=10.0, source="lsd", header=self.HEADER, buttons=["Cancel", "Open"], answered=12.5, button=1, by="a tap"),
                                 dict(at=20.4, source="lsd", header=self.HEADER, buttons=["Cancel", "Open"], answered=30.4, button=1,
                                      by="nobody in 10 s; allow")])
        self.assertEqual(flight_device.tapped(asked), asked[:1])
        self.assertEqual(flight_device.tapped(None), [])

    def test_a_replay_waits_for_the_question_a_finger_answered(self):
        flight = [dict(at=2.0, source="lsd", header="Another?", by="a tap"), dict(at=10.0, source="lsd", header=self.HEADER, by="a tap")]
        late = []
        # The replay's app became active at 100 s of the uptime clock, and its question came on the screen 3 s later
        # than in the flight, at the home-screen process's 413; an older one, before the replay began, does not count.
        with mock.patch.object(flight_device, "home_said", return_value=self.said(7, 90.0) + self.said(8, 413.0)):
            due = flight_device.timeline(100.0, [(10.0, flight_device.question_came("U", flight, flight[1], flight_device.REFERENCE_DATE + 400.0,
                                                                                    100.0, late))], limit=0)
            self.assertEqual((due(9.0), due(10.0), due(12.5)), (109.0, 113.0, 115.5))
        self.assertEqual(late, [])

    def test_a_question_that_does_not_come_keeps_the_flights_times(self):
        question, late = dict(at=10.0, source="lsd", header=self.HEADER, by="a tap"), []
        for said in ([], None):                      # it did not come; a whole device, whose SpringBoard says nothing
            with mock.patch.object(flight_device, "home_said", return_value=said):
                due = flight_device.timeline(100.0, [(10.0, flight_device.question_came("U", [question], question, 0.0, 100.0, late))], limit=0)
                self.assertEqual(due(12.5), 112.5)
        self.assertEqual(late, [10.0, 10.0])

    def test_a_moment_of_the_flight_is_compared_where_the_replay_had_it_due(self):
        # Asked at 10 s in the flight and 12.7 s in the replay, the same question again at 30 and 32.5, and the app opened
        # again at 40 and 39: what came after each is due as long after it as in the flight. The other's question at
        # 5 s was not answered by a finger, so the replay did not wait for it.
        played = dict(openings=dict(flight=[dict(at=0.0), dict(at=40.0)], replay=[dict(at=0.0), dict(at=39.0)], timedAfresh=[40.0]),
                      questions=dict(flight=[dict(at=5.0, source="x", header="Other"), dict(at=10.0, source="lsd", header=self.HEADER),
                                             dict(at=30.0, source="lsd", header=self.HEADER)],
                                     replay=[dict(at=4.0, source="x", header="Other"), dict(at=12.7, source="lsd", header=self.HEADER),
                                             dict(at=32.5, source="lsd", header=self.HEADER)], timedAfresh=[10.0, 30.0]))
        self.assertEqual([flight_device.in_replay(played, at) for at in (9.0, 10.0, 14.0, 31.0, 41.5)], [9.0, 12.7, 16.7, 33.5, 40.5])
        # One that did not come was waited for no longer than its moment in the flight; a replay with no cuts keeps them.
        played["questions"]["notShown"] = [30.0]
        self.assertEqual(flight_device.in_replay(played, 31.0), 33.7)
        self.assertEqual(flight_device.in_replay({}, 31.0), 31.0)

    def test_the_home_screens_lines_are_found_by_its_launch_job(self):
        home = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home)
        job = home / "U/data/Library/LaunchDaemons" / f"{flight_device.xctest.tool.HOME_IDENTIFIER}.plist"
        job.parent.mkdir(parents=True)
        (home / "home.ndjson").write_text('{"step": "alert on the screen", "at": 1.0}\nnot JSON\n')
        job.write_bytes(plistlib.dumps(dict(StandardOutPath=str(home / "home.ndjson"))))
        with mock.patch.object(flight_device.xctest, "SIMULATORS", home):
            self.assertEqual(flight_device.home_said("U"), [dict(step="alert on the screen", at=1.0)])
            self.assertIsNone(flight_device.home_said("V"))


class Asked(unittest.TestCase):
    """The system's questions in a journey, as the home-screen process wrote them, told apart by who asked and what."""

    def test_each_question_is_counted_with_the_answers_of_its_own_button(self):
        out = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, out)
        shown = lambda token, source, header: dict(step="alert shown", detail=dict(token=token, source=source, header=header))
        answered = lambda token, button: dict(step="alert answered", detail=dict(token=token, button=button, by="a tap"))
        lines = [shown(1, "lsd", "Open in “Flight”?"), answered(1, 0), shown(2, "SpringBoard", "“Flight” Would Like to Send You Notifications"),
                 answered(2, 2), shown(3, "SpringBoard", "“Flight” Would Like to Send You Notifications"), answered(3, 1),
                 shown(4, "SpringBoard", "Another question"), answered(4, 2), shown(5, "lsd", "Open in “Flight”?")]
        (out / "home.ndjson").write_text("\n".join(json.dumps(each) for each in lines) + "\nnot JSON\n")
        self.assertEqual(flight_device.asked_to_open(out), (2, 1))
        self.assertEqual(flight_device.asked_to_notify(out), (2, 1))

    def test_the_first_notification_is_timed_from_when_the_app_became_active(self):
        said = dict(active=100.0, notifications=[dict(at=137.5, title="A"), dict(at=140.0, title="B")])
        self.assertEqual(flight_device.told_notification(said), ("A", 37.5))
        self.assertEqual(flight_device.told_notification(dict(active=100.0)), (None, None))


class Appearance(unittest.TestCase):
    """The device's appearance, which a flight keeps and its replay gives."""

    def test_the_appearance_is_given_only_when_it_differs(self):
        asked = []

        def simctl(*words, limit=None):
            asked.append(words)
            return subprocess.CompletedProcess(words, 0, stdout="dark\n" if words == ("ui", "U", "appearance") else "", stderr="")
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=simctl):
            self.assertEqual(flight_device.set_appearance("U", "dark"), "dark")
            self.assertEqual(asked, [("ui", "U", "appearance")])
            self.assertEqual(flight_device.set_appearance("U", "light"), "dark")
            self.assertEqual(asked[-1], ("ui", "U", "appearance", "light"))
            self.assertEqual(flight_device.set_appearance("U", None), "dark")
            self.assertEqual(len(asked), 4)
        with mock.patch.object(flight_device.xctest, "simctl", return_value=subprocess.CompletedProcess([], 0, stdout="unsupported\n", stderr="")):
            self.assertIsNone(flight_device.appearance_of("U"))

    def test_each_appearance_the_app_was_told_is_timed_from_when_it_became_active(self):
        said = dict(active=100.0, appearances=[[99.5, 1.0], [133.25, 2.0]])
        self.assertEqual(flight_device.told_appearances(said), [(-0.5, flight_device.LIGHT), (33.25, flight_device.DARK)])
        self.assertEqual(flight_device.told_appearances(dict(appearances=[[1.0, 1.0]])), [])


class Motion(unittest.TestCase):
    """The device's motion, which a flight keeps as it began and its replay is given with its times moved on."""

    def setUp(self):
        self.scratch = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        patcher = mock.patch.object(flight_device.motion, "folder", return_value=self.scratch / "device")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_flights_motion_is_given_as_far_gone_on_with_its_recording(self):
        kept = self.scratch / "flight" / "motion"
        kept.mkdir(parents=True)
        (kept / "recording-1050000.json").write_text("[]")
        walk = dict(kind="walk", cadence=110, stride=0.75, since=1000)
        walking = dict(began=1000, gait=walk, history=[walk], play=dict(file="recording-1050000.json", at=1050, loop=False))
        self.assertIsNone(flight_device.set_motion("U", walking, kept, 3600))
        given = flight_device.motion.held(self.scratch / "device")
        self.assertEqual((given["gait"]["since"], given["history"][0]["since"], given["play"]["at"]), (4600, 4600, 4650))
        self.assertTrue((self.scratch / "device" / "recording-1050000.json").is_file())
        # None takes the motion away and leaves the recordings, so that the device's own can be given back.
        self.assertEqual(flight_device.set_motion("U", None, None, 0), given)
        self.assertFalse((self.scratch / "device" / "motion.json").exists())
        self.assertTrue((self.scratch / "device" / "recording-1050000.json").is_file())
        self.assertIsNone(flight_device.set_motion("U", given, None, 0))
        self.assertEqual(flight_device.motion.held(self.scratch / "device"), given)

    def test_when_a_flight_began_and_opened_the_app(self):
        flight = dict(began="2026-12-09T18:30:00.250+01:00")
        self.assertEqual(flight_device.began_at(flight), 1796837400.25)
        self.assertEqual(flight_device.began_at(flight, "launched"), 1796837400.25)       # a flight from before it was noted
        self.assertEqual(flight_device.began_at(dict(flight, launched="2026-12-09T18:30:04.000+01:00"), "launched"), 1796837404.0)

    def test_what_the_fixture_was_told_of_the_motion(self):
        self.assertEqual(flight_device.told_walk(dict(walk=dict(activity="walking", steps=55))), ("walking", None, 55))
        self.assertEqual(flight_device.told_walk({}), (None, None, None))

    def test_what_the_fixture_was_told_later_and_found_when_tapped(self):
        said = dict(active=100.0, activities=[[100.5, "walking"], [130.25, "running"]], hearings=[[140.0, -23.0, 880.0]], reads=[[150.5, ["A sticker"]]])
        self.assertEqual(flight_device.told_activities(said), [(0.5, "walking"), (30.25, "running")])
        self.assertEqual(flight_device.told_tapped(said, "hearings"), [(40.0, [-23.0, 880.0])])
        self.assertEqual(flight_device.told_tapped(said, "reads"), [(50.5, ["A sticker"])])
        self.assertEqual((flight_device.told_activities({}), flight_device.told_tapped({"reads": [[1.0, []]]}, "reads")), ([], []))


class MotionMoments(unittest.TestCase):
    """When the motion fixture first read each of the motion journey's steps, from the snapshots it wrote."""

    def steps(self):
        return [(["tilt"], "pitch 30", lambda s: s.get("pitch") == 30), (["turn"], "turning", lambda s: s.get("turning")),
                (["turn", "0"], "still", lambda s: s.get("turning") is False)]

    def test_each_step_is_looked_for_after_the_last_ones_moment(self):
        snapshots = [dict(uptime=99.5, pitch=30), dict(uptime=100.5, pitch=0, turning=False), dict(uptime=101.0, pitch=30, turning=False),
                     dict(uptime=102.5, pitch=0, turning=True), dict(uptime=104.0, pitch=0, turning=False)]
        # Not the snapshot before the app was active, and "still" only after the turning, though it held before.
        self.assertEqual(flight_device.moments(snapshots, self.steps(), 100.0), [1.0, 2.5, 4.0])

    def test_a_step_never_read_is_none_and_the_next_are_looked_for_after_the_last_found(self):
        snapshots = [dict(uptime=101.0, pitch=30), dict(uptime=103.0, turning=False)]
        self.assertEqual(flight_device.moments(snapshots, self.steps(), 100.0), [1.0, None, 3.0])

    def test_the_steps_no_flight_had_tried_are_the_tours_but_the_first_journeys(self):
        with tempfile.TemporaryDirectory() as folder:
            given = [words for words, _, _ in flight_device.motion.tour(pathlib.Path(folder)) if words not in flight_device.MOTION_TRIED]
        self.assertEqual([words[0] for words in given], ["tilt", "tilt", "flat", "turn", "heading", "still", "height", "drive", "still", "headphones",
                                                         "head", "headphones"])


class KeptSound(unittest.TestCase):
    """What the audio's library kept of an app's music, by which the audio journey's second round times the silent
    switch in flight and replay."""

    def setUp(self):
        self.scratch = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        self.made = {}
        import audio_device
        patcher = mock.patch.object(audio_device, "folder", return_value=self.scratch)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(flight_device, "born", side_effect=lambda path: self.made[path.name])
        patcher.start()
        self.addCleanup(patcher.stop)

    def wav(self, name, made, *stretches, rate=48000):
        """A kept file as the library writes it, 16-bit stereo, of STRETCHES: (seconds, sounding)."""
        import array
        import struct
        values = array.array("h")
        for seconds, sounding in stretches:
            for i in range(int(seconds * rate)):
                value = int(0.25 * 32767 * math.sin(2 * math.pi * 523.25 * i / rate)) if sounding else 0
                values.extend((value, value))
        body = values.tobytes()
        header = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(body), b"WAVE", b"fmt ", 16, 1, 2, rate, rate * 4, 4, 16,
                             b"data", len(body))
        (self.scratch / name).write_bytes(header + body)
        self.made[name] = made
        return self.scratch / name

    def test_the_files_of_each_process_of_the_program_in_the_order_it_made_them(self):
        self.wav("played-Ears-20261210-163000-41-2.wav", 1010.0, (0.1, True))
        self.wav("played-Ears-20261210-162950-41-1.wav", 1000.0, (0.1, True))
        self.wav("played-Ears-20261210-163100-57-1.wav", 1100.0, (0.1, True))
        self.wav("played-Ears-Helper-20261210-163000-41-3.wav", 1005.0, (0.1, True))   # another program
        self.wav("played-Ears-20261210-162900-30-1.wav", 900.0, (0.1, True))           # made before
        files = flight_device.kept_files("U", "Ears", 950.0)
        self.assertEqual({pid: [path.name for path in paths] for pid, paths in files.items()},
                         {41: ["played-Ears-20261210-162950-41-1.wav", "played-Ears-20261210-163000-41-2.wav"],
                          57: ["played-Ears-20261210-163100-57-1.wav"]})
        self.assertEqual([path.name for path in flight_device.newest_process(files)], ["played-Ears-20261210-163100-57-1.wav"])
        self.assertEqual(list(flight_device.kept_files("U", "Ears", 950.0, 1050.0)), [41])
        self.assertEqual(flight_device.newest_process({}), [])

    def test_when_each_file_sounded_after_the_app_became_active(self):
        first = self.wav("played-Ears-20261210-163000-41-1.wav", 1000.0, (1.0, True), (1.0, False))
        second = self.wav("played-Ears-20261210-163003-41-2.wav", 1003.25, (0.5, True), (1.0, False))
        quiet = self.wav("played-Ears-20261210-163005-41-3.wav", 1005.0, (0.5, False))
        self.assertEqual(flight_device.kept_stretches([first, second, quiet], 999.5), [(0.5, 1.5), (3.75, 4.25)])

    def test_a_file_is_closed_once_a_second_has_passed_since_it_was_written(self):
        path = self.wav("played-Ears-20261210-163000-41-1.wav", 1000.0, (0.1, True))
        self.assertFalse(flight_device.closed(path))
        os.utime(path, (time.time() - 2, time.time() - 2))
        self.assertTrue(flight_device.closed(path))

    def test_the_second_rounds_checks_by_what_was_told_and_kept(self):
        before = dict(headphones=None, interrupted=False, volume=50, silent=False)
        between = dict(headphones=dict(kind="bluetooth", name="AirPods"), interrupted=False, volume=80, silent=True)
        lines = ["started true", "volume read 0.50", "route changed, reason 1, out BluetoothA2DPOutput, was Speaker",
                 "route changed, reason 2, out Speaker, was BluetoothA2DPOutput", "paused: the headphones went"]
        music = dict(music=dict(startedOut="Speaker", category="AVAudioSessionCategoryAmbient"))
        given = [dict(at=at, operation="audio") for at in (2.0, 5.0, 8.0, 11.0)]
        result = dict(before=before, between=between, afterEnd=between, toldApart=0.02, stopped=dict(given=4, notGiven=[]),
                      played=dict(audioState=dict(before=between), libraries=["attrapp-audio.dylib"]))
        sounded = dict(flight=[(0.1, 2.3), (5.3, 11.4)], replay=[(0.2, 2.4), (5.25, 11.5)])
        checks = flight_device.ambient_checks(result, dict(audioState=before), music, music, sounded, lines, lines, given, "attrapp-audio.dylib")
        self.assertTrue(all(checks.values()), checks)
        self.assertEqual(result["keptApart"], 0.1)
        # The music not silenced in the replay: one stretch, no comparison.
        checks = flight_device.ambient_checks(result, dict(audioState=before), music, music, dict(sounded, replay=[(0.2, 11.5)]), lines, lines,
                                              given, "attrapp-audio.dylib")
        self.assertFalse(checks["the replay's music was silenced and played again as the flight's, each within a second"])
        self.assertIsNone(result["keptApart"])
        # Silenced in the flight only later than a second after the switch went on.
        checks = flight_device.ambient_checks(result, dict(audioState=before), music, music, dict(sounded, flight=[(0.1, 3.5), (5.3, 11.4)]),
                                              lines, lines, given, "attrapp-audio.dylib")
        self.assertFalse(checks["the switch silenced the flight's music within a second and let it play again within a second"])


class ClockMoments(unittest.TestCase):
    """When the clock's fixture first showed each of the clock journey's steps, from the snapshots it wrote."""

    def said(self, seen, zone="Europe/Stockholm", counts=None, wall=1000.0):
        return dict(date="2026-12-10", timeZone=dict(identifier=zone), counts=counts or {},
                    readers={"systemUptime": 100.0 + seen, "Date()": wall + seen})

    def test_each_step_after_the_last_ones_and_reset_at_the_flights_time(self):
        steps = [dict(words=["zone", "America/New_York"], expect=dict(zone="America/New_York", counts=dict(zone=1))),
                 dict(words=["reset"], expect=dict(zone="Europe/Stockholm"), real=True)]
        snapshots = [self.said(0.5, counts=dict(zone=0)), self.said(2.0, zone="America/New_York", counts=dict(zone=1)),
                     self.said(4.0, counts=dict(zone=2))]
        self.assertEqual(flight_device.clock_moments(snapshots, steps, 100.0, 1000.0), [2.0, 4.0])
        # The Mac's time of a minute later than the flight's: `reset` did not give the time the flight's app saw.
        self.assertEqual(flight_device.clock_moments(snapshots, steps, 100.0, 940.0), [2.0, None])
        # A zone counted before the step's snapshot is not the step's.
        self.assertEqual(flight_device.clock_moments([self.said(2.0, zone="America/New_York", counts=dict(zone=1))], steps[:1], 100.0, 1000.0),
                         [None])

    def test_only_the_process_that_became_active_is_looked_at(self):
        # A replay's snapshots begin with what the flight's app wrote until `play` ended it; its counts are not the
        # replay's app's to grow from (`flight-clock-1` saw no step whose counts had to grow until a later step's).
        steps = [dict(words=["rate", "60"], expect=dict(counts=dict(clock=1)))]
        snapshots = [dict(self.said(-30.0, counts=dict(clock=6)), launched=1.0), dict(self.said(0.5, counts=dict(clock=0)), launched=2.0),
                     dict(self.said(3.0, counts=dict(clock=1)), launched=2.0)]
        self.assertEqual(flight_device.clock_moments(snapshots, steps, 100.0, 1000.0), [3.0])
        self.assertEqual(flight_device.clock_moments(snapshots[:1], steps, 100.0, 1000.0), [None])

    def test_the_steps_are_the_clocks_tour_without_its_fetches_and_reset_last(self):
        steps = flight_device.clock_steps("Europe/Stockholm")
        self.assertFalse(any(each.get("fetch") for each in steps))
        self.assertEqual(steps[-1], dict(words=["reset"], expect=dict(zone="Europe/Stockholm"), real=True))
        self.assertEqual([each.get("words", [])[:1] for each in steps], [["zone"], [], ["zone"], [], ["shift"], ["rate"], [], ["rate"], ["reset"]])


class ClockReplay(unittest.TestCase):
    """A flight's clock commands as its replay gives them, the replay's app on a clock of its own from the flight's."""

    def test_a_change_for_every_app_that_the_app_saw_is_given_to_it_alone(self):
        steps = [dict(at=1.0, operation="clock", what=["zone", "America/New_York"], wall=1000.0),
                 dict(at=2.0, operation="state", what=["lowpower", "on"]),
                 dict(at=3.0, operation="clock", what=["shift", "+1d"], app="other"),
                 dict(at=4.0, operation="clock", what=["rate", "60"], app="b"),
                 dict(at=5.0, operation="clock", what=["shift", "+1h"]),
                 dict(at=6.0, operation="clock", what=["shift", "+1h", "reset"], app="b"),
                 dict(at=7.0, operation="clock", what=["reset"])]
        replayed = flight_device.for_own_clock(steps, "b")
        self.assertEqual(replayed[0], dict(steps[0], app="b", everyApp=True))
        self.assertEqual(replayed[1], steps[1])
        self.assertEqual(replayed[2], dict(steps[2], notGiven="it was another app's clock"))
        self.assertEqual(replayed[3], steps[3])
        # The app had a clock of its own from the fourth on, until its own reset gave it the device's again.
        self.assertIn("a clock of its own", replayed[4]["notGiven"])
        self.assertEqual(replayed[5], steps[5])
        self.assertEqual(replayed[6], dict(steps[6], app="b", everyApp=True))
        # One that had a clock of its own as the flight began saw none for every app.
        self.assertIn("notGiven", flight_device.for_own_clock(steps[:1], "b", own=True)[0])

    def test_a_reset_for_every_app_gives_the_flights_real_time_then_as_late_as_it_is_given(self):
        with mock.patch.object(flight_device.time, "clock_gettime", return_value=500.25):
            words = flight_device.real_time_then(["zone", "Asia/Tokyo", "reset", "shift", "+1h"], dict(wall=1_800_000_000.0, due=500.0))
            early = flight_device.real_time_then(["reset"], dict(wall=1_800_000_000.0, due=501.0))
        self.assertEqual(words, ["zone", "Asia/Tokyo", "now", "2027-01-15T08:00:00.250Z", "rate", "1", "zone", "mac", "shift", "+1h"])
        self.assertEqual(early[:2], ["now", "2027-01-15T08:00:00.000Z"])
        # A flight from before the wall time was kept, and words without a reset, are given as they were.
        self.assertEqual(flight_device.real_time_then(["reset"], dict(due=500.0)), ["reset"])
        self.assertEqual(flight_device.real_time_then(["shift", "+1h"], dict(wall=1.0, due=500.0)), ["shift", "+1h"])
        # What the clock then holds: the flight's real time, at the Mac's pace and in its zone.
        state = flight_device.clock.apply(dict(flight_device.clock.UNSET, set=True, offset=86400.0, rate=60.0, zone="Asia/Tokyo"),
                                          flight_device.clock.parse(early), 1_900_000_000.0)
        self.assertAlmostEqual(flight_device.clock.moved(state, 1_900_000_010.0), 1_800_000_010.0, places=2)
        self.assertEqual((state["rate"], state["zone"]), (1.0, None))

    def test_a_replays_app_begins_on_the_flights_time_pace_and_zone_whatever_the_devices(self):
        began = dict(time="2026-12-10T15:59:25Z", zone=None, moved=False, own=False)
        self.assertEqual(flight_device.started_clock(began), ["now", "2026-12-10T15:59:25Z", "rate", "1", "zone", "mac"])
        self.assertEqual(flight_device.started_clock(dict(began, zone="America/New_York", rate=60.0))[3:], ["60", "zone", "America/New_York"])
        # The app's new clock starts from the device's, here in Sydney's zone, three days on and sixty times as fast.
        device = dict(flight_device.clock.UNSET, set=True, offset=259200.0, anchor=1_900_000_000, rate=60.0, zone="Australia/Sydney")
        state = flight_device.clock.apply(device, flight_device.clock.parse(flight_device.started_clock(began)), 1_900_000_100.0)
        self.assertEqual((state["zone"], state["rate"]), (None, 1.0))
        self.assertAlmostEqual(flight_device.clock.moved(state, 1_900_000_110.0),
                               datetime.datetime(2026, 12, 10, 15, 59, 35, tzinfo=datetime.timezone.utc).timestamp(), places=2)

    def test_only_a_change_for_every_app_is_given_as_its_time_then_and_when_it_was_due(self):
        done = []
        with mock.patch.object(flight_device.clock, "change") as change, \
                mock.patch.object(flight_device.time, "clock_gettime", return_value=500.0):
            flight_device.give("U", dict(operation="clock", what=["reset"], app="b", everyApp=True, wall=1_800_000_000.0, due=500.0),
                               pathlib.Path("/f"))
            flight_device.give("U", dict(operation="clock", what=["reset"], app="b", wall=1_800_000_000.0, due=500.0), pathlib.Path("/f"))
            flight_device.giving("U", [dict(at=1.0, operation="clock", what=["shift", "+1h"], notGiven="it was another app's clock"),
                                       dict(at=2.0, operation="clock", what=["reset"], app="b", everyApp=True, wall=1_800_000_000.0)],
                                 lambda at: 500.0, pathlib.Path("/f"), done)
        self.assertEqual(change.call_args_list, [mock.call("U", ["now", "2027-01-15T08:00:00.000Z", "rate", "1", "zone", "mac"], app="b"),
                                                 mock.call("U", ["reset"], app="b"),
                                                 mock.call("U", ["now", "2027-01-15T08:00:00.000Z", "rate", "1", "zone", "mac"], app="b")])
        self.assertEqual(done[0], dict(at=1.0, operation="clock", what=["shift", "+1h"], error="not given: it was another app's clock"))
        self.assertEqual((done[1]["what"], done[1]["late"], "error" in done[1]), (["reset"], 0, False))


class Photos(unittest.TestCase):
    """simctl's permissions and pictures in a flight: what the fixture and the device's photo library say."""

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.home = pathlib.Path(self.scratch.name)

    def test_pictures_are_pngs_that_differ_by_their_seed(self):
        one, two = (flight_device.png(self.home / f"{seed}.png", seed) for seed in (1, 2))
        self.assertEqual(one.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(one.read_bytes()[12:16], b"IHDR")
        self.assertNotEqual(one.read_bytes(), two.read_bytes())

    def test_each_process_of_the_app_is_read_from_its_own_file(self):
        documents = self.home / "Documents"
        documents.mkdir()
        (documents / "flight-11.json").write_text(json.dumps(dict(pid=11, photos=[[5.0, 0, -1]])))
        (documents / "flight-12.json").write_text(json.dumps(dict(pid=12, photos=[[9.0, 3, 6], [12.5, 3, 7], [20.0, 3, 9]])))
        (documents / "flight.json").write_text(json.dumps(dict(pid=12, photos=[[9.0, 3, 6]])))
        (documents / "flight-13.json").write_text("{")
        container = subprocess.CompletedProcess([], 0, f"{self.home}\n", "")
        with mock.patch.object(flight_device.xctest, "simctl", lambda *words, limit=300: container):
            lines = flight_device.photo_lines("U", "B")
        self.assertEqual(lines, [(5.0, 11, 0, -1), (9.0, 12, 3, 6), (12.5, 12, 3, 7), (20.0, 12, 3, 9)])
        self.assertEqual(flight_device.pictures_told(lines, 4.0), [(8.5, 1), (16.0, 2)])
        nothing = subprocess.CompletedProcess([], 2, "", "no such app")
        with mock.patch.object(flight_device.xctest, "simctl", lambda *words, limit=300: nothing):
            self.assertEqual(flight_device.photo_lines("U", "B"), [])

    def test_the_library_says_when_it_added_each_picture(self):
        path = self.home / "U" / flight_device.PHOTO_LIBRARY
        path.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.execute("create table ZASSET (Z_PK integer primary key, ZADDEDDATE timestamp, ZFILENAME varchar)")
            now = time.time() - flight_device.REFERENCE_DATE
            db.executemany("insert into ZASSET (ZADDEDDATE, ZFILENAME) values (?, ?)",
                           [(now - 400000000, "IMG_0001.JPG"), (now - 2.0, "IMG_0008.PNG"), (now - 1.0, "IMG_0009.PNG")])
            db.commit()
        with mock.patch.object(flight_device.xctest, "SIMULATORS", self.home):
            uptime = time.clock_gettime(time.CLOCK_UPTIME_RAW)
            added = flight_device.library_added("U", time.time() - 10, uptime - 10)
            self.assertEqual([name for _, name in added], ["IMG_0008.PNG", "IMG_0009.PNG"])
            self.assertAlmostEqual(added[0][0], 8.0, delta=0.1)
            self.assertAlmostEqual(added[1][0] - added[0][0], 1.0, delta=0.01)
            self.assertEqual(flight_device.library_added("V", 0, 0), [])

    def test_a_run_is_summed_up_from_its_processes_their_ends_and_the_library(self):
        lines = [(5.0, 11, 0, -1), (9.0, 12, 3, 6), (12.5, 12, 3, 7), (20.0, 12, 3, 9)]
        ends = {11: dict(at=3.2, how="with exit reason (namespace: 11 code: 0x0) - OS_REASON_TCC | Access to service kTCCServicePhotos changed.")}
        seen = flight_device.photos_seen(lines, ends, [(8.2, "IMG_0008.PNG"), (15.3, "IMG_0009.PNG"), (15.4, "IMG_0010.PNG")], 4.0)
        self.assertEqual(seen["processes"], 2)
        self.assertEqual(seen["began"], [0, -1])
        self.assertEqual((seen["endedAt"], seen["reopenedAt"], seen["reopened"]), (3.2, 5.0, [3, 6]))
        self.assertIn("kTCCServicePhotos", seen["how"])
        self.assertEqual(seen["told"], [(8.5, 1), (16.0, 2)])
        self.assertEqual(seen["heardAfter"], [0.3, 0.6])
        self.assertEqual(seen["added"], [8.2, 15.3, 15.4])
        nothing = flight_device.photos_seen([], {}, [], 0)
        self.assertEqual((nothing["processes"], nothing["began"], nothing["endedAt"], nothing["reopenedAt"]), (0, None, None, None))


class Bridge(unittest.TestCase):
    """CoreSimulatorBridge writes the volume late on a busy Mac, in one run and not the other."""

    def test_the_volumes_lines_are_timed_from_the_bridges_write(self):
        told = [(0.12, "volume read 0.50"), (2.9, "began, reason 0"), (21.88, "volume told 0.25"), (21.89, "volume read 0.25"),
                (23.9, "paused: the headphones went")]
        self.assertEqual(flight_device.by_the_bridge(told, 21.8), [(0.12, "volume read 0.50"), (2.9, "began, reason 0"), (0.08, "volume told 0.25"),
                                                                   (0.09, "volume read 0.25"), (23.9, "paused: the headphones went")])
        self.assertEqual(flight_device.by_the_bridge(told, None), told)

    def test_each_volume_the_bridge_writes_is_read_with_its_moment(self):
        written = iter([dict(sim_volume=50), dict(sim_volume=50), None, dict(sim_volume=25)])
        import audio_device
        with mock.patch.object(audio_device, "settings", lambda udid: next(written, dict(sim_volume=25))):
            volumes = flight_device.Volumes("U")
            self.assertTrue(flight_device.until(lambda: len(volumes.found) == 2, 5, step=0.05))
            found = volumes.stop()
        self.assertEqual([volume for _, volume in found], [50, 25])
        self.assertLessEqual(found[0][0], found[1][0])


class SessionEnds(unittest.TestCase):
    def test_each_nfc_session_end_after_the_app_became_active(self):
        said = dict(sessionEnds=[[100.25, 204], [109.5, 201], [113.0, 200]])
        self.assertEqual(flight_device.session_ends(said, 100.0), [(0.25, 204), (9.5, 201), (13.0, 200)])
        self.assertEqual((flight_device.session_ends({}, 100.0), flight_device.session_ends(None, 100.0)), ([], []))

    def test_the_journeys_three_commands_are_ones_a_flight_writes_down_and_gives(self):
        for action in ("clear", "seconds", "cancel"):
            self.assertTrue(flight_device.changes("nfc", dict(action=action)), action)
        self.assertFalse(flight_device.changes("nfc", dict(action="show")))


class Audio(unittest.TestCase):
    """What the device's microphone hears, which a flight keeps as it began and its replay is given."""

    def setUp(self):
        self.scratch = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        import audio_device
        self.audio = audio_device
        for name, value in (("folder", mock.Mock(return_value=self.scratch / "device")), ("in_apps", mock.Mock(return_value={}))):
            patcher = mock.patch.object(audio_device, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_flights_sound_is_given_and_the_devices_own_kept_aside_for_end(self):
        device, kept, aside = self.scratch / "device", self.scratch / "flight" / "audio", self.scratch / "left" / "audio"
        device.mkdir(parents=True)
        kept.mkdir(parents=True)
        (device / "heard-1.wav").write_text("own")
        own = dict(kind="file", file="heard-1.wav", level=0.0, loop=True, gap=1.0)
        self.audio.keep(device, own)
        (kept / "heard-2.wav").write_text("flight's")
        flights = dict(kind="file", file="heard-2.wav", level=-6.0, loop=True, gap=1.0)
        self.assertEqual(flight_device.set_audio("U", flights, kept, aside), own)
        self.assertEqual(self.audio.held(device), flights)
        self.assertEqual([path.name for path in device.glob("heard-*")], ["heard-2.wav"])     # the audio's keep took its own away
        self.assertEqual((aside / "heard-1.wav").read_text(), "own")
        self.audio.in_apps.assert_called_once_with("U")
        # `end`: the device's own again, from where it was kept, and the flight's file gone.
        self.assertEqual(flight_device.set_audio("U", own, aside, None), flights)
        self.assertEqual(self.audio.held(device), own)
        self.assertEqual([path.name for path in device.glob("heard-*")], ["heard-1.wav"])
        # Silence: no file, and the library put into no app for it.
        self.audio.in_apps.reset_mock()
        self.assertEqual(flight_device.set_audio("U", None, None, None), own)
        self.assertIsNone(self.audio.held(device))
        self.audio.in_apps.assert_not_called()

    def test_the_rest_of_the_devices_audio_is_set_only_where_it_differs_and_given_back(self):
        device = self.scratch / "device"
        written = dict(sim_volume=80, sim_ringer_state=1)
        springboard = mock.Mock(side_effect=lambda udid, key, value, test, limit=15: written.update(
            {"sim_volume" if key == self.audio.VOLUME_STATE else "sim_ringer_state": value}) or True)
        with mock.patch.object(self.audio, "settings", mock.Mock(side_effect=lambda udid: dict(written))), \
                mock.patch.object(self.audio, "as_springboard", springboard):
            self.audio.plug(device, None)
            self.audio.interrupt(device, dict(interrupted=True, reason=0))
            own = flight_device.audio_state("U")
            self.assertEqual(own, dict(headphones=None, interrupted=True, volume=80, silent=False))
            flights = dict(headphones=dict(kind="wired"), interrupted=False, volume=50, silent=False)
            self.assertEqual(flight_device.set_audio_state("U", flights), own)
            self.assertEqual(flight_device.audio_state("U"), flights)
            springboard.assert_called_once()                 # the switch was as the flight's: not set again
            self.assertEqual(springboard.call_args.args[1:3], (self.audio.VOLUME_STATE, 50))
            self.assertEqual(springboard.call_args.kwargs, dict(limit=60))     # the bridge waited for, as an app reads it opening
            self.assertIs(self.audio.interruption(device)["interrupted"], False)
            # `end`: the device's own again.
            self.assertEqual(flight_device.set_audio_state("U", own), flights)
            self.assertEqual(flight_device.audio_state("U"), own)
            # A flight of a device that CoreSimulatorBridge had written no settings for leaves its volume as it is.
            springboard.reset_mock()
            flight_device.set_audio_state("U", dict(headphones=None, interrupted=True))
            springboard.assert_not_called()

    def test_what_the_audio_fixtures_music_was_told_is_matched_line_by_line(self):
        said = dict(music=dict(told=["started true", "began, reason 0, playing false", "volume read 0.25", "volume read 0.25"],
                               toldAt=[10.0, 12.5, 14.0, 15.0]))
        self.assertEqual(flight_device.told_lines(said), [(10.0, "started true"), (12.5, "began, reason 0"), (14.0, "volume read 0.25"),
                                                          (15.0, "volume read 0.25")])
        self.assertEqual(flight_device.told_lines(None), [])
        flown = [(1.0, "started true"), (3.0, "began, reason 0"), (4.0, "volume read 0.25"), (5.0, "volume read 0.25")]
        again = [(1.2, "started true"), (4.3, "volume read 0.25"), (2.9, "began, reason 0")]
        self.assertEqual(flight_device.told_apart(flown, again), [("started true", 1.0, 1.2), ("began, reason 0", 3.0, 2.9),
                                                                  ("volume read 0.25", 4.0, 4.3), ("volume read 0.25", 5.0, None)])


class Nfc(unittest.TestCase):
    """NFC's field and what apps wrote to tags, which a flight keeps as it began and its replay is given."""

    def setUp(self):
        self.scratch = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        import nfc_device
        self.nfc = nfc_device
        patcher = mock.patch.object(nfc_device, "folder", return_value=self.scratch / "nfc")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_flights_tags_come_near_again_and_the_devices_own_after(self):
        home = self.scratch / "nfc"
        poster = dict(name="poster", identifier="04A224B2C35E80", ndef=dict(message="D1", capacity=137, locked=False))
        label = dict(name="label", identifier="04B1", ndef=dict(message="D2", capacity=48, locked=False))
        self.nfc.keep_field(home, dict(tags=[dict(label, presented=6)], next=7, cancel=3, sessionSeconds=5))
        (home / "memory.json").write_text(json.dumps({"04B1": dict(message="D3")}))
        own = flight_device.nfc_held("U")
        self.assertEqual(own, dict(tags=[dict(label, presented=6)], sessionSeconds=5, memory={"04B1": dict(message="D3")}))
        self.assertEqual(flight_device.set_nfc("U", dict(tags=[dict(poster, presented=1)], memory={})), own)
        # Come near now, with a number no session was told of; the device's count of cancels kept, and the flight's
        # session time, which was none set.
        field = self.nfc.read_field(home)
        self.assertEqual((field["tags"], field["next"], field["cancel"]), ([dict(poster, presented=7)], 8, 3))
        self.assertNotIn("sessionSeconds", field)
        self.assertFalse((home / "memory.json").exists())
        self.assertEqual(flight_device.nfc_words(flight_device.nfc_held("U")), dict(near=["poster"], written=[]))
        # `end`: the device's own again.
        flight_device.set_nfc("U", own)
        field = self.nfc.read_field(home)
        self.assertEqual((field["tags"], field["next"], field["cancel"], field["sessionSeconds"]), ([dict(label, presented=8)], 9, 3, 5))
        self.assertEqual(json.loads((home / "memory.json").read_text()), {"04B1": dict(message="D3")})
        self.assertEqual(flight_device.nfc_words(own), dict(near=["label"], written=["04B1"], sessionSeconds=5))

    def test_a_device_with_no_field_has_no_tag_near(self):
        self.assertEqual(flight_device.nfc_held("U"), dict(tags=[], memory={}))


class Libraries(unittest.TestCase):
    """The stand-ins' libraries the flight's app was opened with, which the replay's app is opened with too."""

    def setUp(self):
        self.scratch = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        for patcher in (mock.patch.object(flight_device.xctest, "SIMULATORS", self.scratch / "devices"), mock.patch.object(flight_device, "ROOT", self.scratch)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.insert = self.scratch / "devices" / "U" / "data/Library/attrapp/insert"
        self.insert.mkdir(parents=True)

    def build(self, label, name):
        path = self.scratch / "build" / label / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(label)
        return path

    def test_those_the_device_lacks_are_put_there_and_said(self):
        nfc, older, newer = self.build("nfc-1", "attrapp-nfc.dylib"), self.build("audio-1", "attrapp-audio.dylib"), self.build("audio-2", "attrapp-audio.dylib")
        os.utime(older, (1, 1))
        clock = self.build("clock-1", "attrapp-clock.dylib")
        os.symlink(clock, self.insert / "attrapp-clock.dylib")
        os.symlink(clock, self.insert / ".attrapp-clock.dylib.123")          # one being put there in one move
        self.assertEqual(flight_device.inserted("U"), {"attrapp-clock.dylib": str(clock.resolve())})
        added = flight_device.put_libraries("U", {"attrapp-clock.dylib": "/elsewhere/attrapp-clock.dylib", "attrapp-nfc.dylib": str(nfc),
                                                  "attrapp-audio.dylib": "/another/mac/build/audio-9/attrapp-audio.dylib", "attrapp-camera.dylib": "/gone"})
        self.assertEqual(added, ["attrapp-audio.dylib", "attrapp-nfc.dylib"])
        self.assertEqual((self.insert / "attrapp-nfc.dylib").resolve(), nfc.resolve())         # the flight's own build
        self.assertEqual((self.insert / "attrapp-audio.dylib").resolve(), newer.resolve())     # else the newest here
        self.assertEqual((self.insert / "attrapp-clock.dylib").resolve(), clock.resolve())     # and the device's kept

    def test_a_device_whose_home_screen_puts_none_is_given_none(self):
        shutil.rmtree(self.insert)
        self.assertEqual(flight_device.inserted("U"), {})
        self.assertEqual(flight_device.put_libraries("U", {"attrapp-nfc.dylib": str(self.build("nfc-1", "attrapp-nfc.dylib"))}), [])
        self.assertEqual(flight_device.set_aside("U", {}, self.scratch / "aside"), [])

    def test_those_the_flights_app_had_not_are_set_aside_but_those_the_replay_needs(self):
        for name in ("attrapp-battery.dylib", "attrapp-camera.dylib", "attrapp-nfc.dylib", "attrapp-flight.dylib", "attrapp-network.dylib",
                     "attrapp-clock.dylib", "attrapp-motion.dylib", "attrapp-inspectable.dylib"):
            os.symlink(self.build("x-1", name), self.insert / name)
        aside = self.scratch / "aside"
        moved = flight_device.set_aside("U", {"attrapp-nfc.dylib": "/b/attrapp-nfc.dylib"}, aside)
        self.assertEqual(moved, ["attrapp-battery.dylib", "attrapp-camera.dylib"])
        self.assertEqual(sorted(each.name for each in aside.iterdir()), moved)
        self.assertEqual(sorted(flight_device.inserted("U")), ["attrapp-clock.dylib", "attrapp-flight.dylib", "attrapp-inspectable.dylib",
                                                               "attrapp-motion.dylib", "attrapp-network.dylib", "attrapp-nfc.dylib"])
        newer = self.build("camera-2", "attrapp-camera.dylib")
        os.symlink(newer, self.insert / "attrapp-camera.dylib")                  # put there again meanwhile, which stays
        flight_device.put_back("U", moved, aside)
        self.assertEqual((self.insert / "attrapp-battery.dylib").resolve(), (self.scratch / "build/x-1/attrapp-battery.dylib").resolve())
        self.assertEqual((self.insert / "attrapp-camera.dylib").resolve(), newer.resolve())


class Notifications(unittest.TestCase):
    """The app's answer to notifications' question, which the device's notification server keeps and drops with the app,
    read and given by flightnotify in the device."""

    def setUp(self):
        self.scratch = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.scratch)
        for patcher in (mock.patch.object(flight_device.xctest, "SIMULATORS", self.scratch),
                        mock.patch.object(flight_device, "newest", return_value=pathlib.Path("/built"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def home_screen(self, *services):
        job = flight_device.xctest.home_job("U")
        job.parent.mkdir(parents=True, exist_ok=True)
        job.write_bytes(plistlib.dumps(dict(MachServices={name: True for name in services})))

    @staticmethod
    def said(*lines, code=0):
        return [subprocess.CompletedProcess([], code, json.dumps(each) + "\n", "") for each in lines]

    def test_a_light_device_without_the_server_is_not_asked(self):
        self.home_screen("com.apple.springboard.services")
        with mock.patch.object(flight_device.xctest, "simctl") as simctl:
            self.assertIsNone(flight_device.notifications("U", "b"))
            self.assertIsNone(flight_device.set_notifications("U", "b", dict(answer="allow", section="S")))
        simctl.assert_not_called()

    def test_the_flights_section_is_given_and_the_devices_own_said(self):
        self.home_screen("com.apple.springboard.services", flight_device.SETTINGS_SERVICE)
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.said(
                dict(app="b", answer="allow", status=2, section="OWN", was="allow"),
                dict(app="b", answer="provisional", status=3, section="FLIGHT", was="allow"))) as simctl:
            was = flight_device.set_notifications("U", "b", dict(answer="provisional", section="FLIGHT"))
        self.assertEqual(was, dict(answer="allow", section="OWN"))
        self.assertEqual(simctl.call_args_list, [mock.call("spawn", "U", "/built/flightnotify", "b", limit=60),
                                                 mock.call("spawn", "U", "/built/flightnotify", "b", "FLIGHT", limit=60)])

    def test_an_app_never_answered_is_given_none_and_the_same_answer_nothing(self):
        # A whole device, with no home-screen job of the lab's: SpringBoard runs the server.
        never = dict(app="b", answer="ask", status=0, section=None, was="ask")
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.said(dict(never, answer="allow", section="OWN"), never)) as simctl:
            flight_device.set_notifications("U", "b", flight_device.NO_ANSWER)
        self.assertEqual(simctl.call_args_list[-1], mock.call("spawn", "U", "/built/flightnotify", "b", "none", limit=60))
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.said(never)) as simctl:
            self.assertEqual(flight_device.set_notifications("U", "b", flight_device.NO_ANSWER), flight_device.NO_ANSWER)
        simctl.assert_called_once()

    def test_a_server_that_does_not_answer_or_a_tool_that_does_not_run_says_none(self):
        for done in (self.said(dict(app="b", error="the notification server did not answer in 5 s: the device runs none"), code=1)[0],
                     subprocess.CompletedProcess([], 1, "", "dyld: Library not loaded")):
            with mock.patch.object(flight_device.xctest, "simctl", return_value=done):
                self.assertIsNone(flight_device.notifications("U", "b"))


class Ends(unittest.TestCase):
    """How each of the app's processes ended, which the device's launchd says and nothing in the app can."""
    BUNDLE = "dev.scratch.simulacrum.flight"

    def setUp(self):
        self.booted = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.booted)
        patcher = mock.patch.object(flight_device.xctest, "BOOTED", self.booted)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_each_end_is_read_with_what_launchd_wrote_over_several_lines(self):
        stamp = lambda seconds: datetime.datetime.fromtimestamp(1000.0 + seconds).strftime("%Y-%m-%d %H:%M:%S.%f")
        app = f"(user/501/UIKitApplication:{self.BUNDLE}[0856][rb-legacy]"
        folder = self.booted / "com.apple.CoreSimulator.SimDevice.U"
        folder.mkdir()
        (folder / "launchd.log").write_text("\n".join([
            f"{stamp(-5)} {app} [10]) <Notice>: exited due to SIGTRAP | sent by exc handler[10], ran for 100ms",
            f"{stamp(1)} {app} [11]) <Notice>: exited due to SIGTRAP | sent by exc handler[11], ran for 11795ms",
            f"{stamp(1.000004)} {app} [11]) <Notice>: service state: exited",
            f"{stamp(2)} (user/501/UIKitApplication:{self.BUNDLE}.other[1][rb-legacy] [12]) <Notice>: exited due to exit(0), ran for 5ms",
            f"{stamp(3.5)} {app} [13]) <Notice>: exited with exit reason (namespace: 10 code: 0xfbfbfbfb) - OS_REASON_SPRINGBOARD | "
            "<RBSTerminateContext| domain:10 code:0xFBFBFBFB explanation:Termination requested by simulator host",
            "", "ProcessVisibility: Foreground", "ProcessState: Running reportType:None maxTerminationResistance:Interactive>, ran for 28978ms",
            f"{stamp(4)} {app} [13]) <Notice>: service state: exited", ""]))
        # The Mac's clock at 1010 s and the uptime clock at 210 s: the log's 1001 is the uptime clock's 201.
        with mock.patch.object(flight_device.time, "time", return_value=1010.0), \
             mock.patch.object(flight_device.time, "clock_gettime", return_value=210.0):
            ends = flight_device.process_ends("U", self.BUNDLE, 1000.0, 200.0)
        self.assertEqual(ends, {11: dict(at=1.0, how="due to SIGTRAP | sent by exc handler"),
                                13: dict(at=3.5, how="with exit reason (namespace: 10 code: 0xfbfbfbfb) - OS_REASON_SPRINGBOARD | "
                                                     "<RBSTerminateContext| domain:10 code:0xFBFBFBFB " + flight_device.TERMINATED)})
        self.assertEqual(flight_device.process_ends("V", self.BUNDLE, 0.0, 0.0), {})

    def test_a_replays_processes_end_as_the_flights_did(self):
        trapped, terminated = "due to SIGTRAP | sent by exc handler", "… " + flight_device.TERMINATED
        flight = flight_device.with_ends([dict(at=0.0, pid=1), dict(at=15.0, pid=2)], {1: dict(at=8.8, how=trapped), 2: dict(at=20.0, how=terminated)})
        replay = flight_device.with_ends([dict(at=0.0, pid=7), dict(at=15.5, pid=8)],
                                         {7: dict(at=8.9, how=trapped), 8: dict(at=20.2, how=terminated), 9: dict(at=1.0, how="another app's")})
        self.assertEqual(flight[1], dict(at=15.0, pid=2, end=dict(at=20.0, how=terminated)))
        self.assertEqual(flight_device.ends_alike(flight, replay), (True, [0.1, 0.3]))
        # One that went on in the flight and ended in the replay is not alike, nor one that the replay did not open.
        self.assertEqual(flight_device.ends_alike(flight[:1] + [dict(at=15.0, pid=2)], replay), (False, [0.1]))
        self.assertEqual(flight_device.ends_alike(flight, replay[:1]), (False, [0.1]))


class Files(unittest.TestCase):
    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)

    def installation(self, name):
        """An installation's data container and its app group's, each with the file that says whose it is."""
        data, group = self.home / name / "data", self.home / name / "group"
        for each in (data, group):
            (each / "Library/Preferences").mkdir(parents=True)
            (each / flight_device.CONTAINER_OWN).write_text(name)
        return data, group

    @staticmethod
    def simctl(data, group, held=None):
        """simctl for an installation, whose cfprefsd holds HELD: {preferences file without .plist: its values}."""
        def answer(*arguments, limit=60):
            if arguments[0] == "get_app_container":
                said = dict(data=f"{data}\n", groups=f"group.example\t{group}\n")[arguments[3]]
                return subprocess.CompletedProcess([], 0, said, "")
            if arguments[:4] == ("spawn", "U", "defaults", "export"):
                values = (held or {}).get(arguments[4])
                return subprocess.CompletedProcess([], 0 if values is not None else 1, plistlib.dumps(values).decode() if values is not None else "", "")
            return subprocess.CompletedProcess([], 0, "", "")
        return answer

    @staticmethod
    def cp(command, **options):                      # /bin/cp -cR, without running it
        source, target = pathlib.Path(command[-2]), pathlib.Path(command[-1])
        shutil.copytree(source, target) if source.is_dir() else shutil.copy2(source, target)
        return subprocess.CompletedProcess(command, 0, "", "")

    def test_the_apps_files_are_kept_when_a_flight_begins_and_a_new_installation_is_given_them(self):
        data, group = self.installation("flight")
        (data / "Documents").mkdir()
        (data / "Documents/first.txt").write_text("then")
        (data / "Library/Preferences/b.plist").write_bytes(plistlib.dumps(dict(openings=1)))
        (group / "shared.txt").write_text("both")
        kept = self.home / "kept"
        # The app's preferences as cfprefsd holds them, the second opening's, not yet on the disk; the group's domain
        # has no file yet either.
        held = {str(data / "Library/Preferences/b"): dict(openings=2), str(group / "Library/Preferences/group.example"): dict(shared=True)}
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.simctl(data, group, held)) as simctl, \
                mock.patch.object(flight_device.subprocess, "run", side_effect=self.cp):
            self.assertEqual(flight_device.keep_files("U", "b", kept),
                             {"data": dict(files=2, preferences=1), "group.example": dict(files=2, preferences=1)})
        self.assertEqual(simctl.call_args_list[0], mock.call("terminate", "U", "b", limit=60))   # nothing half written
        self.assertFalse((kept / "data" / flight_device.CONTAINER_OWN).exists())
        self.assertEqual(plistlib.loads((kept / "data/Library/Preferences/b.plist").read_bytes()), dict(openings=2))
        self.assertEqual(plistlib.loads((kept / "group.example/Library/Preferences/group.example.plist").read_bytes()), dict(shared=True))
        # A new installation's containers keep the file that says they are its own; a group it has no more is said.
        new_data, new_group = self.installation("replay")
        (new_data / "Documents").mkdir()
        (new_data / "Documents/new.txt").write_text("not the flight's")
        (kept / "group.gone").mkdir()
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.simctl(new_data, new_group)), \
                mock.patch.object(flight_device.subprocess, "run", side_effect=self.cp):
            put = flight_device.put_files("U", "b", kept)
        self.assertEqual(put, dict(put={"data": dict(files=2), "group.example": dict(files=2)}, notThere=["group.gone"]))
        self.assertEqual(((new_data / "Documents/first.txt").read_text(), (new_data / flight_device.CONTAINER_OWN).read_text()), ("then", "replay"))
        self.assertFalse((new_data / "Documents/new.txt").exists())
        self.assertEqual((new_group / "shared.txt").read_text(), "both")

    def test_empty_live_preferences_replace_stale_disk_values(self):
        data, group = self.installation("flight")
        (data / "Library/Preferences/b.plist").write_bytes(plistlib.dumps(dict(deleted=True)))
        held = {str(data / "Library/Preferences/b"): {}}
        kept = self.home / "kept"
        with mock.patch.object(flight_device.xctest, "simctl", side_effect=self.simctl(data, group, held)), \
                mock.patch.object(flight_device.subprocess, "run", side_effect=self.cp):
            self.assertEqual(flight_device.keep_files("U", "b", kept)["data"]["preferences"], 1)
        self.assertEqual(plistlib.loads((kept / "data/Library/Preferences/b.plist").read_bytes()), {})


class NotKept(unittest.TestCase):
    def test_a_missing_crash_report_is_explained_by_what_the_crash_reporter_said(self):
        refused = ("2026-12-09 14:05:04.410 Df osanalyticshelper[10225:a15c932] (OSAnalytics) Report of type '309(<private>)' "
                   "not saved because the limit of 25 logs has been reached\n")
        with mock.patch.object(flight_device.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, refused, "")) as run:
            said = flight_device.not_kept(0.0)
        self.assertEqual(said, "the Mac kept none, and its crash reporter said meanwhile: "
                               "Report of type '309(<private>)' not saved because the limit of 25 logs has been reached")
        self.assertEqual(run.call_args.args[0][:3], ["/usr/bin/log", "show", "--style"])
        with mock.patch.object(flight_device.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "", "")):
            self.assertEqual(flight_device.not_kept(0.0), "the Mac wrote none within two minutes")
        with mock.patch.object(flight_device.subprocess, "run", side_effect=subprocess.TimeoutExpired("log", 180)):
            self.assertEqual(flight_device.not_kept(0.0), "the Mac wrote none within two minutes")


class Sleep(unittest.TestCase):
    def test_the_macs_sleep_is_what_its_uptime_clock_missed(self):
        clocks = {flight_device.time.CLOCK_MONOTONIC_RAW: 1000.0, flight_device.time.CLOCK_UPTIME_RAW: 400.0}
        with mock.patch.object(flight_device.time, "clock_gettime", side_effect=lambda which: clocks[which]):
            self.assertEqual(flight_device.asleep(), 600.0)
            self.assertEqual((flight_device.slept_since(500.0), flight_device.slept_since(600.00001)), (100.0, 0.0))
        self.assertEqual(flight_device.slept_words(0.4), "")
        self.assertIn("slept 575.0 s", flight_device.slept_words(575.0))


class Ending(unittest.TestCase):
    def report(self, folder, name, pid, bundle="b", bug_type="309", frames=None, asi=None):
        images = [dict(name="Flight", path="/D/Flight.app/Flight"), dict(name="Flight.debug.dylib", path="/D/Flight.app/Flight.debug.dylib"),
                  dict(name="libswiftCore.dylib", path="/usr/lib/swift/libswiftCore.dylib")]
        body = dict(pid=pid, bundleInfo=dict(CFBundleIdentifier=bundle), exception=dict(type="EXC_BREAKPOINT", signal="SIGTRAP"),
                    asi=asi or {"libswiftCore.dylib": ["Flight/FlightApp.swift:183: Fatal error: Index out of range"]}, usedImages=images,
                    faultingThread=1, threads=[dict(frames=[]), dict(triggered=True, frames=frames or [
                        dict(imageIndex=2, symbol="_assertionFailure(_:_:file:line:flags:)", imageOffset=10),
                        dict(imageIndex=1, symbol="FlightController.tagged(_:)", imageOffset=20, sourceLine=183),
                        dict(imageIndex=1, imageOffset=48)])])
        path = pathlib.Path(folder) / name
        path.write_text(json.dumps(dict(bug_type=bug_type, name="Flight")) + "\n" + json.dumps(body, indent=2))
        return path

    def test_how_the_app_ended_is_what_its_library_wrote(self):
        lines = [dict(flight="F", event="active", uptime=100.0), touch(101.0, "began"),
                 dict(flight="F", event="ended", uptime=107.25, pid=7, signal=5, kind="recording")]
        self.assertEqual(flight_device.ending_of(lines, 100.0), dict(at=7.25, pid=7, signal=5))
        thrown = dict(flight="F", event="ended", uptime=103.5, pid=7, exception="NSRangeException", reason="index 0 beyond bounds")
        self.assertEqual(flight_device.ending_of(lines[:2] + [thrown], 100.0),
                         dict(at=3.5, pid=7, exception="NSRangeException", reason="index 0 beyond bounds"))
        self.assertIsNone(flight_device.ending_of(lines[:2], 100.0))

    def test_the_crash_report_is_the_apps_process(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(flight_device, "REPORTS", pathlib.Path(folder)):
            (pathlib.Path(folder) / "Retired").mkdir()
            self.report(folder, "Flight-1.ips", 8)
            self.report(folder, "other-1.ips", 7, bundle="c")
            self.report(folder, "Flight-2.ips", 7, bug_type="288")      # a hang, not a crash
            wanted = self.report(pathlib.Path(folder) / "Retired", "Flight-3.ips", 7)
            self.assertEqual(flight_device.crash_report("b", 7, 0), wanted)
            self.assertIsNone(flight_device.crash_report("b", 9, 0))
            self.assertIsNone(flight_device.crash_report("b", 7, wanted.stat().st_mtime + 60))

    def test_what_a_crash_report_says_is_the_apps_own_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            said = flight_device.crashed(self.report(folder, "Flight-1.ips", 7))
        self.assertEqual(said, dict(type="EXC_BREAKPOINT", signal="SIGTRAP", said=["Flight/FlightApp.swift:183: Fatal error: Index out of range"],
                                    frames=["Flight.debug.dylib FlightController.tagged(_:):183", "Flight.debug.dylib 0x30"]))

    def test_a_replay_ends_as_its_flight_did(self):
        flight, crash = dict(at=7.25, pid=7, signal=5), dict(type="EXC_BREAKPOINT", signal="SIGTRAP", said=["x"], frames=["Flight f"])
        same = flight_device.endings(flight, dict(at=7.5, pid=9, signal=5), crash, dict(crash))
        self.assertEqual((same["same"], same["apart"], same["samePlace"]), (True, 0.25, True))
        elsewhere = flight_device.endings(flight, dict(at=7.5, pid=9, signal=5), crash, dict(crash, frames=["Flight g"]))
        self.assertEqual((elsewhere["same"], elsewhere["samePlace"]), (True, False))
        self.assertFalse(flight_device.endings(flight, dict(at=7.5, pid=9, signal=11))["same"])
        lived = flight_device.endings(flight, None, crash, None)
        self.assertEqual((lived["same"], lived["apart"], lived["samePlace"]), (False, None, False))
        self.assertEqual(flight_device.endings(None, None)["same"], True)
        self.assertIsNone(flight_device.endings(None, None)["samePlace"])

    def test_the_fingers_of_a_session_that_a_fault_ends(self):
        frames = dict(next=[0.4, 0.5, 0.2, 0.05], keep=[0.45, 0.6, 0.1, 0.05])
        steps = flight_device.crashing(dict(frames=frames))
        self.assertEqual([(each["at"], each["phase"], round(each["y"], 3)) for each in steps if each["phase"] == "began"],
                         [(1.0, "began", 0.525), (3.0, "began", 0.625), (5.0, "began", 0.525), (7.0, "began", 0.525)])


class State(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = pathlib.Path(folder.name) / "flight"
        patcher = mock.patch.object(flight_device, "folder", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_flight_is_held_written_and_taken_away(self):
        self.assertIsNone(flight_device.held("U"))
        flight_device.hold("U", dict(id="F", kind="recording", app="b"))
        self.assertEqual(flight_device.held("U")["kind"], "recording")
        self.assertFalse((self.home / "flight.json.new").exists())
        (self.home / "touches.ndjson").write_text("\n".join([json.dumps(touch(1.0, "began")), "not json", json.dumps(touch(2.0, "began", flight="G")),
                                                             json.dumps(touch(3.0, "ended"))]) + "\n")
        self.assertEqual([each["uptime"] for each in flight_device.written("U", "F")], [1.0, 3.0])
        flight_device.hold("U", None)
        self.assertIsNone(flight_device.held("U"))

    def test_the_words_of_attrapp_flight(self):
        with mock.patch.object(flight_device, "record", return_value="r") as record, mock.patch.object(flight_device, "play") as play:
            play.return_value = dict(compared={}, archive={}, touchesAgain=[])
            self.assertEqual(flight_device.command("D", "record", ["b", "-base", "http://h", "--minutes=5"]), "r")
            record.assert_called_once_with("D", "b", 5.0, ["-base", "http://h"], {})
            record.reset_mock()
            flight_device.command("D", "record", ["--env=DEMO=conversation", "b", "--env=URL=http://h/?a=b", "-x"])
            record.assert_called_once_with("D", "b", 60.0, ["-x"], dict(DEMO="conversation", URL="http://h/?a=b"))
            with self.assertRaisesRegex(ValueError, "NAME=VALUE"):
                flight_device.command("D", "record", ["b", "--env=DEMO"])
            self.assertEqual(flight_device.command("D", "play", ["--fresh", "/f"]), dict(compared={}))
            play.assert_called_once_with("D", "/f", fresh=True, real_clock=False)
            for action, words in (("record", []), ("stop", []), ("play", ["/f", "/g"]), ("fly", ["b"])):
                with self.assertRaises(ValueError):
                    flight_device.command("D", action, words)

    def test_end_gives_the_device_its_keyboard_back(self):
        self.home.mkdir(parents=True)
        (self.home / "left.json").write_text(json.dumps(dict(b=dict(rules=[], clock=False, hardwareKeyboard={"AutomaticMinimizationEnabled": True}),
                                                             c=dict(rules=[], clock=False))))
        with mock.patch.object(flight_device.clock, "booted", return_value="U"), mock.patch.object(flight_device.net, "folder"), \
                mock.patch.object(flight_device.net, "rules", return_value=([], 1)), mock.patch.object(flight_device, "set_keyboard_mode") as given:
            done = flight_device.end("D", "b")
            given.assert_called_once_with("U", {"AutomaticMinimizationEnabled": True})
            self.assertEqual(done["hardwareKeyboard"], {"AutomaticMinimizationEnabled": True})
            self.assertEqual(json.loads((self.home / "left.json").read_text()), dict(c=dict(rules=[], clock=False)))
            given.reset_mock()
            self.assertNotIn("hardwareKeyboard", flight_device.end("D", "c"))
            given.assert_not_called()

    def test_end_gives_the_device_its_motion_back(self):
        self.home.mkdir(parents=True)
        (self.home / "left.json").write_text(json.dumps(dict(b=dict(rules=[], clock=False, motion=None), c=dict(rules=[], clock=False))))
        with mock.patch.object(flight_device.clock, "booted", return_value="U"), mock.patch.object(flight_device.net, "folder"), \
                mock.patch.object(flight_device.net, "rules", return_value=([], 1)), mock.patch.object(flight_device, "set_motion") as given:
            done = flight_device.end("D", "b")
            given.assert_called_once_with("U", None, None, 0)
            self.assertTrue(done["motion"]["motion"].startswith("none"))
            given.reset_mock()
            self.assertNotIn("motion", flight_device.end("D", "c"))     # a flight from before motion was noted
            given.assert_not_called()

    def test_end_gives_the_app_its_answer_to_notifications_back(self):
        own = dict(answer="allow", section="OWN")
        self.home.mkdir(parents=True)
        (self.home / "left.json").write_text(json.dumps(dict(b=dict(rules=[], clock=False, notifications=own), c=dict(rules=[], clock=False))))
        with mock.patch.object(flight_device.clock, "booted", return_value="U"), mock.patch.object(flight_device.net, "folder"), \
                mock.patch.object(flight_device.net, "rules", return_value=([], 1)), mock.patch.object(flight_device, "set_notifications") as given:
            done = flight_device.end("D", "b")
            given.assert_called_once_with("U", "b", own)
            self.assertEqual(done["notifications"], "allow")
            given.reset_mock()
            self.assertNotIn("notifications", flight_device.end("D", "c"))  # a flight from before they were noted
            given.assert_not_called()

    def test_end_gives_the_devices_own_route_back_as_far_along_as_it_is_by_now(self):
        route = ["start", "--speed=10", "0,0", "0,1"]
        self.home.mkdir(parents=True)
        (self.home / "left.json").write_text(json.dumps(dict(b=dict(rules=[], clock=False, place=route, placed=1000.0),
                                                             c=dict(rules=[], clock=False, place=["set", "1,2"]))))
        with mock.patch.object(flight_device.clock, "booted", return_value="U"), mock.patch.object(flight_device.net, "folder"), \
                mock.patch.object(flight_device.net, "rules", return_value=([], 1)), mock.patch.object(flight_device, "set_place") as given, \
                mock.patch.object(flight_device.time, "time", return_value=1030.0):
            done = flight_device.end("D", "b")
            given.assert_called_once_with("U", flight_device.route_from(route, 30.0))
            self.assertEqual(done["place"], flight_device.route_from(route, 30.0))
            given.reset_mock()
            self.assertEqual(flight_device.end("D", "c")["place"], ["set", "1,2"])  # a place, or a flight from before
            given.assert_called_once_with("U", ["set", "1,2"])

    def test_end_gives_the_device_its_text_size_and_contrast_back(self):
        own = dict(content_size="small", increase_contrast="enabled")
        self.home.mkdir(parents=True)
        (self.home / "left.json").write_text(json.dumps(dict(b=dict(rules=[], clock=False, look=own), c=dict(rules=[], clock=False))))
        with mock.patch.object(flight_device.clock, "booted", return_value="U"), mock.patch.object(flight_device.net, "folder"), \
                mock.patch.object(flight_device.net, "rules", return_value=([], 1)), mock.patch.object(flight_device, "set_look") as given:
            self.assertEqual(flight_device.end("D", "b")["look"], own)
            given.assert_called_once_with("U", own)
            given.reset_mock()
            self.assertNotIn("look", flight_device.end("D", "c"))          # a flight from before it was noted
            given.assert_not_called()

    def test_end_gives_the_device_what_it_heard_back(self):
        tone = dict(kind="tone", frequency=440.0, level=-20.0)
        self.home.mkdir(parents=True)
        (self.home / "left.json").write_text(json.dumps(dict(b=dict(rules=[], clock=False, audio=tone))))
        (self.home / "left-b" / "audio").mkdir(parents=True)
        with mock.patch.object(flight_device.clock, "booted", return_value="U"), mock.patch.object(flight_device.net, "folder"), \
                mock.patch.object(flight_device.net, "rules", return_value=([], 1)), mock.patch.object(flight_device, "set_audio") as given:
            done = flight_device.end("D", "b")
        given.assert_called_once_with("U", tone, self.home / "left-b" / "audio", None)
        self.assertEqual(done["audio"], tone)
        self.assertFalse((self.home / "left-b").exists())

    def test_end_gives_nfc_back_and_takes_away_the_libraries_play_put_there(self):
        own = dict(tags=[], memory={})
        self.home.mkdir(parents=True)
        (self.home / "left.json").write_text(json.dumps(dict(b=dict(rules=[], clock=False, nfc=own, libraries=["attrapp-nfc.dylib"]))))
        devices = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, devices)
        insert = devices / "U" / "data/Library/attrapp/insert"
        insert.mkdir(parents=True)
        for name in ("attrapp-nfc.dylib", "attrapp-clock.dylib"):
            os.symlink("/nowhere", insert / name)
        with mock.patch.object(flight_device.xctest, "SIMULATORS", devices), mock.patch.object(flight_device.clock, "booted", return_value="U"), \
                mock.patch.object(flight_device.net, "folder"), mock.patch.object(flight_device.net, "rules", return_value=([], 1)), \
                mock.patch.object(flight_device, "set_nfc") as given:
            done = flight_device.end("D", "b")
        given.assert_called_once_with("U", own)
        self.assertEqual((done["nfc"], done["libraries"]), (dict(near=[], written=[]), ["attrapp-nfc.dylib"]))
        self.assertEqual([each.name for each in insert.iterdir()], ["attrapp-clock.dylib"])

    def test_end_puts_back_the_libraries_play_set_aside(self):
        self.home.mkdir(parents=True)
        (self.home / "left.json").write_text(json.dumps(dict(b=dict(rules=[], clock=False, setAside=["attrapp-battery.dylib"]))))
        (self.home / "aside-b").mkdir()
        os.symlink("/nowhere", self.home / "aside-b" / "attrapp-battery.dylib")
        devices = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, devices)
        insert = devices / "U" / "data/Library/attrapp/insert"
        insert.mkdir(parents=True)
        with mock.patch.object(flight_device.xctest, "SIMULATORS", devices), mock.patch.object(flight_device.clock, "booted", return_value="U"), \
                mock.patch.object(flight_device.net, "folder"), mock.patch.object(flight_device.net, "rules", return_value=([], 1)):
            done = flight_device.end("D", "b")
        self.assertEqual(done["putBack"], ["attrapp-battery.dylib"])
        self.assertEqual([each.name for each in insert.iterdir()], ["attrapp-battery.dylib"])
        self.assertFalse((self.home / "aside-b").exists())

    def test_the_commands_refuse_what_cannot_be_done(self):
        with mock.patch.object(flight_device.clock, "booted", return_value="U"), mock.patch.object(flight_device, "installed", return_value=None):
            with self.assertRaisesRegex(ValueError, "not installed"):
                flight_device.record("D", "b")
            flight_device.hold("U", dict(id="F", kind="playing", app="b"))
            with self.assertRaisesRegex(ValueError, "being played"):
                flight_device.record("D", "b")
            with self.assertRaisesRegex(ValueError, "no flight is being recorded"):
                flight_device.stop("D", self.home / "out")
            with self.assertRaisesRegex(ValueError, "is not a flight"):
                flight_device.play("D", self.home / "nowhere")


class AsFound(unittest.TestCase):
    """What a journey changed, put back when it stops half way as when it ends (flight-run-60 left the next its text
    size and the app's clock a day ahead)."""

    def put_back(self, result, own_clock=True):
        with mock.patch.multiple(flight_device, end=mock.DEFAULT, set_approvals=mock.DEFAULT, set_permissions=mock.DEFAULT,
                                 set_notifications=mock.DEFAULT, set_keyboard_mode=mock.DEFAULT, set_appearance=mock.DEFAULT,
                                 set_look=mock.DEFAULT) as patched, \
                mock.patch.object(flight_device.clock, "held", return_value=dict(perApp=own_clock)), \
                mock.patch.object(flight_device.clock, "change") as change:
            patched["set_permissions"].side_effect = RuntimeError("simctl privacy exited 1")
            failed = flight_device.as_found("U", "b", result)
        return failed, patched, change

    def test_a_journey_that_stopped_has_its_replay_ended_the_apps_clock_taken_away_and_the_device_put_back(self):
        failed, patched, change = self.put_back(dict(appearanceBefore="light", lookBefore=dict(content_size="large")))
        patched["end"].assert_called_once_with("U", "b")
        change.assert_called_once_with("U", ["reset"], app="b", place=False)
        patched["set_notifications"].assert_called_once_with("U", "b", flight_device.NO_ANSWER)
        patched["set_keyboard_mode"].assert_called_once_with("U", {})
        patched["set_appearance"].assert_called_once_with("U", "light")
        patched["set_look"].assert_called_once_with("U", dict(content_size="large"))
        # One that fails is said by name, and the rest are still put back.
        self.assertEqual(failed, dict(permissions="RuntimeError: simctl privacy exited 1"))

    def test_one_that_ended_is_not_ended_again_and_what_it_did_not_find_is_left(self):
        failed, patched, change = self.put_back(dict(ended=dict(app="b")), own_clock=False)
        patched["end"].assert_not_called()
        change.assert_not_called()
        patched["set_appearance"].assert_not_called()
        patched["set_look"].assert_not_called()
        patched["set_approvals"].assert_called_once_with("U", "b", {})


if __name__ == "__main__":
    unittest.main()
