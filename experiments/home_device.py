#!/usr/bin/env python3
"""The home screen with the apps on attrapp's own background (TODO T56).

    home_device.py run LABEL FETCH GAUGES [APP …]
                                            boot the lab's almost-empty device "SIMULACRUM HOME" with HOMESCREEN_PAGE
                                            set, and picture its home screen: with no app installed, with FETCH's and
                                            GAUGES's apps (builds of experiments/network/app and experiments/state/app by
                                            `xctest_device.py build`) and any APP given as a path; then FETCH's UI test
                                            opens Fetch from its icon. The pictures, the home-screen
                                            process's own lines, the test's result and the device's weight go to
                                            evidence/LABEL; the device is shut down again
"""
import json
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
# A lab device of its own, so that a journey here need not wait for those that hold the others.
DEVICE = "SIMULACRUM HOME"
# IconServices' daemon, which draws the icons: without it an app's icon is a blank placeholder (home-run-1).
ICON_JOBS = ["com.apple.iconservices.iconservicesagent"]


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def built_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app"
    return app


def until(test, limit, step=0.5):
    """Waits for a condition with a limit: this Mac is busy."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def lines(out, step):
    """What the home-screen process said of that step, from its own log in the evidence folder."""
    said = []
    for line in (out / "home.ndjson").read_text().splitlines() if (out / "home.ndjson").exists() else []:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("step", "").startswith(step):
            said.append(entry)
    return said


def picture(udid, out, name):
    xctest.simctl("io", udid, "screenshot", str(out / f"{name}.png"), limit=60)
    say("picture:", f"{name}.png")
    return f"{name}.png"


def run(label, fetch, gauges, others):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    apps = [built_app(fetch), built_app(gauges), *[pathlib.Path(each) for each in others]]
    xctestrun = next(iter(sorted((ROOT / "build" / fetch / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fetch} has nothing built for testing"
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    result = dict(label=label, device=dict(name=DEVICE, udid=udid), apps=[app.name for app in apps], pictures=[], weights={}, tests=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, [*xctest.TEST_JOBS, *ICON_JOBS], out, environment={"HOMESCREEN_PAGE": "attrapp"})
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        time.sleep(3)
        result["pictures"].append(picture(udid, out, "no-apps"))
        for app in apps:
            installed = xctest.simctl("install", udid, str(app), limit=300)
            assert installed.returncode == 0, f"installing {app.name} exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        assert until(lambda: any(len(entry.get("detail") or []) >= len(apps) for entry in lines(out, "home screen apps")), 60), \
            "the home screen did not show the installed apps"
        time.sleep(3)
        result["pictures"].append(picture(udid, out, "apps"))
        result["weights"]["withTheApps"] = xctest.weight(udid, before)
        watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watch.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watch, test="testOpensFromTheHomeScreen")
        watch.stop()
        outcome["heaviestDuring"] = watch.heaviest
        result["tests"].append(outcome)
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
        result["homeSaid"] = {step: lines(out, step) for step in ("home screen apps", "home screen tap", "home screen opened")}
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def main():
    arguments = sys.argv[1:]
    if arguments[:1] == ["run"] and len(arguments) >= 4:
        result = run(arguments[1], arguments[2], arguments[3], arguments[4:])
        raise SystemExit(1 if "stopped" in result or any(outcome.get("verdict") != "succeeded" for outcome in result["tests"]) else 0)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
