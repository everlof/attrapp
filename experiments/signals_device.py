#!/usr/bin/env python3
"""Location and push notifications for an app in a lab device: what a whole Simulator does with them and what the
almost-empty device does (TODO T37).

    signals_device.py run LABEL FIXTURE MODE [JOB …] [--keyboard] [--notifications[=allow|deny|ask]]

FIXTURE is a build of experiments/signals (`xctest_device.py build LABEL experiments/signals --scheme=Signals`).
MODE is `slim`, the lab's slim device with SpringBoard, or `empty`, the almost-empty device with the jobs a test
needs and the JOBs named, and with --notifications the two notification servers SpringBoard runs started in the
home-screen process, and the permission question answered as given (allow when nothing is). The device is booted
and the app installed afresh, uninstalled first, which in a whole device also forgets what it was allowed; then, as a
session would: `simctl privacy
grant location` for the app, `simctl location set` to Stockholm, the app opened with `-autoAsk YES` so that it asks
for location and notifications itself, `simctl push` with a notification. Each command's exit and what it said,
the app's own record of what it was told (Documents/state.json), a picture after each step, the device's log of
the processes these go through and launchd's record of services asked for in vain go to evidence/LABEL; the device
is shut down again.
"""
import json
import pathlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the lab's devices and how they are booted, weighed and shut down

ROOT = xctest.ROOT
BUNDLE = "dev.scratch.simulacrum.signals"
STOCKHOLM = "59.3293,18.0686"
PUSH = {"aps": {"alert": {"title": "attrapp", "body": "A push from simctl push"}, "sound": "default"}}
PROCESSES = ("Signals", "locationd", "usernotificationsd", "apsd", "SpringBoard", "homescreen", "CoreSimulatorBridge", "runningboardd")


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def step(result, name, *arguments, limit=120):
    """One simctl command as a session would give it; its exit and what it said are kept."""
    done = xctest.simctl(*arguments, limit=limit)
    result["steps"][name] = dict(exit=done.returncode, said=(done.stdout + done.stderr).strip()[:600])
    say(f"{name}: exit {done.returncode}" + (f", {(done.stdout + done.stderr).strip()[:160]}" if done.returncode else ""))
    return done


def state(udid):
    """What the app has written down, from its container on the Mac; None before it has written anything."""
    found = xctest.simctl("get_app_container", udid, BUNDLE, "data", limit=60)
    path = pathlib.Path(found.stdout.strip()) / "Documents" / "state.json"
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def until(test, limit, step_seconds=1.0):
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step_seconds)
    return test()


def run(label, fixture, mode, extra, keyboard, notifications=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/Signals.app"
    assert app.exists(), f"build/{fixture} has no Signals.app; run `xctest_device.py build {fixture} experiments/signals --scheme=Signals`"
    name = xctest.NAMES[mode]
    udid, state_now = xctest.device(name)
    assert state_now == "Shutdown", f"{name} is {state_now}; shut it down first"
    jobs = [job for each in extra for job in (xctest.TEST_JOBS if each == "tests" else (each,))]
    result = dict(label=label, mode=mode, jobsNamed=extra, keyboard=keyboard, notifications=notifications, device=dict(name=name, udid=udid),
                  steps={}, weights={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        if mode == "empty":
            xctest.boot_empty(udid, list(xctest.TEST_JOBS) + jobs, out, keyboard=keyboard, notifications=notifications)
        else:
            xctest.boot_real(udid, [job for job in xctest.simslim_off() if job not in jobs], out)
            booted = xctest.simctl("boot", udid, limit=600)
            assert booted.returncode == 0, f"simctl boot exited {booted.returncode}: {booted.stderr.strip()[:300]}"
            xctest.simctl("bootstatus", udid, limit=900)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        say(f"{name} booted {mode}: {result['weights']['afterBoot']['megabytesInTheDevice']} MB")
        step(result, "uninstall", "uninstall", udid, BUNDLE, limit=300)
        installed = step(result, "install", "install", udid, str(app), limit=300)
        assert installed.returncode == 0, "the app was not installed"
        step(result, "privacy grant location", "privacy", udid, "grant", "location", BUNDLE)
        step(result, "location set", "location", udid, "set", STOCKHOLM)
        step(result, "launch", "launch", udid, BUNDLE, "-autoAsk", "YES")
        settled = until(lambda: (state(udid) or {}).get("coordinates") and (state(udid) or {}).get("notificationAuthorization") not in (None, "asked", "not asked"), 45)
        result["settled"] = settled
        xctest.simctl("io", udid, "screenshot", str(out / "asked.png"), limit=60)
        result["afterAsking"] = state(udid)
        say("after asking:", json.dumps(result["afterAsking"]))
        payload = out / "push.apns"
        payload.write_text(json.dumps(PUSH))
        step(result, "push", "push", udid, BUNDLE, str(payload))
        until(lambda: (state(udid) or {}).get("pushes"), 20)
        xctest.simctl("io", udid, "screenshot", str(out / "pushed.png"), limit=60)
        result["afterPush"] = state(udid)
        say("after the push:", json.dumps((result["afterPush"] or {}).get("pushes")))
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        minutes = int((time.time() - began) / 60) + 2
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{minutes}m", "--style", "compact", "--predicate",
                             " OR ".join(f'process == "{each}"' for each in PROCESSES), limit=600)
        (out / "device-log.txt").write_text(said.stdout[-40_000_000:])
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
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
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    notifications = next((a.partition("=")[2] or "allow" for a in sys.argv[1:] if a.partition("=")[0] == "--notifications"), None)
    if arguments[:1] == ["run"] and len(arguments) >= 4 and arguments[3] in ("slim", "empty") and notifications in (None, "allow", "deny", "ask"):
        result = run(arguments[1], arguments[2], arguments[3], arguments[4:], "--keyboard" in sys.argv[1:], notifications)
        raise SystemExit(0 if "stopped" not in result else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
