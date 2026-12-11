"""`attrapp stats` drawn for a person at a terminal, from reports as health.py and the collector give them, with the
Keychain and Cloudflare played here: nothing leaves the Mac."""
import contextlib
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

import board
import health
import journal
import settings
import simulacrum
import stats

REPORT = dict(report=1, installation="00112233aabbccdd", hours=168.0, attrapp=dict(commit="d917c81", date="2026-12-10", changed=False),
              mac=dict(macOS="26.7.2", model="MacBookPro18,2", memoryGB=64, cores=10, xcode="27.2", runtimes=["iOS 27.2"]),
              calls=dict(total=6660, answers={"shared": 3210, "simulator": 2000, "tool": 494, "preview": 322, "failed": 298, "light": 140,
                                              "unsupported": 100, "listed": 70, "promoted": 24, "no answer": 2},
                         ownFaults={"failed": 2, "no answer": 2}, crashes={},
                         failed={"as simctl does": 166, "nothing to terminate": 56, "no URL scheme": 39, "no screen": 33, "not installed": 2},
                         unsupported={"spawn": 79, "push": 21}, handedOnSeconds=dict(typical=0.001, slowestTenth=0.004),
                         madeLight={"empty": 119, "slim": 20}),
              callers={"claude-code": dict(calls=6516, versions=["2.1"]), "codex": dict(calls=144, versions=[])},
              devices=dict(seen=188, ways={"light": 103, "shared": 74}),
              coreSimulator=dict(simctlConnected=199, throughTheStandIn=16, around=183),
              runningNow=[dict(level="empty", megabytes=1196, processes=34, model="iPhone 18 Pro", runtime="iOS 27.2"),
                          dict(level="slim", megabytes=2310, processes=120, model="iPhone 17 Pro", runtime="iOS 27.2")],
              update=dict(auto=False, behind=0, updated=0), stats=dict(send=False),
              attrappCommands={"state": 253, "audio": 92, "motion": 67, "nfc": 46, "health": 35, "clock": 34, "recorder": 32})
STATUS = dict(send=False, to="https://collector.example/report", lastSent="2026-12-09 23:52", nextDue=False, error=None)
OTHER = dict(REPORT, installation="ffeeddccbbaa9988", attrapp=dict(commit="ed1b631", date="2026-12-09"), update=dict(auto=True, behind=3),
             mac=dict(REPORT["mac"], model="MacBookPro17,1"), callers={"codex": dict(calls=120, versions=["0.5"])},
             calls=dict(total=120, ownFaults={}, crashes={}, madeLight={"empty": 4}))
EVERYONE = dict(days=30, today="2026-12-10", reports=[dict(day="2026-12-08", report=OTHER), dict(day="2026-12-10", report=REPORT)],
                perDay={"2026-12-08": 1, "2026-12-09": 2, "2026-12-10": 1},
                first={"00112233aabbccdd": "2026-11-20", "ffeeddccbbaa9988": "2026-12-08"})
STYLES = re.compile(r"\033\[[\d;]*m")


class DrawingTests(unittest.TestCase):
    def test_bars_and_sparklines_are_drawn_in_eighths(self):
        self.assertEqual([board.bar(1, 8, 1), board.bar(8, 8, 1), board.bar(3, 6, 4), board.bar(0, 8, 10), board.bar(1, 1000, 10)],
                         ["▏", "█", "██", "", "▏"])
        self.assertEqual(board.sparkline([0, 1, 4, 8]), "·▁▄█")
        self.assertEqual(board.sparkline([0, 0]), "··")

    def test_counts_by_name_fold_what_does_not_fit_into_other(self):
        counts = {"as simctl does": 166, "nothing to terminate": 56, "no URL scheme": 39, "other": 5}
        self.assertEqual(board.largest(counts), "as simctl does 166 · nothing to terminate 56 · no URL scheme 39 · other 5")
        self.assertEqual(board.largest(counts, room=55), "as simctl does 166 · nothing to terminate 56 · other 44")
        self.assertEqual(board.largest(counts, room=54), "as simctl does 166 · other 100")
        self.assertEqual(board.joined(["MacBook Pro (16-inch, 2021)", "64 GB", "macOS 26.7.2"], 40), "MacBook Pro (16-inch, 2021) · 64 GB")

    def test_macs_and_agents_are_named_as_the_collectors_slack_messages_name_them(self):
        macs, agents = board.names()
        self.assertEqual((macs["MacBookPro18,2"], macs["MacBookPro17,1"]), ("MacBook Pro (16-inch, 2021)", "MacBook Pro (13-inch, M1, 2020)"))
        self.assertGreater(len(macs), 30)
        self.assertEqual((agents["claude-code"], agents["codex"]), ("Claude Code", "Codex"))

    def test_this_mac_is_drawn_with_its_numbers_and_fits_every_width(self):
        for width in (100, 80, 56):
            for colour in (False, True):
                text = board.shown(REPORT, STATUS, None, width=width, colour=colour)
                plain = STYLES.sub("", text)
                self.assertEqual(colour, plain != text)
                for line in plain.splitlines():
                    self.assertLessEqual(len(line), width, line)
                for found in ("6,660", "MacBook Pro (16-inch, 2021)", "Claude Code 2.1", "1,196 MB", "empty 119", "Dec 9 23:52",
                              "d917c81 · Dec 10 · up to date", "183 of 199", "`attrapp stats --send`"):
                    self.assertIn(found, plain, (width, found))
                self.assertNotIn("every Mac", plain)

    def test_every_mac_is_drawn_from_each_installations_newest_report(self):
        for width in (100, 56):
            plain = board.shown(REPORT, STATUS, EVERYONE, width=width, colour=False)
            for line in plain.splitlines():
                self.assertLessEqual(len(line), width, line)
            mine = plain.partition("attrapp on every Mac")[2]
            for found in ("6,780", "143", "1 of 2", "4 on 1 Mac", "Codex ×2 · Claude Code", "d917c81 · ed1b631", "·▄█▄"):
                self.assertIn(found, mine, (width, found))
            self.assertRegex(mine, r"\b2\s+1\s+6,780")                     # two Macs, one of them new this week
            # The newest report's Mac comes first, its installation shown where there is room for it.
            self.assertLess(mine.index("MacBook Pro (16-in"), mine.index("MacBook Pro (13-in"))
            # Where the terminal is narrow, the columns that matter least make room for the Mac's name; its installation stays.
            self.assertIn("001122", mine)
            self.assertEqual("Nov 20" in mine, width == 100)

    def test_the_collectors_trouble_is_said_and_a_mac_without_its_token_shows_no_one_elses(self):
        plain = board.shown(REPORT, STATUS, dict(days=30, error="POST /query: 401, Authentication error"), width=100, colour=False)
        self.assertIn("The collector could not be read: POST /query: 401, Authentication error", plain)
        plain = board.shown(REPORT, STATUS, dict(days=30, today="2026-12-10", reports=[], perDay={}, first={}), width=100, colour=False)
        self.assertIn("No Mac sent a report.", plain)

    def test_colour_only_at_a_terminal_and_never_where_no_color_is_set(self):
        terminal = mock.Mock(isatty=lambda: True)
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=False):
            os.environ.pop("NO_COLOR", None)
            self.assertTrue(board.coloured(terminal))
            self.assertFalse(board.coloured(mock.Mock(isatty=lambda: False)))
            with mock.patch.dict(os.environ, {"NO_COLOR": "1"}):
                self.assertFalse(board.coloured(terminal))


class CollectedTests(unittest.TestCase):
    def played(self, keychain, answer=None):
        """collector/deploy.py as stats.collected uses it, its Keychain and its database played."""
        module = types.SimpleNamespace(Stopped=type("Stopped", (Exception,), {}), queries=[])
        module.keychain = lambda name: keychain.get(name)
        module.Cloudflare = lambda token, account: (token, account)
        def query(cloudflare, sql):
            module.queries.append((cloudflare, sql))
            if isinstance(answer, Exception):
                raise answer
            return answer
        module.query = query
        return module

    def test_a_mac_whose_keychain_has_no_token_reads_nothing_whatever_its_environment_says(self):
        module = self.played({})
        with mock.patch.object(stats, "collector", return_value=module), \
                mock.patch.dict(os.environ, {"CLOUDFLARE_API_TOKEN": "t" * 40, "CLOUDFLARE_ACCOUNT_ID": "a" * 32}):
            self.assertIsNone(stats.collected())
        self.assertEqual(module.queries, [])
        with mock.patch.object(stats, "collector", side_effect=FileNotFoundError("collector/deploy.py")):
            self.assertIsNone(stats.collected())

    def test_the_newest_report_of_each_installation_comes_with_the_days_and_the_first_reports(self):
        answer = [[dict(day="2026-12-10", body=json.dumps(REPORT)), dict(day="2026-12-09", body="{not json")],
                  [dict(day="2026-12-09", n=2), dict(day="2026-12-10", n=1)],
                  [dict(installation="00112233aabbccdd", day="2026-11-20")]]
        module = self.played({"cloudflare-token": "t" * 40, "cloudflare-account": "a" * 32}, answer)
        with mock.patch.object(stats, "collector", return_value=module):
            found = stats.collected(days=30)
        (cloudflare, sql), = module.queries
        self.assertEqual(cloudflare, ("t" * 40, "a" * 32))
        self.assertIn("MAX(day)", sql)
        self.assertEqual([each["report"]["installation"] for each in found["reports"]], ["00112233aabbccdd"])
        self.assertEqual((found["perDay"], found["first"], found["days"]),
                         ({"2026-12-09": 2, "2026-12-10": 1}, {"00112233aabbccdd": "2026-11-20"}, 30))
        self.assertRegex(found["today"], r"^\d{4}-\d\d-\d\d$")

    def test_a_collector_that_cannot_be_read_says_why(self):
        module = self.played({"cloudflare-token": "t" * 40, "cloudflare-account": "a" * 32})
        module.query = lambda cloudflare, sql: (_ for _ in ()).throw(module.Stopped("POST /query: 401, Authentication error"))
        with mock.patch.object(stats, "collector", return_value=module):
            self.assertEqual(stats.collected(), dict(days=30, error="POST /query: 401, Authentication error"))


class Terminal(io.StringIO):
    def isatty(self):
        return True


class CommandTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = pathlib.Path(temporary.name).resolve()
        shared = json.loads(settings.SHARED.read_text())
        for target, name, value in ((journal, "PLACES", [root / "journal"]), (settings, "SHARED", root / "settings.json"),
                                    (settings, "LOCAL", root / "settings.local.json")):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        settings.SHARED.write_text(json.dumps(shared))

    def run_attrapp(self, stream, *arguments):
        with mock.patch.object(sys, "argv", ["attrapp", "stats", *arguments]), contextlib.redirect_stdout(stream), \
                mock.patch.object(board, "draw", return_value="the board") as draw, mock.patch.object(stats, "status", return_value=STATUS), \
                mock.patch.object(health, "report") as report:
            simulacrum.main()
        report.assert_not_called()
        return stream.getvalue(), draw.called

    def test_a_terminal_gets_the_board_and_an_agent_a_pipe_or_json_the_numbers(self):
        self.assertEqual(self.run_attrapp(Terminal()), ("the board\n", True))
        for stream, arguments in ((io.StringIO(), ()), (Terminal(), ("--json",))):
            printed, drawn = self.run_attrapp(stream, *arguments)
            self.assertFalse(drawn)
            self.assertEqual(json.loads(printed)["lastSent"], "2026-12-09 23:52")


if __name__ == "__main__":
    unittest.main()
