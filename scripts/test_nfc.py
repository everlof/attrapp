"""NFC for an app (experiments/nfc_device.py, TODO T52): the NDEF records, the tags, the field file and the command.

The device's tools are never run: xctest_device.simctl is replaced by a recorder, and the field is a folder of the test's.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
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

    def test_a_tag_file_has_its_records_in_its_pages_as_an_ntag_holds_them(self):
        tag = nfc_device.tag_from(str(nfc_device.TAGS / "locked.json"))
        held = nfc_device.ndef_held(tag)
        self.assertEqual(nfc_device.decode(bytes.fromhex(held["message"])), [{"url": "https://example.com/locked"}])
        self.assertEqual((held["capacity"], held["locked"]), (137, True))
        self.assertNotIn("records", tag)
        self.assertNotIn("ndef", tag)                   # one truth: the pages

    def test_a_card_holds_no_ndef_and_its_hex_is_plain(self):
        tag = nfc_device.tag_from("card")
        self.assertNotIn("ndef", tag)
        self.assertEqual(tag["exchanges"][1]["response"], "48656C6C6F2066726F6D2074686520636172649000")

    def test_the_same_words_are_the_same_sticker(self):
        one, other = nfc_device.tag_from("url:https://example.com"), nfc_device.tag_from("url:https://example.com")
        self.assertEqual(one["identifier"], other["identifier"])
        self.assertNotEqual(one["identifier"], nfc_device.tag_from("text:https://example.com")["identifier"])
        self.assertEqual(nfc_device.decode(bytes.fromhex(nfc_device.ndef_held(nfc_device.tag_from("text:Hej"))["message"])),
                         [{"text": "Hej", "language": "en"}])

    def test_refuses_what_is_not_a_tag(self):
        for given in ("url:", "nothing-of-the-kind", "text:"):
            with self.assertRaises(ValueError, msg=given):
                nfc_device.tag_from(given)

    def test_a_felica_card_has_its_systems_services_and_blocks_as_plain_hex(self):
        tag = nfc_device.tag_from("transit")
        self.assertEqual([system["code"] for system in tag["systems"]], ["0003", "FE00"])
        self.assertEqual(tag["systems"][1]["idm"], "1114B3A1C2D3E4F5")
        self.assertEqual(sorted(tag["systems"][0]["services"]), ["090F", "1008", "1009"])
        self.assertEqual(tag["systems"][0]["services"]["090F"][2], "1601000226FA0B1A1F2A300000015000")
        self.assertNotIn("ndef", tag)

    def test_an_iso15693_tag_holds_its_records_in_its_blocks_as_a_type_5_tag_does(self):
        tag = nfc_device.tag_from("vicinity")
        ndef = nfc_device.ndef_held(tag)
        held, message = bytes.fromhex("".join(tag["blocks"])), bytes.fromhex(ndef["message"])
        self.assertEqual(len(tag["blocks"]), 28)
        self.assertEqual(held[:4], bytes([0xE1, 0x40, 13, 0x01]))      # 104 bytes of data, several blocks read at once
        self.assertEqual(held[4:7 + len(message)], bytes([0x03, len(message)]) + message + b"\xFE")
        self.assertEqual(held[7 + len(message):], bytes(len(held) - 7 - len(message)))
        self.assertEqual((ndef["capacity"], ndef["locked"]), (102, False))
        self.assertEqual(nfc_device.decode(message), [{"url": "https://example.com/vicinity"}])
        self.assertNotIn("ndef", tag)
        self.assertEqual((tag["lockedBlocks"], tag["custom"]), ([0], {"A1": "C0FFEE"}))

    def test_type_5_blocks_of_a_locked_tag_with_a_long_message_and_a_message_too_long(self):
        blocks, room = nfc_device.type5(b"x" * 300, 4, 100, locked=True)
        self.assertEqual(bytes.fromhex("".join(blocks))[:8], bytes([0xE1, 0x43, 49, 0x01, 0x03, 0xFF, 0x01, 0x2C]))
        self.assertEqual((len(blocks), room), (100, 49 * 8 - 4))
        with self.assertRaises(ValueError):
            nfc_device.type5(b"x" * 200, 4, 28)

    def test_an_ntag213_as_it_leaves_the_factory(self):
        tag = nfc_device.tag_from("poster")
        pages = tag["pages"]
        self.assertEqual(len(pages), 45)
        # The UID with its check bytes (88 ^ 04 ^ A2 ^ 24, and B2 ^ C3 ^ 5E ^ 80), the static lock bytes, the capability container.
        self.assertEqual(pages[:4], ["04A2240A", "B2C35E80", "AF480000", "E1101200"])
        self.assertTrue("".join(pages[4:]).startswith("0103A00C34" + "03"))      # the lock control TLV, then the message's
        self.assertEqual(pages[0x28:], ["000000BD", "040000FF", "00050000", "FFFFFFFF", "00000000"])
        self.assertEqual((tag["configPage"], tag["lockGroup"], tag["version"], tag["signature"], tag["counter"]),
                         (0x29, 2, "0004040201000F03", "00" * 32, 0))
        self.assertEqual(nfc_device.ndef_held(tag)["capacity"], 137)

    def test_the_model_is_the_smallest_ntag_that_holds_the_message_unless_one_is_named(self):
        self.assertEqual(len(nfc_device.tag_from("label")["pages"]), 135)            # it asks for 492 bytes
        self.assertEqual(len(nfc_device.tag_from("url:https://example.com/" + "a" * 200)["pages"]), 135)
        path = pathlib.Path(tempfile.mkdtemp()) / "tag.json"
        path.write_text(json.dumps(dict(identifier="04" + "11" * 6, model="ntag216", records=[{"text": "Hej"}])))
        tag = nfc_device.tag_from(str(path))
        self.assertEqual((len(tag["pages"]), tag["configPage"], tag["lockGroup"], nfc_device.ndef_held(tag)["capacity"]), (231, 0xE3, 16, 868))
        path.write_text(json.dumps(dict(identifier="04" + "11" * 6, records=[{"mime": "text/plain", "data": "x" * 900}])))
        with self.assertRaises(ValueError):
            nfc_device.tag_from(str(path))

    def test_a_locked_ntag_and_one_whose_password_guards_its_pages(self):
        locked = nfc_device.tag_from("locked")["pages"]
        self.assertEqual((locked[2][4:], locked[3], locked[0x28]), ("FFFF", "E110120F", "FFFFFFBD"))
        sticker = nfc_device.tag_from("sticker")
        self.assertEqual(sticker["pages"][0x82:], ["000000BD", "04000010", "10050000", "C0DE5EC2", "80800000"])
        self.assertEqual((sticker["counter"], sticker["signature"]), (41, "5A" * 32))
        for key in ("password", "pack", "protectFrom", "counting", "model"):
            self.assertNotIn(key, sticker)

    def test_the_ndef_in_a_memory_is_found_as_the_library_finds_it(self):
        def ntag(data, written=None, cc="E1101200"):
            pages = ["04000084", "00000000", "00480000", cc] + [data[at:at + 8].ljust(8, "0") for at in range(0, len(data), 8)]
            return nfc_device.ndef_held(dict(type="mifare-ultralight", pages=pages + ["00000000"] * (132 - len(pages))), written)
        # Nothing, a lock control TLV and a proprietary one before the message, whose length takes three bytes.
        message = "D1" + "00" * 299
        found = ntag("00" + "0103A00C34" + "FD0100" + "03FF012C" + message + "FE", cc="E1104000")
        self.assertEqual((found["message"], found["capacity"]), (message.upper(), 512 - 9 - 4))
        # No message's TLV: an empty message after the others; then the same pages with one written over them.
        self.assertEqual(ntag("0103A00C34FE"), dict(message="", locked=False, capacity=144 - 5 - 2))
        self.assertEqual(ntag("0103A00C34FE", written={"pages": {"5": "34030241", "6": "42FE0000"}})["message"], "4142")
        self.assertIsNone(ntag("0300FE", cc="00000000"))                           # not NDEF formatted
        self.assertTrue(ntag("0300FE", cc="E110120F")["locked"])

    def test_refuses_ntags_that_are_not_whole(self):
        for spec in (dict(identifier="04112233"), dict(identifier="04" + "11" * 6, model="ntag999"),
                     dict(identifier="04" + "11" * 6, password="C0DE"), dict(identifier="04" + "11" * 6, pages=["00000000"] * 10),
                     dict(identifier="04" + "11" * 6, signature="00"), dict(identifier="04" + "11" * 6, protectFrom=300)):
            path = pathlib.Path(tempfile.mkdtemp()) / "tag.json"
            path.write_text(json.dumps(dict(spec, records=[])))
            with self.assertRaises(ValueError, msg=spec):
                nfc_device.tag_from(str(path))

    def test_refuses_felica_and_iso15693_tags_that_are_not_whole(self):
        for spec in (dict(type="felica", identifier="0102"), dict(type="felica", identifier="01" * 8),
                     dict(type="felica", identifier="01" * 8, systems=[dict(code="03")]),
                     dict(type="felica", identifier="01" * 8, systems=[dict(code="0003", services={"090F": ["00" * 17]})]),
                     dict(type="iso15693", identifier="E004"), dict(type="iso15693", identifier="E0" * 8, blocks=["0102030405"])):
            path = pathlib.Path(tempfile.mkdtemp()) / "tag.json"
            path.write_text(json.dumps(spec))
            with self.assertRaises(ValueError, msg=spec):
                nfc_device.tag_from(str(path))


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

    def test_commands_at_once_lose_nothing(self):
        # A cancel and a `seconds` at once, as the audit of 10 December ran them: one name for the file being written
        # raised FileNotFoundError, and reading and writing without a lock lost changes.
        nfc_device.present(self.home, ["poster"])
        faults = []

        def change(index):
            try:
                for _ in range(15):
                    nfc_device.cancel(self.home)
                    nfc_device.seconds(self.home, index + 1)
            except Exception as error:                # noqa: BLE001, a fault in a thread is the test's to report
                faults.append(error)

        threads = [threading.Thread(target=change, args=(index,)) for index in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(faults, [])
        field = json.loads((self.home / "field.json").read_text())
        self.assertEqual((field["cancel"], field["serial"], len(field["tags"])), (90, 181, 1))
        self.assertEqual(sorted(path.name for path in self.home.iterdir()), ["field.json", "field.lock"])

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
        pages = nfc_device.type2(nfc_device.encode([{"url": "https://example.com/written"}]), "ntag213", "04C0FFEE123480")
        (self.home / "memory.json").write_text(json.dumps({"04C0FFEE123480": {"pages": {str(number): pages[number] for number in range(4, 12)}}}))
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

    def test_show_says_why_a_session_was_refused(self):
        self.home.mkdir(parents=True, exist_ok=True)
        why = "the app's entitlement com.apple.developer.nfc.readersession.formats does not name TAG"
        lines = [dict(pid=8, session=1, app="tags", event="begun", kind="tag", entitlement=["NDEF"]),
                 dict(pid=8, session=1, event="refused", nfcdError=32, why=why),
                 dict(pid=8, session=1, event="invalidated", code=2, description="Missing required entitlement")]
        (self.home / "events.ndjson").write_text("".join(json.dumps(line) + "\n" for line in lines))
        session = nfc_device.show(self.home)["sessions"][0]
        self.assertEqual((session["state"], session["code"], session["refused"], session["entitlement"]), ("ended", 2, why, ["NDEF"]))

    def test_a_felica_card_with_records_holds_them_as_a_type_3_tag(self):
        lite = nfc_device.tag_from("lite")
        self.assertNotIn("ndef", lite)
        [system] = lite["systems"]
        self.assertEqual((system["code"], len(system["services"]["0009"]), system["services"]["000B"]), ("12FC", 14, "0009"))
        head = bytes.fromhex(system["services"]["0009"][0])
        self.assertEqual((head[:5], head[9:11], sum(head[:14]) & 0xFFFF), (bytes.fromhex("100401000D"), b"\x00\x01", int.from_bytes(head[14:], "big")))
        held = nfc_device.type3_held(lite)
        self.assertEqual((held["capacity"], held["locked"], int.from_bytes(head[11:14], "big")), (208, False, len(bytes.fromhex(held["message"]))))
        self.assertEqual([record.get("url") or record.get("text") for record in nfc_device.decode(bytes.fromhex(held["message"]))],
                         ["https://example.com/lite", "Type 3"])
        shown = nfc_device.describe_tag(lite, {})
        self.assertEqual((shown["systems"], shown["capacity"], shown["written"]), (["12FC"], 208, False))

    def test_a_type_3_tag_holds_what_apps_wrote_and_is_not_ndef_without_its_sum(self):
        lite = nfc_device.tag_from("lite")
        text = nfc_device.encode([{"text": "Raw"}])
        written = {"blocks": {"12FC/0009/0": nfc_device.type3(text, 14, locked=True)[0], "12FC/0009/1": text.ljust(16, b"\0").hex().upper()}}
        held = nfc_device.type3_held(lite, written)
        self.assertEqual((bytes.fromhex(held["message"]), held["locked"]), (text, True))
        self.assertTrue(nfc_device.describe_tag(lite, {lite["identifier"]: written})["written"])
        written["blocks"]["12FC/0009/0"] = written["blocks"]["12FC/0009/0"][:-2] + "00"
        self.assertIsNone(nfc_device.type3_held(lite, written))
        self.assertEqual(nfc_device.describe_tag(lite, {lite["identifier"]: written})["ndef"], "not formatted")
        with self.assertRaises(ValueError):
            nfc_device.type3(bytes(209), 14)

    def test_a_felica_service_can_name_another_of_its_system(self):
        self.home.mkdir(parents=True, exist_ok=True)
        card = self.home / "card.json"
        card.write_text(json.dumps(dict(type="felica", identifier="0101010012345678", systems=[dict(code="88B4", services={"0009": ["00"], "000B": "0009"})])))
        self.assertEqual(nfc_device.tag_from(str(card))["systems"][0]["services"]["000B"], "0009")
        card.write_text(json.dumps(dict(type="felica", identifier="0101010012345678", systems=[dict(code="88B4", services={"000B": "0009"})])))
        with self.assertRaises(ValueError):
            nfc_device.tag_from(str(card))

    def test_show_has_the_blocks_apps_wrote_and_what_they_locked(self):
        nfc_device.present(self.home, ["transit", "vicinity"])
        (self.home / "memory.json").write_text(json.dumps({"0114B3A1C2D3E4F5": {"blocks": {"0003/1009/0": "00" * 16}},
                                                           "E004015012345678": {"blocks": {"20": "CAFEF00D"}, "lockedBlocks": [0, 20], "afi": "07"}}))
        shown = nfc_device.show(self.home)
        self.assertEqual([(each["name"], each.get("systems"), each.get("blocks"), each.get("blocksWritten")) for each in shown["near"]],
                         [("transit", ["0003", "FE00"], None, ["0003/1009/0"]), ("vicinity", None, 28, ["20"])])
        self.assertTrue(shown["near"][1]["written"])
        self.assertEqual(shown["near"][1]["records"], [{"url": "https://example.com/vicinity"}])     # block 20 is past the message
        self.assertEqual(shown["written"]["E004015012345678"], {"blocks": {"20": "CAFEF00D"}, "lockedBlocks": [0, 20], "afi": "07"})

    def test_show_reads_the_ndef_of_an_ntag_from_its_pages_as_apps_left_them(self):
        nfc_device.present(self.home, ["sticker", "vicinity"])
        (self.home / "memory.json").write_text(json.dumps({"04E1A2B3C4D580": {"pages": {"4": "030AD101", "5": "06540265", "6": "6E526177",
                                                                                         "7": "FE000000", "20": "DEADBEEF"}, "counter": 43},
                                                           "E004015012345678": {"blocks": {"5": "CAFEF00D"}}}))
        shown = nfc_device.show(self.home)
        sticker, label = shown["near"]
        self.assertEqual((sticker["records"], sticker["pages"], sticker["pagesWritten"], sticker["counter"], sticker["capacity"]),
                         ([{"text": "Raw", "language": "en"}], 135, ["4", "5", "6", "7", "20"], 43, 492))
        self.assertNotEqual(label["records"], [{"url": "https://example.com/vicinity"}])  # block 5 is in the middle of it
        self.assertEqual(shown["written"]["04E1A2B3C4D580"]["counter"], 43)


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
