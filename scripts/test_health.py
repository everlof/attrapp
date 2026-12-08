"""`attrapp health`: what the journal shows of how attrapp gets on, and above all that a report, which may leave the
Mac, holds counts and listed words and nothing the journal or the Mac said in its own words. No test here reads the
real journal, asks the Mac anything or runs a program."""
import json
import pathlib
import tempfile
import time
import unittest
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


def gathered(found, around=None, installed=True, first=True, booted=(), here=True):
    status = dict(standIn="/Users/somebody/.local/bin/xcrun" if installed else None, xcrunOnPath="/usr/bin/xcrun", override=False, route="preview",
                  light="empty", journal=dict(on=True))
    return dict(hours=24.0, calls=found, around=around, choices=journal.choices(found), booted=list(booted),
                standIn=dict(installed=installed, firstOnPath=installed and first, thisCopy=installed and here, journal=True, days=3.5, since=None,
                             status=status),
                machine=dict(attrapp=dict(commit="3185c90", changed=False),
                             mac=dict(macOS="26.7.2", model="MacBookPro18,2", memoryGB=64, cores=10, xcode="27.2 of /Users/somebody", runtimes=["iOS 27.2"])))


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

    def test_no_stand_in_on_path_is_broken(self):
        self.assertEqual(health.findings(data=gathered([], installed=False))["verdict"], "broken")
        behind = health.findings(data=gathered([], first=False))
        self.assertEqual(behind["verdict"], "broken")
        self.assertIn("PATH finds /usr/bin/xcrun first", behind["findings"][0]["seen"])
        moved = health.findings(data=gathered([call("list")], here=False))
        self.assertEqual(moved["verdict"], "broken")
        self.assertIn("runs another copy of attrapp", moved["findings"][0]["seen"])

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

    def test_devices_made_around_the_stand_in_are_worth_a_look_and_lists_are_not(self):
        lists = dict(since="12-08 10:00", programs={"simctl": 30}, simctl=dict(connected=30, throughTheStandIn=4, around=26, aroundFor={"no device": 26}),
                     boots={}, shutdowns={})
        self.assertEqual(health.findings(data=gathered([call("list")], lists))["verdict"], "well")
        devices = dict(lists, simctl=dict(connected=30, throughTheStandIn=4, around=26, aroundFor={"A phone": 20, "no device": 6}))
        found = health.findings(data=gathered([call("list")], devices))
        self.assertEqual(found["verdict"], "look")
        self.assertEqual(found["findings"][0]["aroundFor"], {"A phone": 20, "no device": 6})

    def test_a_whole_simulator_that_runs_is_named(self):
        booted = [dict(name="A phone", level="whole", megabytes=6100.0, processes=210), dict(name="Light", level="empty", megabytes=500.0, processes=30)]
        found = health.findings(data=gathered([call("list")], booted=booted))
        self.assertEqual(found["verdict"], "well")
        self.assertIn("A phone 6.1 GB", found["findings"][0]["seen"])
        self.assertEqual(len(found["runningNow"]), 2)


if __name__ == "__main__":
    unittest.main()
