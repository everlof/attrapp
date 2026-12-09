"""attrapp's Bluetooth in a flight (experiments/flight_bluetooth.py and flight_device.py, TODO T55): what a proxy keeps
of what an app and its Bluetooth host said, how a host of the flight's own answers a replay's app from it, how the two
compare, and how a flight finds the app's host, opens the app with the proxy's address and ends what it started.
Nothing here runs a Mac tool: the proxy and the player are not started, and a socket pair stands in for an app."""
import json
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import flight_bluetooth as bt
import flight_device

STRAP = "7A6B2A2E-3C1F-4C7E-9C55-2F1E5D0B1A01"


def line(at, connection, side, message):
    return json.dumps(dict(at=at, connection=connection, side=side, line=message))


# A proxy's lines for one connection, as `proxy` writes them: Pulse's requests and peripherals.py's answers.
FLIGHT = [
    json.dumps(dict(at=100.0, connection=1, opened="127.0.0.1:5810")),
    line(100.01, 1, "app", dict(op="hello", version=1, app="dev.example", process=11)),
    line(100.02, 1, "host", dict(event="hello", version=1, host="peripherals.py")),
    line(100.03, 1, "app", dict(op="scan", services=["180D"], duplicates=False)),
    line(100.05, 1, "host", dict(event="advertisement", peripheral=STRAP, name="Pulse Strap", rssi=-52)),
    line(100.06, 1, "app", dict(op="stop")),
    line(100.06, 1, "app", dict(op="connect", peripheral=STRAP)),
    line(100.08, 1, "host", dict(event="connected", peripheral=STRAP)),
    line(100.09, 1, "app", dict(op="notify", peripheral=STRAP, handle=2, on=True)),
    line(100.10, 1, "host", dict(event="notifying", peripheral=STRAP, handle=2, on=True)),
    line(100.11, 1, "host", dict(event="value", peripheral=STRAP, handle=2, value="0048", notification=True)),
    line(100.12, 1, "app", dict(op="write", peripheral=STRAP, handle=4, value="01", response=True)),
    line(100.13, 1, "host", dict(event="written", peripheral=STRAP, handle=4)),
    line(100.32, 1, "host", dict(event="value", peripheral=STRAP, handle=2, value="0049", notification=True)),
    json.dumps(dict(at=101.0, connection=1, closed="app")),
]


class Kept(unittest.TestCase):
    """What a proxy's lines say: the connections, and each request with what came after it."""

    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def test_each_connection_is_its_lines_and_a_refused_one_is_none(self):
        said = self.folder / "said.ndjson"
        said.write_text("\n".join(FLIGHT + [json.dumps(dict(at=102.0, connection=2, refused="the host at 127.0.0.1:5810 did not answer")),
                                            line(102.1, 2, "app", dict(op="hello"))]) + "\nnot json\n")
        sessions = bt.sessions(said)
        self.assertEqual(len(sessions), 2)
        self.assertIsNone(sessions[1])               # and the line after it, of no connection, is left out
        self.assertEqual([(side, message.get("op") or message.get("event")) for _, side, message in sessions[0]][:4],
                         [("app", "hello"), ("host", "hello"), ("app", "scan"), ("host", "advertisement")])
        self.assertEqual(bt.sessions(self.folder / "none.ndjson"), [])

    def test_a_request_holds_the_events_that_came_after_it_with_how_long_after(self):
        said = self.folder / "said.ndjson"
        said.write_text("\n".join(FLIGHT) + "\n")
        requests = bt.requests_of(bt.sessions(said)[0])
        self.assertEqual([request["op"] for request, _, _ in requests], ["hello", "scan", "stop", "connect", "notify", "write"])
        notify = requests[4][2]
        self.assertEqual([(after, event["event"]) for after, event in notify], [(0.01, "notifying"), (0.02, "value")])
        self.assertEqual([(after, event.get("value")) for after, event in requests[5][2]], [(0.01, None), (0.2, "0049")])

    def test_a_request_is_the_flights_when_it_is_of_the_same_kind_about_the_same_thing(self):
        self.assertTrue(bt.same(dict(op="hello", process=99), dict(op="hello", process=11)))
        self.assertTrue(bt.same(dict(op="read", peripheral=STRAP, handle=3), dict(op="read", peripheral=STRAP, handle=3)))
        self.assertFalse(bt.same(dict(op="read", peripheral=STRAP, handle=3), dict(op="read", peripheral=STRAP, handle=5)))
        written = dict(op="write", peripheral=STRAP, handle=4, value="01", response=True)
        self.assertFalse(bt.same(dict(written, value="02"), written))
        self.assertTrue(bt.same(dict(written, value="02"), written, bt.LOOSE))
        self.assertFalse(bt.same(dict(written, response=False), written, bt.LOOSE))
        self.assertFalse(bt.same("not json", written))


class Player(unittest.TestCase):
    """A host of the flight's own answering a replay's app, the app a socket pair's other end."""

    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        said = self.folder / "said.ndjson"
        said.write_text("\n".join(FLIGHT) + "\n")
        self.app, link = socket.socketpair()
        self.addCleanup(self.app.close)
        self.addCleanup(link.close)
        self.app.settimeout(5)
        log = bt.Log(self.folder / "played.ndjson")
        self.addCleanup(log.close)
        self.answers = bt.Answers(link, bt.sessions(said)[0], 1, log)
        self.addCleanup(self.answers.close)
        self.buffer = b""

    def told(self, count):
        """The next COUNT events the app was sent."""
        found = []
        while len(found) < count:
            while b"\n" in self.buffer and len(found) < count:
                text, self.buffer = self.buffer.split(b"\n", 1)
                found.append(json.loads(text))
            if len(found) < count:
                self.buffer += self.app.recv(65536)
        return found

    def test_each_request_is_answered_as_the_flights_was_with_what_came_after_it_in_time(self):
        self.assertEqual(self.answers.asked(dict(op="hello", process=99)), dict(matched=0))
        self.assertEqual(self.told(1), [dict(event="hello", version=1, host="peripherals.py")])
        self.answers.asked(dict(op="scan", services=["180D"], duplicates=False))
        self.assertEqual(self.told(1)[0]["name"], "Pulse Strap")
        self.answers.asked(dict(op="stop"))
        self.answers.asked(dict(op="connect", peripheral=STRAP))
        self.answers.asked(dict(op="notify", peripheral=STRAP, handle=2, on=True))
        began = time.monotonic()
        self.answers.asked(dict(op="write", peripheral=STRAP, handle=4, value="01", response=True))
        events = self.told(5)
        # What came before the flight's write is sent before the write's answer, the rate after it as long after it.
        self.assertEqual([each["event"] for each in events], ["connected", "notifying", "value", "written", "value"])
        self.assertEqual(events[-1]["value"], "0049")
        self.assertGreaterEqual(time.monotonic() - began, 0.15)

    def test_a_write_of_another_value_is_answered_as_the_flights_and_said_so(self):
        for request in (dict(op="hello"), dict(op="scan", services=["180D"], duplicates=False), dict(op="stop"),
                        dict(op="connect", peripheral=STRAP), dict(op="notify", peripheral=STRAP, handle=2, on=True)):
            self.answers.asked(request)
        became = self.answers.asked(dict(op="write", peripheral=STRAP, handle=4, value="02", response=True))
        self.assertEqual(became["matched"], 5)
        self.assertEqual(became["otherwise"]["value"], "01")

    def test_requests_in_another_order_are_each_answered_and_one_not_in_the_flight_is_a_problem(self):
        self.answers.asked(dict(op="hello"))
        self.answers.asked(dict(op="scan", services=["180D"], duplicates=False))
        self.assertEqual(self.answers.asked(dict(op="connect", peripheral=STRAP)), dict(matched=3, skipped=[2]))
        self.assertEqual(self.answers.asked(dict(op="stop")), dict(matched=2))
        self.assertEqual(self.answers.asked(dict(op="read", peripheral=STRAP, handle=9)), dict(unmatched=True))
        events = self.told(4)
        self.assertEqual(events[-1], dict(event="problem", message="not in the flight", op="read"))


class Compared(unittest.TestCase):
    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.flight = self.folder / "said.ndjson"
        self.flight.write_text("\n".join(FLIGHT) + "\n")

    def played(self, lines):
        path = self.folder / f"played-{len(list(self.folder.iterdir()))}.ndjson"
        path.write_text("\n".join(lines) + "\n")
        return path

    def shifted(self, by, change=None):
        """The flight's lines as a replay's, BY seconds later, with CHANGE(message) for the app's requests."""
        lines = []
        for text in FLIGHT:
            each = json.loads(text)
            each["at"] += by
            if each.get("side") == "app" and change:
                each["line"] = change(each["line"])
            lines.append(json.dumps(each))
        return lines

    def test_a_replay_that_asked_the_same_in_turn_is_the_same_and_how_far_apart_is_said(self):
        compared = bt.compared(self.flight, self.played(self.shifted(50.0)))
        self.assertEqual((compared["flight"], compared["replay"], compared["sameOrder"], compared["apartMost"]), (6, 6, True, 0.0))

    def test_another_request_or_one_left_out_or_a_refusal_is_different(self):
        other = bt.compared(self.flight, self.played(self.shifted(5.0, lambda message: dict(message, handle=7) if message.get("op") == "notify" else message)))
        self.assertFalse(other["sameOrder"])
        self.assertEqual(other["different"][0]["index"], 4)
        fewer = bt.compared(self.flight, self.played(self.shifted(5.0)[:-6]))
        self.assertFalse(fewer["sameOrder"])
        refused = bt.compared(self.flight, self.played([json.dumps(dict(at=1.0, connection=1, refused="the flight's host refused it"))]))
        self.assertEqual(refused["different"][0], dict(connection=1, refused="replay"))


class InAFlight(unittest.TestCase):
    """How a flight finds the app's Bluetooth host, opens the app with the proxy's address, keeps its lines, and how a
    replay and `end` start and stop the flight's own host."""

    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)

    def test_the_apps_bluetooth_is_found_by_its_library_and_asks_where_it_was_told(self):
        with mock.patch.object(flight_device, "home_environment", return_value={}):
            self.assertIsNone(flight_device.bluetooth_address("U", {}, {"attrapp-camera.dylib": "/b"}))
            self.assertEqual(flight_device.bluetooth_address("U", {}, {"attrapp-bluetooth.dylib": "/b"}), "127.0.0.1:5810")
            self.assertEqual(flight_device.bluetooth_address("U", {"ATTRAPP_BLUETOOTH": "127.0.0.1:5827"}, {"attrapp-bluetooth.dylib": "/b"}),
                             "127.0.0.1:5827")
        home = {"HOMESCREEN_BLUETOOTH": "127.0.0.1:5811", "HOMESCREEN_BLUETOOTH_LIBRARY": "/b/attrapp-bluetooth.dylib"}
        with mock.patch.object(flight_device, "home_environment", return_value=home):
            self.assertEqual(flight_device.bluetooth_address("U", {}, {}), "127.0.0.1:5811")
            self.assertIsNone(flight_device.camera_address("U", {}, {}))

    def test_the_app_is_opened_with_the_proxys_address_and_its_own_variables(self):
        self.assertEqual(flight_device.opened_with({"A": "1", "ATTRAPP_BLUETOOTH": "127.0.0.1:5827"}, dict(via="127.0.0.1:61000")),
                         {"A": "1", "ATTRAPP_BLUETOOTH": "127.0.0.1:61000"})
        self.assertEqual(flight_device.opened_with({"A": "1"}, None), {"A": "1"})
        self.assertIsNone(flight_device.opened_with(None, None))

    def test_a_proxy_goes_between_an_app_with_bluetooth_and_its_host(self):
        kept = self.folder / "bluetooth"
        with mock.patch.object(flight_device, "bluetooth_address", return_value="127.0.0.1:5827"), \
                mock.patch.object(flight_device, "bluetooth_started", return_value=(4321, 61000)) as started:
            self.assertEqual(flight_device.bluetooth_proxy("U", {}, {}, kept), dict(address="127.0.0.1:5827", proxy=4321, via="127.0.0.1:61000"))
        started.assert_called_once_with("proxy", kept / "proxy.json", "127.0.0.1:5827", kept / flight_device.SAID)
        with mock.patch.object(flight_device, "bluetooth_address", return_value=None), mock.patch.object(flight_device, "bluetooth_started") as started:
            self.assertIsNone(flight_device.bluetooth_proxy("U", {}, {}, kept))
        started.assert_not_called()
        with mock.patch.object(flight_device, "bluetooth_address", return_value="127.0.0.1:5827"), \
                mock.patch.object(flight_device, "bluetooth_started", return_value=None), self.assertRaises(RuntimeError):
            flight_device.bluetooth_proxy("U", {}, {}, kept)

    def test_stop_ends_the_proxy_and_says_what_it_kept(self):
        kept = self.folder / "bluetooth"
        kept.mkdir()
        (kept / flight_device.SAID).write_text("\n".join(FLIGHT + [json.dumps(dict(at=102.0, connection=2, refused="no host"))]) + "\n")
        (kept / "proxy.json").write_text("{}")
        with mock.patch.object(flight_device, "bluetooth_ended", return_value=True) as ended:
            self.assertEqual(flight_device.bluetooth_kept(dict(address="127.0.0.1:5827", proxy=4321, via="127.0.0.1:61000"), kept),
                             dict(address="127.0.0.1:5827", connections=2, refused=1, lines=13))
        ended.assert_called_once_with(4321)
        self.assertFalse((kept / "proxy.json").exists())
        with mock.patch.object(flight_device, "bluetooth_ended", return_value=False):
            self.assertEqual(flight_device.bluetooth_kept(dict(address="127.0.0.1:5827", proxy=4321), kept)["proxyEnded"], "before the flight's end")

    def test_only_a_proxy_or_player_of_its_own_is_ended(self):
        ours = subprocess.CompletedProcess([], 0, "/usr/bin/python3 /lab/experiments/flight_bluetooth.py play /x 1 2\n", "")
        with mock.patch.object(flight_device.subprocess, "run", return_value=ours), mock.patch.object(flight_device.os, "kill") as kill, \
                mock.patch.object(flight_device, "gone", return_value=True):
            self.assertTrue(flight_device.bluetooth_ended(4321))
        kill.assert_called_once_with(4321, flight_device.signal.SIGTERM)
        another = subprocess.CompletedProcess([], 0, "/usr/bin/somebody\n", "")      # the number is another process's now
        with mock.patch.object(flight_device.subprocess, "run", return_value=another), mock.patch.object(flight_device.os, "kill") as kill:
            self.assertFalse(flight_device.bluetooth_ended(4321))
        kill.assert_not_called()
        self.assertFalse(flight_device.bluetooth_ended(None))

    def test_a_replay_gets_a_host_of_the_flights_own_and_end_stops_it_and_compares(self):
        recording, kept = self.folder / "flight" / flight_device.SAID, self.folder / "left"
        with mock.patch.object(flight_device, "bluetooth_started", return_value=(5555, 62000)) as started:
            given = flight_device.play_bluetooth(recording, kept)
        self.assertEqual((given["player"], given["via"], given["recording"]), (5555, "127.0.0.1:62000", str(recording)))
        self.assertEqual(started.call_args.args[:3], ("play", kept / "player.json", recording))
        self.assertTrue(given["played"].startswith(str(kept / "played-")))
        with mock.patch.object(flight_device, "bluetooth_ended", return_value=True), \
                mock.patch.object(bt, "compared", return_value=dict(sameOrder=True)) as compared:
            self.assertEqual(flight_device.bluetooth_played(given), dict(stopped=5555, compared=dict(sameOrder=True)))
        compared.assert_called_once_with(given["recording"], given["played"])
        with mock.patch.object(flight_device, "bluetooth_started", return_value=None), self.assertRaises(RuntimeError):
            flight_device.play_bluetooth(recording, kept)

    def test_a_started_helper_is_waited_for_until_it_says_its_port(self):
        ready = self.folder / "player.json"

        class Started:
            pid = 777

            def poll(self):
                ready.write_text(json.dumps(dict(port=63000, pid=777)))
                return None
        with mock.patch.object(flight_device.subprocess, "Popen", return_value=Started()) as popen:
            self.assertEqual(flight_device.bluetooth_started("play", ready, "a", "b", limit=2), (777, 63000))
        self.assertEqual(popen.call_args.args[0][1:], [str(flight_device.HERE / "flight_bluetooth.py"), "play", str(ready), "a", "b"])

        class Ended:
            pid = 778

            def poll(self):
                return 1

            def kill(self):
                pass
        ready.unlink()
        with mock.patch.object(flight_device.subprocess, "Popen", return_value=Ended()):
            self.assertIsNone(flight_device.bluetooth_started("play", ready, limit=2))

    def test_what_the_fixtures_strap_told_it_is_timed_from_when_it_became_active(self):
        said = dict(active=10.0, bluetooth=[[10.5, "state", 5], [11.0, "found", "Pulse Strap"], [12.25, "rate", 72], [13.25, "rate", 74]])
        told = flight_device.strap_told(said)
        self.assertEqual(told[:2], [(0.5, "state", 5), (1.0, "found", "Pulse Strap")])
        self.assertEqual(flight_device.rates_of(told), [(2.25, 72), (3.25, 74)])
        self.assertEqual(flight_device.strap_told(dict(bluetooth=[[1.0, "state", 5]])), [])
        self.assertEqual(flight_device.strap_told(None), [])


if __name__ == "__main__":
    unittest.main()
