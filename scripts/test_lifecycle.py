"""An app's life beside a phone's (experiments/lifecycle_device.py, TODO T76): how RunningBoard's log is read, how a
step is judged against a phone, and how the matrix is written. No device is booted and no tool of the Mac's is run.
"""
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import lifecycle_device as life

APP = "app<dev.scratch.simulacrum.lifecycle((null))>"


def logged(stamp, message):
    return json.dumps({"timestamp": f"2026-12-10 15:00:{stamp}+0100", "eventMessage": message})


def events(*names, start=100.0):
    return [dict(event=name, at=start + i) for i, name in enumerate(names)]


class RunningBoardsLog(unittest.TestCase):
    def test_reads_each_change_of_state_once_and_the_refused_suspension(self):
        text = "\n".join([
            logged("01.000000", f"Calculated state for {APP}: running-active (role: UserInteractiveFocal) (endowments: …)"),
            logged("01.100000", f"Calculated state for {APP}: running-active (role: UserInteractiveFocal) (endowments: …)"),
            logged("02.000000", f"[{APP}:4242] Suspending task."),
            logged("02.000500", f"Calculated state for {APP}: running-suspended (role: None) (endowments: …)"),
            logged("02.003000", f"[{APP}:4242] pid_suspend() failed with error 1: Operation not permitted"),
            logged("02.004000", "Calculated state for app<com.apple.Preferences((null))>: running-suspended (role: None)"),
            "not json",
        ])
        found = life.states_of(text)
        self.assertEqual([each.get("state") or each.get("said") for each in found],
                         ["running-active", "suspending", "running-suspended", "pid_suspend refused"])
        self.assertAlmostEqual(found[2]["at"] - found[0]["at"], 1.0005, places=3)


class Judged(unittest.TestCase):
    def seen(self, step, names, decided=(), timeline=(), ends=None):
        return life.observe(life.BY_NAME[step], events(*names), list(decided), ends or {}, 99, 200, list(timeline))

    def test_suspended_by_runningboard_but_running_on_is_not_as_on_a_phone(self):
        seen = self.seen("home", ["scene.willResignActive", "scene.didEnterBackground"],
                         decided=[dict(at=101.4, state="running-suspended", role="None")],
                         timeline=[dict(at=116, did="watched", beatAge=0.1)])
        self.assertEqual(seen["suspendedAfter"], 0.4)
        self.assertEqual(life.judge(life.BY_NAME["home"], seen),
                         ("differs", ["RunningBoard suspended it 0.4 s after it went to the background, and it ran on (heartbeat 0.1 s old)"]))

    def test_suspended_and_stopped_is_as_on_a_phone(self):
        seen = self.seen("home", ["scene.willResignActive", "scene.didEnterBackground"],
                         decided=[dict(at=101.4, state="running-suspended", role="None")],
                         timeline=[dict(at=116, did="watched", beatAge=14.2, stopped=True, priority=4, cpuUsed=0.0, load=12, seconds=15)])
        self.assertEqual(life.judge(life.BY_NAME["home"], seen), ("same", []))

    def test_a_heartbeat_stopped_by_runningboards_suspension_is_frozen(self):
        # The kernel keeps a suspended task's status as running: the stop is in the heartbeat. Processor time is kept
        # but not judged, for the watch begins before the suspension (lifecycle-slim-2).
        seen = self.seen("home", ["scene.willResignActive", "scene.didEnterBackground"],
                         decided=[dict(at=101.4, state="running-suspended", role="None")],
                         timeline=[dict(at=110, did="watched", beatAge=3.0, stopped=False, priority=4, cpuUsed=0.0, load=11, seconds=10),
                                   dict(at=116, did="watched", beatAge=14.2, stopped=False, priority=4, cpuUsed=0.0109, load=11, seconds=15)])
        self.assertEqual((seen["priority"], seen["cpuUsed"], seen["load"], seen["seconds"]), (4, 0.0109, 11, 15))
        self.assertEqual(life.judge(life.BY_NAME["home"], seen), ("same", []))

    def test_a_freeze_macos_refused_is_not_as_on_a_phone(self):
        seen = self.seen("home", ["scene.willResignActive", "scene.didEnterBackground"],
                         decided=[dict(at=101.4, state="running-suspended", role="None"), dict(at=101.41, said="pid_suspend refused")],
                         timeline=[dict(at=116, did="watched", beatAge=4.0, stopped=False, priority=4, cpuUsed=0.0, load=230, seconds=15)])
        self.assertEqual(life.judge(life.BY_NAME["home"], seen),
                         ("differs", ["RunningBoard suspended it 0.4 s after it went to the background, and macOS refused the freeze (pid_suspend)"]))

    def test_never_suspended_says_so(self):
        seen = self.seen("other-app", ["scene.willResignActive", "scene.didEnterBackground"], timeline=[dict(at=116, did="watched", beatAge=0.1)])
        self.assertEqual(life.judge(life.BY_NAME["other-app"], seen), ("differs", ["RunningBoard did not suspend it"]))

    def test_a_screen_over_the_app_that_never_came_is_nothing(self):
        seen = self.seen("control-center", [])
        verdict, why = life.judge(life.BY_NAME["control-center"], seen)
        self.assertEqual(verdict, "nothing")
        self.assertEqual(why, ["no scene.willResignActive, scene.didBecomeActive"])

    def test_notification_center_all_the_way_down_sends_the_app_to_the_background(self):
        # As SpringBoard does in the referee (lifecycle-slim-2), where Control Center leaves the app in the foreground.
        names = ["scene.willResignActive", "scene.didBecomeActive", "scene.willResignActive", "scene.didEnterBackground",
                 "scene.willEnterForeground", "scene.didBecomeActive"]
        self.assertEqual(life.judge(life.BY_NAME["notification-center"], self.seen("notification-center", names)), ("same", []))

    def test_a_screen_over_the_app_must_not_send_it_to_the_background(self):
        seen = self.seen("control-center", ["scene.willResignActive", "scene.didEnterBackground", "scene.willEnterForeground", "scene.didBecomeActive"])
        self.assertEqual(life.judge(life.BY_NAME["control-center"], seen),
                         ("differs", ["scene.didEnterBackground, which a phone does not give"]))

    def test_a_question_answered_ends_with_a_resign_and_becoming_active(self):
        # SpringBoard leaves the app active under locationd's question and tells it both at once as the answer goes
        # (lifecycle-slim-3); the light device tells it nothing (lifecycle-empty-3).
        springboard = ["asked", "location.authorization", "scene.willResignActive", "scene.didBecomeActive"]
        self.assertEqual(life.judge(life.BY_NAME["question"], self.seen("question", springboard)), ("same", []))
        self.assertEqual(life.judge(life.BY_NAME["question"], self.seen("question", ["asked", "location.authorization"])),
                         ("differs", ["no scene.willResignActive, scene.didBecomeActive"]))

    def strap_step(self, wakes):
        """The strap's step: frozen from 102, woken at each of WAKES; measurements at 110 and 129.9."""
        names = events("scene.willResignActive", "scene.didEnterBackground", start=99.0)
        gap = dict(event="heartbeat.gap", at=130.05, seconds=28.0, **{"from": 102.0, "to": 130.0})
        news = dict(event="bluetooth.notified", at=130.1, value="0040")
        happened = [dict(each, pid=7) for each in (*names, gap, news)]
        decided = [dict(at=102.0, state="running-suspended", role="None"), dict(at=130.0, state="running-active", role="NonUserInteractive"),
                   dict(at=141.0, state="running-suspended", role="None")]
        home = [dict(at=at, step="woken for Bluetooth", detail=dict(pid=7, bytes=125, held=True)) for at in wakes]
        sent = [(110.0, "0041"), (129.9, "0040"), (135.0, "0042")]     # the last while it runs: no wake wanted
        return life.observe(life.BY_NAME["bluetooth-wake"], happened, decided, {}, 99, 200, [], home, sent)

    def test_a_measurement_that_came_while_suspended_and_woke_nothing_is_said(self):
        # A blocked recv() in a frozen app took the bytes before the home-screen process saw them (lifecycle-audio-empty-7).
        seen = self.strap_step([130.0])
        self.assertEqual((seen["measurementsWhileSuspended"], seen["missedWakes"]), (2, 1))
        self.assertEqual((seen["frozenBeforeNews"], seen["ranAfterNews"]), (28.0, 11.0))
        self.assertEqual(life.judge(life.BY_NAME["bluetooth-wake"], seen),
                         ("differs", ["1 of the strap's 2 measurements while it was suspended did not wake it"]))

    def test_every_measurement_while_suspended_woke_it(self):
        seen = self.strap_step([110.1, 130.0])
        self.assertEqual((seen["measurementsWhileSuspended"], seen["missedWakes"]), (2, 0))
        self.assertEqual(life.judge(life.BY_NAME["bluetooth-wake"], seen), ("same", []))

    def test_the_strap_record_gives_each_measurement_sent(self):
        with tempfile.TemporaryDirectory() as folder:
            record = pathlib.Path(folder) / "strap.log"
            record.write_text("\n".join(json.dumps(line) for line in (
                {"at": 1.0, "serving": "127.0.0.1:5810"},
                {"at": 2.0, "to": ["127.0.0.1", 5], "event": {"event": "notifying", "on": True}},
                {"at": 3.5, "to": ["127.0.0.1", 5], "event": {"event": "value", "value": "0042", "notification": True}})) + "\nnot json\n")
            self.assertEqual(life.strap_sent(record), [(3.5, "0042")])
            self.assertEqual(life.strap_sent(pathlib.Path(folder) / "none.log"), [])

    def test_opened_again_wants_the_gap_of_its_freeze(self):
        names = ["scene.willEnterForeground", "scene.didBecomeActive"]
        self.assertEqual(life.judge(life.BY_NAME["front"], self.seen("front", names)), ("differs", ["no heartbeat.gap"]))
        frozen = events("heartbeat.gap", *names)
        frozen[0]["seconds"] = 14.6
        seen = life.observe(life.BY_NAME["front"], frozen, [], {}, 99, 200, [])
        self.assertEqual(seen["gaps"], [14.6])
        self.assertEqual(life.judge(life.BY_NAME["front"], seen), ("same", []))

    def test_a_background_task_that_expires_late_is_said(self):
        names = ["scene.willResignActive", "scene.didEnterBackground", "backgroundTask.began"]
        timed = events(*names) + [dict(event="backgroundTask.expired", at=101 + 40)]
        seen = life.observe(life.BY_NAME["background-task"], timed, [dict(at=142, state="running-suspended", role="None")], {}, 99, 200,
                            [dict(at=150, did="watched", beatAge=8, stopped=True)])
        self.assertEqual(seen["expiredAfter"], 40)
        self.assertEqual(life.judge(life.BY_NAME["background-task"], seen),
                         ("differs", ["the task expired 40.0 s after the app went to the background"]))

    def test_an_app_opened_again_without_its_state_is_not_as_on_a_phone(self):
        names = events("scene.didEnterBackground", "app.didFinishLaunching", "scene.willConnect", "scene.didBecomeActive")
        seen = life.observe(life.BY_NAME["ended"], names, [], {}, 99, 200, [])
        self.assertIs(seen["restored"], False)
        self.assertEqual(life.judge(life.BY_NAME["ended"], seen), ("differs", ["its scene's state was not given back"]))
        names[2]["restored"] = {"type": "dev.scratch.simulacrum.lifecycle.restore", "info": {"launch": 1}}
        seen = life.observe(life.BY_NAME["ended"], names, [], {}, 99, 200, [])
        self.assertEqual(life.judge(life.BY_NAME["ended"], seen), ("same", []))

    def test_opened_again_as_a_new_process_is_not_resumed(self):
        earlier = [dict(event="scene.didEnterBackground", at=90, pid=7652)]
        later = [dict(event="app.willFinishLaunching", at=100, pid=9238), dict(event="scene.willEnterForeground", at=101, pid=9238),
                 dict(event="scene.didBecomeActive", at=102, pid=9238), dict(event="heartbeat.gap", at=103, pid=9238, seconds=3)]
        seen = life.observe(life.BY_NAME["front"], earlier + later, [], {}, 99, 200, [])
        self.assertEqual(seen["pids"], [7652, 9238])
        self.assertEqual(life.judge(life.BY_NAME["front"], seen),
                         ("differs", ["opened again as a new process: the one in the background was ended"]))
        resumed = [dict(each, pid=7652) for each in later]
        self.assertEqual(life.judge(life.BY_NAME["front"], life.observe(life.BY_NAME["front"], earlier + resumed, [], {}, 99, 200, [])),
                         ("same", []))

    def test_a_command_the_simulator_refused_is_said(self):
        timeline = [dict(at=120, did="silent push", exit=121, said="An error was encountered processing the command (domain=UNErrorDomain, "
                                                                  "code=1401):\n\tNotification has no user visible content"),
                    dict(at=121, did="push with an alert", exit=0, said="")]
        seen = life.observe(life.BY_NAME["silent-push"], events("scene.didEnterBackground", "push.received"), [], {}, 99, 200, timeline)
        self.assertEqual(life.judge(life.BY_NAME["silent-push"], seen),
                         ("differs", ["silent push refused: Notification has no user visible content"]))

    def test_a_refresh_is_read_as_submitted_or_refused(self):
        seen = self.seen("home", ["scene.didEnterBackground", "refresh.refused"])
        self.assertEqual(seen["refresh"], "refused")

    def test_in_order_allows_others_between(self):
        self.assertTrue(life.in_order(["a", "x", "b", "y", "c"], ["a", "b", "c"]))
        self.assertFalse(life.in_order(["b", "a", "c"], ["a", "b", "c"]))


class Hands(unittest.TestCase):
    def test_a_swipe_begins_moves_is_held_and_ends_where_it_was_held(self):
        steps = life.swipe([(0.5, 0.997), (0.5, 0.62)], 0.45, hold=0.6)
        self.assertEqual(steps[0]["phase"], "began")
        self.assertEqual(steps[-1]["phase"], "ended")
        self.assertEqual({each["phase"] for each in steps[1:-1]}, {"moved"})
        self.assertEqual((steps[-1]["x"], steps[-1]["y"]), (0.5, 0.62))
        self.assertAlmostEqual(steps[-1]["at"], 0.45 + 0.6 + 0.02, places=3)
        self.assertEqual([each["at"] for each in steps], sorted(each["at"] for each in steps))

    def test_a_button_is_pressed_on_the_consumer_page(self):
        self.assertEqual(life.key(life.HOME), [dict(at=0, key=0x40, page=12, down=True), dict(at=0.08, key=0x40, page=12, down=False)])


class Matrix(unittest.TestCase):
    def test_writes_a_row_for_each_step_and_one_for_the_refresh(self):
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            run = root / "evidence/run-1"
            run.mkdir(parents=True)
            steps = [dict(name="home", verdict="same", why=[],               # judged again by today's rules
                          seen=dict(events=["scene.willResignActive", "scene.didEnterBackground"], refresh="refused")),
                     dict(name="memory-warning", verdict="same", why=[], seen=dict(events=["app.didReceiveMemoryWarning", "scene.didBecomeActive"])),
                     dict(name="switcher", verdict="nothing", why=["no scene.willResignActive, scene.didBecomeActive"], seen=dict(events=[]))]
            (run / "result.json").write_text(json.dumps(dict(label="run-1", device=dict(level="empty"), steps=steps)))
            with mock.patch.object(life, "ROOT", root), mock.patch("builtins.print"):
                life.matrix("matrix-1", ["run-1"])
            written = json.loads((root / "evidence/matrix-1/matrix.json").read_text())
            self.assertEqual(len(written["rows"]), len(life.STEPS) + 1)
            rows = {row[0]: row for row in written["rows"]}
            self.assertEqual(rows["The home button"][2], "✗ RunningBoard did not suspend it")
            self.assertEqual(rows["Memory warning in front"][2], "✓ didBecomeActive")
            self.assertEqual(rows["Opened again"][2], "not run")
            self.assertTrue(rows["The app switcher, and back"][2].startswith("– not checked: the journey's swipe from the bottom edge"))
            self.assertEqual(rows["A refresh asked of BGTaskScheduler"][2], "✗ refused (BGTaskScheduler unavailable)")
            page = (root / "evidence/matrix-1/index.html").read_text()
            self.assertTrue(page.startswith("<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">"))
            with self.assertRaises(FileExistsError), mock.patch.object(life, "ROOT", root):
                life.matrix("matrix-1", ["run-1"])     # a label is used once


if __name__ == "__main__":
    unittest.main()
