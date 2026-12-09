"""A flight recorder for an app (experiments/flight_device.py, TODO T55): how a flight's touches are timed and told
apart, how a replay is compared with the flight, the device's state file, and what the commands refuse. Nothing here
runs a Mac tool: whatever would ask the device is patched."""
import contextlib
import io
import json
import pathlib
import plistlib
import subprocess
import sys
import tempfile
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
        lines = flight_device.written("A", "F", "given.ndjson")
        self.assertEqual([each["operation"] for each in lines], ["state", "audio", "clock"])
        self.assertNotIn("action", lines[0])
        self.assertEqual(lines[1]["what"], ["hear", "file", "flight:given/1-tone.wav", "-20"])
        self.assertEqual((flight_device.folder("A") / "given/1-tone.wav").read_bytes(), b"RIFF")
        steps = flight_device.given_of(lines, 100.0)
        self.assertEqual([each["at"] for each in steps], [1.5, 3.0, 0.0])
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

    def test_the_commands_are_given_at_their_times(self):
        done = []
        with mock.patch.object(flight_device, "give", side_effect=[None, RuntimeError("no device")]):
            flight_device.giving("U", [dict(at=0.0, operation="state", what=["lowpower", "on"]), dict(at=0.0, operation="motion", what=["walk"])],
                                 0.0, pathlib.Path("/f"), done)
        self.assertEqual([("error" in each, each["operation"]) for each in done], [(False, "state"), (True, "motion")])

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
                 dict(at=117.0, asked=["simctl", "--set", "/s", "openurl", "A", "x://three"])]
        out = self.devices.parent / "flight"
        out.mkdir()
        with mock.patch.object(flight_device, "journal_calls", return_value=calls), mock.patch.object(flight_device.time, "time", return_value=200.0), \
                mock.patch.object(flight_device.time, "clock_gettime", return_value=100.0):
            steps, left = flight_device.simctl_given("A", 100.0, 5.0, out)
        # The Mac's time is the monotonic clock plus 100 s here, and the app became active at 5 s of it: 105 s.
        self.assertEqual([(each["at"], each["command"], each["what"]) for each in steps],
                         [(5.0, "openurl", ["x://one"]), (6.0, "location", ["set", "59.3,18.0"]), (7.0, "push", ["b", "flight:given/simctl-1-push.json"])])
        self.assertEqual(steps[2]["device"], "booted")
        self.assertEqual((out / "given/simctl-1-push.json").read_text(), "{}")
        self.assertEqual([each["what"][-1] for each in left], ["-", "x://failed"])
        with mock.patch.object(flight_device.xctest, "simctl", return_value=subprocess.CompletedProcess([], 0, "", "")) as simctl:
            flight_device.give("U", steps[2], out)
        simctl.assert_called_once_with("push", "U", "b", str(out / "given/simctl-1-push.json"), limit=120)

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


if __name__ == "__main__":
    unittest.main()
