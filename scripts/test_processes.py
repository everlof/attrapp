"""The catalog of processes, launchd's log of a device, and whose CoreSimulator's helpers on the Mac are (TODO T57).
Nothing here runs the Mac's tools: the logs and launch jobs are files written here, and the processes are given."""
import json
import os
import pathlib
import plistlib
import re
import sys
import tempfile
import unittest
from unittest import mock

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parents[1] / folder) for folder in ("device", "experiments")]

import processes

STARTED = ("2026-12-09 07:02:04.083779 (system/com.apple.logd [94745]) <Notice>: Successfully spawned logd[94745] because ipc (socket)\n"
           "2026-12-09 07:02:04.085009 (user/501/com.apple.backboardd [94749]) <Notice>: Successfully spawned backboardd[94749] because speculative\n"
           "2026-12-09 07:02:04.440080 (system/com.apple.logd_helper) <Notice>: launching: ipc (mach)\n")
ENDED = ("2026-12-09 07:02:44.362010 (user/501/UIKitApplication:dev.scratch.simulacrum.fetch.uitests.xctrunner[327a][rb-legacy] [96572]) <Notice>: "
         "exited due to exit(0), ran for 13035ms\n"
         "2026-12-09 07:02:45.575268 (system/com.apple.notifyd [94755]) <Notice>: signaled service: Killed: 9\n"
         "2026-12-09 07:02:45.575290 (system/com.apple.notifyd [94755]) <Notice>: exited due to SIGKILL | sent by SpringBoard[94753], ran for 41001ms\n")


class LaunchdLog(unittest.TestCase):
    def test_starts_and_ends_with_their_reasons(self):
        found = processes.events((STARTED + ENDED).splitlines())
        self.assertEqual([(e["event"], e["pid"]) for e in found], [("started", 94745), ("started", 94749), ("ended", 96572), ("ended", 94755)])
        self.assertEqual((found[0]["name"], found[0]["label"], found[0]["reason"]), ("logd", "com.apple.logd", "ipc (socket)"))
        self.assertEqual(found[1]["reason"], "speculative")
        self.assertEqual(found[2]["label"], "UIKitApplication:dev.scratch.simulacrum.fetch.uitests.xctrunner[327a][rb-legacy]")
        self.assertEqual((found[2]["how"], found[2]["ranSeconds"]), ("exit(0)", 13.0))
        self.assertEqual((found[3]["how"], found[3]["ranSeconds"]), ("SIGKILL | sent by SpringBoard[94753]", 41.0))
        self.assertAlmostEqual(found[1]["at"] - found[0]["at"], 0.00123, places=5)

    def test_every_reason_launchd_gives_is_explained(self):
        for reason in ("speculative", "ipc (mach)", "launch job demand", "ipc (socket)", "event publisher", "xpc event", "interval"):
            self.assertIn(reason, processes.REASONS)

    def test_a_log_is_read_as_it_grows_and_again_once_rotated(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(processes, "log_folder", return_value=pathlib.Path(folder)):
            log = pathlib.Path(folder) / "launchd.log"
            (pathlib.Path(folder) / "launchd.log.1").write_text(ENDED.splitlines()[0] + "\n")
            log.write_text(STARTED + ENDED.splitlines()[1][:40])                    # the last line still being written
            reader = processes.Log("UDID")
            self.assertEqual([e["pid"] for e in reader.new()], [96572, 94745, 94749])  # the older log first
            self.assertEqual(reader.new(), [])
            with log.open("a") as handle:
                handle.write(ENDED.splitlines()[1][40:] + "\n" + ENDED.splitlines()[2] + "\n")
            self.assertEqual([(e["event"], e["pid"]) for e in reader.new()], [("ended", 94755)])
            log.unlink()
            log.write_text(STARTED.splitlines()[0] + "\n")                         # launchd began a new log
            self.assertEqual([e["pid"] for e in reader.new()], [94745])

    def test_a_device_without_a_log_has_no_events(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(processes, "log_folder", return_value=pathlib.Path(folder) / "gone"):
            self.assertEqual(processes.Log("UDID").new(), [])


class LaunchJobs(unittest.TestCase):
    def test_what_a_job_says_of_its_program(self):
        with tempfile.TemporaryDirectory() as root:
            daemons = pathlib.Path(root) / "System/Library/LaunchDaemons"
            daemons.mkdir(parents=True)
            (daemons / "a.plist").write_bytes(plistlib.dumps({
                "Label": "com.apple.iconservices.iconservicesagent", "Program": "/System/Library/CoreServices/iconservicesagent",
                "MachServices": {"com.apple.iconservices": True}, "EnablePressuredExit": True, "RunAtLoad": False}))
            (daemons / "b.plist").write_bytes(plistlib.dumps({
                "Label": "com.apple.backboardd", "ProgramArguments": ["/usr/libexec/backboardd"], "KeepAlive": True,
                "LaunchEvents": {"com.apple.notifyd.matching": {}}}))
            (daemons / "c.plist").write_bytes(plistlib.dumps({"Program": "/usr/libexec/nolabel"}))
            found = processes.jobs(root)
        self.assertEqual(sorted(found), ["backboardd", "iconservicesagent"])
        self.assertEqual(found["iconservicesagent"][0], dict(label="com.apple.iconservices.iconservicesagent", folder="daemon", starts=[],
                                                              services=["com.apple.iconservices"], events=[], idleExit=True))
        self.assertEqual(found["backboardd"][0]["starts"], ["KeepAlive"])
        self.assertEqual(found["backboardd"][0]["events"], ["com.apple.notifyd.matching"])


class Owners(unittest.TestCase):
    """A device's render server and Metal hosts start just before its launchd_sim; nothing else says whose they are."""

    def setUp(self):
        import empty_device
        self.tool = empty_device

    def everything(self):
        one, two = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
        devices = "/Users/someone/Library/Developer/CoreSimulator/Devices"
        listed = {
            10: (1, "SimRenderServer", "/x/SimRenderServer"), 11: (1, "SimMetalHost", "/x/SimMetalHost"),
            12: (1, "SimMetalHost", "/x/SimMetalHost"), 13: (1, "SimMetalHost", "/x/SimMetalHost"),
            14: (1, "launchd_sim", f"launchd_sim {devices}/{one}/data/var/run/launchd_bootstrap.plist"),
            20: (1, "SimRenderServer", "/x/SimRenderServer"), 21: (1, "SimMetalHost", "/x/SimMetalHost"),
            24: (1, "launchd_sim", f"launchd_sim {devices}/{two}/data/var/run/launchd_bootstrap.plist"),
            30: (1, "SimRenderServer", "/x/SimRenderServer"),                       # a device that is shut down again
            40: (1, "SimAudioProcessorService", "/x/SimAudioProcessorService"),
            50: (1, "backboardd", "/x/backboardd"),
        }
        starts = {10: 100.00, 11: 100.13, 12: 100.13, 13: 100.14, 14: 100.21, 20: 500.0, 21: 500.1, 24: 500.2, 30: 900.0, 40: 950.0}
        return listed, starts.get, one, two

    def test_helpers_go_to_the_device_that_booted_just_after_them(self):
        listed, start, one, two = self.everything()
        whose = self.tool.owners(listed, start)
        self.assertEqual({pid: whose[pid] for pid in (10, 11, 12, 13)}, dict.fromkeys((10, 11, 12, 13), one))
        self.assertEqual((whose[20], whose[21]), (two, two))
        self.assertIsNone(whose[30])
        self.assertNotIn(50, whose)
        self.assertNotIn(14, whose)

    def test_a_helper_started_when_wanted_is_a_device_s_only_when_one_runs(self):
        listed, start, one, two = self.everything()
        self.assertIsNone(self.tool.owners(listed, start)[40])
        alone = {pid: row for pid, row in listed.items() if pid not in (20, 21, 24)}
        self.assertEqual(self.tool.owners(alone, start)[40], one)


class Level(unittest.TestCase):
    """CoreSimulator writes a list of launch jobs that are off for every device; a whole one's turns none of them off."""

    def level(self, switches):
        import monitor
        with tempfile.TemporaryDirectory() as folder:
            path = pathlib.Path(folder) / "disabled.plist"
            if switches is not None:
                path.write_bytes(plistlib.dumps(switches))
            with mock.patch("light_device.state", return_value=None), mock.patch("light_device.switches", return_value=path), \
                    mock.patch("light_device.slim_jobs", return_value=["com.apple.nanonewscd", "com.apple.tipsd"]):
                return monitor.level("EE3ACB73-38B0-407B-A92A-A886160A3B6C", pathlib.Path(folder))

    def test_a_list_that_turns_nothing_off_is_a_whole_device(self):
        self.assertEqual(self.level({"com.apple.nanonewscd": False, "com.apple.companionmessagesd": False}), "whole")

    def test_a_list_that_turns_the_labs_jobs_off_is_slim(self):
        self.assertEqual(self.level({"com.apple.nanonewscd": True, "com.apple.tipsd": True}), "slim")

    def test_no_list_or_a_broken_one_is_a_whole_device(self):
        self.assertEqual(self.level(None), "whole")
        self.assertEqual(self.level(["not", "a", "dictionary"]), "whole")


class Catalog(unittest.TestCase):
    def test_each_entry_says_where_it_runs_what_it_is_and_why(self):
        entries = json.loads(processes.CATALOG.read_text(encoding="utf-8"))["processes"]
        names = [entry["name"] for entry in entries]
        self.assertEqual(len(names), len(set(names)), "a process is in the catalog twice")
        for entry in entries:
            with self.subTest(entry["name"]):
                self.assertIn(entry["where"], ("device", "mac"))
                for field in ("brief", "detail", "runs"):
                    self.assertTrue(entry.get(field, "").strip(), f"{field} is empty")
                self.assertLessEqual(len(entry["brief"]), 140, "a brief is one line")

    @unittest.skipUnless((pathlib.Path(__file__).resolve().parents[1] / "docs/knowledge").is_dir(),
                         "the lab's notes, which most sources are, stay in its own repository")
    def test_its_sources_are_in_the_repository(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        for entry in json.loads(processes.CATALOG.read_text(encoding="utf-8"))["processes"]:
            for source in entry.get("sources", ()):
                path = source.split(":")[0].split(" ")[0]
                if re.search(r"\.(md|py|m|json|swift)$", path):
                    with self.subTest(entry["name"], source=source):
                        self.assertTrue((root / path).exists() or path.startswith(("TODO.md", "LOG.md")), path)

    def test_a_name_is_found_by_its_prefix(self):
        with mock.patch.object(processes, "_catalog", {"SimMetalHost": dict(name="SimMetalHost"),
                                                       "an app": dict(name="an app", prefixes=["UIKitApplication:"])}):
            self.assertEqual(processes.known("SimMetalHost")["name"], "SimMetalHost")
            self.assertEqual(processes.known("UIKitApplication:dev.app[1]")["name"], "an app")
            self.assertIsNone(processes.known("nothing"))


class Pages(unittest.TestCase):
    """A name is anyone's to choose: in a page's data it stays a name, and ends no element of the page."""
    NAME = "iPhone</script><script>alert(1)</script><!-- & \u2028"

    def given(self, text, start):
        """The script's data as the browser would get it: the text from `start` to the line's end."""
        self.assertEqual(text.count("</script>"), 1, "the data ended the page's script element")
        self.assertNotIn("<!--", text)
        return json.loads(text.split(start, 1)[1].split("\n", 1)[0].rstrip(";"))

    def test_the_monitors_snapshot_keeps_a_devices_name_inside_its_script(self):
        import monitor
        data = dict(at=0, devices=[dict(name=self.NAME)])
        self.assertEqual(self.given(monitor.page(data), "const GIVEN = "), data)

    def test_the_catalogs_page_keeps_a_name_inside_its_script(self):
        with mock.patch.object(processes, "catalog", return_value={"x": dict(name=self.NAME, where="device")}):
            self.assertEqual(self.given(processes.page(), "const ENTRIES = "), [dict(name=self.NAME, where="device")])


if __name__ == "__main__":
    unittest.main()
