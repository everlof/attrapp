#!/usr/bin/env python3
"""What an app's own frameworks get in a lab device: the same checks in a whole Simulator's slim device and in the
almost-empty one, so that what differs is plain (TODO T38).

    capabilities_device.py run LABEL FIXTURE MODE [--keyboard] [--notifications[=allow|deny|ask]]
                         [--lazy[=services|events|copies|all-copies]] [--idle-exit=SECONDS] [--alerts=observe|allow|deny]

FIXTURE is a build of experiments/capabilities (`xctest_device.py build LABEL experiments/capabilities
--scheme=Capabilities`). MODE is `slim` or `empty`; the options give an empty device what asks_device.py's do. The
app is installed afresh, photos, contacts, calendars, reminders and the media library are granted with `simctl
privacy grant` so that what is measured is the framework and not its question, and the app is opened with
`-autoRun YES`, which asks every framework once. What each answered and how long it took (Documents/state.json),
a picture, the weights, the device's log of the app and launchd's record of services asked for in vain go to
evidence/LABEL; the device is shut down again.
"""
import json
import pathlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import asks_device as asks                         # which jobs left on to be asked for ran
import signals_device as signals                   # one step, waiting for a condition
import xctest_device as xctest                     # the lab's devices and how they are booted, weighed and shut down

ROOT = xctest.ROOT
BUNDLE = "dev.scratch.simulacrum.capabilities"
GRANTS = ("photos", "contacts", "calendar", "reminders", "media-library")
CHECKS = 20


def checks(udid):
    """What the app has written down: {check: {asked, ok, answer, seconds}}; empty before it has written anything."""
    found = xctest.simctl("get_app_container", udid, BUNDLE, "data", limit=60)
    try:
        return json.loads((pathlib.Path(found.stdout.strip()) / "Documents" / "state.json").read_text()).get("checks", {})
    except (OSError, ValueError):
        return {}


def run(label, fixture, mode, keyboard=False, notifications=None, lazy=None, idle_exit=None, alerts=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/Capabilities.app"
    assert app.exists(), f"build/{fixture} has no Capabilities.app; run `xctest_device.py build {fixture} experiments/capabilities --scheme=Capabilities`"
    name = xctest.NAMES[mode]
    udid, state_now = xctest.device(name)
    assert state_now == "Shutdown", f"{name} is {state_now}; shut it down first"
    result = dict(label=label, mode=mode, keyboard=keyboard, notifications=notifications, lazy=lazy, idleExit=idle_exit, alerts=alerts,
                  device=dict(name=name, udid=udid), steps={}, weights={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        if mode == "empty":
            xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=keyboard, notifications=notifications, lazy=lazy, idle_exit=idle_exit,
                              alerts=alerts)
            if lazy:
                result["onDemand"] = xctest.tool.on_demand(udid, events=lazy == "events", asked=lazy not in ("copies", "all-copies"))
                result["onDemand"].update({label: "copy" for label in xctest.tool.jobs(udid) if label.startswith(xctest.tool.LAZY_LABEL)})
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
        for service in GRANTS:
            signals.step(result, f"privacy grant {service}", "privacy", udid, "grant", service, BUNDLE)
        signals.step(result, "launch", "launch", udid, BUNDLE, "-autoRun", "YES")
        signals.until(lambda: len([c for c in checks(udid).values() if "answer" in c]) >= CHECKS, 60)
        xctest.simctl("io", udid, "screenshot", str(out / "checks.png"), limit=60)
        result["checks"] = checks(udid)
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        if lazy:
            result["onDemandRan"] = asks.started(result, "atTheEnd")
        signals.say(f"{sum(1 for c in result['checks'].values() if c.get('ok'))} of {len(result['checks'])} answered; "
                    f"{result['weights']['atTheEnd']['megabytesInTheDevice']} MB")
        minutes = int((time.time() - began) / 60) + 2
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{minutes}m", "--style", "compact", "--predicate", 'process == "Capabilities"', limit=600)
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
    lazy = (given["lazy"] or "services") if "lazy" in given else None
    alerts = (given["alerts"] or "allow") if "alerts" in given else None
    if (arguments[:1] == ["run"] and len(arguments) == 4 and arguments[3] in ("slim", "empty") and notifications in (None, "allow", "deny", "ask")
            and lazy in (None, "services", "events", "copies", "all-copies") and alerts in (None, "observe", "allow", "deny")):
        result = run(arguments[1], arguments[2], arguments[3], "keyboard" in given, notifications, lazy,
                     int(given["idle-exit"]) if given.get("idle-exit") else None, alerts)
        raise SystemExit(0 if "stopped" not in result else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
