#!/usr/bin/env python3
"""`attrapp camera on|off DEVICE` (experiments/camera_device.py `turn`): the camera library put into a light device's
apps and its host started, and both taken away again. Nothing here runs the Mac's tools."""
import json
import pathlib
import shutil
import signal
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import camera_device


class Turn(unittest.TestCase):
    def setUp(self):
        self.devices = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.devices)
        self.library = camera_device.ROOT / "build" / "camera-x" / camera_device.LIBRARY
        for patch in (mock.patch.object(camera_device.xctest, "SIMULATORS", self.devices),
                      mock.patch.object(camera_device, "newest_library", return_value=self.library),
                      mock.patch.object(camera_device.subprocess, "run"), mock.patch.object(camera_device.subprocess, "Popen")):
            patch.start()
            self.addCleanup(patch.stop)

    def folder(self, udid):
        made = self.devices / udid / "data/Library/attrapp/insert"
        made.mkdir(parents=True)
        return made

    def test_on_puts_the_library_into_the_apps_and_starts_a_host_where_none_runs(self):
        self.folder("U")
        with mock.patch.object(camera_device.xctest, "insert", return_value=True) as insert, \
                mock.patch.object(camera_device, "sources", side_effect=[None, {"back": "pattern", "front": "pattern"}]), \
                mock.patch.object(camera_device, "start_newest", return_value=4321) as start:
            done = camera_device.turn("U", True)
        insert.assert_called_once_with("U", self.library)
        self.assertEqual(start.call_args.args, (5820, "pattern"))
        self.assertEqual(done["host"], {"port": 5820, "started": 4321, "shows": {"back": "pattern", "front": "pattern"}})
        self.assertTrue(done["on"])
        self.assertEqual(json.loads(camera_device.held_host("U").read_text()), {"pid": 4321, "port": 5820})

    def test_on_uses_a_host_that_runs_already_and_starts_none(self):
        self.folder("U")
        with mock.patch.object(camera_device.xctest, "insert", return_value=True), \
                mock.patch.object(camera_device, "sources", return_value={"back": "qr:hello", "front": "pattern"}), \
                mock.patch.object(camera_device, "start_newest") as start:
            done = camera_device.turn("U", True)
        start.assert_not_called()
        self.assertEqual(done["host"]["started"], None)
        self.assertFalse(camera_device.held_host("U").exists())

    def test_a_device_without_a_folder_of_libraries_gets_nothing_and_no_host(self):
        with mock.patch.object(camera_device.xctest, "insert", return_value=False), \
                mock.patch.object(camera_device, "start_newest") as start:
            done = camera_device.turn("W", True)
        self.assertFalse(done["on"])
        self.assertIn("no folder of libraries", done["inApps"])
        start.assert_not_called()

    def test_another_port_is_refused_since_the_apps_library_asks_5820(self):
        with self.assertRaises(ValueError):
            camera_device.turn("U", True, port=5830)

    def test_off_takes_the_library_out_and_stops_the_host_on_started_once_no_device_has_the_camera(self):
        link = self.folder("U") / camera_device.LIBRARY
        link.symlink_to(self.library)
        camera_device.held_host("U").parent.mkdir(parents=True)
        camera_device.held_host("U").write_text(json.dumps({"pid": 4321, "port": 5820}))
        with mock.patch.object(camera_device, "is_host", return_value=True), mock.patch.object(camera_device.os, "kill") as kill, \
                mock.patch.object(camera_device, "sources", return_value=None):
            done = camera_device.turn("U", False)
        self.assertFalse(link.is_symlink())
        kill.assert_called_once_with(4321, signal.SIGTERM)
        self.assertEqual(done["hostStopped"], 4321)
        self.assertFalse(camera_device.held_host("U").exists())

    def test_off_leaves_the_host_while_another_device_has_the_camera(self):
        link = self.folder("U") / camera_device.LIBRARY
        link.symlink_to(self.library)
        (self.folder("V") / camera_device.LIBRARY).symlink_to(self.library)
        camera_device.held_host("U").parent.mkdir(parents=True)
        camera_device.held_host("U").write_text(json.dumps({"pid": 4321, "port": 5820}))
        with mock.patch.object(camera_device, "is_host", return_value=True), mock.patch.object(camera_device.os, "kill") as kill, \
                mock.patch.object(camera_device, "sources", return_value={"back": "pattern"}):
            done = camera_device.turn("U", False)
        kill.assert_not_called()
        self.assertFalse(link.is_symlink())
        self.assertIsNone(done["hostStopped"])
        self.assertIn("1", done["hostLeft"])

    def test_a_process_number_given_again_is_not_taken_for_the_host(self):
        with mock.patch.object(camera_device.os, "kill"), \
                mock.patch.object(camera_device.subprocess, "run", return_value=mock.Mock(stdout="/usr/libexec/somethingelse\n")):
            self.assertFalse(camera_device.is_host(4321))
        with mock.patch.object(camera_device.os, "kill"), \
                mock.patch.object(camera_device.subprocess, "run", return_value=mock.Mock(stdout=f"/b/{camera_device.HOST}\n")):
            self.assertTrue(camera_device.is_host(4321))
        with mock.patch.object(camera_device.os, "kill", side_effect=ProcessLookupError):
            self.assertFalse(camera_device.is_host(4321))


if __name__ == "__main__":
    unittest.main()
