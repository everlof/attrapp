"""`attrapp health`: what the journal shows of how attrapp gets on, and above all that a report, which may leave the
Mac, holds counts and listed words and nothing the journal or the Mac said in its own words. No test here reads the
real journal, asks the Mac anything or runs a program."""
import json
import pathlib
import plistlib
import tempfile
import time
import unittest
import zipfile
from unittest import mock

import health
import journal

# What must never be in a report: a person's folder, a project, an app, a device and a session, as a journal has them.
SECRETS = ("/Users/somebody", "secret-project", "com.example.banking", "Somebody's iPhone", "0A1B2C3D-0000-4000-8000-00000000BEEF", "session-4711",
           "my-own-wrapper", "SecretTool", "token=hunter2")


def call(*words, answer="simulator", **more):
    at = time.time() - 60
    made = dict(call="c", time=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(at)) + ".000+00:00", at=at, pid=4242,
                asked=["simctl", *words], answer=answer, seconds=0.002, folder="/Users/somebody/secret-project",
                session={"AI_AGENT": "claude-code_2-1-304_agent", "CLAUDE_CODE_SESSION_ID": "session-4711"},
                by=[dict(pid=1, name="zsh"), dict(pid=2, name="claude", program="/Users/somebody/bin/claude")])
    made.update(more)
    if answer is None:
        del made["answer"]
    return made


def gathered(found, around=None, installed=True, first=True, booted=(), here=True, runtimes=("iOS 27.2",)):
    status = dict(standIn="/Users/somebody/.local/bin/xcrun" if installed else None, xcrunOnPath="/usr/bin/xcrun", override=False, route="preview",
                  light="empty", journal=dict(on=True))
    return dict(hours=24.0, calls=found, around=around, choices=journal.choices(found), booted=list(booted),
                standIn=dict(installed=installed, firstOnPath=installed and first, thisCopy=installed and here, journal=True, days=3.5, since=None,
                             status=status),
                machine=dict(attrapp=dict(commit="3185c90", date="2026-12-09", changed=False),
                             mac=dict(macOS="26.7.2", model="MacBookPro18,2", memoryGB=64, cores=10, xcode="27.2 of /Users/somebody", runtimes=list(runtimes))))


class ReportTests(unittest.TestCase):
    def report(self, data):
        with mock.patch.object(health, "installation", return_value="00112233aabbccdd"):
            return health.report(data=data)

    def test_a_report_holds_counts_and_listed_words_and_nothing_of_the_macs_own(self):
        device = "0A1B2C3D-0000-4000-8000-00000000BEEF"
        found = [
            call("create", "Somebody's iPhone", "iPhone 18 Pro", answer="light", device=device, light="empty", name="Somebody's iPhone"),
            call("install", device, "/Users/somebody/secret-project/build/Banking.app"),
            call("launch", device, "com.example.banking", "token=hunter2", answer="failed", code=1,
                 said="attrapp: com.example.banking is not installed on Somebody's iPhone"),
            call("spawn", device, "/Users/somebody/bin/SecretTool", "--flag", answer="unsupported", code=1, said="attrapp: `simctl spawn SecretTool` needs the Simulator"),
            call("spawn", device, "launchctl", "print", "system", answer="unsupported", code=1),
            call("frobnicate", "/Users/somebody/secret-project"),
            call("boot", device, answer="crashed", said="KeyError('Somebody\\'s iPhone')"),
            call("boot", device, answer="made up by /Users/somebody"),
            call("list", session={}, by=[dict(pid=1, name="zsh"), dict(pid=2, name="my-own-wrapper")]),
            call("list", session={}, by=[dict(pid=1, name="-zsh")]),
        ]
        around = dict(since="12-08 10:00", programs={"simctl": 9, "SecretTool": 3, "xcodebuild": 2},
                      simctl=dict(connected=9, throughTheStandIn=7, around=2, aroundFor={"Somebody's iPhone": 2}),
                      boots={"simctl around it": 1, "SecretTool": 1}, shutdowns={})
        booted = [dict(name="Somebody's iPhone", level="empty", megabytes=512.4, processes=31, model="iPhone 18 Pro", runtime="iOS 27.2"),
                  dict(name="Another", level="made up", megabytes=6100, processes=210, model="secret-project device", runtime="/Users/somebody")]
        made = self.report(gathered(found, around, booted=booted))
        text = json.dumps(made, ensure_ascii=False)
        for secret in SECRETS:
            self.assertNotIn(secret, text)
        self.assertNotIn("/Users", text)
        self.assertEqual(made["calls"]["total"], 10)
        self.assertEqual(made["calls"]["commands"]["other"]["calls"], 1)             # the command simctl does not have
        self.assertEqual(made["calls"]["answers"]["other"], 1)                       # and the answer the stand-in does not give
        self.assertEqual(made["calls"]["crashes"], {"KeyError": 1})
        self.assertEqual(made["calls"]["failed"], {"not installed": 1})
        self.assertEqual(made["calls"]["unsupportedSpawn"], {"launchctl": 1, "other": 1})
        self.assertEqual(made["calls"]["madeLight"], {"empty": 1})
        self.assertEqual(made["callers"], {"a shell": dict(calls=1, versions=[]), "claude-code": dict(calls=8, versions=["2.1"]),
                                           "other": dict(calls=1, versions=[])})
        self.assertEqual(made["coreSimulator"]["programs"], {"simctl": 9, "other": 3, "xcodebuild": 2})
        self.assertEqual(made["coreSimulator"]["boots"], {"other": 1, "simctl around it": 1})
        self.assertEqual(made["devices"]["ways"], {"light": 1})
        self.assertEqual(made["mac"]["xcode"], "other")                              # a version that was more than a version
        self.assertEqual([(device["level"], device["megabytes"], device["model"], device["runtime"]) for device in made["runningNow"]],
                         [("empty", 512, "iPhone 18 Pro", "iOS 27.2"), ("other", 6100, "other", "other")])
        self.assertEqual(made["installation"], "00112233aabbccdd")
        self.assertEqual(made["attrapp"], dict(commit="3185c90", date="2026-12-09", changed=False))

    def test_a_key_that_is_not_one_of_the_lists_words_is_refused(self):
        with self.assertRaises(ValueError):
            health.fit({"calls": {"/Users/somebody/secret-project": 1}})
        self.assertEqual(health.fit({"calls": {"boot": 1, "KeyError": 2}, "model": "Mac16,5", "runtime": "of /Users/somebody"}),
                         {"calls": {"boot": 1, "KeyError": 2}, "model": "Mac16,5", "runtime": "other"})

    def test_the_settings_in_a_report_are_switches_and_words(self):
        with mock.patch.object(health.settings, "value", return_value=dict(override=False, light="empty", sharedHeavy=2048, route="/Users/somebody")):
            made = self.report(gathered([]))
        self.assertEqual(made["settings"], dict(override=False, light="empty", sharedHeavy=2048, route="other"))

    def test_every_setting_of_the_stand_ins_has_a_place_in_a_report(self):
        # A setting added to settings.json is added to health.FIELDS, or a report says nothing of it.
        names = json.loads((pathlib.Path(health.settings.ROOT) / "settings.json").read_text())["simctl"]
        self.assertEqual(sorted(set(names) - health.FIELDS), [])

    def test_the_installations_number_is_made_once_and_kept(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(journal, "PLACES", [pathlib.Path(folder) / "journal"]):
            self.assertIsNone(health.installation(make=False))
            first = health.installation()
            self.assertRegex(first, r"^[0-9a-f]{16}$")
            self.assertEqual(health.installation(), first)


class WhoAndWhyTests(unittest.TestCase):
    def test_an_agent_is_told_by_its_product_and_version(self):
        self.assertEqual(health.agent(call("list")), ("claude-code", "2.1"))
        self.assertEqual(health.agent(call("list", session={}, by=[dict(pid=1, name="zsh"), dict(pid=2, name="codex")])), ("codex", None))
        self.assertEqual(health.agent(call("list", session={}, by=[dict(pid=1, name="zsh"), dict(pid=2, name="xcodebuild")])), ("xcode", None))
        self.assertEqual(health.agent(call("list", session={}, by=[dict(pid=1, name="bash")])), ("a shell", None))
        self.assertEqual(health.agent(call("list", session={}, by=[dict(pid=1, name="zsh"), dict(pid=2, name="my-own-wrapper")])), ("other", None))

    def test_a_refusal_as_simctl_would_refuse_is_not_a_fault_of_the_stand_ins(self):
        as_simctl = call("terminate", "booted", "com.example.banking", answer="failed", code=3,
                         said="An error was encountered processing the command (domain=NSPOSIXErrorDomain, code=3):")
        own = call("boot", "booted", answer="failed", code=1, said="attrapp: the shared device did not come up, so it cannot be served")
        sandbox = call("create", "A", "iPhone 18 Pro", answer="failed", code=1, said="this shell may not write /Users/somebody/x")
        python = call("boot", "booted", answer="failed", code=1, said="ValueError: settings.local.json is not valid JSON")
        self.assertEqual([health.failure(each) for each in (as_simctl, own, sandbox, python)],
                         ["as simctl does", "shared device did not come up", "sandbox", "error"])
        self.assertEqual([health.own_fault(each) for each in (as_simctl, own, sandbox, python)], [False, True, True, True])
        self.assertEqual(health.numbers([python])["failedErrors"], {"ValueError": 1})
        unanswered = call("boot", "booted", answer=None)
        unanswered["at"] = time.time() - 600
        self.assertTrue(health.own_fault(unanswered))
        self.assertTrue(health.refused(call("boot", "booted", answer="simulator", code=149)))
        self.assertFalse(health.own_fault(call("boot", "booted", answer="simulator", code=149)))


class FindingsTests(unittest.TestCase):
    def test_nothing_to_say_is_well(self):
        found = health.findings(data=gathered([call("list"), call("create", "A", "iPhone 18 Pro", answer="light", light="empty")]))
        self.assertEqual((found["verdict"], found["findings"]), ("well", []))
        self.assertEqual(found["calls"]["total"], 2)
        self.assertEqual((found["attrapp"]["commit"], found["attrapp"]["date"], found["mac"]["xcode"]), ("3185c90", "2026-12-09", "27.2 of /Users/somebody"))

    def test_no_stand_in_on_path_is_broken(self):
        self.assertEqual(health.findings(data=gathered([], installed=False))["verdict"], "broken")
        behind = health.findings(data=gathered([], first=False))
        self.assertEqual(behind["verdict"], "broken")
        self.assertIn("PATH finds /usr/bin/xcrun first", behind["findings"][0]["seen"])
        moved = health.findings(data=gathered([call("list")], here=False))
        self.assertEqual(moved["verdict"], "broken")
        self.assertIn("runs another copy of attrapp", moved["findings"][0]["seen"])

    def test_the_line_that_puts_the_stand_in_first_is_given_for_the_users_shell(self):
        # A line in ~/.zshenv alone is undone in Terminal, whose login shells run macOS's path_helper after it.
        with mock.patch.dict(health.os.environ, {"SHELL": "/bin/zsh"}):
            do = health.findings(data=gathered([], first=False))["findings"][0]["do"]
        self.assertIn('`export PATH="/Users/somebody/.local/bin:$PATH"`', do)
        self.assertIn("~/.zshenv", do)
        self.assertIn("~/.zprofile", do)
        self.assertIn("path_helper", do)
        with mock.patch.dict(health.os.environ, {"SHELL": "/bin/bash"}):
            self.assertIn("~/.bash_profile", health.findings(data=gathered([], first=False))["findings"][0]["do"])
        self.assertEqual(health.shown(pathlib.Path.home() / ".local/bin"), "$HOME/.local/bin")

    def test_a_mac_without_the_runtime_light_devices_run_on_is_worth_a_look(self):
        # Every new device stays whole there, and before the first call nothing else would say so.
        data = gathered([], runtimes=["iOS 26.1"])
        data["machine"]["mac"]["xcode"] = "26.1.1"
        found = health.findings(data=data)
        self.assertEqual(found["verdict"], "look")
        self.assertIn("are iOS 26.1, with Xcode 26.1.1; none is iOS 27.2", found["findings"][0]["seen"])
        self.assertEqual(health.findings(data=gathered([], runtimes=[]))["verdict"], "well")       # none was found: nothing is said
        self.assertEqual(health.runtime_name("com.apple.CoreSimulator.SimRuntime.iOS-27-2"), "iOS 27.2")

    def test_the_devices_that_run_are_the_monitors_without_its_loose_helpers(self):
        device, helper = dict(name="A phone", level="empty", megabytes=480.0, processes=30), dict(pid=1, name="MTLCompilerService", megabytes=12.0)
        with mock.patch("shared_device.lab", return_value="the lab"), mock.patch("monitor.weigh", return_value=([device], [helper])) as weigh:
            self.assertEqual(health.booted(), [device])
        weigh.assert_called_once_with("the lab")

    def test_a_crash_is_worth_a_look_and_says_which_call(self):
        found = health.findings(data=gathered([call("list"), call("boot", "booted", answer="crashed", said="KeyError('device')")]))
        self.assertEqual(found["verdict"], "look")
        crash = found["findings"][0]
        self.assertIn("crashed on 1 of 2 calls: KeyError ×1", crash["seen"])
        self.assertIn("boot booted", crash["calls"][0])

    def test_calls_refused_as_simctl_refuses_are_a_note(self):
        refused = call("terminate", "booted", "com.example.banking", answer="failed", code=3,
                       said="An error was encountered processing the command (domain=NSPOSIXErrorDomain, code=3):")
        found = health.findings(data=gathered([refused, call("push", "booted", "x.apns", answer="unsupported", code=1)]))
        self.assertEqual((found["verdict"], [each["weight"] for each in found["findings"]]), ("well", ["note"]))
        self.assertIn("as simctl does ×1", found["findings"][0]["seen"])
        self.assertIn("push ×1", found["findings"][0]["seen"])

    def test_each_choice_says_what_it_means_and_what_to_do(self):
        # Every hint once had the meaning of a device that went to the Simulator, a shared device's boot among them.
        device = "0A1B2C3D-0000-4000-8000-00000000BEEF"
        found = health.findings(data=gathered([call("boot", device, answer="shared", device=device, sharedUpSeconds=4.2),
                                               call("privacy", device, "grant", "contacts", "x", answer="promoted", device=device, promoted="privacy",
                                                    promotedSeconds=3.1)]))
        said = {each["seen"].split(" ")[0]: each for each in found["findings"]}
        self.assertIn("while its shared device boots", said["A"]["means"])
        self.assertIn("not a mystery", said["A"]["do"])
        self.assertIn("booted for real", said["Commands"]["means"])
        self.assertIn("do without the ones named", said["Commands"]["do"])

    def test_devices_made_around_the_stand_in_are_worth_a_look_and_lists_are_not(self):
        lists = dict(since="12-08 10:00", programs={"simctl": 30}, simctl=dict(connected=30, throughTheStandIn=4, around=26, aroundFor={"no device": 26}),
                     boots={}, shutdowns={})
        self.assertEqual(health.findings(data=gathered([call("list")], lists))["verdict"], "well")
        devices = dict(lists, simctl=dict(connected=30, throughTheStandIn=4, around=26, aroundFor={"A phone": 20, "no device": 6}))
        found = health.findings(data=gathered([call("list")], devices))
        self.assertEqual(found["verdict"], "look")
        self.assertEqual(found["findings"][0]["aroundFor"], {"A phone": 20, "no device": 6})
        # The lab's journeys run /usr/bin/xcrun by its path on purpose, for its own devices.
        lab = dict(lists, simctl=dict(connected=30, throughTheStandIn=4, around=26, aroundFor={"SIMULACRUM NETWORK": 20, "no device": 6}))
        found = health.findings(data=gathered([call("list")], lab))
        self.assertEqual((found["verdict"], [each["weight"] for each in found["findings"]]), ("well", ["note"]))
        self.assertIn("20 of them for the lab's own devices", found["findings"][0]["seen"])
        self.assertIn("and 0 for another device", found["findings"][0]["seen"])

    def test_apple_tools_that_cannot_run_are_broken_and_said_first(self):
        data = gathered([call("list")], installed=False)
        data["xcode"] = dict(developer="/Library/Developer/CommandLineTools", chosenBy="xcode-select", simctl=False, app="/Library", licenseAgreed=None)
        found = health.findings(data=data)
        self.assertEqual(found["verdict"], "broken")
        self.assertIn("where there is no simctl: the Command Line Tools' folder", found["findings"][0]["seen"])
        self.assertIn("`sudo xcode-select --switch /Applications/Xcode.app`", found["findings"][0]["do"])
        self.assertIn("The Mac's owner", found["findings"][0]["do"])
        self.assertIn("There is no stand-in", found["findings"][1]["seen"])
        data = gathered([call("list")])
        data["xcode"] = dict(developer="/Applications/Xcode.app/Contents/Developer", chosenBy="xcode-select", simctl=True, app="/Applications/Xcode.app",
                             licenseAgreed=False)
        found = health.findings(data=data)
        self.assertEqual(found["verdict"], "broken")
        self.assertIn("license of the Xcode at /Applications/Xcode.app has not been agreed to", found["findings"][0]["seen"])
        self.assertIn("`sudo xcodebuild -license`", found["findings"][0]["do"])
        self.assertIn("not an agent's", found["findings"][0]["do"])
        for told in (True, None):                     # agreed to, or not to be told: nothing is said
            data["xcode"]["licenseAgreed"] = told
            self.assertEqual(health.findings(data=data)["verdict"], "well")

    def test_a_whole_simulator_that_runs_is_named(self):
        booted = [dict(name="A phone", level="whole", megabytes=6100.0, processes=210), dict(name="Light", level="empty", megabytes=500.0, processes=30)]
        found = health.findings(data=gathered([call("list")], booted=booted))
        self.assertEqual(found["verdict"], "well")
        self.assertIn("A phone 6.1 GB", found["findings"][0]["seen"])
        self.assertEqual(len(found["runningNow"]), 2)


class XcodeTests(unittest.TestCase):
    """The Developer folder and Xcode's license, from files the test writes. The license's cases were put to Xcode
    27.2's own DVTLicenseAgreement, and each answer here is the one it gave."""

    def agreed(self, kind, accepted, version="27.2"):
        with tempfile.TemporaryDirectory() as folder:
            contents = pathlib.Path(folder) / "Xcode.app/Contents"
            (contents / "Resources").mkdir(parents=True)
            (contents / "Resources/LicenseInfo.plist").write_bytes(plistlib.dumps(dict(licenseID="EA2002", licenseType=kind)))
            (contents / "version.plist").write_bytes(plistlib.dumps(dict(CFBundleShortVersionString=version)))
            path = pathlib.Path(folder) / "com.apple.dt.Xcode.plist"
            if accepted is not None:
                path.write_bytes(plistlib.dumps(accepted))
            return health.license_agreed(contents, path)

    def test_a_license_is_agreed_to_as_xcodes_own_agreement_decides(self):
        def last(kind, license, version=None):
            return {**({f"IDELast{kind}LicenseAgreedTo": license} if license else {}),
                    **({f"IDEXcodeVersionForAgreedTo{kind}License": version} if version else {})}

        for kind, accepted, version, answer in (
                ("GM", last("GM", "EA2002", "27.2"), "27.2", True), ("GM", last("GM", "EA2002", "26.0"), "27.2", True),
                ("GM", last("GM", "EA2002"), "27.2", True),                                  # its own license, with any version or none
                ("GM", last("GM", "EA1910", "26.0"), "27.2", False), ("GM", last("GM", "EA2003", "27.2"), "27.2", False),
                ("GM", last("GM", "EA2003", "27.3"), "27.2", True), ("GM", last("GM", "EA1910", "28.0"), "27.2", True),   # agreed with a newer Xcode
                ("GM", last("GM", "EA1910"), "27.2", False), ("GM", {}, "27.2", False), ("GM", None, "27.2", False),
                ("GM", last("Beta", "EA2002", "27.2"), "27.2", True), ("GM", last("Beta", "EA1910", "28.0"), "27.2", False),
                ("GM", last("PTR", "EA2002", "27.2"), "27.2", False), ("Beta", last("GM", "EA2002", "27.2"), "27.2", True),
                ("Beta", last("GM", "EA1910", "28.0"), "27.2", False), ("Beta", {}, "27.2", False),
                ("GM", {**last("GM", "EA1910", "26.0"), **last("Beta", "EA2002", "27.2")}, "27.2", True),
                ("GM", last("GM", "EA2003", "27.10"), "27.9", True), ("GM", last("GM", "EA2003", "27.2.0"), "27.2", True),
                ("GM", last("GM", "EA2003", "27.2"), "27.2.0", False), ("GM", last("GM", "EA2003", "x"), "27.2", True),
                ("GM", {**last("GM", "EA1910", "28.0"), **last("PTR", "EA1910", "27.2")}, "27.2", False),  # a GM Xcode goes by PTR's version first
                ("GM", {**last("GM", "EA1910", "27.0"), **last("PTR", None, "28.0")}, "27.2", True),
                ("Beta", last("Beta", None, "27.10"), "27.3", True), ("Beta", last("PTR", None, "28.0"), "27.2", False),
                ("PTR", {}, "27.2", None)):                                                 # a kind Xcode itself refuses
            with self.subTest(kind=kind, accepted=accepted, version=version):
                self.assertIs(self.agreed(kind, accepted, version), answer)
        with tempfile.TemporaryDirectory() as folder:                                       # the Command Line Tools have none
            self.assertIsNone(health.license_agreed(pathlib.Path(folder), pathlib.Path(folder) / "none.plist"))

    def test_the_developer_folder_is_developer_dirs_and_else_xcode_selects(self):
        with tempfile.TemporaryDirectory() as folder:
            link, developer = pathlib.Path(folder) / "xcode_select_link", pathlib.Path(folder) / "Xcode.app/Contents/Developer"
            (developer / "usr/bin").mkdir(parents=True)
            with mock.patch.object(health, "SELECTED", link), mock.patch.dict(health.os.environ, {"DEVELOPER_DIR": ""}):
                self.assertEqual(health.developer_folder(), (None, None))                   # never chosen: not guessed at
                self.assertIsNone(health.xcode_state())
                link.symlink_to(developer)
                self.assertEqual(health.developer_folder(), (developer.resolve(), "xcode-select"))
                self.assertFalse(health.xcode_state()["simctl"])
                (developer / "usr/bin/simctl").write_text("")
                state = health.xcode_state()
                self.assertEqual((state["simctl"], state["app"], state["licenseAgreed"]), (True, str((pathlib.Path(folder) / "Xcode.app").resolve()), None))
                for chosen in (pathlib.Path(folder) / "Xcode.app", developer):
                    with mock.patch.dict(health.os.environ, {"DEVELOPER_DIR": str(chosen)}):
                        self.assertEqual(health.developer_folder(), (developer.resolve(), "DEVELOPER_DIR"))


class BundleTests(unittest.TestCase):
    NOW = dict(commit="3185c90", date="2026-12-09", subject="Bring attrapp up to the lab's state of 2026-12-09",
               origin="https://github.com/everlof/attrapp.git", updated=[], changed=[])

    def bundle(self, mac, found, **given):
        """A bundle of `found` and of a Mac whose CoreSimulator log and devices are in the folder `mac`."""
        mac.mkdir(parents=True, exist_ok=True)
        log = mac / "CoreSimulator.log"
        log.write_text(time.strftime("%b %d %H:%M:%S", time.localtime(time.time() - 3 * 86400)) + " mac CoreSimulatorService[1] <Debug>: before the hours\n"
                       + time.strftime("%b %d %H:%M:%S", time.localtime(time.time() - 600)) + " mac CoreSimulatorService[1] <Debug>: within them\n")
        device = mac / "Devices" / "0A1B2C3D-0000-4000-8000-00000000BEEF"
        device.mkdir(parents=True)
        (device / "device.plist").write_bytes(plistlib.dumps(dict(name="Somebody's iPhone", deviceType="com.apple.CoreSimulator.SimDeviceType.iPhone-18-Pro",
                                                                  runtime="com.apple.CoreSimulator.SimRuntime.iOS-27-2", state=1)))
        with mock.patch.object(health, "gathered", return_value=gathered(found)), mock.patch.object(health, "version", return_value=self.NOW), \
                mock.patch.object(health, "installation", return_value="00112233aabbccdd"), \
                mock.patch.object(health.settings, "value", return_value=dict(light="empty", route="shared")) as self.value, \
                mock.patch.object(journal, "CORE_SIMULATOR", log), mock.patch.object(journal, "SIMULATORS", mac / "Devices"), \
                mock.patch("light_device.state", return_value=dict(level="empty")), mock.patch.object(health, "monitor_page") as self.page:
            return health.bundle(hours=24, **given)

    def test_a_bundle_holds_everything_behind_the_findings_and_says_which_attrapp(self):
        found = [call("create", "Somebody's iPhone", "iPhone 18 Pro", answer="light", light="empty"),
                 call("boot", "booted", answer="crashed", said="KeyError('device')")]
        with tempfile.TemporaryDirectory() as folder:
            made = self.bundle(pathlib.Path(folder), found, folder=folder)
            self.assertEqual(pathlib.Path(made["file"]).parent, pathlib.Path(folder))
            with zipfile.ZipFile(made["file"]) as archive:
                inside = {pathlib.PurePath(name).name: archive.read(name).decode() for name in archive.namelist()}
        self.assertEqual(sorted(inside), sorted(name for name, _ in health.FILES if name != "monitor.html"))       # nothing runs
        self.page.assert_not_called()
        self.assertEqual((made["verdict"], made["attrapp"]), ("look", dict(commit="3185c90", date="2026-12-09", changed=False)))
        self.assertIn("3185c90 of 2026-12-09, from https://github.com/everlof/attrapp.git", inside["summary.txt"])
        self.assertIn("crashed on 1 of 2 calls: KeyError", inside["summary.txt"])
        self.assertIn("Installation  00112233aabbccdd", inside["summary.txt"])
        # The calls as the journal has them, the folder they came from too: this is for a person, not for an issue.
        self.assertEqual(len(inside["calls.jsonl"].splitlines()), 2)
        self.assertIn("/Users/somebody/secret-project", inside["calls.jsonl"])
        self.assertNotIn("/Users/somebody", inside["report.json"])
        self.assertIn("within them", inside["coresimulator.log"])
        self.assertNotIn("before the hours", inside["coresimulator.log"])
        devices = json.loads(inside["devices.json"])
        self.assertEqual([(each["name"], each["model"], each["runtime"], each["state"], each["attrapp"]) for each in devices],
                         [("Somebody's iPhone", "iPhone-18-Pro", "iOS 27.2", "shut down", dict(level="empty"))])
        self.assertEqual(json.loads(inside["attrapp.json"])["version"]["commit"], "3185c90")
        # Of the settings only attrapp's own simctl ones are read: whatever else a Mac keeps in them stays out.
        self.assertEqual({each.args for each in self.value.call_args_list}, {("simctl",)})

    def test_a_bundle_goes_onto_the_desktop_and_else_where_it_was_asked_for(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = pathlib.Path(folder)
            (folder / "Desktop").mkdir()
            (folder / "here").mkdir()
            with mock.patch.object(health.pathlib.Path, "home", return_value=folder), mock.patch.object(health.pathlib.Path, "cwd", return_value=folder / "here"):
                first = self.bundle(folder / "one", [])
                (folder / "Desktop").chmod(0o500)                                    # a Desktop this shell may not write
                try:
                    second = self.bundle(folder / "two", [])
                finally:
                    (folder / "Desktop").chmod(0o700)
            self.assertEqual(pathlib.Path(first["file"]).parent, folder / "Desktop")
            self.assertEqual(pathlib.Path(second["file"]).parent, folder / "here")

    def test_this_copys_version_keeps_a_token_out_of_where_it_came_from(self):
        said = {("rev-parse", "--short", "HEAD"): "3185c90", ("log", "-1", "--format=%cs"): "2026-12-09",
                ("remote", "get-url", "origin"): "https://x-access-token:hunter2@github.com/everlof/attrapp.git",
                ("status", "--porcelain", "--untracked-files=no"): "M scripts/health.py"}
        with mock.patch.object(health, "git", side_effect=lambda *arguments: said.get(arguments, "")):
            now = health.version()
        self.assertEqual(now["origin"], "https://github.com/everlof/attrapp.git")
        self.assertEqual((now["commit"], now["date"], now["subject"], now["changed"]), ("3185c90", "2026-12-09", None, ["M scripts/health.py"]))


if __name__ == "__main__":
    unittest.main()
