#!/usr/bin/env python3
"""The system's views that another process draws into an app, in a lab device: the share sheet, the photo picker,
the document picker, the Safari view, the contact picker, the App Store's product view and the colour picker, in a
whole Simulator's slim device and in the almost-empty one (TODO T39).

    views_device.py run LABEL FIXTURE MODE [VIEW …] [--keyboard] [--notifications[=allow|deny|ask]]
                        [--lazy[=services|events|copies|all-copies]] [--idle-exit=SECONDS] [--alerts=observe|allow|deny]

FIXTURE is a build of experiments/views (`xctest_device.py build LABEL experiments/views --scheme=Views`). MODE is
`slim` or `empty`, with the options of asks_device.py for an empty device. The app is installed afresh, photos and
contacts are granted, and each VIEW (all of them unless named) is shown in a launch of its own with `-autoShow
VIEW`: five seconds after it was presented the app writes down whether it is on the screen and whether the other
process's view has arrived in it, and a picture is taken. What each launch found, the pictures, the device's log
of the app and of the processes that draw such views, and launchd's record go to evidence/LABEL; the device is shut
down again.
"""
import json
import pathlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import signals_device as signals                   # one step, waiting for a condition
import xctest_device as xctest                     # the lab's devices and how they are booted, weighed and shut down

ROOT = xctest.ROOT
BUNDLE = "dev.scratch.simulacrum.views"
VIEWS = ("share", "photos", "documents", "safari", "contacts", "store", "colour")


def state(udid):
    """What the app has written down in this launch; {} before it has written anything."""
    found = xctest.simctl("get_app_container", udid, BUNDLE, "data", limit=60)
    try:
        return json.loads((pathlib.Path(found.stdout.strip()) / "Documents" / "state.json").read_text())
    except (OSError, ValueError):
        return {}


def run(label, fixture, mode, views, keyboard=False, notifications=None, lazy=None, idle_exit=None, alerts=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/Views.app"
    assert app.exists(), f"build/{fixture} has no Views.app; run `xctest_device.py build {fixture} experiments/views --scheme=Views`"
    name = xctest.NAMES[mode]
    udid, state_now = xctest.device(name)
    assert state_now == "Shutdown", f"{name} is {state_now}; shut it down first"
    result = dict(label=label, mode=mode, keyboard=keyboard, notifications=notifications, lazy=lazy, idleExit=idle_exit, alerts=alerts,
                  device=dict(name=name, udid=udid), steps={}, weights={}, views={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        if mode == "empty":
            xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=keyboard, notifications=notifications, lazy=lazy, idle_exit=idle_exit,
                              alerts=alerts)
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
        for service in ("photos", "contacts"):
            signals.step(result, f"privacy grant {service}", "privacy", udid, "grant", service, BUNDLE)
        for view in views:
            xctest.simctl("terminate", udid, BUNDLE, limit=60)
            signals.step(result, f"launch {view}", "launch", udid, BUNDLE, "-autoShow", view)
            signals.until(lambda: state(udid).get("name") == view and state(udid).get("state") == "looked", 20)
            xctest.simctl("io", udid, "screenshot", str(out / f"{view}.png"), limit=60)
            result["views"][view] = state(udid)
            found = result["views"][view]
            signals.say(f"{view}: {found.get('presented', 'nothing written')}, remote views {[(r['class'], r['width'], r['height']) for r in found.get('remoteViews', [])]}")
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        minutes = int((time.time() - began) / 60) + 2
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{minutes}m", "--style", "compact", "--predicate",
                             'process == "Views" OR process == "homescreen" OR process == "SpringBoard" OR process == "runningboardd" OR '
                             'eventMessage CONTAINS[c] "view service" OR eventMessage CONTAINS[c] "ViewService"', limit=600)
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
    given = {a.partition("=")[0][2:]: a.partition("=")[2] for a in sys.argv[1:] if a.startswith("--")}
    notifications = (given["notifications"] or "allow") if "notifications" in given else None
    lazy = (given["lazy"] or "copies") if "lazy" in given else None
    alerts = (given["alerts"] or "allow") if "alerts" in given else None
    views = arguments[4:] or list(VIEWS)
    if (arguments[:1] == ["run"] and len(arguments) >= 4 and arguments[3] in ("slim", "empty") and set(views) <= set(VIEWS)
            and notifications in (None, "allow", "deny", "ask") and lazy in (None, "services", "events", "copies", "all-copies")
            and alerts in (None, "observe", "allow", "deny")):
        result = run(arguments[1], arguments[2], arguments[3], views, "keyboard" in given, notifications, lazy,
                     int(given["idle-exit"]) if given.get("idle-exit") else None, alerts)
        raise SystemExit(0 if "stopped" not in result else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
