"""A full disk for one app (experiments/disk_device.py, TODO T47): what is asked for, how the filler leaves the room
asked for, and the order in which an app's container is put on a volume of its own and given back.

The Mac's tools are never run: xctest_device.simctl and disk_device.tool are replaced by recorders. The filler is
written for real, into a temporary folder, with a volume that a test pretends to be.
"""
import json
import pathlib
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import disk_device


def answered(stdout="", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout, "")


class Words(unittest.TestCase):
    def test_reads_each_kind(self):
        self.assertEqual(disk_device.parse(["full"]), ("full", 0))
        self.assertEqual(disk_device.parse(["free", "4M"]), ("free", 4 << 20))
        self.assertEqual(disk_device.parse(["free", "512k"]), ("free", 512 << 10))
        self.assertEqual(disk_device.parse(["free", "1GB"]), ("free", 1 << 30))
        self.assertEqual(disk_device.parse(["free", "1000"]), ("free", 1000))
        self.assertEqual(disk_device.parse(["normal"]), ("normal", None))
        self.assertIsNone(disk_device.parse([]))

    def test_refuses_what_it_does_not_know(self):
        for words in (["free"], ["free", "-1"], ["free", "4T"], ["free", "lots"], ["full", "now"], ["empty"], ["normal", "4M"]):
            with self.assertRaises(ValueError, msg=words):
                disk_device.parse(words)


class Sizes(unittest.TestCase):
    def test_an_image_holds_the_files_and_the_room_in_whole_megabytes(self):
        self.assertEqual(disk_device.image_size(100 << 10, 0), disk_device.SMALLEST)
        size = disk_device.image_size(10 << 20, 4 << 20)
        self.assertEqual(size % (1 << 20), 0)
        self.assertGreaterEqual(size, (10 << 20) + (4 << 20) + disk_device.SLACK)

    def test_refuses_an_image_bigger_than_the_lab_keeps(self):
        with self.assertRaises(ValueError):
            disk_device.image_size(10 << 20, disk_device.LARGEST)


class Filler(unittest.TestCase):
    """A volume of 1 MB with 4 KB blocks, whose free room is what the filler and the other files leave."""

    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder))
        self.capacity, self.block, self.extra = 1 << 20, 4096, 0
        patcher = mock.patch.object(disk_device, "room", side_effect=self.room)
        patcher.start()
        self.addCleanup(patcher.stop)

    def room(self, path):
        filler = self.folder / disk_device.FILLER
        size = filler.stat().st_size if filler.exists() else 0
        taken = -(-size // self.block) * self.block + self.extra
        return dict(free=max(self.capacity - taken, 0), size=self.capacity, block=self.block)

    def test_fills_to_nothing_left(self):
        self.assertEqual(disk_device.fill(self.folder, 0)["free"], 0)

    def test_leaves_what_is_asked_to_the_block(self):
        self.assertEqual(disk_device.fill(self.folder, 300_000)["free"], 300_000 - 300_000 % self.block)
        self.assertEqual(disk_device.fill(self.folder, 512 << 10)["free"], 512 << 10)  # cut back
        self.assertEqual(disk_device.fill(self.folder, 0)["free"], 0)                  # and grown again

    def test_asks_again_when_something_else_took_a_block(self):
        disk_device.fill(self.folder, 64 << 10)
        self.extra = self.block
        self.assertEqual(disk_device.fill(self.folder, 64 << 10)["free"], 64 << 10)

    def test_says_when_the_volume_cannot_give_that_much(self):
        self.extra = 900 << 10
        with self.assertRaises(disk_device.TooSmall):
            disk_device.fill(self.folder, 512 << 10)


class Order(unittest.TestCase):
    """The order of what is done to a device and its app, with every tool of the Mac and the device replaced."""

    def setUp(self):
        self.folder = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder))
        self.calls, self.running, self.mounts = [], True, {}
        self.home = self.folder / "Containers/Data/Application/C0FFEE"
        (self.home / "Documents").mkdir(parents=True)
        (self.home / disk_device.METADATA).write_bytes(plistlib.dumps({"MCMMetadataIdentifier": "app.room"}))
        for name, value in (("RECORDS", self.folder / "records"), ):
            patcher = mock.patch.object(disk_device, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for target, name, effect in ((disk_device.xctest, "simctl", self.simctl), (disk_device, "tool", self.tool),
                                     (disk_device, "fill", lambda volume, left: dict(free=left, size=8 << 20, block=4096)),
                                     (disk_device, "copy_attributes", lambda source, target: []),
                                     (disk_device, "staging", lambda udid, bundle: self.folder / "staging"),
                                     (disk_device, "room", lambda path: dict(free=123, size=456, block=4096)),
                                     (disk_device.os, "sync", lambda: None)):
            patcher = mock.patch.object(target, name, side_effect=effect)
            patcher.start()
            self.addCleanup(patcher.stop)

    def simctl(self, *arguments, limit=300):
        self.calls.append(("simctl",) + arguments[:1])
        if arguments[0] == "get_app_container":
            return answered(f"{self.home}\n")
        if arguments[0] == "terminate":
            was, self.running = self.running, False
            return answered(returncode=0 if was else 3)
        if arguments[0] == "list":
            return answered(json.dumps({"devices": {"iOS": [{"udid": "UDID", "name": "Phone", "state": "Booted"}]}}))
        return answered()

    def tool(self, command, limit=300):
        name, verb = pathlib.Path(command[0]).name, command[1] if len(command) > 1 else ""
        self.calls.append((name, verb) + (("readonly",) if "-readonly" in command else ()))
        if name == "hdiutil" and verb == "create":
            pathlib.Path(command[-1]).write_bytes(b"image")
        elif name == "hdiutil" and verb == "attach":
            self.mounts[command[-1]] = command[-2]
        elif name == "umount":
            self.mounts = {image: point for image, point in self.mounts.items() if point != command[-1]}
        elif name == "hdiutil" and verb == "info":
            return answered(plistlib.dumps({"images": [{"image-path": image, "system-entities": [{"mount-point": point, "dev-entry": "/dev/disk9"}]}
                                                       for image, point in self.mounts.items()]}).decode())
        return answered()

    def test_full_ends_the_app_puts_its_container_on_a_volume_and_opens_it_again(self):
        done = disk_device.change("Phone", "app.room", ["full"])
        self.assertEqual(done["changed"]["ended"], True)
        self.assertEqual(done["changed"]["reopened"], True)
        self.assertEqual([call for call in self.calls if call[0] != "simctl" or call[1] != "list"],
                         [("simctl", "get_app_container"), ("simctl", "terminate"), ("hdiutil", "create"),
                          ("hdiutil", "attach"), ("ditto", str(self.home)), ("hdiutil", "info"), ("umount", str(self.folder / "staging")),
                          ("hdiutil", "detach"), ("hdiutil", "attach"), ("simctl", "launch"), ("hdiutil", "info")])
        self.assertEqual(list(self.mounts.values()), [str(self.home)])
        record = json.loads((self.folder / "records/UDID/app.room.json").read_text())
        self.assertEqual((record["state"], record["left"], record["container"]), ("attached", 0, str(self.home)))
        self.assertEqual(done["now"]["disk"], "free")       # the stand-in room says 123 bytes

    def test_more_room_while_it_is_on_its_own_volume_leaves_the_app_running(self):
        disk_device.change("Phone", "app.room", ["full"])
        self.running, self.calls = True, []
        done = disk_device.change("Phone", "app.room", ["free", "4M"])
        self.assertEqual(done["changed"]["ended"], False)
        self.assertNotIn(("simctl", "terminate"), self.calls)
        self.assertTrue(self.running)

    def test_normal_ends_the_app_and_copies_the_volume_back(self):
        disk_device.change("Phone", "app.room", ["full"], reopen=False)
        (self.folder / "staging").mkdir(exist_ok=True)
        (self.folder / "staging" / "Documents").mkdir(exist_ok=True)
        (self.folder / "staging" / disk_device.FILLER).write_text("filler")
        (self.folder / "staging" / disk_device.METADATA).write_bytes(plistlib.dumps({"MCMMetadataIdentifier": "app.room"}))
        self.running, self.calls = True, []
        done = disk_device.change("Phone", "app.room", ["normal"])
        self.assertEqual(done["changed"]["ended"], True)
        made = [call for call in self.calls if call[0] != "simctl" or call[1] in ("terminate", "launch")]
        self.assertEqual(made[:6], [("hdiutil", "info"), ("simctl", "terminate"), ("hdiutil", "info"), ("umount", str(self.home)), ("hdiutil", "detach"),
                                    ("hdiutil", "attach", "readonly")])
        copied = [call[1] for call in made if call[0] == "ditto"]
        self.assertEqual(sorted(pathlib.Path(path).name for path in copied), [disk_device.METADATA, "Documents"])
        self.assertIn(("simctl", "launch"), made)
        self.assertEqual(self.mounts, {})
        self.assertFalse((self.folder / "records/UDID/app.room.json").exists())
        self.assertEqual(done["now"]["disk"], "normal")

    def test_more_than_an_image_may_hold_is_refused_before_the_app_is_ended(self):
        disk_device.change("Phone", "app.room", ["full"], reopen=False)
        self.running, self.calls = True, []
        with mock.patch.object(disk_device, "fill", side_effect=disk_device.TooSmall("no room")):
            with self.assertRaises(ValueError):
                disk_device.change("Phone", "app.room", ["free", "200M"])
        self.assertTrue(self.running)
        self.assertNotIn(("umount", str(self.home)), self.calls)
        self.assertTrue((self.folder / "records/UDID/app.room.json").exists())

    def test_an_app_uninstalled_on_its_own_volume_leaves_nothing(self):
        disk_device.change("Phone", "app.room", ["full"], reopen=False)
        record = disk_device.disk("UDID", "app.room")
        # What the uninstall leaves: the volume emptied, and under it the folder as it was.
        with mock.patch.object(disk_device, "owner", side_effect=[None, "app.room"]):
            done = disk_device.back("UDID", "app.room", record)
        self.assertTrue(done["uninstalled"])
        self.assertFalse(self.home.exists())
        self.assertNotIn(("hdiutil", "attach", "readonly"), self.calls)

    def test_a_device_that_is_not_running_is_refused_unless_it_is_given_back(self):
        with mock.patch.object(disk_device.xctest, "simctl", side_effect=lambda *a, limit=300: answered(
                json.dumps({"devices": {"iOS": [{"udid": "UDID", "name": "Phone", "state": "Shutdown"}]}}))):
            with self.assertRaises(ValueError):
                disk_device.change("Phone", "app.room", ["full"])
            self.assertEqual(disk_device.find("Phone", running=False), ("UDID", "Shutdown"))


class Judge(unittest.TestCase):
    def said(self, free, size, lines):
        keys = {key: {"value": free} for key in ("available", "important", "opportunistic")} | {"total": {"value": size}}
        return dict(statfs=dict(free=free, size=size), keys=keys, lines=lines)

    def test_a_full_disk_is_seen_in_every_way(self):
        said = self.said(0, 8 << 20, ["write(2) 1 MB: open: No space left on device (28)", "Data.write 1 MB: NSCocoaErrorDomain 640, NSPOSIXErrorDomain 28",
                                      "SQLite 1 MB: unable to open database file (14)", "download: NSPOSIXErrorDomain 28"])
        self.assertTrue(all(disk_device.judge("full", said, dict(size=8 << 20)).values()))

    def test_a_key_that_does_not_follow_the_volume_is_caught(self):
        said = self.said(0, 8 << 20, [])
        said["keys"]["important"]["value"] = 5 << 30
        self.assertFalse(disk_device.judge("full", said, dict(size=8 << 20))["keysFollowStatfs"])


if __name__ == "__main__":
    unittest.main()
