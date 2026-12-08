#!/usr/bin/env python3
"""The system's permission questions for an app in a lab device: what an app is told when it asks for contacts,
photos, calendars and location and nothing has answered for it beforehand. A whole Simulator's SpringBoard shows
each question and waits for a tap; the almost-empty device has nothing that can show one (TODO T38).

    asks_device.py run LABEL FIXTURE MODE [--grant] [--keyboard] [--notifications[=allow|deny|ask]] [--lazy[=services|events|copies|all-copies]]
                   [--idle-exit=SECONDS] [--alerts=observe|allow|deny]

FIXTURE is a build of experiments/asks (`xctest_device.py build LABEL experiments/asks --scheme=Asks`). MODE is
`slim`, the lab's slim device with SpringBoard, or `empty`, the almost-empty device with the jobs a test needs.
The app is installed afresh, uninstalled first so that nothing it was told before is kept, and opened with
`-autoAsk YES`, which makes it ask for all four at once. With --grant, `simctl privacy grant` answers each before
the app is opened, as a session can; `simctl privacy reset` takes away first what an earlier run was told. With --lazy every job that starts only when it is asked for is left on in
an empty device (xctest_device.boot_empty), and which of them ran is written down with the weights; with
--idle-exit the home-screen process ends daemons that have been idle that long, and the device is weighed again
two minutes after the answers; with --alerts the home-screen process takes the system's alerts, writes each
down and answers the permission questions as given (observe answers none). What the
app was told and when (Documents/state.json), a picture after the answers or after a minute, the device's log
of the processes the questions go through, and launchd's record of services asked for in vain go to
evidence/LABEL; the device is shut down again.
"""
import ctypes
import json
import pathlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import signals_device as signals                   # one step, the app's own record, waiting for a condition
import xctest_device as xctest                     # the lab's devices and how they are booted, weighed and shut down

ROOT = xctest.ROOT
BUNDLE = "dev.scratch.simulacrum.asks"
QUESTIONS = ("contacts", "photos", "calendars", "location", "tracking")
GRANTS = {"contacts": "contacts", "photos": "photos", "calendars": "calendar", "location": "location"}   # simctl has none for tracking
PROCESSES = ("Asks", "tccd", "locationd", "homescreen", "SpringBoard", "runningboardd", "CoreSimulatorBridge")
WAIT = 60


def answers(udid):
    """What the app has written down: {question: {asked, answer, seconds}}; empty before it has written anything."""
    found = xctest.simctl("get_app_container", udid, BUNDLE, "data", limit=60)
    try:
        return json.loads((pathlib.Path(found.stdout.strip()) / "Documents" / "state.json").read_text()).get("answers", {})
    except (OSError, ValueError):
        return {}


def idle_exits(udid):
    """For each process in the device that launchd tracks, whether it allows being ended when idle and whether it
    is clean now: {name: (allows, dirty)}. iOS ends such a process when it is clean and memory is wanted."""
    get = ctypes.CDLL(None).proc_get_dirty
    get.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint32)]
    found = {}
    for row in xctest.tool.weigh(udid)["inTheDevice"]:
        flags = ctypes.c_uint32()
        if get(row["pid"], ctypes.byref(flags)) == 0 and flags.value & 0x1:          # PROC_DIRTY_TRACKED
            found[row["name"]] = (bool(flags.value & 0x2), bool(flags.value & 0x4))  # ALLOWS_IDLE_EXIT, IS_DIRTY
    return found


def started(result, moment):
    """The processes at that moment whose names are programs of jobs that were left on only to be asked for."""
    programs = {xctest.tool.jobs(result["device"]["udid"]).get(label) for label in result.get("onDemand", {})}
    return sorted(row for row in result["weights"][moment]["inTheDevice"] if row.rsplit(" ", 1)[0] in programs)


def run(label, fixture, mode, grant, keyboard, notifications=None, lazy=None, idle_exit=None, alerts=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/Asks.app"
    assert app.exists(), f"build/{fixture} has no Asks.app; run `xctest_device.py build {fixture} experiments/asks --scheme=Asks`"
    name = xctest.NAMES[mode]
    udid, state_now = xctest.device(name)
    assert state_now == "Shutdown", f"{name} is {state_now}; shut it down first"
    result = dict(label=label, mode=mode, grant=grant, keyboard=keyboard, notifications=notifications, lazy=lazy, idleExit=idle_exit, alerts=alerts,
                  device=dict(name=name, udid=udid), steps={}, weights={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        if mode == "empty":
            xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=keyboard, notifications=notifications, lazy=lazy, idle_exit=idle_exit,
                              alerts=alerts)
            if lazy:
                result["onDemand"] = xctest.tool.on_demand(udid, events=lazy == "events")
        else:
            xctest.boot_real(udid, xctest.simslim_off(), out)
            booted = xctest.simctl("boot", udid, limit=600)
            assert booted.returncode == 0, f"simctl boot exited {booted.returncode}: {booted.stderr.strip()[:300]}"
            xctest.simctl("bootstatus", udid, limit=900)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        signals.say(f"{name} booted {mode}: {result['weights']['afterBoot']['megabytesInTheDevice']} MB")
        signals.step(result, "uninstall", "uninstall", udid, BUNDLE, limit=300)
        installed = signals.step(result, "install", "install", udid, str(app), limit=300)
        assert installed.returncode == 0, "the app was not installed"
        # An uninstall left an earlier run's answers in place (asks-empty-8, and a denial of tracking in asks-empty-17).
        signals.step(result, "privacy reset", "privacy", udid, "reset", "all", BUNDLE)
        if grant:
            for question in GRANTS:
                signals.step(result, f"privacy grant {GRANTS[question]}", "privacy", udid, "grant", GRANTS[question], BUNDLE)
        opened = time.time()
        signals.step(result, "launch", "launch", udid, BUNDLE, "-autoAsk", "YES")
        settled = signals.until(lambda: all("answer" in answers(udid).get(question, {}) for question in QUESTIONS), WAIT)
        result["secondsToSettle"] = round(time.time() - opened, 1) if settled else None
        xctest.simctl("io", udid, "screenshot", str(out / "asked.png"), limit=60)
        result["answers"] = answers(udid)
        for question in QUESTIONS:
            entry = result["answers"].get(question, {})
            signals.say(f"{question}: " + (f"{entry['answer']} after {entry['seconds']} s" if "answer" in entry else f"no answer in {WAIT} s"))
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        if lazy:
            # Which of the jobs left on for the asking ran by the end, and which still ran a minute after.
            result["onDemandRan"] = started(result, "atTheEnd")
            time.sleep(120 if idle_exit else 60)
            result["weights"]["aMinuteLater"] = xctest.weight(udid, before)
            result["onDemandStillRan"] = started(result, "aMinuteLater")
            result["tracked"] = {name: dict(allowsIdleExit=allows, dirty=dirty) for name, (allows, dirty) in idle_exits(udid).items()}
            signals.say(f"jobs that start when asked: {len(result['onDemandRan'])} ran, {len(result['onDemandStillRan'])} a minute later; "
                        f"{result['weights']['aMinuteLater']['megabytesInTheDevice']} MB")
        minutes = int((time.time() - began) / 60) + 2
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{minutes}m", "--style", "compact", "--predicate",
                             " OR ".join(f'process == "{each}"' for each in PROCESSES), limit=600)
        (out / "device-log.txt").write_text(said.stdout[-40_000_000:])
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        signals.say("stopped:", result["stopped"])
    finally:
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        launchd = xctest.BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
        if launchd.exists():
            shutil.copyfile(launchd, out / "launchd.log")
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        signals.say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    notifications = next((a.partition("=")[2] or "allow" for a in sys.argv[1:] if a.partition("=")[0] == "--notifications"), None)
    lazy = next((a.partition("=")[2] or "services" for a in sys.argv[1:] if a.partition("=")[0] == "--lazy"), None)
    idle_exit = next((int(a.partition("=")[2]) for a in sys.argv[1:] if a.partition("=")[0] == "--idle-exit"), None)
    alerts = next((a.partition("=")[2] or "allow" for a in sys.argv[1:] if a.partition("=")[0] == "--alerts"), None)
    if (arguments[:1] == ["run"] and len(arguments) == 4 and arguments[3] in ("slim", "empty") and notifications in (None, "allow", "deny", "ask")
            and lazy in (None, "services", "events", "copies", "all-copies")):
        result = run(arguments[1], arguments[2], arguments[3], "--grant" in sys.argv[1:], "--keyboard" in sys.argv[1:], notifications, lazy, idle_exit,
                     alerts)
        raise SystemExit(0 if "stopped" not in result else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
