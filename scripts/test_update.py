"""`attrapp update`, the daily job and the weekly report. An update is tried with real git on repositories of the test's
own, a "public" one and a clone of it, never on this copy; the unit tests an update runs, launchd and curl are played.
No test here reads the real journal or settings.local.json, touches the stand-in on PATH or sends anything."""
import json
import os
import pathlib
import plistlib
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

import daily
import health
import journal
import settings
import simulacrum
import stats
import update

# Git as the test's own: no hooks, signing or settings of the Mac's user, and an author of its own.
GIT = dict(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null", GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.com",
           GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.com")


class Isolated(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = pathlib.Path(temporary.name).resolve()
        for target, name, value in ((journal, "PLACES", [self.root / "journal"]), (settings, "SHARED", self.root / "settings.json"),
                                    (settings, "LOCAL", self.root / "settings.local.json"), (daily, "AGENTS", self.root / "LaunchAgents")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.dict(os.environ, GIT)
        patcher.start()
        self.addCleanup(patcher.stop)
        settings.SHARED.write_text(json.dumps(dict(simctl=dict(light="off"), update=dict(auto=False), stats=dict(send=False, to=None))))

    def git(self, folder, *arguments):
        return subprocess.run(["git", "-C", str(folder), *arguments], check=True, capture_output=True, text=True).stdout.strip()


class UpdateTests(Isolated):
    def setUp(self):
        super().setUp()
        self.public, self.copy = self.root / "public.git", self.root / "copy"
        made = self.root / "made"
        subprocess.run(["git", "init", "--quiet", "--initial-branch", "main", str(made)], check=True)
        self.commit(made, "README.md", "one\n", "Bring attrapp up to the state of the first day")
        subprocess.run(["git", "clone", "--quiet", "--bare", str(made), str(self.public)], check=True)
        subprocess.run(["git", "clone", "--quiet", str(self.public), str(self.copy)], check=True)
        self.made = made
        # The new commit's tests and the new code's settling are the test's to play.
        for name, value in (("tests", mock.Mock(return_value=dict(passed=True, seconds=1.0, said="OK"))),
                            ("settle", mock.Mock(return_value=dict(standIn=False, daily=dict(job=False))))):
            patcher = mock.patch.object(update, name, value)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def commit(self, folder, name, text, subject):
        (folder / name).write_text(text)
        self.git(folder, "add", name)
        self.git(folder, "commit", "--quiet", "--message", subject)
        return self.git(folder, "rev-parse", "HEAD")

    def publish(self, text, subject):
        made = self.commit(self.made, "README.md", text, subject)
        self.git(self.made, "push", "--quiet", str(self.public), "main")
        return made

    def test_a_copy_nobody_changed_is_brought_forward_once_the_tests_pass(self):
        left = self.git(self.copy, "rev-parse", "HEAD")
        self.assertEqual(update.update(self.copy)["why"], "up to date")
        newer = self.publish("two\n", "Bring attrapp up to the state of the second day")
        checked = update.check(self.copy)
        self.assertEqual((checked["behind"], checked["ahead"], checked["changed"]), (1, 0, []))
        self.assertEqual(checked["coming"][0]["subject"], "Bring attrapp up to the state of the second day")
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), left)            # a check changes nothing
        done = update.update(self.copy)
        self.assertEqual((done["done"], done["commit"], done["left"]), ("updated", newer[:7], left[:7]))
        self.assertTrue(done["came"][0].endswith("Bring attrapp up to the state of the second day"))
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), newer)
        self.assertEqual((self.copy / "README.md").read_text(), "two\n")
        self.tests.assert_called_once_with(self.copy, newer)
        self.settle.assert_called_once_with(self.copy)
        kept = update.remembered()
        self.assertEqual([(entry["commit"], entry["to"], entry["auto"]) for entry in kept["updates"]], [(left, newer, False)])
        self.assertEqual(kept["last"]["done"], "updated")

    def test_a_commit_whose_tests_fail_here_is_not_taken(self):
        left = self.git(self.copy, "rev-parse", "HEAD")
        self.publish("two\n", "A commit that breaks the tests")
        self.tests.return_value = dict(passed=False, seconds=2.0, said="FAILED (failures=1)")
        done = update.update(self.copy, auto=True)
        self.assertEqual(done["done"], "refused")
        self.assertIn("did not pass on this Mac", done["why"])
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), left)
        self.settle.assert_not_called()
        self.assertEqual((update.remembered()["last"]["done"], update.remembered()["last"]["auto"]), ("refused", True))

    def test_a_copy_with_changes_or_commits_of_its_own_is_left_as_it_is(self):
        self.publish("two\n", "Newer")
        (self.copy / "README.md").write_text("mine\n")
        done = update.update(self.copy)
        self.assertEqual((done["done"], done["changed"]), ("refused", ["README.md"]))
        self.assertEqual((self.copy / "README.md").read_text(), "mine\n")
        self.git(self.copy, "checkout", "--quiet", "README.md")
        own = self.commit(self.copy, "NOTES.md", "mine\n", "A commit of this copy's own")
        done = update.update(self.copy)
        self.assertEqual((done["done"], done["ahead"]), ("refused", 1))
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), own)
        self.tests.assert_not_called()

    def test_back_returns_to_the_commit_before_and_the_daily_job_leaves_it_there(self):
        left = self.git(self.copy, "rev-parse", "HEAD")
        newer = self.publish("two\n", "Newer")
        update.update(self.copy)
        went = update.back(self.copy)
        self.assertEqual((went["done"], went["commit"], went["left"]), ("back", left[:7], newer[:7]))
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), left)
        self.assertEqual(update.remembered()["held"], newer)
        self.assertIn("held", update.update(self.copy, auto=True)["why"])           # the job does not take it again
        self.assertEqual(self.git(self.copy, "rev-parse", "HEAD"), left)
        newest = self.publish("three\n", "Newest")
        self.assertEqual(update.update(self.copy, auto=True)["commit"], newest[:7])    # but takes what came after it
        update.remember(updates=[])
        with self.assertRaisesRegex(RuntimeError, "nothing to go back to"):
            update.back(self.copy)

    def test_health_asks_the_repository_at_most_once_a_day_and_knows_a_commit_it_never_fetched_is_newer(self):
        self.assertEqual(update.quick(self.copy)["newer"], False)
        newer = self.publish("two\n", "Newer")
        self.assertEqual(update.quick(self.copy)["newer"], False)                   # the look of a moment ago holds for a day
        update.remember(looked=dict(update.remembered()["looked"], at=time.time() - update.FRESH - 1))
        looked = update.quick(self.copy)
        self.assertEqual((looked["newer"], looked["behind"], looked["there"]), (True, None, newer))
        update.check(self.copy)                                                     # fetched: now it is counted
        update.remember(looked=dict(update.remembered()["looked"], at=time.time() - update.FRESH - 1))
        self.assertEqual(update.quick(self.copy)["behind"], 1)

    def test_two_writers_of_update_json_each_keep_what_the_other_wrote(self):
        read = update.remembered

        def slowly():                                       # each reads before the other writes, unless one waits
            found = read()
            time.sleep(0.1)
            return found
        with mock.patch.object(update, "remembered", side_effect=slowly):
            writers = [threading.Thread(target=update.remember, kwargs={name: 1}) for name in ("looked", "last")]
            for writer in writers:
                writer.start()
            for writer in writers:
                writer.join()
        self.assertEqual(sorted(update.remembered()), ["last", "looked"])

    def test_an_offline_look_says_nothing_new(self):
        self.git(self.copy, "remote", "set-url", "origin", str(self.root / "gone.git"))
        self.assertIsNone(update.quick(self.copy))
        self.assertIn("git fetch", update.update(self.copy)["why"])
        self.assertIn("error", update.check(self.copy))

    def test_a_second_update_at_the_same_time_does_nothing(self):
        with update.alone(), self.assertRaisesRegex(RuntimeError, "another"):
            update.update(self.copy)


class TestsOfTheNewCommitTests(Isolated):
    def test_the_new_commits_tests_run_in_a_folder_of_their_own(self):
        made = self.root / "made"
        subprocess.run(["git", "init", "--quiet", "--initial-branch", "main", str(made)], check=True)
        (made / "scripts").mkdir()
        (made / "scripts/test_one.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.assertTrue(True)\n")
        self.git(made, "add", "scripts")
        self.git(made, "commit", "--quiet", "--message", "Passing")
        passing = self.git(made, "rev-parse", "HEAD")
        (made / "scripts/test_one.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.fail('no')\n")
        self.git(made, "commit", "--quiet", "--all", "--message", "Failing")
        found = update.tests(made, passing)
        self.assertTrue(found["passed"], found)
        found = update.tests(made, "HEAD")
        self.assertFalse(found["passed"])
        self.assertIn("FAILED", found["said"])
        self.assertEqual(self.git(made, "status", "--porcelain"), "")              # nothing was written into the repository


class SettleTests(Isolated):
    def test_the_new_code_gives_the_light_devices_its_home_screen_and_keeps_which_it_was(self):
        import light_device
        import recorder
        import simctl
        given = dict(home="/built/homescreen-new/SpringBoard", renewed=[dict(udid="U1", name="Work phone")], waiting=[], failed=[], said="1 light devices …")
        with mock.patch.object(simctl, "refresh", return_value=False), mock.patch.object(daily, "sync", return_value=dict(job=False)), \
                mock.patch.object(recorder, "sync", return_value=dict(wanted=False)), mock.patch.object(light_device, "renew", return_value=given) as renew:
            self.assertEqual(update.settled(), dict(standIn=False, daily=dict(job=False), recorder=dict(wanted=False), light=given))
            self.assertEqual(update.remembered()["home"], "/built/homescreen-new/SpringBoard")
            renew.side_effect = AssertionError("SpringBoard's table of display shapes did not answer")
            self.assertEqual(update.settled()["light"], dict(error="SpringBoard's table of display shapes did not answer"))
            renew.side_effect, renew.return_value = None, dict(given, home=None, renewed=[])
            update.settled()
        self.assertEqual(update.remembered()["home"], "/built/homescreen-new/SpringBoard")   # until an update gives another


class DailyTests(Isolated):
    def setUp(self):
        super().setUp()
        self.calls, self.loaded = [], False

        def launchctl(*arguments):
            # launchd as far as the job needs it: what is bootstrapped is loaded until it is booted out.
            self.calls.append(arguments)
            if arguments[0] in ("bootstrap", "bootout"):
                self.loaded = arguments[0] == "bootstrap"
            return subprocess.CompletedProcess(arguments, 113 if arguments[0] == "print" and not self.loaded else 0, "", "")
        patcher = mock.patch.object(daily, "launchctl", side_effect=launchctl)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_job_is_there_while_either_setting_is_on_and_goes_when_both_are_off(self):
        self.assertEqual(daily.sync(), dict(job=False))
        self.assertEqual(self.calls, [("print", f"gui/{os.getuid()}/{daily.LABEL}")])
        settings.store("update.auto", "true")
        made = daily.sync()
        self.assertEqual((made["job"], made["loaded"]), (True, True))
        job = plistlib.loads(daily.plist_path().read_bytes())
        self.assertEqual(job["ProgramArguments"][1:], [str(daily.ROOT / "bin/attrapp"), "daily"])
        self.assertEqual((job["Label"], job["StartInterval"], job["RunAtLoad"]), (daily.LABEL, 4 * 3600, True))
        self.assertEqual(job["StandardErrorPath"], str(self.root / "journal/daily.err"))
        self.assertIn(("bootstrap", f"gui/{os.getuid()}", str(daily.plist_path())), self.calls)
        self.calls.clear()
        self.assertEqual(daily.sync()["loaded"], True)                               # as it is: left alone
        self.assertEqual([call[0] for call in self.calls], ["print"])
        settings.store("update.auto", "false")
        settings.store("stats.send", "true")
        self.assertTrue(daily.sync()["job"])
        settings.store("stats.send", "false")
        self.assertEqual(daily.sync()["job"], False)
        self.assertFalse(daily.plist_path().exists())
        self.assertEqual(self.calls[-1][0], "bootout")

    def test_another_copys_job_is_left_alone_while_that_copy_is_there(self):
        another = self.root / "another copy/bin/attrapp"
        another.parent.mkdir(parents=True)
        another.write_text("")
        daily.AGENTS.mkdir()
        theirs = plistlib.dumps(dict(daily.job(), ProgramArguments=["/usr/bin/python3", str(another), "daily"]))
        daily.plist_path().write_bytes(theirs)
        self.assertEqual(daily.sync(), dict(job=False, another=str(another), error=None))      # off here: theirs stays
        settings.store("update.auto", "true")
        self.assertIn("turn update.auto and stats.send off there", daily.sync()["error"])
        self.assertEqual(daily.plist_path().read_bytes(), theirs)
        self.assertEqual(self.calls, [])
        another.unlink()                                                                        # a copy that is gone has no job
        self.assertTrue(daily.sync()["loaded"])
        self.assertEqual(plistlib.loads(daily.plist_path().read_bytes())["ProgramArguments"][1], str(daily.ROOT / "bin/attrapp"))

    def test_each_piece_runs_when_it_is_on_and_due_and_not_in_between(self):
        settings.store("update.auto", "true")
        settings.store("stats.send", "true")
        with mock.patch.object(update, "update", return_value=dict(done="nothing", why="up to date")) as updated, \
                mock.patch.object(stats, "send", return_value=dict(sent=True)) as sent:
            first = daily.run()
            self.assertEqual(first["did"], dict(update=dict(done="nothing", why="up to date"), stats=dict(sent=True)))
            updated.assert_called_once_with(auto=True)
            stats.remember(sent=time.time())
            self.assertEqual(daily.run()["did"], {})                                  # four hours later: nothing is due
            self.assertEqual((updated.call_count, sent.call_count), (1, 1))
            self.assertEqual(daily.read()["did"]["update"]["why"], "up to date")      # what was done last is kept
            updated.return_value = dict(done="nothing", why="git fetch origin main: could not resolve host")
            (journal.PLACES[0] / "daily.json").write_text(json.dumps(dict(daily.read(), tried=time.time() - daily.DAY - 1)))
            daily.run()
            daily.run()                                                               # offline: tried again at the next start
            self.assertEqual(updated.call_count, 3)

    def test_a_start_that_only_sends_the_report_keeps_the_update_it_refused(self):
        settings.store("update.auto", "true")
        settings.store("stats.send", "true")
        refused = dict(done="refused", why="the unit tests of abc1234 did not pass on this Mac")
        with mock.patch.object(update, "update", return_value=refused), mock.patch.object(stats, "send", return_value=dict(sent=True)):
            stats.remember(sent=time.time())
            self.assertEqual(daily.run()["did"], dict(update=refused))
            stats.remember(sent=time.time() - daily.WEEK - 1)
            self.assertEqual(daily.run()["did"], dict(stats=dict(sent=True)))          # the update is not due again for a day
        self.assertEqual(daily.read()["did"], dict(update=refused, stats=dict(sent=True)))

    def test_nothing_is_done_with_both_off(self):
        with mock.patch.object(update, "update") as updated, mock.patch.object(stats, "send") as sent:
            self.assertEqual(daily.run()["did"], {})
        updated.assert_not_called()
        sent.assert_not_called()
        self.assertIn("ran", daily.read())


class StatsTests(Isolated):
    def test_commands_are_counted_by_name_a_day_at_a_time(self):
        for name in ("health", "health", "camera", "/Users/somebody/secret-project"):
            stats.count(name)
        self.assertEqual(stats.commands(24), {"health": 2, "camera": 1, "/Users/somebody/secret-project": 1})
        # A report holds the names it knows and adds up the rest as "other".
        self.assertEqual(health.by_word(stats.commands(24), health.ATTRAPP), {"health": 2, "camera": 1, "other": 1})
        days = {"2026-01-01": {"health": 5}, **json.loads((journal.PLACES[0] / "commands.json").read_text())}
        (journal.PLACES[0] / "commands.json").write_text(json.dumps(days))
        self.assertNotIn("2026-01-01", json.dumps(stats.commands(24)))
        self.assertEqual(stats.commands(24)["health"], 2)

    def test_a_report_goes_with_curl_and_what_went_is_kept(self):
        settings.store("stats.to", "https://collector.example/report")
        report = dict(report=1, installation="00112233aabbccdd", attrapp=dict(commit="f0adad9"))
        with mock.patch.object(health, "report", return_value=report), \
                mock.patch.object(stats.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "kept\n", "")) as curl:
            sent = stats.send()
        self.assertTrue(sent["sent"])
        command = curl.call_args.args[0]
        self.assertEqual((command[0], command[-1]), ("/usr/bin/curl", "https://collector.example/report"))
        self.assertIn("attrapp/f0adad9", command)
        self.assertEqual(json.loads(curl.call_args.kwargs["input"]), report)
        self.assertEqual(json.loads(stats.copies()[-1].read_text()), report)
        self.assertAlmostEqual(stats.last_sent(), time.time(), delta=60)
        with mock.patch.object(health, "report", return_value=report), \
                mock.patch.object(stats.subprocess, "run", return_value=subprocess.CompletedProcess([], 22, "a key that is none of the words\n", "")):
            failed = stats.send()
        self.assertFalse(failed["sent"])
        self.assertIn("none of the words", stats.remembered()["error"])

    def test_nothing_goes_where_there_is_no_address(self):
        with mock.patch.object(stats.subprocess, "run") as curl:
            self.assertFalse(stats.send()["sent"])
        curl.assert_not_called()

    def test_the_collectors_lists_are_health_pys(self):
        made = (pathlib.Path(health.settings.ROOT) / "collector/words.js").read_text()
        self.assertEqual(made, health.words_module(), "collector/words.js is behind scripts/health.py: run "
                         "python3 -c 'import sys; sys.path.insert(0, \"scripts\"); import health; print(health.words_module(), end=\"\")' > collector/words.js")


class CommandTests(unittest.TestCase):
    # The parser is built as the command builds it, from the settings as they are.
    def test_every_command_of_attrapps_is_a_word_a_report_may_hold(self):
        import argparse
        built = []

        def parsed(parser, *arguments, **more):
            built.append(parser)
            raise SystemExit
        with mock.patch.object(argparse.ArgumentParser, "parse_args", autospec=True, side_effect=parsed), self.assertRaises(SystemExit):
            simulacrum.arguments([])
        names = next(action.choices for action in built[0]._actions if isinstance(action, argparse._SubParsersAction))
        self.assertEqual(sorted(set(names) - set(health.ATTRAPP) - {"daily"}), [])


class HealthTests(Isolated):
    def test_a_report_says_how_new_the_copy_is_and_whether_it_is_kept_so(self):
        from test_health import gathered
        data = dict(gathered([]), update=dict(behind=3, newer=True, at=time.time()), updates=[dict(at=time.time() - 3600), dict(at=time.time() - 30 * 86400)],
                    commands={"health": 2, "/Users/somebody": 1}, switches=dict(auto=True, send=False))
        with mock.patch.object(health, "installation", return_value="00112233aabbccdd"):
            made = health.report(data=data)
        self.assertEqual(made["update"], dict(auto=True, behind=3, updated=1))
        self.assertEqual(made["stats"], dict(send=False))
        self.assertEqual(made["attrappCommands"], {"health": 2, "other": 1})

    def test_findings_say_when_a_newer_copy_is_out_and_when_the_job_does_not_run(self):
        from test_health import gathered
        say = lambda **more: {each["seen"].split(":")[0].split(" (")[0]: each["weight"] for each in health.findings(data=dict(gathered([]), **more))["findings"]}
        newer = dict(behind=2, newer=True, at=time.time())
        self.assertEqual(say(update=newer)["A newer attrapp is out"], "note")
        self.assertNotIn("A newer attrapp is out", say(update=dict(newer, ahead=4)))              # a copy of its own, as the lab's
        self.assertNotIn("A newer attrapp is out", say(update=newer, switches=dict(auto=True, send=False)))   # the job takes it
        refused = dict(plist=True, ran=time.time(), did=dict(update=dict(done="refused", why="the unit tests of abc1234 did not pass on this Mac")))
        self.assertIn("look", say(update=newer, switches=dict(auto=True, send=False), daily=refused).values())
        stale = dict(plist=True, ran=time.time() - 3 * 86400)
        self.assertEqual(say(switches=dict(auto=False, send=True), daily=stale)["The daily job has not run since " +
                                                                                time.strftime("%Y-%m-%d", time.localtime(stale["ran"])) + "."], "look")
        self.assertEqual(say(switches=dict(auto=True, send=False), daily=dict(plist=False))["update.auto or stats.send is on, and the daily job is not in place."],
                         "look")
        self.assertEqual(say(switches=dict(auto=False, send=True), daily=dict(plist=True, ran=time.time()), stats=dict(error="curl: (6) no host"))
                         ["The last report did not go"], "note")
        self.assertEqual(health.findings(data=gathered([]))["verdict"], "well")      # none of it where nothing was gathered

    def test_a_light_device_left_with_an_older_home_screen_by_an_update_is_worth_a_look(self):
        from test_health import gathered
        import light_device
        import shared_device
        self.assertEqual(health.older_home(), [])                                     # no update has given one
        update.remember(home="/built/homescreen-new/SpringBoard")
        listed = [("U1", "Work phone", dict(level="empty")), ("U2", "Busy phone", dict(level="empty")), ("U3", "Work tablet", dict(level="slim"))]
        made = {"U1": "/built/homescreen-new/SpringBoard", "U2": "/built/homescreen-old/SpringBoard"}
        with mock.patch.object(shared_device, "lab", return_value=object()), mock.patch.object(light_device, "listed", return_value=listed), \
                mock.patch.object(light_device, "made_with", side_effect=lambda udid, tool: made.get(udid)):
            older = health.older_home()
        self.assertEqual(older, [dict(udid="U2", name="Busy phone")])
        found = health.findings(data=dict(gathered([]), olderHome=older))
        self.assertEqual((found["verdict"], found["findings"][0]["seen"]), ("look", "1 light devices run an older home-screen process than this copy's: Busy phone."))
        self.assertIn("`attrapp light DEVICE empty`", found["findings"][0]["do"])
        with mock.patch.object(health, "installation", return_value="00112233aabbccdd"):
            self.assertNotIn("Busy phone", json.dumps(health.report(data=dict(gathered([]), olderHome=older))))   # a name never leaves the Mac


if __name__ == "__main__":
    unittest.main()
