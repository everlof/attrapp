"""An app's network as CFNetwork records it and as rules answer it (experiments/network_device.py, TODO T48): what is
asked of the device, how the log's lines become an HTTP archive, and what the rules file holds after each change.

The device's tools are never run: xctest_device.simctl is replaced by a recorder, and the rules are a temporary folder.
"""
import datetime
import json
import pathlib
import plistlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import network_device


def answered(stdout="", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout, "")


def entry(url, process="Fetch", pid=7, app=None):
    return dict(eventMessage=json.dumps(dict(request=dict(method="GET", url=url), response=dict(status=200, content=dict(text="{}")),
                                             _sourceApplicationBundleIdentifier=app)),
                processImagePath=f"/somewhere/{process}.app/{process}", processID=pid)


class Device(unittest.TestCase):
    def setUp(self):
        self.calls, self.log = [], []
        self.app = tempfile.TemporaryDirectory()
        (pathlib.Path(self.app.name) / "Info.plist").write_bytes(plistlib.dumps(dict(CFBundleExecutable="Fetch")))
        devices = tempfile.TemporaryDirectory()
        self.addCleanup(devices.cleanup)
        self.devices = pathlib.Path(devices.name)
        for patcher in (mock.patch.object(network_device.xctest, "simctl", side_effect=self.simctl),
                        mock.patch.object(network_device.xctest, "SIMULATORS", self.devices)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.app.cleanup)

    def simctl(self, *arguments, limit=300):
        self.calls.append(arguments)
        if arguments[:1] == ("get_app_container",):
            return answered(self.app.name + "\n")
        if arguments[2:4] == ("log", "show"):
            return answered("".join(json.dumps(line) + "\n" for line in self.log) + '{"count": 0, "finished": 1}\n')
        return answered()

    def ahead(self, seconds, app="dev.example.fetch"):
        """An app's clock SECONDS ahead, as `attrapp clock DEVICE --app APP shift` keeps it."""
        state = self.devices / "UDID/data/Library/attrapp/clock.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps(dict(apps={app: dict(offset=float(seconds), anchor=0, rate=1.0, zone=None)})) + "\n")

    def dates(self):
        """The dates written to CFNetwork's preference, in seconds from now."""
        return [round(datetime.datetime.strptime(call[7], "%Y-%m-%d %H:%M:%S %z").timestamp() - time.time()) for call in self.calls
                if call[2:6] == ("defaults", "write", "com.apple.CFNetwork", "har-capture-global")]

    def test_on_dates_the_recording_to_reach_an_apps_clock_that_is_ahead_and_off_forgets_when_it_ends(self):
        recording = self.devices / "UDID/data/Library/attrapp/network/recording.json"
        self.assertNotIn("dated", network_device.record("UDID", True, minutes=60))
        self.assertAlmostEqual(self.dates()[0], 3600, delta=5)
        self.assertAlmostEqual(json.loads(recording.read_text())["until"] - time.time(), 3600, delta=5)
        # CFNetwork in an app a day ahead compares the date with its own clock (clockhar-probe-1).
        self.ahead(86400)
        self.calls.clear()
        self.assertIn("dated", network_device.record("UDID", True, minutes=60))
        self.assertAlmostEqual(self.dates()[0], 86400 + 3600, delta=5)
        self.assertAlmostEqual(json.loads(recording.read_text())["until"] - time.time(), 3600, delta=5)
        network_device.record("UDID", False)
        self.assertFalse(recording.exists())

    def test_a_recording_is_dated_again_for_the_clocks_as_they_are_until_it_ends(self):
        self.assertIsNone(network_device.redate("UDID"))
        self.assertEqual(self.calls, [])
        network_device.record("UDID", True, minutes=60)
        self.ahead(86400)
        self.calls.clear()
        self.assertIsNotNone(network_device.redate("UDID"))
        self.assertAlmostEqual(self.dates()[0], 86400 + 3600, delta=5)
        self.assertEqual(self.calls[-1][2:], ("notifyutil", "-p", "com.apple.CFNetwork.har-capture-update"))
        # One that has ended by the Mac's clock is left alone, and so is one turned off.
        (self.devices / "UDID/data/Library/attrapp/network/recording.json").write_text(json.dumps(dict(until=time.time() - 1)) + "\n")
        self.calls.clear()
        self.assertIsNone(network_device.redate("UDID"))
        network_device.record("UDID", True, minutes=60)
        network_device.record("UDID", False)
        self.calls.clear()
        self.assertIsNone(network_device.redate("UDID"))
        self.assertEqual(self.calls, [])

    def test_on_sets_the_preference_turns_the_category_on_and_tells_cfnetwork(self):
        network_device.record("UDID", True)
        asked = [call[2:] for call in self.calls]
        self.assertEqual(asked[0][:4], ("defaults", "write", "com.apple.CFNetwork", "har-capture-global"))
        self.assertEqual(asked[0][4], "-date")
        self.assertEqual(asked[1][3:], ("har-body-size-limit", "-int", str(1 << 20)))
        self.calls.clear()
        self.assertEqual(network_device.record("UDID", True, limit=4 * (1 << 20))["bodiesUpTo"], 4 << 20)
        self.assertEqual(self.calls[1][5:], ("har-body-size-limit", "-int", str(4 << 20)))
        self.assertEqual(asked[2], ("log", "config", "--subsystem", "com.apple.CFNetwork", "--category", "HAR", "--mode", "level:default,persist:default"))
        self.assertEqual(asked[3], ("notifyutil", "-p", "com.apple.CFNetwork.har-capture-update"))

    def test_off_takes_both_back(self):
        network_device.record("UDID", False)
        asked = [call[2:] for call in self.calls]
        self.assertEqual(asked[0], ("defaults", "delete", "com.apple.CFNetwork", "har-capture-global"))
        self.assertEqual(asked[1][-1], "--reset")

    def test_a_long_entry_is_put_together_from_its_pieces(self):
        whole = entry("http://127.0.0.1/a")
        text = whole["eventMessage"]
        self.log = [dict(whole, eventMessage="<incomplete> " + text[:20]), dict(whole, eventMessage=text[20:]), entry("http://127.0.0.1/b")]
        har, lines = network_device.archive("UDID")
        self.assertEqual([each["request"]["url"] for each in har["log"]["entries"]], ["http://127.0.0.1/a", "http://127.0.0.1/b"])
        self.assertEqual(har["log"]["version"], "1.2")
        self.assertEqual(har["log"]["entries"][0]["_process"], dict(name="Fetch", pid=7))

    def test_an_app_is_its_own_process_and_what_others_loaded_for_it(self):
        self.log = [entry("http://127.0.0.1/own"), entry("http://127.0.0.1/other", process="Other"),
                    entry("http://127.0.0.1/background", process="nsurlsessiond", app="dev.example.fetch")]
        har, _ = network_device.archive("UDID", app="dev.example.fetch")
        self.assertEqual([each["request"]["url"] for each in har["log"]["entries"]], ["http://127.0.0.1/own", "http://127.0.0.1/background"])

    def test_the_librarys_entry_takes_the_place_of_cfnetworks_for_a_task_it_answered(self):
        now = datetime.datetime.now().astimezone()
        at = lambda seconds: (now - datetime.timedelta(seconds=seconds)).isoformat(timespec="milliseconds")
        cached = entry("http://127.0.0.1/a")
        cached["eventMessage"] = json.dumps(dict(json.loads(cached["eventMessage"]), _taskUUID="OUTER", startedDateTime=at(20), _fetchType="Local Cache"))
        real = entry("http://127.0.0.1/slow")
        real["eventMessage"] = json.dumps(dict(json.loads(real["eventMessage"]), _taskUUID="INNER", startedDateTime=at(9), serverIPAddress="127.0.0.1"))
        waiting = entry("http://127.0.0.1/slow")
        waiting["eventMessage"] = json.dumps(dict(json.loads(waiting["eventMessage"]), _taskUUID="WAITING", startedDateTime=at(10)))
        self.log = [cached, real, waiting]
        with tempfile.TemporaryDirectory() as home, mock.patch.object(network_device, "folder", return_value=pathlib.Path(home)):
            own = [dict(startedDateTime=at(20), time=1, request=dict(method="GET", url="http://127.0.0.1/a"), response=dict(status=503),
                        _fetchType="attrapp", _attrapp=dict(id=1, kind="answer"), _taskUUID="OUTER", _bundle="dev.example.fetch"),
                   dict(startedDateTime=at(10), time=2500, request=dict(method="GET", url="http://127.0.0.1/slow"), response=dict(status=200),
                        _fetchType="attrapp", _attrapp=dict(id=2, kind="slow", real="INNER"), _taskUUID="WAITING", _bundle="dev.example.fetch"),
                   dict(startedDateTime=at(4000), time=1, request=dict(method="GET", url="http://127.0.0.1/old"), _fetchType="attrapp",
                        _attrapp=dict(id=3, kind="fail"), _bundle="dev.example.fetch")]
            (pathlib.Path(home) / "answered.ndjson").write_text("".join(json.dumps(each) + "\n" for each in own))
            har, _ = network_device.archive("UDID", last="10m")
        entries = har["log"]["entries"]
        self.assertEqual([(each["request"]["url"][-4:], each["_served"], (each.get("response") or {}).get("status")) for each in entries],
                         [(".1/a", "rule", 503), ("slow", "server", 200)])
        self.assertEqual(entries[1]["_attrapp"], dict(id=2, kind="slow", real="INNER", time=2500))

    def test_a_web_sockets_messages_go_into_the_entry_of_its_upgrade(self):
        now = time.time()
        at = lambda seconds: datetime.datetime.fromtimestamp(now - seconds).astimezone().isoformat(timespec="milliseconds")

        def upgrade(url, task, seconds):
            event = entry(url, process="Web")
            event["eventMessage"] = json.dumps(dict(json.loads(event["eventMessage"]), response=dict(status=101), _taskUUID=task, startedDateTime=at(seconds)))
            return event

        def line(seconds, kind, data, **more):
            return dict(time=now - seconds, type=kind, opcode=1, data=data, pid=7, process="Web", _bundle="dev.example.fetch", **more)

        # A task of CFNetwork's loader is named as the archive names it. One of Network.framework's says what it is of
        # itself, and CFNetwork records no upgrade of it, so its messages get an entry of their own, as do those of a
        # socket whose upgrade is not in the archive.
        self.log = [upgrade("ws://127.0.0.1/echo", "NAMED", 30), upgrade("ws://127.0.0.1/nw", "OTHER", 20)]
        written = [line(29, "receive", "hi", task="NAMED", url="ws://127.0.0.1/echo"), line(29.5, "send", "hi", task="NAMED", url="ws://127.0.0.1/echo"),
                   line(19, "send", "first", object="Task <S>.<1>", url="ws://127.0.0.1/nw"), line(18, "receive", "first", object="Task <S>.<1>", url="ws://127.0.0.1/nw"),
                   line(5, "send", "alone", task="GONE", url="ws://127.0.0.1/old"), line(4000, "send", "too old", task="OLD", url="ws://127.0.0.1/old")]
        with tempfile.TemporaryDirectory() as home, mock.patch.object(network_device, "folder", return_value=pathlib.Path(home)):
            (pathlib.Path(home) / "sockets.ndjson").write_text("".join(json.dumps(each) + "\n" for each in written) + "not a line\n")
            har, _ = network_device.archive("UDID", last="10m")
        entries = har["log"]["entries"]
        self.assertEqual([(each.get("_taskUUID"), each["request"]["url"], [message["data"] for message in each.get("_webSocketMessages", [])]) for each in entries],
                         [("NAMED", "ws://127.0.0.1/echo", ["hi", "hi"]), ("OTHER", "ws://127.0.0.1/nw", []), (None, "ws://127.0.0.1/nw", ["first", "first"]),
                          ("GONE", "ws://127.0.0.1/old", ["alone"])])
        self.assertEqual([message["type"] for message in entries[0]["_webSocketMessages"]], ["send", "receive"])     # in the order sent
        self.assertEqual(set(entries[0]["_webSocketMessages"][0]), {"time", "type", "opcode", "data"})
        own, alone = entries[2], entries[3]
        self.assertEqual((own["_attrapp"]["kind"], own["_served"], own["_process"]), ("messages", "server", dict(name="Web", pid=7)))
        self.assertIn("Network.framework", own["_attrapp"]["why"])
        self.assertEqual((alone["_attrapp"]["kind"], alone["_served"]), ("messages", "nobody"))     # nothing came back on it
        self.assertEqual(network_device.summary(har)[0]["messages"], 2)

    def test_the_tasks_cfnetwork_began_are_read_and_those_the_archive_has_no_entry_for_named(self):
        def said(task, words, at, category="Default", process="Fetch", pid=7):
            return dict(eventMessage=f"Task <{task}>.<1> {words}", category=category, processImagePath=f"/somewhere/{process}.app/{process}",
                        processID=pid, timestamp=f"2026-12-09 22:57:{at}+0100")
        kept, failed, running = "FDA8398F-328A-4D76-9CD4-4C214D1A1B96", "0a2b3c4d-1111-2222-3333-444455556666", "99999999-AAAA-BBBB-CCCC-DDDDEEEEFFFF"
        resuming = "resuming, timeouts(60.0, 604800.0) qos(0x19) voucher(<OS_voucher: 0x1>) activity(A)"
        self.log = [said(kept, resuming, "29.900000"),
                    said(kept, "summary for task success {transaction_duration_ms=12, response_status=200, connection=1}", "30.000000", "Summary"),
                    said(failed, resuming, "31.000000"),
                    said(failed, "summary for task failure {transaction_duration_ms=3, response_status=-1}", "31.100000", "Summary"),
                    said(running, resuming, "32.000000"),
                    said("12345678-AAAA-BBBB-CCCC-DDDDEEEEFFFF", resuming, "33.000000", process="Other", pid=8),
                    said("87654321-AAAA-BBBB-CCCC-DDDDEEEEFFFF", resuming, "01.000000"),         # before the flight
                    dict(eventMessage="Task <not one>.<1> resuming", processImagePath="/somewhere/Fetch.app/Fetch")]
        since = datetime.datetime.fromisoformat("2026-12-09T22:57:10+01:00").timestamp()
        begun = network_device.tasks("UDID", app="dev.example.fetch", since=since)
        self.assertEqual([(each["task"], each.get("ended"), each.get("status")) for each in begun],
                         [(kept, "success", 200), (failed.upper(), "failure", -1), (running, None, None)])
        self.assertEqual(begun[0]["process"], dict(name="Fetch", pid=7))
        unkept = network_device.not_archived(dict(log=dict(entries=[dict(_taskUUID=kept), dict(request={})])), begun)
        self.assertEqual([each["task"] for each in unkept], [failed.upper(), running])
        self.assertEqual(datetime.datetime.fromisoformat(unkept[1]["began"]).timestamp(), since + 22)

    def test_who_answered(self):
        self.assertEqual(network_device.served(dict(_fetchType="attrapp")), "rule")
        self.assertEqual(network_device.served(dict(_fetchType="Network Load", serverIPAddress="17.0.0.1")), "server")
        self.assertEqual(network_device.served(dict(_fetchType="Local Cache", serverIPAddress="")), "cache")
        # A load that reached no server; CFNetwork still shows the cache's copy of an answer in it.
        self.assertEqual(network_device.served(dict(_fetchType="Network Load", serverIPAddress="", response=dict(status=200))), "nobody")
        # A web socket whose upgrade is not in the archive: a server was there if anything came from it.
        self.assertEqual(network_device.served(dict(_attrapp=dict(kind="messages"), _webSocketMessages=[dict(type="send"), dict(type="receive")])), "server")


class Kind(unittest.TestCase):
    def test_words_become_the_bits_the_library_reads_and_come_back(self):
        for words, value in ((["none"], 0), (["mac"], 1), (["wifi"], 257), (["cellular"], 513), (["wired"], 769), (["wifi", "expensive"], 261),
                             (["cellular", "constrained"], 521), (["offline"], 3), (["offline", "loopback"], 19)):
            self.assertEqual(network_device.kind_value(words), value, words)
            self.assertEqual(network_device.kind_words(value), words, value)
        self.assertEqual(network_device.kind_value(["loopback"]), 19)
        self.assertEqual(network_device.kind_value(["cellular", "wifi"]), 257)
        with self.assertRaises(ValueError):
            network_device.kind_value(["5g"])

    def test_a_kind_is_set_so_that_it_lasts_and_the_frameworks_are_told_to_ask_again(self):
        calls = []
        with mock.patch.object(network_device.state_device, "hold", side_effect=lambda *given: calls.append(given) or dict(keptBy="a holder")), \
                mock.patch.object(network_device.state_device, "read", return_value=513), \
                mock.patch.object(network_device.xctest, "simctl", side_effect=lambda *given, limit=300: calls.append(given) or answered()):
            said = network_device.kind("UDID", ["cellular"], app="dev.example.shop")
            self.assertEqual(said, dict(name="dev.scratch.attrapp.network.kind.dev.example.shop", kind=["cellular"], value=513, keptBy="a holder"))
            self.assertEqual(calls, [("UDID", "dev.scratch.attrapp.network.kind.dev.example.shop", 513),
                                     ("spawn", "UDID", "notifyutil", "-p", "com.apple.system.SystemConfiguration.nwi")])
            # With no words it only says what the device holds.
            self.assertEqual(network_device.kind("UDID"), dict(name="dev.scratch.attrapp.network.kind", kind=["cellular"]))
            self.assertEqual(len(calls), 2)


class Library(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.devices = pathlib.Path(folder.name)
        patcher = mock.patch.object(network_device.xctest, "SIMULATORS", self.devices)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.builds = [self.devices / "one" / network_device.LIBRARY, self.devices / "two" / network_device.LIBRARY]
        for build in self.builds:
            build.parent.mkdir()
            build.write_bytes(b"")

    def test_a_device_whose_home_screen_reads_the_folder_gets_a_link_to_the_build(self):
        folder = self.devices / "UDID/data/Library/attrapp/insert"
        folder.mkdir(parents=True)
        for build in (self.builds[0], self.builds[0], self.builds[1]):
            with mock.patch.object(network_device, "newest", return_value=build):
                said = network_device.in_apps("UDID")
            self.assertEqual(said, dict(path=str(build), inApps="those opened from now on in this device"))
            self.assertEqual([each.name for each in folder.iterdir()], [network_device.LIBRARY])
            self.assertEqual((folder / network_device.LIBRARY).resolve(), build.resolve())

    def test_a_device_without_the_folder_is_told_how_to_open_its_app(self):
        with mock.patch.object(network_device, "newest", return_value=self.builds[0]):
            said = network_device.in_apps("UDID")
        self.assertIn(f"SIMCTL_CHILD_DYLD_INSERT_LIBRARIES={self.builds[0]}", said["inApps"])
        self.assertFalse((self.devices / "UDID").exists())


class Rules(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = pathlib.Path(folder.name) / "network"
        self.given = pathlib.Path(folder.name)

    def held(self):
        return json.loads((self.home / "rules.json").read_text())["rules"]

    def archive(self, entries):
        path = self.given / "shop.har"
        path.write_text(json.dumps(dict(log=dict(version="1.2", entries=entries))))
        return path

    def test_an_answer_has_a_number_a_type_and_goes_first(self):
        network_device.answer(self.home, "https://api.example.com/items", body='{"items": []}')
        second = network_device.answer(self.home, "*/login", method="post", status=401, body="no", headers=["X-Why: testing"], after=1.5)
        self.assertEqual([each["id"] for each in self.held()], [2, 1])
        self.assertEqual(self.held()[1], dict(id=1, kind="answer", url="https://api.example.com/items", status=200,
                                              headers={"Content-Type": "application/json"}, body='{"items": []}'))
        self.assertEqual(second, dict(id=2, kind="answer", url="*/login", method="POST", status=401,
                                      headers={"X-Why": "testing", "Content-Type": "text/plain; charset=utf-8"}, body="no", after=1.5))

    def test_a_rule_for_the_same_requests_takes_the_place_of_the_old_one(self):
        network_device.answer(self.home, "*/items", body="one")
        network_device.answer(self.home, "*/other", body="other")
        network_device.bad(self.home, "offline", "*/items")
        self.assertEqual([(each["id"], each["kind"], each["url"]) for each in self.held()], [(3, "fail", "*/items"), (2, "answer", "*/other")])
        # For one app it is another rule.
        network_device.answer(self.home, "*/items", body="two", app="dev.example.shop")
        self.assertEqual([each["id"] for each in self.held()], [4, 3, 2])

    def test_a_bad_network(self):
        self.assertEqual(network_device.bad(self.home, "offline"), dict(id=1, kind="fail", error="offline", url="*"))
        self.assertEqual(network_device.bad(self.home, "timeout", "*/basket", after=2), dict(id=2, kind="fail", error="timeout", url="*/basket", after=2))
        self.assertEqual(network_device.bad(self.home, "slow", "*/slow"), dict(id=3, kind="slow", url="*/slow", after=2.0))
        self.assertEqual(network_device.bad(self.home, "slow", "*/paced", rate=2000), dict(id=4, kind="slow", url="*/paced", rate=2000))
        for refused in (lambda: network_device.bad(self.home, "flaky"), lambda: network_device.bad(self.home, "offline", rate=10)):
            with self.assertRaises(ValueError):
                refused()

    def test_an_answer_is_refused_when_it_cannot_be_one(self):
        for refused in (dict(headers=["no colon"]), dict(status=42), dict(body="a", body_file=str(self.given / "x")), dict(body_file=str(self.given / "missing"))):
            with self.assertRaises(ValueError):
                network_device.answer(self.home, "*", **refused)
        self.assertEqual(network_device.rules(self.home), ([], 1))

    def test_a_body_from_a_file_is_copied_into_the_device(self):
        picture = self.given / "pixel.png"
        picture.write_bytes(b"\x89PNG")
        rule = network_device.answer(self.home, "*/pixel.png", body_file=str(picture))
        picture.unlink()
        self.assertEqual(pathlib.Path(rule["bodyFile"]).read_bytes(), b"\x89PNG")
        self.assertEqual(pathlib.Path(rule["bodyFile"]).parent, self.home)
        self.assertEqual(rule["headers"], {"Content-Type": "image/png"})

    def test_an_archive_is_copied_goes_after_the_answers_and_takes_the_place_of_the_last(self):
        answered = dict(request=dict(method="get", url="https://api.example.com/items"), response=dict(status=200, content=dict(text="[]")))
        failed = dict(request=dict(method="GET", url="https://api.example.com/gone"), response=dict(status=0))
        first = network_device.play(self.home, self.archive([answered, answered, failed]))
        self.assertEqual((first["answers"], first["requests"], first["kind"], first["url"]), (2, 1, "play", "*"))
        network_device.answer(self.home, "*/items", body="by hand")
        second = network_device.play(self.home, self.archive([answered]), only=True)
        self.assertEqual([(each["id"], each["kind"]) for each in self.held()], [(2, "answer"), (3, "play")])
        self.assertEqual(self.held()[1]["others"], "offline")
        self.assertFalse(pathlib.Path(first["archive"]).exists())
        self.assertTrue(pathlib.Path(second["archive"]).exists())
        # A body that was cut when it was recorded is not played, and the command says which.
        cut = dict(request=dict(method="GET", url="https://api.example.com/large"),
                   response=dict(status=200, content=dict(size=10, text="AAAAAAAA", encoding="base64")))
        text = dict(request=dict(method="GET", url="https://api.example.com/å"), response=dict(status=200, content=dict(size=2, text="å")))
        third = network_device.play(self.home, self.archive([answered, cut, text]))
        self.assertEqual((third["answers"], third["notPlayed"]["requests"]), (2, ["GET https://api.example.com/large"]))
        for refused in (self.archive([failed]), self.archive([cut]), self.given / "missing.har"):
            with self.assertRaises(ValueError):
                network_device.play(self.home, refused)
        (self.given / "not.har").write_text("not json")
        with self.assertRaises(ValueError):
            network_device.play(self.home, self.given / "not.har")

    def test_a_continued_archive_counts_its_answers_in_the_device_and_goes_with_its_rule(self):
        answered = dict(request=dict(method="GET", url="https://api.example.com/items"), response=dict(status=200, content=dict(text="[]")))
        each_process = network_device.play(self.home, self.archive([answered]))
        self.assertNotIn("turns", each_process)
        continued = network_device.play(self.home, self.archive([answered]), only=True, continued=True)
        # The count is there before the rule is, so that no request is counted in its process alone.
        self.assertEqual((continued["turns"], pathlib.Path(continued["turns"]).read_text()), (str(self.home / "turns-2.json"), "{}\n"))
        self.assertEqual(self.held()[0]["turns"], continued["turns"])
        network_device.clear(self.home)
        self.assertFalse(pathlib.Path(continued["turns"]).exists())

    def test_a_recorded_web_socket_is_played_from_its_messages_and_its_upgrade_is_no_answer(self):
        answered = dict(request=dict(method="GET", url="https://api.example.com/items"), response=dict(status=200, content=dict(text="[]")))
        said = [dict(type="send", opcode=1, data="hi", time=1.0), dict(type="receive", opcode=1, data="hello", time=1.1)]
        socket = dict(request=dict(method="GET", url="wss://api.example.com/live"), response=dict(status=101), _webSocketMessages=said)
        upgrade = dict(request=dict(method="GET", url="wss://api.example.com/quiet"), response=dict(status=101))
        both = network_device.play(self.home, self.archive([answered, socket, upgrade]))
        self.assertEqual((both["answers"], both["requests"], both["webSockets"]), (1, 1, 1))
        alone = network_device.play(self.home, self.archive([socket]), only=True)
        self.assertEqual((alone["answers"], alone["webSockets"], alone["others"]), (0, 1, "offline"))
        with self.assertRaises(ValueError):
            network_device.play(self.home, self.archive([upgrade]))

    def test_an_app_whose_clock_is_moved_is_told_apart_by_the_macs_time(self):
        # An app whose clock was set back an hour (TODO T51) stamps what it writes down with that; the Mac's time
        # beside it says when it was.
        now = time.time()
        back = datetime.datetime.fromtimestamp(now - 3600).astimezone().isoformat()
        entry = dict(startedDateTime=back, _macTime=now - 5, request=dict(method="GET", url="http://h/a"), _bundle="b")
        self.home.mkdir(parents=True)
        (self.home / "answered.ndjson").write_text(json.dumps(entry) + "\n" + json.dumps(dict(entry, _macTime=now - 3600)) + "\n")
        self.assertEqual([round(network_device.started(each)) for each in network_device.answered(self.home, "1m")], [round(now - 5)])
        self.assertEqual(round(network_device.started(dict(entry, _macTime=None))), round(now - 3600))
        line = dict(task="T", time=now - 3600, macTime=now - 4, type="send", opcode=1, data="hi", url="ws://h/s", pid=1, process="p", _bundle="b")
        (self.home / "sockets.ndjson").write_text(json.dumps(line) + "\n")
        found = network_device.messages(self.home, "1m")
        self.assertEqual((list(found), found["T"]["macTime"]), (["T"], now - 4))
        self.assertEqual(found["T"]["messages"], [dict(time=now - 3600, type="send", opcode=1, data="hi")])

    def test_clear_takes_rules_away_with_their_copies(self):
        network_device.answer(self.home, "*/a", body="a")
        played = network_device.play(self.home, self.archive([dict(request=dict(method="GET", url="http://h/a"), response=dict(status=200))]))
        network_device.bad(self.home, "offline")
        with self.assertRaises(ValueError):
            network_device.clear(self.home, [9])
        self.assertEqual([each["id"] for each in network_device.clear(self.home, [1])], [1])
        self.assertEqual([each["id"] for each in self.held()], [3, 2])
        self.assertEqual([each["id"] for each in network_device.clear(self.home)], [3, 2])
        self.assertEqual(self.held(), [])
        self.assertFalse(pathlib.Path(played["archive"]).exists())
        # The numbers go on, so that what was written down of an old rule is not taken for a new one.
        self.assertEqual(network_device.bad(self.home, "lost")["id"], 4)

    def test_the_command(self):
        library = dict(path="/somewhere/attrapp-network.dylib", inApps="those opened from now on in this device")
        with mock.patch.object(network_device, "folder", return_value=self.home), mock.patch.object(network_device, "in_apps", return_value=library), \
                mock.patch.object(network_device, "web_host", return_value=dict(on=True, host=42)) as web_host:
            done = network_device.command("UDID", "bad", ["slow", "*/items"], rate=500.0, app="dev.example.shop")
            self.assertEqual(done["rule"], dict(id=1, kind="slow", url="*/items", rate=500.0, app="dev.example.shop"))
            self.assertEqual(done["library"], library)
            self.assertEqual(done["webViews"], dict(on=True, host=42))
            web_host.assert_called_with("UDID", True, 1.0)
            self.assertEqual(network_device.command("UDID", "pass", ["*/health"])["rules"][0], dict(id=2, kind="pass", url="*/health"))
            with mock.patch.object(network_device, "kind", return_value=dict(kind=["none"])):
                self.assertEqual([each["id"] for each in network_device.command("UDID", "rules")["rules"]], [2, 1])
            self.assertEqual(network_device.command("UDID", "clear", ["1"])["rules"], [dict(id=2, kind="pass", url="*/health")])
            for action, what in (("answer", []), ("bad", []), ("play", ["a", "b"]), ("clear", ["all"]), ("rules", ["x"]), ("on", ["x"])):
                with self.assertRaises(ValueError):
                    network_device.command("UDID", action, what)

    def test_the_web_views_host(self):
        import signal
        import webinspector_device
        started = []

        class Started:
            pid = 4242

        with mock.patch.object(network_device, "folder", return_value=self.home), \
                mock.patch.object(network_device.xctest, "SIMULATORS", self.given / "Devices"), \
                mock.patch.object(webinspector_device, "newest", return_value=pathlib.Path("/somewhere/attrapp-inspectable.dylib")), \
                mock.patch.object(network_device.xctest, "insert", return_value=True), \
                mock.patch.object(network_device.subprocess, "Popen", side_effect=lambda command, **options: started.append(command) or Started()):
            done = network_device.web_host("UDID", True, 2.0)
            self.assertEqual((done["host"], done["inApps"]), (4242, "those opened from now on"))
            self.assertEqual(started[0][2:5], ["host", "UDID", "--megabytes=2.0"])
            # A host that runs is not started again, and `off` ends it.
            (self.home / "web" / "host.json").write_text(json.dumps(dict(pid=4242)))
            with mock.patch.object(network_device.os, "kill") as kill:
                self.assertEqual(network_device.web_host("UDID", True)["host"], 4242)
                self.assertEqual(len(started), 1)
                (self.home / "web" / "hold").write_text("2\n")
                self.assertEqual(network_device.web_host("UDID", False), dict(on=False, ended=4242))
            kill.assert_any_call(4242, signal.SIGINT)
            self.assertFalse((self.home / "web" / "hold").exists())


if __name__ == "__main__":
    unittest.main()
