"""A bundle sent to the project's collector, with curl played here: nothing leaves the Mac."""
import contextlib
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import health
import journal
import settings
import simulacrum
import stats


class BundleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = pathlib.Path(temporary.name).resolve()
        # The settings as the repository has them, which the command's parser reads, with the collector of a test's own.
        self.settings = dict(json.loads(settings.SHARED.read_text()), stats=dict(send=False, to="https://collector.example/report"))
        for target, name, value in ((journal, "PLACES", [self.root / "journal"]), (settings, "SHARED", self.root / "settings.json"),
                                    (settings, "LOCAL", self.root / "settings.local.json"), (health, "installation", lambda: "00112233aabbccdd"),
                                    (health, "model", lambda: "MacBookPro18,2")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        settings.SHARED.write_text(json.dumps(self.settings))
        self.zip = self.root / "attrapp-bundle.zip"
        self.zip.write_bytes(b"PK\x03\x04 the zip")

    def test_a_bundle_goes_with_curl_to_the_collectors_bundle_address_and_its_code_comes_back(self):
        answer = subprocess.CompletedProcess([], 0, '{"code":"K7QM-2XPB","days":30,"bytes":2097152}\n\n201', "")
        with mock.patch.object(stats.subprocess, "run", return_value=answer) as curl:
            sent = stats.send_bundle(self.zip, "f0adad9")
        command = curl.call_args.args[0]
        self.assertEqual((command[0], command[-1]), ("/usr/bin/curl",
                         "https://collector.example/bundle?installation=00112233aabbccdd&commit=f0adad9&model=MacBookPro18%2C2"))
        self.assertIn(f"@{self.zip}", command)
        self.assertIn("Content-Type: application/zip", command)
        self.assertEqual((sent["sent"], sent["code"], sent["days"], sent["megabytes"]), (True, "K7QM-2XPB", 30, 2.0))
        self.assertIn("K7QM-2XPB", sent["next"])

    def test_a_refused_bundle_says_why(self):
        for answer, why in ((subprocess.CompletedProcess([], 0, "too large for a bundle\n\n413", ""), "413 too large for a bundle"),
                            (subprocess.CompletedProcess([], 7, "\n000", "Failed to connect"), "Failed to connect"),
                            (subprocess.CompletedProcess([], 0, "not json\n201", ""), "201 not json")):
            with mock.patch.object(stats.subprocess, "run", return_value=answer):
                sent = stats.send_bundle(self.zip)
            self.assertFalse(sent["sent"])
            self.assertIn(why, sent["why"])

    def test_nothing_goes_where_no_collector_is_named(self):
        settings.SHARED.write_text(json.dumps(dict(self.settings, stats=dict(send=False, to=None))))
        with mock.patch.object(stats.subprocess, "run") as curl:
            self.assertFalse(stats.send_bundle(self.zip)["sent"])
        curl.assert_not_called()

    def run_attrapp(self, *arguments):
        printed = io.StringIO()
        with mock.patch.object(sys, "argv", ["attrapp", *arguments]), contextlib.redirect_stdout(printed):
            simulacrum.main()
        return json.loads(printed.getvalue())

    def test_health_sends_the_bundle_it_made_only_when_asked_and_never_shows_it_in_finder_then(self):
        made = dict(file=str(self.zip), megabytes=0.0, attrapp=dict(commit="f0adad9"), next="Send the file to whoever asked for it.")
        sent = dict(sent=True, code="K7QM-2XPB", next="Put the code K7QM-2XPB in the issue.")
        with mock.patch.object(health, "bundle", return_value=dict(made)), mock.patch.object(stats, "send_bundle", return_value=sent) as send, \
                mock.patch.object(simulacrum.subprocess, "run") as finder:
            found = self.run_attrapp("health", "--bundle", str(self.root), "--send")
        send.assert_called_once_with(str(self.zip), "f0adad9")
        finder.assert_not_called()
        self.assertEqual((found["sent"]["code"], found["next"]), ("K7QM-2XPB", "Put the code K7QM-2XPB in the issue."))
        with mock.patch.object(health, "bundle", return_value=dict(made)), mock.patch.object(stats, "send_bundle") as send:
            self.run_attrapp("health", "--bundle", str(self.root))
        send.assert_not_called()
        with self.assertRaisesRegex(SystemExit, "--bundle --send"), contextlib.redirect_stderr(io.StringIO()):
            self.run_attrapp("health", "--send")


if __name__ == "__main__":
    unittest.main()
