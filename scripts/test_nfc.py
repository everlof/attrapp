"""NFC for an app (experiments/nfc_device.py, TODO T52): the NDEF records, the tags, the field file and the command.

The device's tools are never run: xctest_device.simctl is replaced by a recorder, and the field is a folder of the test's.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import nfc_device


class Records(unittest.TestCase):
    def test_a_link_takes_the_longest_prefix_the_record_type_has(self):
        message = nfc_device.encode([{"url": "https://www.example.com/a"}])
        self.assertEqual(message.hex().upper(), "D1010E5502" + b"example.com/a".hex().upper())
        self.assertEqual(nfc_device.decode(message), [{"url": "https://www.example.com/a"}])

    def test_several_records_are_begun_and_ended_once(self):
        message = nfc_device.encode([{"url": "https://example.com/poster"}, {"text": "Hej", "language": "sv"},
                                     {"mime": "application/json", "data": "{}"}])
        self.assertEqual([message[0] & 0xC0, ], [0x80])
        self.assertEqual(nfc_device.decode(message), [{"url": "https://example.com/poster"}, {"text": "Hej", "language": "sv"},
                                                     {"mime": "application/json", "data": "{}"}])

    def test_a_long_payload_is_not_a_short_record(self):
        message = nfc_device.encode([{"mime": "text/plain", "data": "x" * 300}])
        self.assertEqual(message[0] & 0x10, 0)
        self.assertEqual(nfc_device.decode(message)[0]["data"], "x" * 300)

    def test_reads_the_utf16_text_that_corenfc_itself_writes(self):
        # What CoreNFC's +wellKnownTypeTextPayloadWithString:locale: wrote in the probe (nfc-1): UTF-16 with a mark.
        payload = bytes.fromhex("82656EFFFE7700720069007400740065006E00")
        message = bytes([0xD1, 1, len(payload)]) + b"T" + payload
        self.assertEqual(nfc_device.decode(message), [{"text": "written", "language": "en"}])

    def test_no_records_is_an_empty_message(self):
        self.assertEqual(nfc_device.encode([]), b"")
        self.assertEqual(nfc_device.decode(b""), [])

    def test_refuses_a_record_it_does_not_know(self):
        with self.assertRaises(ValueError):
            nfc_device.encode([{"picture": "x"}])


class Tags(unittest.TestCase):
    def test_every_example_tag_can_be_read(self):
        for path in sorted(nfc_device.TAGS.glob("*.json")):
            tag = nfc_device.tag_from(str(path))
            self.assertIn(tag["type"], nfc_device.TYPES, path.name)
            self.assertTrue(tag["identifier"], path.name)

    def test_a_tag_file_has_its_records_as_ndef_bytes(self):
        tag = nfc_device.tag_from(str(nfc_device.TAGS / "locked.json"))
        self.assertEqual(nfc_device.decode(bytes.fromhex(tag["ndef"]["message"])), [{"url": "https://example.com/locked"}])
        self.assertEqual((tag["ndef"]["capacity"], tag["ndef"]["locked"]), (137, True))
        self.assertNotIn("records", tag)

    def test_a_card_holds_no_ndef_and_its_hex_is_plain(self):
        tag = nfc_device.tag_from("card")
        self.assertNotIn("ndef", tag)
        self.assertEqual(tag["exchanges"][1]["response"], "48656C6C6F2066726F6D2074686520636172649000")

    def test_the_same_words_are_the_same_sticker(self):
        one, other = nfc_device.tag_from("url:https://example.com"), nfc_device.tag_from("url:https://example.com")
        self.assertEqual(one["identifier"], other["identifier"])
        self.assertNotEqual(one["identifier"], nfc_device.tag_from("text:https://example.com")["identifier"])
        self.assertEqual(nfc_device.decode(bytes.fromhex(nfc_device.tag_from("text:Hej")["ndef"]["message"])), [{"text": "Hej", "language": "en"}])

    def test_refuses_what_is_not_a_tag(self):
        for given in ("url:", "nothing-of-the-kind", "text:"):
            with self.assertRaises(ValueError, msg=given):
                nfc_device.tag_from(given)


class Field(unittest.TestCase):
    def setUp(self):
        self.home = pathlib.Path(tempfile.mkdtemp()) / "nfc"

    def test_each_tag_comes_near_with_a_number_of_its_own(self):
        nfc_device.present(self.home, ["poster", "url:https://example.com"])
        nfc_device.present(self.home, ["poster"])
        field = nfc_device.read_field(self.home)
        self.assertEqual([tag["presented"] for tag in field["tags"]], [3])
        self.assertEqual((field["serial"], field["next"]), (2, 4))
        self.assertFalse((self.home / "field.json.new").exists())

    def test_remove_cancel_and_seconds(self):
        nfc_device.present(self.home, ["poster"])
        nfc_device.remove(self.home)
        nfc_device.cancel(self.home)
        nfc_device.cancel(self.home)
        nfc_device.seconds(self.home, 5)
        field = nfc_device.read_field(self.home)
        self.assertEqual((field["tags"], field["cancel"], field["sessionSeconds"]), ([], 2, 5))
        nfc_device.seconds(self.home, None)
        self.assertNotIn("sessionSeconds", nfc_device.read_field(self.home))
        with self.assertRaises(ValueError):
            nfc_device.seconds(self.home, 0)

    def test_clear_forgets_and_keeps_the_cancel_count(self):
        nfc_device.present(self.home, ["blank"])
        nfc_device.cancel(self.home)
        (self.home / "memory.json").write_text("{}")
        (self.home / "events.ndjson").write_text("{}\n")
        nfc_device.clear(self.home)
        self.assertFalse((self.home / "memory.json").exists() or (self.home / "events.ndjson").exists())
        self.assertEqual((nfc_device.read_field(self.home)["tags"], nfc_device.read_field(self.home)["cancel"]), ([], 1))

    def test_show_has_what_was_written_and_each_session(self):
        nfc_device.present(self.home, ["blank"])
        written = nfc_device.encode([{"url": "https://example.com/written"}]).hex().upper()
        (self.home / "memory.json").write_text(json.dumps({"04C0FFEE123480": {"message": written, "locked": False, "capacity": 137}}))
        lines = [dict(pid=7, session=1, app="tags", event="begun", kind="ndef", delegate="messages", alert="Hold it near."),
                 dict(pid=7, session=1, event="alert", text="Read."), dict(pid=7, session=1, event="detected", tags=["blank"]),
                 dict(pid=7, session=1, event="invalidated", code=204, description="First NDEF tag read"),
                 dict(pid=7, session=2, event="begun", kind="tag", alert="Card?"), dict(pid=7, session=2, event="active")]
        (self.home / "events.ndjson").write_text("".join(json.dumps(line) + "\n" for line in lines) + "not json\n")
        shown = nfc_device.show(self.home)
        self.assertEqual(shown["near"][0]["records"], [{"url": "https://example.com/written"}])
        self.assertTrue(shown["near"][0]["written"])
        self.assertEqual([(each["state"], each.get("code"), each["alert"]) for each in shown["sessions"]],
                         [("ended", 204, "Read."), ("active", None, "Card?")])
        self.assertEqual(shown["sessions"][0]["tags"], ["blank"])


class Command(unittest.TestCase):
    def setUp(self):
        self.devices = pathlib.Path(tempfile.mkdtemp())
        for patcher in (mock.patch.object(nfc_device.xctest, "simctl", side_effect=self.simctl),
                        mock.patch.object(nfc_device.xctest, "SIMULATORS", self.devices)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.state = "Booted"

    def simctl(self, *arguments, limit=300):
        assert arguments[:2] == ("list", "devices"), arguments
        listing = {"devices": {"iOS 27.2": [{"udid": "UDID", "name": "Phone", "state": self.state}]}}
        return subprocess.CompletedProcess([], 0, json.dumps(listing), "")

    def test_present_puts_the_library_where_the_home_screen_finds_it(self):
        placed = dict(path="/somewhere/attrapp-nfc.dylib", inApps="those opened from now on in this device")
        with mock.patch.object(nfc_device.xctest, "into_apps", return_value=placed) as into, \
                mock.patch.object(nfc_device, "newest", return_value="/somewhere/attrapp-nfc.dylib"):
            done = nfc_device.command("Phone", "present", ["poster"])
            into.assert_called_once_with("UDID", "/somewhere/attrapp-nfc.dylib")
            self.assertEqual((done["library"], done["near"][0]["name"]), (placed, "poster"))
            self.assertTrue((self.devices / "UDID/data/Library/attrapp/nfc/field.json").exists())
            self.assertNotIn("library", nfc_device.command("UDID", "cancel"))
            self.assertEqual(nfc_device.command("UDID", "seconds", ["5"])["sessionSeconds"], 5.0)
            self.assertEqual(nfc_device.command("UDID", "show")["near"][0]["records"][0], {"url": "https://example.com/poster"})
            into.assert_called_once()

    def test_a_device_that_is_not_booted_is_said(self):
        self.state = "Shutdown"
        with self.assertRaisesRegex(ValueError, "not booted"):
            nfc_device.command("Phone", "show")
        with self.assertRaisesRegex(ValueError, "no Simulator device"):
            nfc_device.command("Other", "show")

    def test_refuses_words_it_does_not_take(self):
        for action, what in (("scan", []), ("remove", ["poster"]), ("seconds", []), ("seconds", ["soon"]), ("present", [])):
            with self.assertRaises(ValueError, msg=(action, what)):
                nfc_device.command("Phone", action, what)

    def test_attrapp_nfc_takes_several_tags(self):
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import simulacrum
        args = simulacrum.arguments(["nfc", "SIMULACRUM NFC", "present", "poster", "url:https://example.com/a", "text:Hello"])
        self.assertEqual((args.device, args.action, args.what), ("SIMULACRUM NFC", "present", ["poster", "url:https://example.com/a", "text:Hello"]))


class Builds(unittest.TestCase):
    """Which build goes into a device: one with the Swift half beside the library, newer than every source."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name)
        self.sources = [self.root / name for name in ("attrapp-nfc.m", "attrapp-nfc-swift.swift")]
        for source in self.sources:
            source.write_text("")
        self.built = []
        for patcher in (mock.patch.object(nfc_device, "ROOT", self.root), mock.patch.object(nfc_device, "SOURCES", self.sources),
                        mock.patch.object(nfc_device, "build", side_effect=self.build)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def build(self, label):
        self.built.append(label)
        self.make(label, swift=True, at=3000)
        return 0

    def make(self, label, swift, at):
        folder = self.root / "build" / f"nfc-{label}"
        folder.mkdir(parents=True)
        for name in [nfc_device.LIBRARY] + ([nfc_device.SWIFT_HALF] if swift else []):
            (folder / name).write_text("")
            os.utime(folder / name, (at, at))

    def sources_at(self, at):
        for source in self.sources:
            os.utime(source, (at, at))

    def test_a_build_without_the_swift_half_is_passed_over(self):
        self.sources_at(1000)
        self.make("old", swift=False, at=2000)
        found = nfc_device.newest()
        self.assertEqual(len(self.built), 1)
        self.assertEqual(found.parent.name, f"nfc-{self.built[0]}")

    def test_the_newest_whole_build_is_taken_unless_a_source_is_newer(self):
        self.sources_at(1000)
        self.make("whole", swift=True, at=2000)
        self.assertEqual(nfc_device.newest().parent.name, "nfc-whole")
        self.assertEqual(self.built, [])
        self.sources_at(2500)
        self.assertNotEqual(nfc_device.newest().parent.name, "nfc-whole")
        self.assertEqual(len(self.built), 1)

    def test_the_link_in_a_devices_folder_of_libraries_is_taken_out(self):
        insert = self.root / "devices/UDID/data/Library/attrapp/insert"
        insert.mkdir(parents=True)
        (insert / nfc_device.LIBRARY).symlink_to("/somewhere/build/nfc-1/attrapp-nfc.dylib")
        with mock.patch.object(nfc_device.xctest, "SIMULATORS", self.root / "devices"):
            self.assertEqual(nfc_device.unlink_library("UDID"), "/somewhere/build/nfc-1/attrapp-nfc.dylib")
            self.assertFalse((insert / nfc_device.LIBRARY).is_symlink())
            self.assertIsNone(nfc_device.unlink_library("UDID"))


if __name__ == "__main__":
    unittest.main()
