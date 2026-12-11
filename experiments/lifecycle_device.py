#!/usr/bin/env python3
"""An app's life in a lab device beside a phone's: the matrix of TODO T76.

    lifecycle_device.py run LABEL FIXTURE [--slim] [--only=STEP,…] [--app=audio] [--home=PROGRAM] [--audio=LIBRARY]
                                            [--bluetooth=LIBRARY]
                                            the lab's device "SIMULACRUM LIFE", made almost empty as `xcrun simctl
                                            create` makes a device through the stand-in on this Mac (light_device.apply
                                            with this Mac's settings), or with --slim "SIMULACRUM LIFE SLIM", made slim: a
                                            real Simulator, SpringBoard and all, the referee for what SpringBoard does.
                                            Booted, with Lifecycle (FIXTURE, a build of experiments/lifecycle by
                                            `xctest_device.py build FIXTURE experiments/lifecycle --scheme=Lifecycle`)
                                            and the lab's probe installed, the app is taken through STEPS as a phone's
                                            user and system take an app: the home button, another app, a memory
                                            warning, a URL, a push, Notification Center, Control Center, the app
                                            switcher, the swipe home, the lock, an end and an opening again, a question
                                            over it. Keys and touches go into the device's HID system by the flight
                                            player, as a finger's and a button's come. Every callback the app got, the
                                            gaps in its heartbeat, what RunningBoard decided of it (the device's log),
                                            how its processes ended (launchd's log), a picture after each step and the
                                            device's weight go to evidence/LABEL, with each step judged against a phone
                                            (result.json); the device is shut down again.
                                            --app=audio takes LifecycleAudio instead, the same app with the audio and
                                            bluetooth-central background modes, through the steps that are for it: it
                                            plays in the background and stops, and a heart-rate strap wakes it there.
                                            --home runs another build of the home-screen process in the light device,
                                            --audio puts build/audio-LIBRARY's library into its apps, and --bluetooth
                                            build/bluetooth-LIBRARY's, with a strap played by bluetooth/peripherals.py
                                            that measures every 20 s
    lifecycle_device.py matrix OUT LABEL …  the matrix: a row for each step, what a phone does (from Apple's
                                            documentation, or SpringBoard where it says so) and what each run saw,
                                            judged again, into evidence/OUT as matrix.md and index.html. Boots
                                            nothing
"""
import ctypes
import datetime
import html
import json
import os
import pathlib
import plistlib
import re
import shutil
import socket
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import flight_device as flight                     # the flight player, which sends keys and touches into a device
import state_device as state                       # the memory warning, as Simulator.app's menu gives it
import xctest_device as xctest                     # the lab's devices and how they are booted, weighed and shut down
import light_device                                # (scripts/) what makes a device light, as the stand-in's create does
import shared_device                               # (scripts/) whether a home-screen process answers

ROOT = xctest.ROOT
LIGHT, SLIM = "SIMULACRUM LIFE", "SIMULACRUM LIFE SLIM"
BUNDLE = "dev.scratch.simulacrum.lifecycle"
# The builds of experiments/lifecycle: each app's bundle and its folder in the fixture's products.
APPS = {"lifecycle": (BUNDLE, "Lifecycle.app"), "audio": ("dev.scratch.simulacrum.lifecycle.audio", "LifecycleAudio.app")}
PLAY = "dev.scratch.simulacrum.lifecycle.play"
STRAP = "dev.scratch.simulacrum.lifecycle.strap"     # connect to the strap and subscribe; STRAP + ".end" lets it go
STRAP_SECONDS = 20                                  # how often the strap measures: a frozen app waits that long at most
OTHER_APP, OTHER = ROOT / "build/simctl-probe-sim-2/SimulacrumProbe.app", "dev.scratch.simulacrum.probe"
HOME, LOCK = 0x40, 0x30                             # the consumer page's menu (the home button) and power (the side button)
ASK_LOCATION = "dev.scratch.simulacrum.lifecycle.ask-location"
ASK_NOTIFICATIONS = "dev.scratch.simulacrum.lifecycle.ask-notifications"
WHILE_USING = (0.5, 0.581)                          # "Allow While Using App" on an iPhone 18 Pro (lifecycle-slim-2's question.png)
SILENT_PUSH = {"aps": {"content-available": 1}, "lifecycle": "silent"}
VISIBLE_PUSH = {"aps": {"content-available": 1, "alert": {"title": "Lifecycle", "body": "A push that wakes the app"}}, "lifecycle": "visible"}
# The calls of a scene's life, in the order UIKit makes them: what each step's record is read for.
SCENE = ("scene.willConnect", "scene.willEnterForeground", "scene.didBecomeActive", "scene.willResignActive", "scene.didEnterBackground",
         "scene.didDisconnect")


LIBPROC = ctypes.CDLL("/usr/lib/libproc.dylib")


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def process(pid):
    """How a process of the device stands in the Mac's kernel: whether it is stopped (a freeze), its task's priority and
    the processor time it has used. An app in front runs at 31; RunningBoard's role for one in the background, which it
    sets when macOS has refused it the freeze, is the throttled band, 4 (lifecycle-empty-1). None once it is gone."""
    info, task = ctypes.create_string_buffer(136), ctypes.create_string_buffer(96)
    if not pid or LIBPROC.proc_pidinfo(pid, 3, 0, info, 136) != 136:       # PROC_PIDTBSDINFO, struct proc_bsdinfo
        return None
    known = LIBPROC.proc_pidinfo(pid, 4, 0, task, 96) == 96                # PROC_PIDTASKINFO, struct proc_taskinfo
    return dict(stopped=int.from_bytes(info.raw[4:8], "little") == 4,     # pbi_status SSTOP
                priority=int.from_bytes(task.raw[92:96], "little", signed=True) if known else None,  # pti_priority
                cpu=xctest.tool.processor_seconds(pid))


def until(test, limit, step=0.5):
    """Waits for a condition with a limit: this Mac is busy."""
    end = time.time() + limit
    while time.time() < end:
        found = test()
        if found:
            return found
        time.sleep(step)
    return test()


def key(usage, hold=0.08):
    """A press of a button on the consumer page, down and up."""
    return [dict(at=0, key=usage, page=12, down=True), dict(at=hold, key=usage, page=12, down=False)]


def swipe(points, seconds, hold=0.0):
    """A finger along the points, x and y from the top left as fractions of the screen, in that many seconds, and held
    still at the last for `hold` seconds before it is lifted."""
    steps, count = [], max(len(points), 12)
    for i in range(count):
        part = i / (count - 1) * (len(points) - 1)
        low = min(int(part), len(points) - 2)
        x0, y0 = points[low]
        x1, y1 = points[low + 1]
        f = part - low
        steps.append(dict(at=round(i / (count - 1) * seconds, 3), phase="began" if i == 0 else "moved", finger=1,
                          x=round(x0 + (x1 - x0) * f, 4), y=round(y0 + (y1 - y0) * f, 4)))
    last = steps[-1]
    for i in range(1, int(hold / 0.05) + 1):
        steps.append(dict(last, at=round(seconds + i * 0.05, 3), phase="moved"))
    steps.append(dict(last, at=round(seconds + hold + 0.02, 3), phase="ended"))
    return steps


def tap(x, y):
    return [dict(at=0, phase="began", finger=1, x=x, y=y), dict(at=0.08, phase="ended", finger=1, x=x, y=y)]


# Swipes from the screen's edges, which SpringBoard takes for its own screens on an iPhone without a home button.
NOTIFICATION_CENTER = swipe([(0.25, 0.003), (0.25, 0.7)], 0.35)
CONTROL_CENTER = swipe([(0.9, 0.003), (0.9, 0.7)], 0.35)
UP_FROM_BOTTOM = swipe([(0.5, 0.997), (0.5, 0.45)], 0.2)
SWITCHER = swipe([(0.5, 0.997), (0.5, 0.62)], 0.45, hold=0.6)


class Run:
    """One run of the steps in a booted device: what was done, when, and what the app wrote down."""

    def __init__(self, udid, out, player, bundle=BUNDLE):
        self.udid, self.out, self.player, self.bundle = udid, out, player, bundle
        self.container = None
        self.played = 0
        self.timeline = []

    def did(self, what, **details):
        entry = dict(at=round(time.time(), 3), did=what, **details)
        self.timeline.append(entry)
        say(what, *(f"{k}={v}" for k, v in details.items() if k != "said"))
        return entry

    def simctl(self, what, *arguments, limit=120):
        done = xctest.simctl(*arguments, limit=limit)
        self.did(what, exit=done.returncode, said=(done.stdout + done.stderr).strip()[:300])
        return done

    def play(self, what, steps):
        """Keys and touches into the device's HID system, by the flight player (flightplay.m)."""
        self.played += 1
        plan = self.out / "hands" / f"{self.played:02d}-{what.replace(' ', '-')}.json"
        plan.parent.mkdir(exist_ok=True)
        plan.write_text(json.dumps(steps))
        return self.simctl(what, "spawn", self.udid, str(self.player), str(plan), "0")

    def launch(self):
        return self.simctl("launch", "launch", self.udid, self.bundle, limit=180)

    def notify(self, name):
        return self.simctl(f"notify {name.rsplit('.', 1)[-1]}", "spawn", self.udid, "notifyutil", "-p", name)

    def plan(self, **wanted):
        """What the app is to do when it next goes to the background (Lifecycle.swift, Life.plan)."""
        (self.container / "Documents/plan.json").write_text(json.dumps(wanted))
        self.did("plan", **wanted)

    def life(self):
        """The app's record, from its container on the Mac."""
        try:
            text = (self.container / "Documents/life.ndjson").read_text()
        except OSError:
            return []
        found = []
        for line in text.splitlines():
            try:
                found.append(json.loads(line))
            except ValueError:
                continue
        return found

    def event(self, name, since):
        """The first `name` the app wrote down since SINCE, or None."""
        return next((each for each in self.life() if each.get("event") == name and each.get("at", 0) >= since), None)

    def wait_for(self, name, since, limit):
        found = until(lambda: self.event(name, since), limit)
        self.did(f"waited for {name}", came=round(found["at"] - since, 2) if found else None)
        return found

    def beat_age(self):
        """How long ago the app's heartbeat last beat: more than a second or two, and it is not running."""
        try:
            return round(time.time() - float((self.container / "Documents/beat").read_text().split()[0]), 2)
        except (OSError, ValueError, IndexError):
            return None

    def pid(self):
        """The app's process now, as its record last named it."""
        found = self.life()
        return found[-1].get("pid") if found else None

    def watch(self, seconds, what="watched"):
        """Lets SECONDS go by, as a phone's user would leave the app, and says how long ago it last beat at the end, how
        its process stood then and how much processor time it used meanwhile, with the Mac's load."""
        pid = self.pid()
        first = process(pid)
        time.sleep(seconds)
        last = process(pid)
        used = round(last["cpu"] - first["cpu"], 4) if first and last and None not in (first["cpu"], last["cpu"]) else None
        return self.did(what, seconds=seconds, beatAge=self.beat_age(), pid=pid, stopped=last and last["stopped"],
                        priority=last and last["priority"], cpuUsed=used, load=round(os.getloadavg()[0]))

    def picture(self, name):
        path = self.out / "pictures" / f"{name}.png"
        path.parent.mkdir(exist_ok=True)
        shot = xctest.simctl("io", self.udid, "screenshot", str(path), limit=120)
        if shot.returncode:
            say(f"no picture {name}: {shot.stderr.strip()[:120]}")

    def front(self):
        """The app in front and active again, opened as a session opens it, unless it is."""
        last = [each["event"] for each in self.life() if each.get("event") in SCENE]
        if last and last[-1] == "scene.didBecomeActive":
            return
        since = time.time()
        self.launch()
        self.wait_for("scene.didBecomeActive", since, 60)


# The steps, each from the app in front and active. A step does what a phone's user or system does; what came of it is
# read afterwards from the app's record, RunningBoard's log and launchd's (observe), and judged against PHONE (judge).
def step_launch(run):
    since = time.time()
    run.launch()
    run.wait_for("scene.didBecomeActive", since, 120)


def step_home(run):
    since = time.time()
    run.play("home button", key(HOME))
    run.wait_for("scene.didEnterBackground", since, 20)
    run.watch(15)


def step_front(run):
    since = time.time()
    run.launch()
    run.wait_for("scene.didBecomeActive", since, 60)


def step_background_task(run):
    run.plan(backgroundTask=True)
    since = time.time()
    run.play("home button", key(HOME))
    run.wait_for("scene.didEnterBackground", since, 20)
    run.wait_for("backgroundTask.expired", since, 70)
    run.watch(6)                                     # RunningBoard suspends it some 4.5 s after the handler (lifecycle-empty-2)
    run.watch(10)                                    # the longer watch is the one judged: all of it after the suspension
    run.plan()
    run.front()


def step_other_app(run):
    since = time.time()
    run.simctl("launch the other app", "launch", run.udid, OTHER, limit=180)
    run.wait_for("scene.didEnterBackground", since, 30)
    run.watch(10)
    run.picture("other-app")
    run.front()


def step_memory_warning(run):
    since = time.time()
    run.did("memory warning", touched=str(state.memory_warning(run.udid)))
    run.wait_for("app.didReceiveMemoryWarning", since, 20)


def step_memory_warning_background(run):
    since = time.time()
    run.play("home button", key(HOME))
    run.wait_for("scene.didEnterBackground", since, 20)
    run.watch(10)
    run.did("memory warning", touched=str(state.memory_warning(run.udid)))
    run.watch(10)                                    # brought back by the next step, outside this one: a warning it gets then is not counted


def step_open_url(run):
    since = time.time()
    run.play("home button", key(HOME))
    run.wait_for("scene.didEnterBackground", since, 20)
    run.watch(10)
    since = time.time()
    run.simctl("open a URL", "openurl", run.udid, "lifecycle://matrix")
    # LaunchServices asks "Open in “Lifecycle”?" first, as a phone does for a URL from elsewhere: the user taps Open,
    # the right of its two buttons (lifecycle-empty-1, where nobody did and nothing opened).
    time.sleep(4)
    run.picture("open-url-asked")
    run.play("open tapped", tap(*flight.OPEN))
    run.wait_for("scene.didBecomeActive", since, 60)


def step_silent_push(run):
    # A push that shows something is taken only for an app that may send notifications ("Source is not authorized",
    # lifecycle-empty-2): the app asks, and the question is answered Allow, by a tap or, in the almost-empty device, by
    # the answer this Mac gives one that nobody taps.
    since = time.time()
    run.notify(ASK_NOTIFICATIONS)
    time.sleep(4)
    run.picture("push-asked")
    run.play("allow tapped", tap(*flight.ALLOW))
    run.wait_for("notifications.answered", since, 20)
    since = time.time()
    run.play("home button", key(HOME))
    run.wait_for("scene.didEnterBackground", since, 20)
    run.watch(10)
    since = time.time()
    for name, push in (("silent push", SILENT_PUSH), ("push with an alert", VISIBLE_PUSH)):
        payload = run.out / f"{name.replace(' ', '-')}.json"
        payload.write_text(json.dumps(push))
        if run.simctl(name, "push", run.udid, BUNDLE, str(payload)).returncode == 0:
            break                                    # simctl refuses one with nothing to show (lifecycle-empty-1, -slim-1)
    run.wait_for("push.received", since, 30)
    run.watch(10)
    run.front()


def covered(run, name, opening, closing):
    """A screen of the system's over the app, and away again."""
    since = time.time()
    run.play(f"{name} open", opening)
    run.wait_for("scene.willResignActive", since, 8)
    run.picture(name.replace(" ", "-"))
    run.play(f"{name} closed", closing)
    run.wait_for("scene.didBecomeActive", since, 8)
    run.watch(2)
    run.front()


def step_plays(run):
    """Music, as a phone's user leaves it playing: the app plays in front, goes home, plays on there and stops."""
    run.plan(play=12)
    since = time.time()
    run.notify(PLAY)
    run.wait_for("audio.started", since, 20)
    run.play("home button", key(HOME))
    run.wait_for("scene.didEnterBackground", since, 20)
    run.wait_for("audio.stopped", since, 60)
    run.watch(10)
    run.plan()


def step_bluetooth(run):
    """A strap's measurement for the app frozen in the background, as a connected peripheral's news comes. The app
    subscribes in front and lets the strap go in front again at the end, so that its news wakes the app in no other
    step."""
    since = time.time()
    run.notify(STRAP)
    run.wait_for("bluetooth.subscribed", since, 60)
    since = time.time()
    run.play("home button", key(HOME))
    run.wait_for("scene.didEnterBackground", since, 20)
    run.watch(3)
    frozen = time.time()                             # a measurement from now on comes to a frozen app
    run.wait_for("bluetooth.notified", frozen, STRAP_SECONDS + 20)
    run.watch(18)                                    # woken for some 10 s, then frozen again
    run.watch(2 * STRAP_SECONDS + 5)                 # two more measurements for the frozen app, each to wake it
    run.front()
    since = time.time()
    run.notify(STRAP + ".end")
    run.wait_for("bluetooth.disconnected", since, 30)


def step_notification_center(run):
    covered(run, "notification center", NOTIFICATION_CENTER, UP_FROM_BOTTOM)


def step_control_center(run):
    covered(run, "control center", CONTROL_CENTER, UP_FROM_BOTTOM)


def step_switcher(run):
    covered(run, "app switcher", SWITCHER, tap(0.5, 0.45))


def step_swipe_home(run):
    since = time.time()
    run.play("swipe up from the bottom", UP_FROM_BOTTOM)
    run.wait_for("scene.didEnterBackground", since, 10)
    run.picture("swiped-home")
    run.front()


def step_lock(run):
    since = time.time()
    run.play("side button", key(LOCK))
    went = run.wait_for("scene.didEnterBackground", since, 10)
    run.picture("locked")
    run.watch(5)
    if went:                                         # unlocked only where it was locked: elsewhere the home button goes home
        again = time.time()
        run.play("home button on the lock screen", key(HOME))
        if not run.wait_for("scene.didBecomeActive", again, 5):
            run.play("swipe up on the lock screen", UP_FROM_BOTTOM)
            run.wait_for("scene.didBecomeActive", again, 10)
    run.front()


def step_ended(run):
    since = time.time()
    run.play("home button", key(HOME))
    run.wait_for("scene.didEnterBackground", since, 20)
    run.watch(3)
    run.simctl("terminate", "terminate", run.udid, BUNDLE)
    run.watch(3)
    since = time.time()
    run.launch()
    run.wait_for("scene.didBecomeActive", since, 60)


def step_question(run):
    # Answered as a user would: Allow While Using App, the middle of locationd's three. The almost-empty device answers
    # one that nobody taps after 10 s, by this Mac's settings; SpringBoard waits (lifecycle-slim-2), with the app active
    # under it, and tells the app it resigned and became active again as it goes (lifecycle-slim-3).
    since = time.time()
    run.notify(ASK_LOCATION)
    time.sleep(4)
    run.picture("question")
    run.play("allow while using tapped", tap(*WHILE_USING))
    run.wait_for("location.authorization", since + 1, 20)
    run.wait_for("scene.didBecomeActive", since, 3)
    run.picture("answered")


# Each step: its function, the matrix's name for it, what a phone does in words, and what of that the app's record must
# show: `expect` in that order, `present` anywhere, `absent` nowhere; `suspended`, RunningBoard's suspension after the
# app went to the background and its heartbeat stopped; `restored`, the scene's state given back as it connects again.
STEPS = [
    dict(name="launch", run=step_launch, title="Opened from nothing",
         phone="Launched, its scene connected, to the foreground and active.",
         expect=["app.didFinishLaunching", "scene.willConnect", "scene.willEnterForeground", "scene.didBecomeActive"]),
    dict(name="home", run=step_home, title="The home button",
         phone="Inactive, to the background, and suspended within seconds: it runs no code until it is opened again.",
         expect=["scene.willResignActive", "scene.didEnterBackground"], suspended=True),
    dict(name="front", resumed=True, run=step_front, title="Opened again", fromFront=False,
         phone="To the foreground and active; its heartbeat shows that nothing of it ran while it was suspended.",
         expect=["scene.willEnterForeground", "scene.didBecomeActive"], present=["heartbeat.gap"]),
    dict(name="background-task", resumed=True, run=step_background_task, title="A background task",
         phone="Runs on in the background for about 30 s; the expiration handler is called before the time is up, "
               "then it is suspended.",
         expect=["scene.didEnterBackground", "backgroundTask.began", "backgroundTask.expired"], suspended=True, expires=(20, 35)),
    dict(name="other-app", resumed=True, run=step_other_app, title="Another app opened",
         phone="Inactive, to the background, suspended.",
         expect=["scene.willResignActive", "scene.didEnterBackground"], suspended=True),
    dict(name="memory-warning", run=step_memory_warning, title="Memory warning in front",
         phone="Told to free memory; it stays active.",
         present=["app.didReceiveMemoryWarning"], absent=["scene.willResignActive"]),
    dict(name="memory-warning-background", run=step_memory_warning_background, title="Memory warning in the background",
         phone="Nothing: a suspended app is frozen and not warned. When memory is short the system ends it instead, "
               "without a word.",
         expect=["scene.didEnterBackground"], absent=["app.didReceiveMemoryWarning"], suspended=True),
    dict(name="open-url", resumed=True, run=step_open_url, title="A URL for it from the background",
         phone="Asked “Open in “Lifecycle”?” first; opened, it comes to the foreground and gets the URL.",
         expect=["scene.willEnterForeground", "scene.didBecomeActive"], present=["scene.openURL"]),
    dict(name="silent-push", resumed=True, run=step_silent_push, title="A push that wakes it in the background",
         phone="A push with content-available wakes it in the background for about 30 s, one with nothing to show "
               "as well; then it is suspended again.",
         present=["push.received"]),
    dict(name="notification-center", run=step_notification_center, title="Notification Center pulled down",
         phone="Inactive as it comes down. All the way down it covers the app as the lock screen does, and the app goes "
               "to the background until it is pushed up (SpringBoard in the referee; not checked on a phone).",
         expect=["scene.willResignActive", "scene.didEnterBackground", "scene.willEnterForeground", "scene.didBecomeActive"]),
    dict(name="control-center", run=step_control_center, title="Control Center pulled down",
         phone="Inactive while it is down, active again after; it stays in the foreground.",
         expect=["scene.willResignActive", "scene.didBecomeActive"], absent=["scene.didEnterBackground"]),
    dict(name="switcher", run=step_switcher, title="The app switcher, and back",
         phone="Inactive in the switcher, active again when it is chosen.",
         expect=["scene.willResignActive", "scene.didBecomeActive"], absent=["scene.didEnterBackground"],
         unchecked="the journey's swipe from the bottom edge moved SpringBoard no more than the home-screen process"),
    dict(name="swipe-home", run=step_swipe_home, title="Swipe up from the bottom",
         phone="Home, as with the home button: inactive and to the background.",
         expect=["scene.willResignActive", "scene.didEnterBackground"],
         unchecked="the journey's swipe from the bottom edge moved SpringBoard no more than the home-screen process"),
    dict(name="lock", resumed=True, run=step_lock, title="Locked and unlocked",
         phone="Inactive and to the background when locked (with a passcode its protected files close); "
               "to the foreground and active when unlocked.",
         expect=["scene.willResignActive", "scene.didEnterBackground", "scene.willEnterForeground", "scene.didBecomeActive"]),
    dict(name="ended", run=step_ended, title="Ended in the background, opened again",
         phone="The system ends a suspended app without a word; opened again, it starts cold and its scene's state is "
               "given back.",
         expect=["scene.didEnterBackground", "app.didFinishLaunching", "scene.willConnect", "scene.didBecomeActive"],
         absent=["app.willTerminate"], restored=True),
    dict(name="question", run=step_question, title="A question of the system's over it",
         phone="Shown over the app, which stays active under it. Once it is answered the app has the answer, and is told "
               "at once that it resigned and became active again (SpringBoard in the referee; not checked on a phone).",
         expect=["location.authorization", "scene.willResignActive", "scene.didBecomeActive"]),
    # For LifecycleAudio (--app=audio), which has the audio and bluetooth-central background modes.
    dict(name="plays-in-background", app="audio", run=step_plays, title="Playing in the background, then stopping",
         phone="With the audio background mode it plays on in the background, running, for as long as it plays; once "
               "it has stopped it is suspended like any other app.",
         expect=["audio.started", "scene.didEnterBackground", "audio.stopped"], suspended=True, plays=True),
    dict(name="bluetooth-wake", app="audio", run=step_bluetooth, title="Woken by Bluetooth in the background",
         phone="Suspended in the background; with bluetooth-central a connected peripheral's news wakes it there, each "
               "time, for about 10 s, and it is suspended again.",
         expect=["scene.didEnterBackground", "bluetooth.notified"], wakes=True),
]
BY_NAME = {each["name"]: each for each in STEPS}
# The steps LifecycleAudio is taken through when no others are named: those of the plain app it differs in.
# The strap's step comes before the play: an app that has played through the runtime's own audio is not suspended again
# in a Simulator (docs/knowledge/lifecycle.md).
AUDIO_STEPS = ("launch", "home", "front", "other-app", "bluetooth-wake", "plays-in-background")


def runningboard(udid, since, bundle=BUNDLE, keep=None):
    """What RunningBoard calculated for the app since SINCE, from the device's log: [(at, state, role)], a line where
    it changed, and where it said that it suspended the task and that macOS refused (pid_suspend). Every line of
    RunningBoard's about the app, the assertions it was given among them, goes to KEEP where one is named."""
    start = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(since - 2))
    shown = xctest.simctl("spawn", udid, "log", "show", "--start", start, "--style", "ndjson", "--predicate",
                          f'process == "runningboardd" AND eventMessage CONTAINS "{bundle}"', limit=600)
    if keep:
        keep.write_text(shown.stdout[-20_000_000:])
    return states_of(shown.stdout, bundle)


def states_of(text, bundle=BUNDLE):
    found, last = [], None
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message, stamp = entry.get("eventMessage") or "", entry.get("timestamp") or ""
        try:
            at = datetime.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S.%f%z").timestamp()
        except ValueError:
            continue
        # The bundle and not a longer one that begins with it: LifecycleAudio's begins with Lifecycle's.
        calculated = re.search(r"Calculated state for app<" + re.escape(bundle) + r"(?![\w.])[^>]*>: (\S+) \(role: (\w+)\)", message)
        if calculated:
            if (calculated[1], calculated[2]) != last:
                found.append(dict(at=round(at, 3), state=calculated[1], role=calculated[2]))
                last = (calculated[1], calculated[2])
        elif "Suspending task" in message:
            found.append(dict(at=round(at, 3), said="suspending"))
        elif "pid_suspend() failed" in message:
            found.append(dict(at=round(at, 3), said="pid_suspend refused"))
        elif "Ignoring suspend because this process is simulated" in message:
            found.append(dict(at=round(at, 3), said="suspend skipped: simulated, with background audio"))
    return found


def home_said(path, since):
    """What the light device's home-screen process said from SINCE on (homescreen.m, one JSON line each), with Unix times:
    its own are CFAbsoluteTime, from 2001."""
    found = []
    try:
        with open(path, "rb") as said:
            said.seek(since)
            for line in said.read().decode(errors="replace").splitlines():
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("at"), (int, float)):
                    found.append(dict(entry, at=round(entry["at"] + 978307200, 2)))
    except OSError:
        pass
    return found


def observe(step, events, decided, ends, began, ended, timeline, home=(), sent=()):
    """What came of a step, from the app's record, RunningBoard's states and the ends of the app's processes within it,
    and what the light device's home-screen process did to the app meanwhile (HOME, home_said)."""
    inside = [each for each in events if began <= each.get("at", 0) < ended]
    names = [each["event"] for each in inside]
    seen = dict(events=names, gaps=[round(each["seconds"], 1) for each in inside if each["event"] == "heartbeat.gap"],
                states=sorted({each["state"] for each in inside if "state" in each and each["event"].startswith("scene.")}))
    background = next((each["at"] for each in inside if each["event"] == "scene.didEnterBackground"), None)
    if background:
        suspended = next((each for each in decided if background <= each["at"] < ended and each.get("state") == "running-suspended"), None)
        seen["suspendedAfter"] = round(suspended["at"] - background, 2) if suspended else None
        seen["suspendRefused"] = any(each.get("said") == "pid_suspend refused" and background <= each["at"] < ended for each in decided)
        watched = [entry for entry in timeline if entry["did"] == "watched" and began <= entry["at"] <= ended and entry.get("beatAge") is not None]
        if watched:
            longest = max(watched, key=lambda entry: entry["beatAge"])
            seen.update({key: longest.get(key) for key in ("beatAge", "stopped", "priority", "cpuUsed", "load", "seconds")})
        else:
            seen["beatAge"] = None
    expired = next((each for each in inside if each["event"] == "backgroundTask.expired"), None)
    if expired and background:
        seen["expiredAfter"] = round(expired["at"] - background, 1)
    connected = [each for each in inside if each["event"] == "scene.willConnect"]
    if connected:
        seen["restored"] = bool(connected[-1].get("restored"))
    refresh = [each["event"] for each in inside if each["event"].startswith("refresh.")]
    if refresh:
        seen["refresh"] = refresh[0].split(".", 1)[1]
    seen["ended"] = [dict(how=each["how"]) for pid, each in ends.items() if began <= each["at"] < ended]
    seen["refused"] = [dict(did=entry["did"], said=entry["said"].splitlines()[-1].strip()[:160] if entry.get("said") else "")
                       for entry in timeline if began <= entry["at"] <= ended and entry.get("exit")]
    earlier = [each for each in events if each.get("at", 0) < began and "pid" in each]
    seen["pids"] = sorted({each["pid"] for each in inside + earlier[-1:] if "pid" in each})   # the process it began with, and any after
    did = [each["step"] for each in home if began <= each["at"] < ended and isinstance(each.get("detail"), dict)
           and each["detail"].get("pid") in seen["pids"] and each["step"] in HOME_STEPS]
    if did:
        seen["home"] = did
    started = next((each for each in inside if each["event"] == "audio.started"), None)
    stopped = next((each for each in inside if each["event"] == "audio.stopped"), None)
    if started and stopped and background:
        seen["played"] = round(stopped["at"] - started["at"], 1)
        seen["gapsWhilePlaying"] = [round(each["seconds"], 1) for each in inside
                                    if each["event"] == "heartbeat.gap" and background <= each.get("from", 0) < stopped["at"]]
        seen["suspendedWhilePlaying"] = any(each.get("state") == "running-suspended" and background <= each["at"] < stopped["at"] for each in decided)
        after = next((each for each in decided if each.get("state") == "running-suspended" and each["at"] >= stopped["at"]), None)
        seen["suspendedAfterStop"] = round(after["at"] - stopped["at"], 2) if after else None
    if step.get("wakes") and background:
        # Woken: the measurement came after a gap in the heartbeat, which the app writes down as it runs again.
        gaps = [each for each in inside if each["event"] == "heartbeat.gap" and each.get("from", 0) >= background]
        news = [each for each in inside if each["event"] == "bluetooth.notified" and each["at"] > background + 1]
        woken = next(((gap, item) for item in news for gap in gaps if 0 <= item["at"] - gap.get("to", 0) < 2), None)
        seen["newsInTheBackground"] = len(news)
        if woken:
            gap, item = woken
            seen["frozenBeforeNews"] = round(gap["seconds"], 1)
            again = next((each for each in decided if each.get("state") == "running-suspended" and each["at"] > gap["to"]), None)
            seen["ranAfterNews"] = round(again["at"] - gap["to"], 1) if again else None
        # Every measurement the strap sent (SENT, strap_sent) while RunningBoard had the app suspended, and whether the
        # home-screen process woke it for that within 1.5 s.
        states = [(each["at"], each["state"]) for each in decided if "state" in each]
        wakes = [each["at"] for each in home if each.get("step") == "woken for Bluetooth" and isinstance(each.get("detail"), dict)
                 and each["detail"].get("pid") in seen["pids"]]
        frozen = [at for at, _ in sent if background <= at < ended
                  and next((state for when, state in reversed(states) if when <= at), "").startswith("running-suspended")]
        seen["measurementsWhileSuspended"] = len(frozen)
        seen["missedWakes"] = sum(1 for at in frozen if not any(at <= wake <= at + 1.5 for wake in wakes))
    return seen


# What the home-screen process says it did to an app (homescreen.m, Life).
HOME_STEPS = ("frozen", "thawed", "woken for Bluetooth", "Bluetooth's time over")


def in_order(names, wanted):
    """Whether WANTED come in NAMES in that order, others between them."""
    left = iter(names)
    return all(any(name == each for name in left) for each in wanted)


def judge(step, seen):
    """As on a phone, or how not: (verdict, reasons). `same`, `differs`, or `nothing` where none of the step's calls came."""
    why = []
    names = seen.get("events", [])
    if step.get("expect") and not in_order(names, step["expect"]):
        missing = [each for each in step["expect"] if each not in names]
        why.append(f"no {', '.join(missing)}" if missing else f"not in the order {', '.join(step['expect'])}")
    for each in step.get("present", []):
        if each not in names:
            why.append(f"no {each}")
    for each in step.get("absent", []):
        if each in names:
            why.append(f"{each}, which a phone does not give")
    if step.get("suspended") and "scene.didEnterBackground" in names:
        after, age = seen.get("suspendedAfter"), seen.get("beatAge")
        if after is None:
            why.append("RunningBoard did not suspend it")
        elif seen.get("suspendRefused"):
            why.append(f"RunningBoard suspended it {after} s after it went to the background, and macOS refused the freeze (pid_suspend)")
        elif age is not None and age < 2:
            why.append(f"RunningBoard suspended it {after} s after it went to the background, and it ran on (heartbeat {age} s old)")
        # Otherwise frozen, as on a phone: RunningBoard's pid_suspend, which macOS refuses for the runtime's own
        # processes, is not refused for an app the user installed, and the heartbeat stopped with it. At priority 4 the
        # app had beaten on through its background task, at the same load (lifecycle-empty-2): no starved process. Its
        # processor time is not judged: the watch begins before the suspension, and the app's own going to the
        # background is in it (lifecycle-slim-2: 0.0109 s in 15 s, suspended after 0.43 s).
    if step.get("plays") and "played" in seen:
        if seen["gapsWhilePlaying"]:
            why.append(f"frozen while it played: its heartbeat stood still {max(seen['gapsWhilePlaying'])} s")
        if seen["suspendedWhilePlaying"]:
            why.append("RunningBoard calculated it suspended while it played: nothing said that it played")
    if step.get("wakes") and "scene.didEnterBackground" in names and "bluetooth.notified" in names:
        if "frozenBeforeNews" not in seen:
            why.append("not frozen when the news came: it was running in the background")
        elif seen.get("ranAfterNews") is None:
            why.append("not suspended again after the news")
        elif not 5 <= seen["ranAfterNews"] <= 20:
            why.append(f"ran {seen['ranAfterNews']} s after the news before it was suspended again")
        if seen.get("missedWakes"):
            why.append(f"{seen['missedWakes']} of the strap's {seen['measurementsWhileSuspended']} measurements while it was suspended "
                       "did not wake it")
    if step.get("expires") and "expiredAfter" in seen:
        low, high = step["expires"]
        if not low <= seen["expiredAfter"] <= high:
            why.append(f"the task expired {seen['expiredAfter']} s after the app went to the background")
    if step.get("restored") and seen.get("restored") is False:
        why.append("its scene's state was not given back")
    if step.get("resumed") and len(seen.get("pids", [])) > 1:
        why.append("opened again as a new process: the one in the background was ended")
    for each in seen.get("refused", []):
        why.append(f"{each['did']} refused: {each['said']}")
    relevant = set(step.get("expect", [])) | set(step.get("present", []))
    if why and relevant and not relevant & set(names):
        return "nothing", why
    return ("differs" if why else "same"), why


def strap(out, port):
    """bluetooth/peripherals.py with a heart-rate strap that measures every STRAP_SECONDS, its record in OUT; running
    once it says where it serves."""
    played = out / "strap.json"
    played.write_text(json.dumps({"peripherals": [{
        "identifier": "5C1E2A4B-7D3F-4E61-9A20-3B7C1D0E2F11", "name": "Slow Strap", "rssi": -50,
        "services": [{"uuid": "180D", "characteristics": [
            {"uuid": "2A37", "properties": ["notify"], "play": "heartRate", "from": 60, "to": 70, "every": STRAP_SECONDS}]}]}]}))
    record = out / "strap.log"
    with record.open("w") as log:
        server = subprocess.Popen([sys.executable, str(ROOT / "bluetooth/peripherals.py"), str(played), f"--port={port}"],
                                  stdout=log, stderr=subprocess.STDOUT)
    assert until(lambda: "serving" in record.read_text(), 30), "the strap's host did not start"
    return server


def strap_sent(record):
    """The strap's measurements as its host sent them, from its record (strap): [(at, value)]."""
    sent = []
    try:
        for line in record.read_text().splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry.get("event"), dict) and entry["event"].get("event") == "value":
                sent.append((entry["at"], entry["event"].get("value")))
    except OSError:
        pass
    return sent


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def run(label, fixture, slim, only, app="lifecycle", home=None, audio=None, bluetooth=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    bundle, folder = APPS[app]
    built = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator" / folder
    assert built.exists(), f"build/{fixture} has no {folder}; run `xctest_device.py build {fixture} experiments/lifecycle --scheme=Lifecycle`"
    libraries = {kind: ROOT / "build" / f"{kind}-{given}" / f"attrapp-{kind}.dylib" for kind, given in (("audio", audio), ("bluetooth", bluetooth)) if given}
    for each in libraries.values():
        assert each.exists(), f"no {each.relative_to(ROOT)}"
    assert not (slim and (home or libraries)), "--home, --audio and --bluetooth are for the light device, whose home-screen process puts libraries into apps"
    name = SLIM if slim else LIGHT
    udid, now = xctest.device(name)
    assert now == "Shutdown", f"{name} is {now}; shut it down first"
    chosen = [BY_NAME[each] for each in only] if only else [BY_NAME[each] for each in AUDIO_STEPS] if app == "audio" else STEPS
    # A step for the other app is not taken, nor a strap's news without the Bluetooth library.
    steps = [step for step in chosen if step.get("app", app) == app and not (step.get("wakes") and "bluetooth" not in libraries)]
    if steps[0]["name"] != "launch":
        steps = [BY_NAME["launch"], *steps]
    result = dict(label=label, fixture=fixture, app=app, device=dict(name=name, udid=udid, level="slim" if slim else "empty"),
                  home=home and str(pathlib.Path(home).resolve()), libraries={kind: str(path.relative_to(ROOT)) for kind, path in libraries.items()},
                  steps=[])
    before, began = set(xctest.tool.processes()), time.time()
    home_log = light_device.DEVICES / udid / "home.ndjson"
    home_from = home_log.stat().st_size if home_log.exists() else 0
    player = flight.newest() / flight.PLAYER
    server, inserted = None, None
    try:
        result["light"] = light_device.apply(udid, "slim" if slim else "empty")
        if home or "bluetooth" in libraries:
            job = light_device.home_job(udid, shared_device.lab())
            written = plistlib.loads(job.read_bytes())
            if home:
                written["Program"] = result["home"]
            if "bluetooth" in libraries:
                port = free_port()
                server = strap(out, port)
                written["EnvironmentVariables"].update(HOMESCREEN_BLUETOOTH=f"127.0.0.1:{port}", HOMESCREEN_BLUETOOTH_LIBRARY=str(libraries["bluetooth"]))
            job.write_bytes(plistlib.dumps(written, fmt=plistlib.FMT_XML))
        booted = xctest.simctl("boot", udid, limit=600)
        assert booted.returncode == 0, f"simctl boot exited {booted.returncode}: {booted.stderr.strip()[:300]}"
        if slim:
            xctest.simctl("bootstatus", udid, limit=900)
        else:
            host = dict(socket=str(light_device.switches(udid).with_name("attrapp.sock")))
            assert until(lambda: shared_device.answers(host), 300), "the home-screen process did not come up"
        if "audio" in libraries:
            assert xctest.insert(udid, libraries["audio"]), "the device's home-screen process puts no libraries into apps"
            inserted = xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / libraries["audio"].name
        xctest.simctl("uninstall", udid, bundle, limit=300)
        for each in (built, OTHER_APP):
            installed = xctest.simctl("install", udid, str(each), limit=600)
            assert installed.returncode == 0, f"{each.name} was not installed: {installed.stderr.strip()[:300]}"
        result["weightAfterBoot"] = xctest.weight(udid, before)
        running = Run(udid, out, player, bundle)
        found = xctest.simctl("get_app_container", udid, bundle, "data", limit=60)
        assert found.returncode == 0, f"{bundle} has no data container: {found.stderr.strip()[:300]}"
        running.container = pathlib.Path(found.stdout.strip())
        for step in steps:
            say(f"— {step['name']}")
            if step["name"] != "launch" and step.get("fromFront", True):
                running.front()
            started = time.time()
            try:
                step["run"](running)
            except Exception as error:                   # one step that fails is evidence; the rest still run
                running.did("step raised", error=f"{type(error).__name__}: {error}"[:300])
            result["steps"].append(dict(name=step["name"], began=round(started, 3), ended=round(time.time(), 3)))
            running.picture(step["name"])
        result["weightAtTheEnd"] = xctest.weight(udid, before)
        decided = runningboard(udid, began, bundle, out / "runningboard.ndjson")
        ends = flight.process_ends(udid, bundle, began, 0)
        offset = time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW)
        ends = {pid: dict(each, at=each["at"] + offset) for pid, each in ends.items()}
        events = running.life()
        told = [] if slim else home_said(home_log, home_from)
        sent = strap_sent(out / "strap.log") if server else []
        (out / "life.ndjson").write_text("".join(json.dumps(each) + "\n" for each in events))
        (out / "runningboard.json").write_text(json.dumps(decided, indent=1) + "\n")
        (out / "timeline.json").write_text(json.dumps(running.timeline, indent=1) + "\n")
        for each in result["steps"]:
            step = BY_NAME[each["name"]]
            each["seen"] = observe(step, events, decided, ends, each["began"], each["ended"], running.timeline, told, sent)
            each["verdict"], each["why"] = judge(step, each["seen"])
            say(f"{each['name']}: {each['verdict']}" + (f" ({'; '.join(each['why'])})" if each["why"] else ""))
    finally:
        if home_log.exists():
            with open(home_log, "rb") as said:
                said.seek(home_from)
                (out / "home.ndjson").write_bytes(said.read())
        if inserted:                                 # the device's apps go without the audio library again
            inserted.unlink(missing_ok=True)
        xctest.simctl("shutdown", udid, limit=300)
        if server:
            server.terminate()
            server.wait(30)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        result["seconds"] = round(time.time() - began)
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['seconds']} s; evidence/{label}/result.json")
    return result


# The matrix's columns: a run's level, and the words for it.
COLUMNS = {"slim": "Simulator (SpringBoard, slim)", "empty": "attrapp light device"}
APP_NAMES = {"audio": "an app with the audio and bluetooth-central modes"}
MARKS = {"same": "✓", "differs": "✗", "nothing": "✗"}


def cell(each, step):
    """✓ with the calls the app got and how long it stood frozen, or ✗ with how it was not as on a phone."""
    if not each:
        return "not run"
    if step.get("unchecked"):
        return f"– not checked: {step['unchecked']}"
    if each["why"]:
        return f"{MARKS[each['verdict']]} " + "; ".join(each["why"])
    seen = each["seen"]
    calls = [name.split(".", 1)[1] for name in seen.get("events", [])
             if name.startswith(("scene.", "push.received", "push.completed", "backgroundTask."))
             and name != "scene.stateRestorationActivity"]
    said = ", ".join(calls[:8]) or "as on a phone"
    if step.get("expires") and seen.get("expiredAfter") is not None:
        said += f"; expired {seen['expiredAfter']} s after it went to the background"
    if step.get("plays") and seen.get("played") is not None:
        said += f"; played {seen['played']} s, ran on in the background meanwhile"
        if seen.get("suspendedAfterStop") is not None:
            said += f"; frozen {seen['suspendedAfterStop']} s after it stopped, no heartbeat for {seen.get('beatAge')} s"
    elif step.get("suspended") and seen.get("suspendedAfter") is not None:
        said += f"; frozen {seen['suspendedAfter']} s after, no heartbeat for {seen.get('beatAge')} s"
    if step.get("wakes") and seen.get("ranAfterNews") is not None:
        said += f"; frozen {seen['frozenBeforeNews']} s, woken by the strap's news, ran {seen['ranAfterNews']} s and frozen again"
    if seen.get("home"):
        said += f" (by the home-screen process: {', '.join(dict.fromkeys(seen['home']))})"
    if seen.get("gaps"):
        said += f"; its heartbeat had stood still for {max(seen['gaps'])} s"
    return "✓ " + said


def matrix(out_label, labels):
    out = ROOT / "evidence" / out_label
    out.mkdir(parents=True)
    runs = [json.loads((ROOT / "evidence" / label / "result.json").read_text()) for label in labels]
    header = ["", "iPhone"] + [f"{COLUMNS[r['device']['level']]}{', ' + APP_NAMES[r['app']] if r.get('app', 'lifecycle') != 'lifecycle' else ''}, "
                               f"{r['label']}" for r in runs]
    rows = []
    for step in STEPS:
        found = [next((each for each in r["steps"] if each["name"] == step["name"]), None) for r in runs]
        for each in filter(None, found):             # judged again by today's rules, from what the run saw
            each["verdict"], each["why"] = judge(step, each["seen"])
        rows.append([step["title"], step["phone"]] + [cell(each, step) for each in found])
    refresh = []
    for r in runs:
        said = {each["seen"].get("refresh") for each in r["steps"]} - {None}
        refresh.append("✓ submitted" if "submitted" in said else ("✗ refused (BGTaskScheduler unavailable)" if "refused" in said else "not seen"))
    rows.append(["A refresh asked of BGTaskScheduler", "Accepted; the system runs it later, when it sees fit."] + refresh)
    markdown = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    markdown += ["| " + " | ".join(cell.replace("|", "/") for cell in row) + " |" for row in rows]
    (out / "matrix.md").write_text("\n".join(markdown) + "\n")
    (out / "matrix.json").write_text(json.dumps(dict(labels=labels, header=header, rows=rows), indent=1, ensure_ascii=False) + "\n")
    (out / "index.html").write_text(page(header, rows, labels))
    print("\n".join(markdown))
    say(f"evidence/{out_label}/index.html")


def page(header, rows, labels):
    def td(text):
        kind = "same" if text.startswith("✓") else "differs" if text.startswith("✗") else "unchecked" if text.startswith("–") else ""
        return f'<td class="{kind}">{html.escape(text)}</td>'
    body = "\n".join("<tr><th>" + html.escape(row[0]) + "</th>" + "".join(td(text) for text in row[1:]) + "</tr>" for row in rows)
    head = "".join(f"<th>{html.escape(text)}</th>" for text in header)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>App lifecycle matrix</title>
<style>
:root {{ --text: #1d1d1f; --muted: #6e6e73; --line: #d2d2d7; --page: #ffffff; --same: #e8f5e9; --differs: #fdecea; }}
@media (prefers-color-scheme: dark) {{
  :root {{ --text: #f5f5f7; --muted: #a1a1a6; --line: #3a3a3c; --page: #1c1c1e; --same: #1e3a24; --differs: #3d1f1c; }}
}}
body {{ margin: 0; padding: 24px 16px; background: var(--page); color: var(--text); font: 14px/1.45 -apple-system, BlinkMacSystemFont, sans-serif; }}
h1 {{ font-size: 20px; margin: 0 0 4px; }}
p {{ color: var(--muted); margin: 0 0 16px; max-width: 70em; }}
.scroll {{ overflow-x: auto; }}
table {{ border-collapse: collapse; min-width: 900px; }}
th, td {{ border: 1px solid var(--line); padding: 8px 10px; text-align: left; vertical-align: top; }}
thead th {{ position: sticky; top: 0; background: var(--page); }}
tbody th {{ white-space: nowrap; }}
td.same {{ background: var(--same); }}
td.differs {{ background: var(--differs); }}
td.unchecked {{ color: var(--muted); }}
</style>
</head>
<body>
<h1>An app's life: phone, Simulator and attrapp</h1>
<p>Each row is a step of experiments/lifecycle_device.py, done to the lab's Lifecycle app as a phone's user or system does it. The
iPhone column is what Apple documents, or, where it says so, what SpringBoard did in the referee; no phone has been tried. The
others are what the app was told, measured in the runs {html.escape(', '.join(labels))} (TODO T76). ✓ as on a phone, ✗ not,
– not checked. "Frozen" is RunningBoard's suspension, after which the app's heartbeat, every 100 ms, stopped.</p>
<div class="scroll"><table>
<thead><tr>{head}</tr></thead>
<tbody>
{body}
</tbody>
</table></div>
</body>
</html>
"""


def main():
    arguments = [argument for argument in sys.argv[1:] if not argument.startswith("--")]
    options = dict(argument[2:].split("=", 1) if "=" in argument else (argument[2:], True) for argument in sys.argv[1:] if argument.startswith("--"))
    if arguments[:1] == ["run"] and len(arguments) == 3:
        only = [each for each in str(options.get("only", "")).split(",") if each]
        assert all(each in BY_NAME for each in only), f"steps are {', '.join(BY_NAME)}"
        assert options.get("app", "lifecycle") in APPS, f"apps are {', '.join(APPS)}"
        run(arguments[1], arguments[2], bool(options.get("slim")), only, options.get("app", "lifecycle"), options.get("home"),
            options.get("audio"), options.get("bluetooth"))
    elif arguments[:1] == ["matrix"] and len(arguments) >= 3:
        matrix(arguments[1], arguments[2:])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
