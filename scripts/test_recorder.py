"""The recorder (recorder.py): CoreSimulator's lines followed to who asked and why, a device made around the stand-in made
light, its log followed across its turning over, and what health says of it. Nothing here runs the Mac's tools or asks a
process of the Mac's: the lines and processes are given, the device's files are written here."""
import contextlib
import json
import os
import pathlib
import plistlib
import tempfile
import time
import unittest
from unittest import mock

import health
import journal
import recorder

UDID = "5772E6AC-E679-4034-9C10-9D344BF3E76D"
SET = "/Users/somebody/Library/Developer/CoreSimulator/Devices"
SENT = (f"Dec  9 15:23:42 Mac com.apple.CoreSimulator.simctl[501] <Info>: Sending request to create device with set ({SET}): name=Hints, "
        "deviceType=com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro, runtime=com.apple.CoreSimulator.SimRuntime.iOS-27-2")
ASKED = ("Dec  9 15:23:42 Mac CoreSimulatorService[10668] <Debug>: Create device request: (Hints, com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro, "
         "com.apple.CoreSimulator.SimRuntime.iOS-27-2)")
ADDED = f"Dec  9 15:23:42 Mac CoreSimulatorService[10668] <Debug>: Adding device Hints ({UDID}, iOS 27.2, Shutdown) to _devicesByUDID for set {SET}"
# Every client logs the devices it loads in the same words; only the service's line says that one was made.
CLIENT_ADDED = f"Dec  9 15:23:43 Mac com.apple.CoreSimulator.simctl[777] <Debug>: Adding device Hints ({UDID}, iOS 27.2, Shutdown) to _devicesByUDID for set {SET}"
BOOT = f"Dec  9 15:24:00 Mac com.apple.dt.xcodebuild[900] <Debug>: Boot requested: Hints ({UDID}, iOS 27.2, Shutdown) Options: {{"
SERVICE_BOOT = f"Dec  9 15:24:00 Mac CoreSimulatorService[10668] <Debug>: Boot requested: Hints ({UDID}, iOS 27.2, Shutdown) Options: {{"
DELETED = f"Dec  9 16:00:00 Mac CoreSimulatorService[10668] <Debug>: Delete device request: {UDID}"
PEER = f"Dec  9 23:15:13 Mac CoreSimulatorService[10668] <Debug>: Received request for device {UDID} from peer {{peer}}: {{action}}"
SHUTDOWN = f"Dec  9 23:15:13 Mac com.apple.CoreSimulator.simctl[501] <Debug>: Shutdown requested: Hints ({UDID}, iOS 27.2, Booted)"
SERVICE_SHUTDOWN = f"Dec  9 23:15:13 Mac CoreSimulatorService[10668] <Debug>: Shutdown requested: Hints ({UDID}, iOS 27.2, Booted)"
APP = dict(pid=400, name="Threading", program="/Applications/Threading.app/Contents/MacOS/Threading")
SIMCTL = dict(pid=501, name="simctl", program="/Library/Developer/PrivateFrameworks/CoreSimulator.framework/Versions/A/Resources/bin/simctl")


def settings_with(**values):
    defaults = {"simctl.lightAround": True, "simctl.light": "empty", "simctl.recorder": True}
    defaults.update({name.replace("_", "."): value for name, value in values.items()})
    return lambda name: defaults[name]


class Following(unittest.TestCase):
    def setUp(self):
        self.written, self.asked, self.lightened = [], [], []
        self.came = dict(chain=[SIMCTL, APP], folder="/", session={}, standInFirst=False)
        self.calls = []
        self.recorder = recorder.Recorder(write=self.written.append, ask=self.ask, calls=lambda: self.calls, light=self.light)
        patch = mock.patch.object(recorder.settings, "value", side_effect=settings_with())
        patch.start()
        self.addCleanup(patch.stop)
        level = mock.patch.object(recorder, "level", return_value="whole")
        level.start()
        self.addCleanup(level.stop)

    def ask(self, pid):
        self.asked.append(pid)
        return self.came

    def light(self, udid, name, came, reason, device_set):
        self.lightened.append((udid, name, reason, device_set))
        return dict(level="empty", seconds=0.15)

    def feed(self, *lines, late=False):
        for text in lines:
            self.recorder.line(text, late)

    def test_a_device_an_app_made_is_written_down_with_the_app_and_made_light(self):
        self.feed(SENT, ASKED, CLIENT_ADDED, ADDED)
        self.assertEqual(self.asked, [501])
        [record] = self.written
        self.assertEqual((record["event"], record["device"], record["name"], record["by"], record["pid"]),
                         ("create", UDID, "Hints", "com.apple.CoreSimulator.simctl", 501))
        self.assertEqual((record["through"], record["why"], record["app"]), (False, "app", "Threading"))
        self.assertEqual(record["chain"], [SIMCTL, APP])
        self.assertEqual(record["light"], dict(level="empty", seconds=0.15))
        self.assertEqual(self.lightened, [(UDID, "Hints", "app", SET)])

    def test_a_device_the_stand_in_made_is_left_to_the_stand_in(self):
        stand_in = dict(pid=480, name="Python", program="/opt/python3", standIn=True)
        self.came = dict(self.came, chain=[SIMCTL, stand_in])
        self.feed(SENT, ASKED, ADDED)
        self.assertTrue(self.written[0]["through"])
        self.assertNotIn("why", self.written[0])
        self.assertEqual(self.lightened, [])

    def test_a_call_the_stand_in_handed_on_is_known_by_its_process(self):
        self.calls = [dict(pid=501, asked=["simctl", "create", "Hints"])]
        self.came = None                             # the process had ended; the journal still has it
        self.feed(SENT, ASKED, ADDED)
        self.assertTrue(self.written[0]["through"])
        self.assertEqual(self.lightened, [])

    def test_a_line_read_late_asks_nobody_and_changes_nothing(self):
        self.feed(SENT, ASKED, ADDED, late=True)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.lightened, [])
        self.assertTrue(self.written[0]["late"])
        self.assertEqual(self.written[0]["why"], "gone")

    def test_without_the_asking_process_line_nobody_is_named(self):
        self.feed(ASKED, ADDED)
        [record] = self.written
        self.assertEqual((record["by"], record["why"], record["through"]), (None, "unknown", False))

    def test_with_light_around_off_the_device_is_only_written_down(self):
        with mock.patch.object(recorder.settings, "value", side_effect=settings_with(simctl_lightAround=False)):
            self.feed(SENT, ASKED, ADDED)
        self.assertNotIn("light", self.written[0])
        self.assertEqual(self.lightened, [])

    def test_a_boot_is_written_down_with_who_asked_and_the_service_line_is_not(self):
        self.feed(SERVICE_BOOT, BOOT)
        [record] = self.written
        self.assertEqual((record["event"], record["by"], record["pid"], record["why"], record["level"]),
                         ("boot", "com.apple.dt.xcodebuild", 900, "xcodebuild", "whole"))

    def test_a_shutdown_only_the_service_names_the_asker_of_is_written_down_when_its_wait_is_over(self):
        # DeviceHub quitting: CoreDevice's service asks for every booted device, and writes no line of its own.
        self.feed(PEER.format(peer="CoreDeviceService[8308]", action="device_shutdown"), SERVICE_SHUTDOWN)
        self.assertEqual(self.written, [])
        self.recorder.settle(time.time() + recorder.PEER_WAIT)
        [record] = self.written
        self.assertEqual((record["event"], record["name"], record["by"], record["pid"], record["why"], record["through"]),
                         ("shutdown", "Hints", "CoreDeviceService", 8308, "coreDevice", False))

    def test_a_shutdown_whose_asker_wrote_its_own_line_is_written_down_once(self):
        for lines in ((PEER.format(peer="simctl[501]", action="device_shutdown"), SHUTDOWN),
                      (SHUTDOWN, PEER.format(peer="simctl[501]", action="device_shutdown"))):
            self.written.clear()
            self.feed(*lines)
            self.recorder.settle(time.time() + recorder.PEER_WAIT)
            self.assertEqual([(record["event"], record["by"]) for record in self.written], [("shutdown", "com.apple.CoreSimulator.simctl")])

    def test_a_delete_keeps_the_name_of_a_device_it_saw(self):
        self.feed(SENT, ASKED, ADDED, DELETED)
        self.assertEqual((self.written[-1]["event"], self.written[-1]["name"]), ("delete", "Hints"))

    def test_overlapping_names_keep_both_devices_without_guessing_their_makers(self):
        self.came = dict(self.came, ATTRAPP_LIGHT="off")
        self.feed(SENT)
        self.came = dict(self.came, ATTRAPP_LIGHT="empty")
        other = "5772E6AC-E679-4034-9C10-9D344BF3E76E"
        self.feed(SENT.replace("[501]", "[502]"), ASKED, ASKED, ADDED.replace(UDID, other), ADDED)
        self.assertEqual([entry["device"] for entry in self.written], [other, UDID])
        self.assertTrue(all(entry["ambiguous"] and entry["pid"] is None for entry in self.written))
        self.assertEqual(self.lightened, [])
        self.assertTrue(all("overlapping" in entry["light"]["left"] for entry in self.written))

    def test_identical_names_in_other_sets_have_their_own_makers(self):
        self.feed(SENT, SENT.replace("[501]", "[502]").replace(SET, "/other/set"), ASKED, ASKED,
                  ADDED.replace(SET, "/other/set"), ADDED)
        self.assertEqual([entry["pid"] for entry in self.written], [502, 501])

    def test_an_earlier_stand_in_create_with_the_same_name_is_not_this_request(self):
        self.calls = [dict(pid=123, asked=["simctl", "create", "Hints"])]
        self.feed(SENT, ASKED, ADDED)
        self.assertFalse(self.written[0]["through"])

    def test_overlapping_service_requests_without_makers_are_not_made_light(self):
        self.feed(ASKED, ASKED, ADDED, ADDED.replace(UDID, UDID[:-1] + "E"))
        self.assertEqual(len(self.written), 2)
        self.assertTrue(all(entry["ambiguous"] for entry in self.written))
        self.assertEqual(self.lightened, [])

    def restarted(self):
        """A recorder started again from what this one kept with its place in the state file."""
        kept = json.loads(json.dumps(self.recorder.pending()))
        self.recorder = recorder.Recorder(write=self.written.append, ask=self.ask, calls=lambda: self.calls, light=self.light)
        self.assertTrue(self.recorder.resume(kept))

    def test_a_create_begun_before_a_restart_keeps_its_maker_and_its_maker_s_choice(self):
        # The place was kept without the requests it waited on (review of 10 December): a restart between the lines lost the
        # create, or made the device light at simctl.light's level over its maker's ATTRAPP_LIGHT=off.
        import light_device
        self.came = dict(self.came, ATTRAPP_LIGHT="off")
        for before, after in (((SENT,), (ASKED, ADDED)), ((SENT, ASKED), (ADDED,))):
            self.written.clear()
            self.feed(*before)
            self.restarted()
            self.recorder.light = recorder.lighten
            with mock.patch.object(light_device, "SIMULATORS", pathlib.Path(SET)), mock.patch.object(light_device, "apply") as apply:
                self.feed(*after)
            [record] = self.written
            self.assertEqual((record["device"], record["by"], record["pid"], record["ATTRAPP_LIGHT"], record["why"]),
                             (UDID, "com.apple.CoreSimulator.simctl", 501, "off", "app"))
            self.assertEqual(record["light"], dict(left="its maker had ATTRAPP_LIGHT=off"))
            apply.assert_not_called()
        self.assertEqual(self.asked, [501, 501])                  # the maker was asked once for each, before the restart

    def test_a_shutdown_and_a_name_seen_before_a_restart_are_written_down_after_it(self):
        self.feed(SENT, ASKED, ADDED, PEER.format(peer="CoreDeviceService[8308]", action="device_shutdown"))
        self.written.clear()
        self.restarted()
        self.feed(SERVICE_SHUTDOWN)
        self.recorder.settle(time.time() + recorder.PEER_WAIT)
        self.feed(DELETED)
        self.assertEqual([(record["event"], record["name"], record.get("by")) for record in self.written],
                         [("shutdown", "Hints", "CoreDeviceService"), ("delete", "Hints", None)])

    def test_what_a_recorder_before_10_december_kept_or_a_broken_file_starts_with_nothing(self):
        for kept in (None, {}, dict(sent="no", requested=[], peers=[], own=[], names={}), dict(sent=[dict(at=1)], requested=[], peers=[], own=[], names={})):
            fresh = recorder.Recorder(write=self.written.append)
            self.assertFalse(fresh.resume(kept))
            self.assertEqual((fresh.sent, fresh.requested, fresh.peers, fresh.own, fresh.names), ([], [], [], [], {}))


class Privacy(unittest.TestCase):
    def test_arguments_and_unrecognized_environment_values_are_not_retained(self):
        secret = "synthetic-private-value"
        chain = [dict(SIMCTL), dict(pid=400, name="bash", program="/bin/bash"),
                 dict(pid=300, name="Python", program="/opt/python3")]
        arguments = {501: (["simctl", "create", "Hints"], {"PATH": "/usr/bin:/bin", "ATTRAPP_LIGHT": "off", "ATTRAPP_SIMCTL": secret}),
                     400: (["bash", "-c", "export KEY=" + secret], {}),
                     300: (["python3", str(recorder.ROOT / "bin/attrapp"), "xcrun"], {})}
        with mock.patch.object(journal, "callers", return_value=chain), mock.patch.object(recorder, "folder", return_value="/"), \
                mock.patch.object(recorder, "arguments", side_effect=lambda pid: arguments[pid]):
            found = recorder.asked(501)
        self.assertNotIn(secret, json.dumps(found))
        self.assertTrue(all("argv" not in entry for entry in found["chain"]))
        self.assertEqual(found["ATTRAPP_LIGHT"], "off")
        self.assertTrue(recorder.through(found, 501, calls=[]))
        self.assertEqual(recorder.why(found, "simctl"), ("lab", None))

    def test_legacy_arguments_are_not_exported_by_record_readers(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(journal, "PLACES", [pathlib.Path(folder)]):
            record = dict(time=journal.now(), chain=[dict(APP, argv=["bash", "-c", "synthetic-private-value"])])
            (pathlib.Path(folder) / recorder.NAME).write_text(json.dumps(record) + "\n")
            self.assertNotIn("synthetic-private-value", json.dumps(recorder.records()))


class Why(unittest.TestCase):
    def came(self, *chain, **more):
        return dict(dict(chain=[SIMCTL, *chain], folder="/Users/somebody/work", session={}, standInFirst=None), **more)

    def test_reasons(self):
        shell, agent = dict(pid=2, name="bash", program="/bin/bash", argv=["bash"]), dict(pid=3, name="claude", program="/opt/claude", argv=["claude"])
        python = dict(pid=4, name="Python", argv=["python3", "x.py"],
                      program="/opt/Python.framework/Versions/3.14/Resources/Python.app/Contents/MacOS/Python")
        root = pathlib.Path("/Users/somebody/attrapp")
        cases = [
            ((None, "com.apple.dt.xcodebuild"), ("xcodebuild", None)),
            ((None, "com.apple.CoreSimulator.simctl"), ("gone", None)),
            ((self.came(shell, APP), "simctl"), ("app", "Threading")),
            ((self.came(shell, agent, standInFirst=False), "simctl"), ("path", None)),
            ((self.came(shell, agent, standInFirst=True), "simctl"), ("byPath", None)),
            ((self.came(shell, agent, ATTRAPP_SIMCTL="0", standInFirst=True), "simctl"), ("switchedOff", None)),
            ((self.came(shell, agent, folder=str(root / "experiments")), "simctl"), ("lab", None)),
            ((self.came(python, APP), "simctl"), ("unknown", None)),          # the nearest is Python, an app of a framework's
            ((self.came(agent), "simctl"), ("unknown", None)),
        ]
        for (came, program), expected in cases:
            with self.subTest(program=program, came=came and [entry["name"] for entry in came["chain"]]):
                self.assertEqual(recorder.why(came, program, root=root), expected)

    def test_stand_in_first_on_path(self):
        with mock.patch.object(recorder, "STAND_IN", pathlib.Path("/Users/somebody/.local/bin")):
            self.assertTrue(recorder.stand_in_first("/Users/somebody/.local/bin:/usr/bin:/bin"))
            self.assertFalse(recorder.stand_in_first("/usr/bin:/bin:/Users/somebody/.local/bin"))
            self.assertFalse(recorder.stand_in_first("/usr/bin:/bin:/usr/sbin:/sbin"))
            self.assertIsNone(recorder.stand_in_first("/opt/bin"))


class Lighten(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.set = pathlib.Path(self.folder.name) / "Devices"
        (self.set / UDID).mkdir(parents=True)
        self.state = 1
        for name, value in (("SIMULATORS", self.set), ("RECORD", 0.2)):
            patch = mock.patch.object(recorder, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        import light_device
        self.applied = []
        for patch in (mock.patch.object(light_device, "SIMULATORS", self.set),
                      mock.patch.object(light_device, "state", return_value=None),
                      mock.patch.object(light_device, "simulator", side_effect=lambda udid: dict(state=self.state)),
                      mock.patch.object(light_device, "apply", side_effect=self.apply),
                      mock.patch.object(recorder.settings, "value", side_effect=settings_with())):
            patch.start()
            self.addCleanup(patch.stop)

    def apply(self, udid, level, unless_light=False):
        self.applied.append((udid, level))
        return dict(level=level)

    def test_a_device_made_around_is_made_light_at_simctl_light_s_level(self):
        made = recorder.lighten(UDID, "Hints", None, "app", str(self.set))
        self.assertEqual(made["level"], "empty")
        self.assertEqual(self.applied, [(UDID, "empty")])

    def test_its_maker_s_attrapp_light_wins(self):
        recorder.lighten(UDID, "Hints", dict(ATTRAPP_LIGHT="slim"), "path", str(self.set))
        self.assertEqual(self.applied, [(UDID, "slim")])
        made = recorder.lighten(UDID, "Hints", dict(ATTRAPP_LIGHT="off"), "path", str(self.set))
        self.assertEqual(made, dict(left="its maker had ATTRAPP_LIGHT=off"))

    def test_what_is_left_as_it_was_made(self):
        cases = [(("Hints", None, "app", "/elsewhere/XCTestDevices"), "it is in another device set"),
                 (("SIMULACRUM NETWORK", None, "byPath", str(self.set)), "it is the lab's own, whose tools say what it is"),
                 (("Hints", None, "lab", str(self.set)), "it is the lab's own, whose tools say what it is")]
        for arguments, left in cases:
            with self.subTest(arguments):
                self.assertEqual(recorder.lighten(UDID, *arguments), dict(left=left))
        with mock.patch.object(recorder.settings, "value", side_effect=settings_with(simctl_light="off")):
            self.assertEqual(recorder.lighten(UDID, "Hints", None, "app", str(self.set)), dict(left="simctl.light is off"))
        self.assertEqual(self.applied, [])

    def test_a_device_that_is_no_longer_shut_down_is_left_whole(self):
        self.state = 2
        self.assertEqual(recorder.lighten(UDID, "Hints", None, "app", str(self.set)), dict(left="it was booting before it could be made light"))
        self.assertEqual(self.applied, [])

    def test_a_boot_that_began_while_it_was_made_light_is_said(self):
        def apply(udid, level, unless_light=False):
            self.state = 2
            return dict(level=level)
        import light_device
        with mock.patch.object(light_device, "apply", side_effect=apply):
            made = recorder.lighten(UDID, "Hints", None, "app", str(self.set))
        self.assertEqual(made["raced"], "a boot began while it was made light")

    def test_one_the_stand_in_made_light_meanwhile_is_left_as_it_is(self):
        import light_device
        with mock.patch.object(light_device, "apply", return_value=None) as apply:
            made = recorder.lighten(UDID, "Hints", None, "gone", str(self.set))
        self.assertEqual(made, dict(left="it was light already"))
        self.assertEqual(apply.call_args.kwargs, dict(unless_light=True))

    def test_a_failure_leaves_it_whole_and_says_why(self):
        import light_device
        with mock.patch.object(light_device, "apply", side_effect=ValueError("Hints runs iOS-26-1; only iOS 27.2 has been booted light")):
            made = recorder.lighten(UDID, "Hints", None, "app", str(self.set))
        self.assertEqual(made, dict(left="Hints runs iOS-26-1; only iOS 27.2 has been booted light"))


class Tailing(unittest.TestCase):
    def test_lines_are_whole_and_the_rest_of_a_turned_over_log_is_read_first(self):
        with tempfile.TemporaryDirectory() as folder:
            log = pathlib.Path(folder) / "CoreSimulator.log"
            log.write_bytes(b"before\n")
            tail = recorder.Tail(log)                # from the end: what was there is not read
            self.addCleanup(tail.close)
            with log.open("ab") as file:
                file.write(b"one\ntw")
            self.assertEqual(tail.lines(), [b"one"])
            with log.open("ab") as file:
                file.write(b"o\nthree\n")
            log.rename(log.with_name("CoreSimulator.prev.log"))
            log.write_bytes(b"four\n")
            self.assertEqual(tail.lines(), [b"two", b"three", b"four"])
            inode, offset = tail.position()
            self.assertEqual((inode, offset), (os.stat(log).st_ino, 5))
            with log.open("ab") as file:
                file.write(b"five\n")
            again = recorder.Tail(log, inode, offset)  # started again where it was
            self.addCleanup(again.close)
            self.assertEqual(again.lines(), [b"five"])


    def test_the_journals_first_call_is_read_and_half_a_line_is_not(self):
        call = lambda pid: json.dumps(dict(time=journal.now(), pid=pid, asked=["simctl", "list"]))
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(journal, "PLACES", [pathlib.Path(folder)]):
            path = pathlib.Path(folder) / journal.NAME
            path.write_text(call(1) + "\n" + call(2) + "\n")
            self.assertEqual([each["pid"] for each in recorder.recent_calls()], [1, 2])
            path.write_text("x" * (600 * 1024) + call(1) + "\n" + call(2) + "\n")
            self.assertEqual([each["pid"] for each in recorder.recent_calls()], [2])

class Summary(unittest.TestCase):
    def test_health_says_what_went_around_and_whether_the_recorder_runs(self):
        records = [dict(time="2026-12-09T15:23:42.000+01:00", event="create", name="Hints", through=False, why="app", app="Threading",
                        light=dict(level="empty", seconds=0.15)),
                   dict(time="2026-12-09T15:30:00.000+01:00", event="create", name="Other", through=False, why="path",
                        light=dict(left="it was booting before it could be made light")),
                   dict(time="2026-12-09T15:31:00.000+01:00", event="create", name="Mine", through=True),
                   dict(time="2026-12-09T15:32:00.000+01:00", event="boot", name="Other", through=False, why="path", level="whole")]
        with mock.patch.object(recorder, "records", return_value=records), mock.patch.object(recorder, "alive", return_value=False), \
                mock.patch.object(recorder, "state", return_value={}), mock.patch.object(recorder.settings, "value", side_effect=settings_with()):
            made = recorder.summary(24)
        self.assertEqual(made["madeAround"], {"Threading": 1, "path": 1})
        self.assertEqual((made["madeLight"], made["leftWhole"], made["wholeBootsAround"]),
                         (1, {"it was booting before it could be made light": 1}, {"Other: path": 1}))
        data = dict(hours=24.0, calls=[], around=None, choices=journal.choices([]), booted=[], recorded=made, machine={},
                    standIn=dict(installed=True, firstOnPath=True, thisCopy=True, journal=True, days=1, since=None,
                                 status=dict(standIn="/Users/somebody/.local/bin/xcrun", override=False, route="shared", light="empty")))
        seen = [each["seen"] for each in health.findings(data=data)["findings"]]
        self.assertIn("simctl.recorder is on, and the recorder is not running.", seen)
        self.assertTrue(any(each.startswith("2 devices were made around the stand-in: Threading ×1, path ×1. 1 of them were made light") for each in seen), seen)
        self.assertIn("Whole devices were booted around attrapp: Other: path ×1.", seen)


class Job(unittest.TestCase):
    def test_the_launch_agent_is_there_while_the_setting_is_on(self):
        import daily
        with tempfile.TemporaryDirectory() as folder:
            done = []

            def launchctl(*arguments):
                done.append(arguments[0])
                return mock.Mock(returncode=0 if arguments[0] in ("bootstrap", "bootout") or "bootstrap" in done else 1, stdout="", stderr="")
            with mock.patch.object(recorder, "AGENTS", pathlib.Path(folder)), mock.patch.object(daily, "launchctl", side_effect=launchctl), \
                    mock.patch.object(recorder.settings, "value", side_effect=settings_with()), \
                    mock.patch.object(journal, "PLACES", [pathlib.Path(folder) / "journal"]):
                made = recorder.sync()
                self.assertTrue(made["loaded"])
                job = plistlib.loads(recorder.plist_path().read_bytes())
                self.assertEqual(job["ProgramArguments"][-2:], ["recorder", "run"])
                self.assertTrue(job["KeepAlive"])
                with mock.patch.object(recorder.settings, "value", side_effect=settings_with(simctl_recorder=False)):
                    self.assertEqual(recorder.sync()["job"], False)
                self.assertFalse(recorder.plist_path().exists())


class Ending(unittest.TestCase):
    """launchd ends the recorder with SIGTERM: where it was is kept when every line it read was followed, else the last
    beat's place stands, so that a line is read twice rather than lost."""

    def ended(self, raising_on, state={}):
        kept, lines = [], [b"one", b"two"]

        class Tail:
            def __init__(self, *_):
                pass

            def lines(self):
                if raising_on == "read":
                    raise SystemExit(0)
                return lines

            def position(self):
                return (7, 42)

            def wait(self, _):
                raise SystemExit(0)

        line = mock.Mock(side_effect=SystemExit(0)) if raising_on == "line" else mock.Mock()
        with mock.patch.object(recorder, "Tail", Tail), mock.patch.object(recorder, "keep", side_effect=kept.append), \
                (mock.patch.object(recorder, "state", return_value=state) if state is not None else contextlib.nullcontext()), \
                mock.patch.object(recorder, "sources", return_value=[]), \
                mock.patch.object(recorder, "KEYS", [b"o"]), mock.patch.object(recorder.Recorder, "line", line), \
                mock.patch.object(recorder.signal, "signal") as handler, mock.patch.dict("sys.modules", {"shared_device": None}):
            with self.assertRaises(SystemExit):
                recorder.run()
        handler.assert_called_once()
        return kept

    def test_where_it_was_is_kept_when_every_line_read_was_followed(self):
        kept = self.ended("wait")
        self.assertEqual((kept[-1]["inode"], kept[-1]["offset"], kept[-1]["lines"]), (7, 42, 2))
        self.assertEqual(kept[-1]["pending"], recorder.Recorder().pending())      # with what it waits on, here nothing

    def test_it_begins_with_what_the_one_before_it_waited_on(self):
        waited = dict(sent=[], requested=[dict(at=time.time(), stamp="Dec  9 15:23:42", name="Hints", model="m", runtime="r", ambiguous=False)],
                      peers=[], own=[], names={UDID: "Hints"})
        with mock.patch.object(recorder.Recorder, "resume", autospec=True) as resume:
            with mock.patch.object(recorder, "state", return_value=dict(inode=7, offset=42, pending=waited)):
                self.ended("wait", state=None)
        self.assertEqual(resume.call_args.args[1], waited)

    def test_the_last_beats_place_stands_when_it_was_ended_in_the_middle_of_its_lines(self):
        self.assertEqual(self.ended("line"), [])                  # nothing past what the last beat kept

if __name__ == "__main__":
    unittest.main()
