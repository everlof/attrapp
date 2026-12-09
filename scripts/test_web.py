"""What attrapp's network library reaches besides URLSession's data tasks (experiments/web_device.py, TODO T48): the page
the web view loads, the web socket echo server's handshake and frames, how the archive's entries are sorted into the
app's parts, and how each step's outcome becomes the table.

The device's tools are never run: xctest_device.simctl is replaced by a recorder, and no server is started.
"""
import json
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import web_device


def masked(payload, opcode=1, mask=b"\x01\x02\x03\x04"):
    """A frame as a client sends it: masked, as RFC 6455 requires of a client."""
    head = bytes([0x80 | opcode])
    if len(payload) < 126:
        head += bytes([0x80 | len(payload)])
    else:
        head += bytes([0x80 | 126]) + len(payload).to_bytes(2, "big")
    return head + mask + bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))


def reader(data):
    position = [0]

    def read(count):
        piece = data[position[0]:position[0] + count]
        position[0] += count
        return piece
    return read


class Socket(unittest.TestCase):
    def test_the_handshake_answer_is_the_one_in_the_standard(self):
        self.assertEqual(web_device.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_a_masked_frame_is_read_unmasked(self):
        self.assertEqual(web_device.read_frame(reader(masked(b"hello 1"))), (1, b"hello 1"))

    def test_a_longer_frame_takes_two_bytes_of_length(self):
        payload = bytes(range(256)) * 2
        self.assertEqual(web_device.read_frame(reader(masked(payload, opcode=2))), (2, payload))
        sent = web_device.frame(payload, 2)
        self.assertEqual(sent[:4], bytes([0x82, 126, 2, 0]))
        self.assertEqual(sent[4:], payload)

    def test_the_end_of_the_stream_is_no_frame(self):
        self.assertEqual(web_device.read_frame(reader(b"\x81")), (None, b""))

    def test_the_server_frame_is_final_and_unmasked(self):
        self.assertEqual(web_device.frame(b"hi"), b"\x81\x02hi")


class Page(unittest.TestCase):
    def test_each_part_of_the_page_carries_the_round(self):
        html = web_device.page_html(7)
        for part in ("style.css?round=7", "pixel.png?round=7", "page.js?round=7", "round: 7"):
            self.assertIn(part, html)
        self.assertTrue(html.startswith("<!doctype html>"))
        self.assertIn('<meta charset="utf-8">', html)

    def test_the_script_fetches_with_the_round(self):
        self.assertIn('fetch("data.json?round=" + said.round)', web_device.SCRIPT)


def har_entry(url, process, status=200, served="server", version="http/1.1", app=None, rule=None):
    return {"request": {"method": "GET", "url": url}, "response": {"status": status, "httpVersion": version},
            "_process": {"name": process, "pid": 1}, "_served": served, "_sourceApplicationBundleIdentifier": app,
            **({"_attrapp": {"kind": rule}} if rule else {})}


class Parts(unittest.TestCase):
    def test_urls_are_sorted_into_parts(self):
        self.assertEqual(web_device.part_of("http://127.0.0.1:5850/web/page.html?round=1"), "page")
        self.assertEqual(web_device.part_of("http://127.0.0.1:5850/web/data.json?round=1"), "page.fetch")
        self.assertEqual(web_device.part_of("ws://127.0.0.1:5852/echo"), "socket")
        self.assertEqual(web_device.part_of("http://127.0.0.1:5850/web/download.bin?round=2"), "background")
        self.assertEqual(web_device.part_of("https://www.apple.com/"), "http2")
        self.assertEqual(web_device.part_of("https://cloudflare-quic.com/"), "http3")
        self.assertIsNone(web_device.part_of("https://www.apple.com/elsewhere"))

    def test_entries_keep_who_recorded_them(self):
        har = {"log": {"entries": [har_entry("https://www.apple.com/", "Web", version="h2"),
                                   har_entry("http://127.0.0.1:5850/web/download.bin?round=1", "nsurlsessiond", app="dev.scratch.simulacrum.web"),
                                   har_entry("http://127.0.0.1:5850/elsewhere", "Web")]}}
        found = web_device.entries_by_part(har)
        self.assertEqual(sorted(found), ["background", "http2"])
        self.assertEqual(found["http2"][0]["httpVersion"], "h2")
        self.assertEqual(found["background"][0]["process"], "nsurlsessiond")
        self.assertEqual(found["background"][0]["forApp"], "dev.scratch.simulacrum.web")


class Table(unittest.TestCase):
    def steps(self):
        recorded = web_device.entries_by_part({"log": {"entries": [
            har_entry("https://www.apple.com/", "Web", version="h2"), har_entry("https://cloudflare-quic.com/", "Web", version="h3"),
            har_entry("http://127.0.0.1:5850/web/download.bin?round=1", "nsurlsessiond"),
            har_entry("http://127.0.0.1:5850/web/data.json?round=1", "Web", served="nobody")]}})
        return [
            dict(step="as-it-is", archive=recorded, app={}),
            dict(step="answered", ruleAnswered=[dict(url="https://www.apple.com/")], app=dict(
                page=dict(fetch="200 {\"said\": \"from the Mac\"}"), socket=dict(socket="echo hello 2"),
                background=dict(background="1024 bytes", begins="downloaded from the Mac"), public=dict(http2="200 ? 17 bytes", http3="200 h3 1 bytes"))),
            dict(step="bad-offline", app=dict(page=dict(document="loaded", fetch="200 x"), socket=dict(socket="echo hello 3"),
                                              public=dict(http2="failed -1009", http3="failed -1009"))),
            dict(step="kind-offline", app=dict(page=dict(document="failed -1009"), socket=dict(socket="send failed -1009"),
                                               background=dict(background="failed -1009"), public=dict(http2="failed -1009", http3="failed -1009")))]

    def test_the_table_says_what_each_change_reached(self):
        rows = web_device.table(self.steps())
        self.assertEqual(rows["http2"], dict(recorded=["Web"], answered=True, badOffline=True, kindOffline=True))
        self.assertEqual(rows["http3"]["answered"], False)
        self.assertEqual(rows["background"]["recorded"], ["nsurlsessiond"])
        self.assertEqual(rows["background"]["answered"], False)
        self.assertEqual(rows["background"]["badOffline"], False)          # no word in time is not a failure seen
        self.assertEqual(rows["page.fetch"]["recorded"], False)            # an entry that reached nobody is not a recording
        self.assertEqual(rows["page"]["badOffline"], False)
        self.assertEqual(rows["page"]["kindOffline"], True)
        self.assertEqual(rows["socket"]["answered"], False)
        self.assertEqual(rows["socket"]["kindOffline"], True)

    def test_a_part_that_said_nothing_is_not_known(self):
        self.assertIsNone(web_device.verdict("page", "answered", None, None, []))
        self.assertIsNone(web_device.verdict("socket", "kind-offline", {}, None, []))


class Device(unittest.TestCase):
    def setUp(self):
        self.calls = []
        patcher = mock.patch.object(web_device.xctest, "simctl", side_effect=self.simctl)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("run", "check_output", "Popen"):
            guard = mock.patch.object(subprocess, name, side_effect=AssertionError(f"subprocess.{name} was called"))
            guard.start()
            self.addCleanup(guard.stop)

    def simctl(self, *arguments, limit=300):
        self.calls.append(arguments)
        lines = [dict(eventMessage="attrapp-network: in dev.scratch.simulacrum.web: rules in /x, 0 now", processImagePath="/a/Web.app/Web", processID=9),
                 dict(eventMessage="Entitled for HAR logging com.apple.private.cfnetwork.har-capture-delegation = 1",
                      processImagePath="/usr/libexec/nsurlsessiond", processID=4)]
        return subprocess.CompletedProcess([], 0, "".join(json.dumps(line) + "\n" for line in lines), "")

    def test_where_the_library_is_comes_from_the_device_log(self):
        found = web_device.loaded_in("UDID", 90)
        self.assertEqual(found["Web 9"]["library"], ["attrapp-network: in dev.scratch.simulacrum.web: rules in /x, 0 now"])
        self.assertIn("nsurlsessiond 4", found)
        self.assertEqual([call[:4] for call in self.calls], [("spawn", "UDID", "log", "show")] * 2)
        self.assertIn("90s", self.calls[0])


if __name__ == "__main__":
    unittest.main()
