#!/usr/bin/env python3
"""Does a device made almost empty follow `xcrun simctl ui DEVICE appearance`, as a whole Simulator does? (TODO T58)

    appearance_device.py run LABEL SIGNALS [--model="iPhone 18 Pro"]

The device is made the way an agent's is, with `xcrun simctl create` through a stand-in of this run's own at the
level `empty`, and booted with simctl. The app of the build SIGNALS (experiments/signals) is installed and opened.
From then on simctl is Apple's own, with nothing of attrapp's on the way, as for a device made light with
`attrapp light` on a Mac without the stand-in: the appearance is set to dark while the app runs; the app is started
again in the dark device, and once more after the device has been shut down and booted again; it is ended, so that
the home screen shows; and the appearance is set to light again, with the app opened once more. Each step keeps the
device's screenshot and what the device's other processes are told the appearance is: the state of
com.apple.UIKit.SystemUIServiceUserInterfaceStyleNotification, which UIKitServices' UISCurrentUserInterfaceStyleValue
reads, asked with notifyutil in the device. The home-screen process's lines, launchd's record of what started and why,
the device's weight at the end and result.json go to evidence/LABEL. The device is shut down and made whole again.

It boots a Simulator device for some minutes, twice: ask first.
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
import costs_device as costs                       # making the device as an agent does, settling, launchd's record
import xctest_device as xctest                     # Apple's simctl, weighing and the lab's helpers

ROOT, tool, light_device = xctest.ROOT, xctest.tool, xctest.light_device
say = xctest.say
BUNDLE = costs.BUNDLE
PUBLISHED = "com.apple.UIKit.SystemUIServiceUserInterfaceStyleNotification"
# Pixels under the status bar, in an iPhone 18 Pro's screenshot of 1206 by 2622: the app's list turned dark changes
# most of them, and the plain home screen all; two pictures of one appearance differ in a few at most.
TURNED, ALIKE = 100_000, 5_000


def published(udid):
    """What the device's processes are told the appearance is: 1 light, 2 dark, 0 while nothing has said it."""
    done = xctest.simctl("spawn", udid, "notifyutil", "-g", PUBLISHED, limit=60)
    found = re.search(r"(\d+)$", done.stdout.strip())
    return int(found.group(1)) if done.returncode == 0 and found else None


def run(label, signals, model):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = costs.app_of(signals)
    attrapp = [sys.executable, str(ROOT / "bin/attrapp")]
    subprocess.run([*attrapp, "simctl", "install", "--directory", str(out / "bin")], check=True, capture_output=True, timeout=120)
    environment = dict(os.environ, PATH=f"{out / 'bin'}:{os.environ['PATH']}", ATTRAPP_LIGHT="empty")
    environment.pop("ATTRAPP_SIMCTL", None)
    name = f"SIMULACRUM {label}"
    made = subprocess.run(["xcrun", "simctl", "create", name, model, xctest.RUNTIME], env=environment, capture_output=True, text=True, timeout=300)
    udid = made.stdout.strip()
    result = dict(journey="appearance", label=label, device=dict(name=name, udid=udid, model=model, runtime=xctest.RUNTIME), signals=signals,
                  steps={}, published={}, pixels={}, checks={})
    say(f"create exited {made.returncode}: {udid}")
    before, began = set(tool.processes()), time.time()

    def step(key, *arguments, limit=300):
        done = xctest.simctl(*arguments, limit=limit)
        result["steps"][key] = dict(exit=done.returncode, said=(done.stdout + done.stderr).strip()[-400:], at=round(time.time(), 3))
        assert done.returncode == 0, f"{key} exited {done.returncode}: {done.stderr.strip()[:300]}"
        return done

    def picture(key, wait):
        time.sleep(wait)                             # an app being drawn, or UIKit animating the change
        path = out / f"{key}.png"
        step(f"picture {key}", "io", udid, "screenshot", str(path), limit=60)
        result["published"][key] = published(udid)
        say(f"{key}: published {result['published'][key]}")
        return path

    def compare(key, first, second, turned):
        pixels = tool.differing_under_bar(first, second)
        result["pixels"][key] = pixels
        result["checks"][key] = pixels is not None and (pixels > TURNED if turned else pixels < ALIKE)
        say(f"{key}: {pixels} pixels differ under the bar")

    def booted():
        step("boot" if "boot" not in result["steps"] else "boot again", "boot", udid, limit=600)
        step("bootstatus" if "bootstatus" not in result["steps"] else "bootstatus again", "bootstatus", udid, "-b", limit=600)
        costs.settle(udid, before)

    try:
        assert made.returncode == 0 and re.fullmatch(r"[0-9A-F-]{36}", udid), made.stderr
        result["light"] = light_device.state(udid)
        assert result["light"] and result["light"]["level"] == "empty", f"the device was not made almost empty: {result['light']}"
        booted()
        home_light = picture("home-light", 0)
        step("install", "install", udid, str(app))
        step("launch", "launch", udid, BUNDLE)
        app_light = picture("app-light", 3)
        step("dark", "ui", udid, "appearance", "dark")
        result["checks"]["simctlSaysDark"] = step("asked", "ui", udid, "appearance").stdout.strip() == "dark"
        app_dark = picture("app-dark", 1.5)
        compare("appTurnedDark", app_light, app_dark, True)
        step("launch in dark", "launch", "--terminate-running-process", udid, BUNDLE)
        compare("appStartedDark", app_dark, picture("app-started-dark", 3), False)
        # What started from the change of the appearance on, and why: the arbiter's own work, if any. launchd begins a
        # new log at each boot, so this boot's is kept before the next.
        first = xctest.BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
        if first.exists():
            shutil.copyfile(first, out / "launchd-first-boot.log")
        since = result["steps"]["dark"]["at"]
        result["startedAfterDark"] = [entry for entry in costs.spawns(out / "launchd-first-boot.log") if entry["at"] >= since - 1]
        step("shutdown", "shutdown", udid, limit=300)
        booted()
        step("launch after boot", "launch", udid, BUNDLE)
        compare("appDarkAfterBoot", app_dark, picture("app-dark-after-boot", 3), False)
        step("terminate", "terminate", udid, BUNDLE)
        home_dark = picture("home-dark", 2)
        compare("homeTurnedDark", home_light, home_dark, True)
        step("light", "ui", udid, "appearance", "light")
        compare("homeLightAgain", home_light, picture("home-light-again", 1.5), False)
        step("launch in light", "launch", udid, BUNDLE)
        compare("appLightAgain", app_light, picture("app-light-again", 3), False)
        expected = {"home-light": 1, "app-dark": 2, "app-started-dark": 2, "app-dark-after-boot": 2, "home-dark": 2, "home-light-again": 1, "app-light-again": 1}
        result["checks"]["publishedToTheDevice"] = all(result["published"].get(key) == value for key, value in expected.items())
        result["weight"] = costs.settle(udid, before, quiet=20, limit=120)
        say(f"at the end: {result['weight']['megabytesInTheDevice']} MB in {result['weight']['processesInTheDevice']} processes")
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if re.fullmatch(r"[0-9A-F-]{36}", udid):
            launchd = xctest.BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
            if launchd.exists():
                shutil.copyfile(launchd, out / "launchd.log")
            home = light_device.DEVICES / udid / "home.ndjson"
            if home.exists():
                shutil.copyfile(home, out / "home.ndjson")
                lines = [json.loads(line) for line in home.read_text(errors="replace").splitlines() if line.startswith("{")]
                result["homeScreenSaid"] = [line for line in lines if line.get("step") == "appearance"]
            xctest.simctl("shutdown", udid, limit=300)
            whole = subprocess.run([*attrapp, "light", udid, "off"], capture_output=True, text=True, timeout=120)
            result["checks"]["wholeAgain"] = whole.returncode == 0 and light_device.state(udid) is None
        result["secondsUp"] = round(time.time() - began, 1)
        result["passed"] = "stopped" not in result and all(result["checks"].values())
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{'passed' if result['passed'] else 'FAILED'}: {result['checks']}; evidence/{label}/result.json")
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if len(arguments) != 3 or arguments[0] != "run":
        raise SystemExit(__doc__)
    result = run(arguments[1], arguments[2], options.get("model", "iPhone 18 Pro"))
    sys.exit(0 if result["passed"] else 1)


if __name__ == "__main__":
    main()
