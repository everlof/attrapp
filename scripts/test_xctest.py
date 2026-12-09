"""The lab's almost-empty device as the journeys boot it (experiments/xctest_device.py, TODO T35): what is said when
its home-screen process does not come up. Nothing here runs a Mac tool."""
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import xctest_device


class NotUp(unittest.TestCase):
    def setUp(self):
        self.booted = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.booted)
        patcher = mock.patch.object(xctest_device, "BOOTED", self.booted)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.said = self.booted / "home.ndjson"

    def test_what_the_process_wrote_is_said_first(self):
        self.said.write_text('{"step": "started"}\nnot a line of JSON\n{"step": "keyboard"}\n')
        self.assertEqual(xctest_device.not_up("U", self.said), "started, keyboard")

    def test_where_it_wrote_nothing_the_devices_launchd_says_why(self):
        self.said.write_text("")
        log = self.booted / "com.apple.CoreSimulator.SimDevice.U/launchd.log"
        log.parent.mkdir()
        label = xctest_device.tool.HOME_IDENTIFIER
        log.write_text(f"2026-12-09 15:43:18.427634 (user/501/{label}) <Warning>: The endpoint \"x\" defined in plist already exists\n"
                       f"2026-12-09 15:43:18.440929 (user/501/{label} [47215]) <Error>: Service could not initialize: Unable to create"
                       " stdout directory (//evidence/x/home.ndjson), error 0x1e - Read-only file system\n"
                       "2026-12-09 15:43:18.441000 (user/501/com.apple.other [12]) <Error>: another job's\n")
        said = xctest_device.not_up("U", self.said)
        self.assertTrue(said.startswith("it wrote nothing; the device's launchd: Service could not initialize: Unable to create"
                                        " stdout directory"), said)
        self.assertNotIn("another job's", said)

    def test_without_the_devices_log_it_says_it_has_nothing(self):
        self.assertEqual(xctest_device.not_up("U", self.said), "it wrote nothing; the device's launchd: nothing of its job")


if __name__ == "__main__":
    unittest.main()
