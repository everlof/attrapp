#!/usr/bin/env python3
"""What an attrapp device weighs as an agent uses it, step by step, and what each step starts (TODO T45).

    costs_device.py run LABEL SIGNALS XCTEST [--model="iPhone 18 Pro"]

A new device is made the way an agent's is, with `xcrun simctl create` through a temporary stand-in, at the level
`empty` and with this Mac's other simctl.light settings, which the record of the device in result.json has. A flag
that is being tried for one shell, as ATTRAPP_NO_WATCH was before simctl.lightWatch, reaches it as it reaches any
create; it belongs in TRIED, the result names it under `experiment`, and site/collect.py never takes such a run. Then, as an agent goes: the device is booted with simctl and left until nothing new starts;
the app of the build SIGNALS (experiments/signals) is installed and opened; a minute passes; the app is opened again
and asks for location and notifications itself, which the device answers; a push is sent with simctl; the UI test
that types, from the build XCTEST (experiments/xctest), runs through xcodebuild; a minute passes again. After each
step the device is weighed once nothing new has started for a while, every process in it and CoreSimulator's
helpers on the Mac. launchd's own record of every process it started, when and why, the home-screen process's
lines, the app's record of what it was told and a picture after the push go to evidence/LABEL with result.json.
The device is shut down and made whole again at the end, as `created` in xctest_device.py leaves its devices.

It boots a Simulator device for some ten minutes: ask first.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # simctl, weighing, xcodebuild and the lab's helpers

ROOT, tool, light_device, settings = xctest.ROOT, xctest.tool, xctest.light_device, xctest.settings
say = xctest.say
BUNDLE = "dev.scratch.simulacrum.signals"
PUSH = {"aps": {"alert": {"title": "attrapp", "body": "A push from simctl push"}, "sound": "default"}}
TRIED = ()                                       # flags tried for one shell before they are anybody's default; none now


def options_tried():
    return sorted(name for name in TRIED if os.environ.get(name))


SPAWNED = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+) .*Successfully spawned (.+?)\[(\d+)\] because (.+)$")


def app_of(build):
    found = sorted((ROOT / "build" / build / "DerivedData/Build/Products").glob("*-iphonesimulator/*.app"))
    found = [app for app in found if not app.name.endswith("-Runner.app")]
    assert found, f"build/{build} has no app; build it with `xctest_device.py build`"
    return found[0]


def names(weight):
    return sorted(line.rpartition(" ")[0] for line in weight["inTheDevice"])


def settle(udid, before, quiet=30, limit=240):
    """The device weighed once the processes in it have stayed the same for `quiet` seconds, or at `limit`."""
    began, seen, since, weight = time.time(), None, time.time(), None
    while True:
        try:
            weight = xctest.weight(udid, before)
        except Exception:                        # a process that left while it was being asked
            time.sleep(2)
            continue
        if names(weight) != seen:
            seen, since = names(weight), time.time()
        if time.time() - since >= quiet or time.time() - began >= limit:
            return dict(weight, settledAfter=round(time.time() - began, 1), settled=time.time() - since >= quiet)
        time.sleep(5)


def app_state(udid):
    """What the app wrote it was told, from its Documents/state.json."""
    container = xctest.simctl("get_app_container", udid, BUNDLE, "data", limit=60).stdout.strip()
    try:
        return json.loads((pathlib.Path(container) / "Documents/state.json").read_text())
    except (OSError, ValueError):
        return {}


def until(test, limit, step=2):
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def spawns(path):
    """Every process launchd started in the device: when, which, and launchd's reason."""
    found = []
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        match = SPAWNED.match(line)
        if match:
            at = time.mktime(time.strptime(match.group(1).split(".")[0], "%Y-%m-%d %H:%M:%S")) + float("0." + match.group(1).split(".")[1])
            found.append(dict(at=round(at, 3), name=match.group(2), pid=int(match.group(3)), reason=match.group(4).strip()))
    return found


def run(label, signals, xctest_build, model):
    # The step "asked" weighs the device once the app's questions are answered with nobody tapping, which a Mac does
    # only when its settings say so; by default a question waits for a tap.
    unanswered = [name for name in ("simctl.lightPermissionAnswer", "simctl.lightNotificationAnswer") if settings.value(name) not in ("allow", "deny")]
    if unanswered:
        raise SystemExit(f"{' and '.join(unanswered)} leave the app's questions for a tap; this journey needs each at allow (attrapp settings NAME allow)")
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = app_of(signals)
    xctestrun = next(iter(sorted((ROOT / "build" / xctest_build / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{xctest_build} has nothing built for testing"
    attrapp = [sys.executable, str(ROOT / "bin/attrapp")]
    subprocess.run([*attrapp, "simctl", "install", "--directory", str(out / "bin")], check=True, capture_output=True, timeout=120)
    environment = dict(os.environ, PATH=f"{out / 'bin'}:{os.environ['PATH']}", ATTRAPP_LIGHT="empty")
    environment.pop("ATTRAPP_SIMCTL", None)
    name = f"SIMULACRUM {label}"
    made = subprocess.run(["xcrun", "simctl", "create", name, model, xctest.RUNTIME], env=environment, capture_output=True, text=True, timeout=300)
    udid = made.stdout.strip()
    result = dict(journey="costs", label=label, device=dict(name=name, udid=udid, model=model, runtime=xctest.RUNTIME),
                  experiment=options_tried(), signals=signals, xctest=xctest_build, moments=[], steps={}, checks={})
    say(f"create exited {made.returncode}: {udid}")
    before, began = set(tool.processes()), time.time()

    def moment(key, what, weight):
        result["moments"].append(dict(key=key, what=what, at=round(time.time(), 3), weight=weight))
        say(f"{key}: {weight['megabytesInTheDevice']} MB in {weight['processesInTheDevice']} processes, {weight['megabytesOnTheMac']} MB on the Mac"
            f"{'' if weight.get('settled', True) else ' (still changing)'}")

    def step(key, *arguments, limit=300, env=None):
        done = subprocess.run(xctest.SIMCTL + list(arguments), env=env, capture_output=True, text=True, timeout=limit)
        result["steps"][key] = dict(exit=done.returncode, said=(done.stdout + done.stderr).strip()[-400:], at=round(time.time(), 3))
        assert done.returncode == 0, f"{key} exited {done.returncode}: {done.stderr.strip()[:300]}"
        return done

    try:
        assert made.returncode == 0 and re.fullmatch(r"[0-9A-F-]{36}", udid), made.stderr
        result["light"] = light_device.state(udid)
        assert result["light"] and result["light"]["level"] == "empty", f"the device was not made almost empty: {result['light']}"
        step("boot", "boot", udid, limit=600)
        step("bootstatus", "bootstatus", udid, "-b", limit=600)
        moment("booted", "The device booted, with nothing new starting for half a minute", settle(udid, before))
        step("install", "install", udid, str(app))
        moment("installed", "The app installed", settle(udid, before, quiet=20, limit=120))
        step("launch", "launch", udid, BUNDLE)
        moment("open", "The app open", settle(udid, before, quiet=20, limit=120))
        time.sleep(75)                               # a daemon left idle a minute is ended (simctl.lightIdleExit)
        moment("open-later", "The app open, a minute on", settle(udid, before, quiet=20, limit=120))
        step("ask", "launch", "--terminate-running-process", udid, BUNDLE, "-autoAsk", "YES")
        # The app writes "granted" or "denied" once it is answered, and "not determined" for location until then
        answered = until(lambda: app_state(udid).get("notificationAuthorization") in ("granted", "denied")
                         and app_state(udid).get("locationAuthorization") not in (None, "", "not determined"), 90)
        result["checks"]["questionsAnswered"] = answered
        moment("asked", "The app asked for location and notifications, and was answered", settle(udid, before, quiet=20, limit=120))
        payload = out / "push.apns"
        payload.write_text(json.dumps({**PUSH, "Simulator Target Bundle": BUNDLE}))
        step("push", "push", udid, BUNDLE, str(payload))
        result["checks"]["pushArrived"] = until(lambda: len(app_state(udid).get("pushes") or []) > 0, 45)
        time.sleep(1.5)                              # the banner all the way on
        xctest.simctl("io", udid, "screenshot", str(out / "pushed.png"), limit=60)
        moment("notified", "A notification arrived and was shown", settle(udid, before, quiet=20, limit=120))
        result["app"] = app_state(udid)
        watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watch.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watch, "testTyping")
        watch.stop()
        outcome["heaviestDuring"], outcome["samples"] = watch.heaviest, watch.samples
        result["tests"] = [outcome]
        result["checks"]["typingPassed"] = outcome["verdict"] == "succeeded"
        if watch.heaviest:
            moment("typing", "The heaviest moment while a UI test typed", dict(watch.heaviest, settled=True))
        moment("tested", "After the UI test", settle(udid, before, quiet=20, limit=180))
        time.sleep(75)
        moment("idle", "A minute later, with nothing in use", settle(udid, before, quiet=20, limit=120))
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if re.fullmatch(r"[0-9A-F-]{36}", udid):
            launchd = xctest.BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
            if launchd.exists():
                shutil.copyfile(launchd, out / "launchd.log")
            result["spawns"] = [dict(entry, after=round(entry["at"] - result["steps"].get("boot", {}).get("at", began), 1)) for entry in spawns(out / "launchd.log")]
            home = light_device.DEVICES / udid / "home.ndjson"
            if home.exists():
                shutil.copyfile(home, out / "home.ndjson")
            xctest.simctl("shutdown", udid, limit=300)
            whole = subprocess.run([*attrapp, "light", udid, "off"], capture_output=True, text=True, timeout=120)
            result["checks"]["wholeAgain"] = whole.returncode == 0 and light_device.state(udid) is None
        result["secondsUp"] = round(time.time() - began, 1)
        result["passed"] = "stopped" not in result and all(result["checks"].get(key) for key in ("questionsAnswered", "pushArrived", "typingPassed"))
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{'passed' if result['passed'] else 'FAILED'}: {result['checks']}; evidence/{label}/result.json")
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if arguments[:1] == ["run"] and len(arguments) == 4:
        raise SystemExit(0 if run(arguments[1], arguments[2], arguments[3], options.get("model", xctest.MODEL))["passed"] else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
