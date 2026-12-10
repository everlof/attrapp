#!/usr/bin/env python3
"""An app that hides and shows its status bar while it runs, in a lab device: whether the bar over the app goes and
comes back as the app asks. Until 10 December an almost-empty device kept it on the screen.

    statusbar_device.py run LABEL FIXTURE MODE
    statusbar_device.py renew LABEL FIXTURE OLD

FIXTURE is a build of experiments/statusbar (`xctest_device.py build LABEL experiments/statusbar --scheme=StatusBar`).
MODE is `slim`, the lab's slim device, where SpringBoard draws the bar over an app as in a whole Simulator, or `empty`,
the almost-empty device, where the lab's home-screen process draws it. The app is installed afresh and opened with its
bar, then asked to hide it and show it again in turn: without an animation, with a fade and with a slide (STEPS). Once
the app has written down what UIKit made of a step, the device's screenshot is taken until two in a row are the same,
and the dark pixels are counted in the band the bar takes at the top of the app's white screen, away from the corners:
a bar that is drawn has hundreds, a hidden one none. The pictures, the counts and the app's own record go to
evidence/LABEL, with what the home-screen process said of the app's wishes in an empty device (home.ndjson); the
device is shut down again.

`renew` is a light device that an older attrapp made, given this one's home-screen process as `attrapp update` gives
it (light_device.renew, TODO T77). The lab's device SIMULACRUM RENEW is made light as `xcrun simctl create` makes a
device on this Mac, and its job is pointed at OLD, an older build in build/ (homescreen-shared-c030782e9d82 was the
last before the fix). Booted as an agent's tool boots it, with nothing written for it, it keeps the bar. Shut down, it
is renewed, and booted again the bar follows the app. Which build ran at each boot, the jobs CoreSimulator wrote into
the device at its first boot and whether they stayed on, the pictures and the weights go to evidence/LABEL; the device
is left shut down and light.
"""
import json
import os
import pathlib
import plistlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import signals_device as signals                   # one step, waiting for a condition
import xctest_device as xctest                     # the lab's devices and how they are booted, weighed and shut down
import light_device                                # importable once xctest_device has put scripts/ on the path
import shared_device

ROOT = xctest.ROOT
BUNDLE = "dev.scratch.simulacrum.statusbar"
STEPS = [(True, "none"), (False, "none"), (True, "fade"), (False, "fade"), (True, "slide"), (False, "slide")]
DARK = 160                                         # a pixel of the bar's dark content on the white screen, in grey 0 to 255
DRAWN = 50                                         # dark pixels in the band from which a bar counts as drawn
RENEW = "SIMULACRUM RENEW"


def documents(udid):
    found = xctest.simctl("get_app_container", udid, BUNDLE, "data", limit=60)
    return pathlib.Path(found.stdout.strip()) / "Documents"


def state(udid):
    """What the app has written down last; {} before it has written anything."""
    try:
        return json.loads((documents(udid) / "state.json").read_text())
    except (OSError, ValueError):
        return {}


def ask(udid, step, hidden, animation):
    """The app's next step, written in one move so that the app never reads half of it."""
    folder = documents(udid)
    beside = folder / f".command.{os.getpid()}.json"
    beside.write_text(json.dumps(dict(step=step, hidden=hidden, animation=animation)))
    os.replace(beside, folder / "command.json")


def bar_pixels(path):
    """The dark pixels in the band the bar takes, from 15 % to 85 % of the width, which leaves out the screen's
    corners; None when there is no picture."""
    if not path.exists():
        return None
    from PIL import Image
    image = Image.open(path).convert("L")
    band = image.crop((int(image.width * 0.15), 0, int(image.width * 0.85), xctest.tool.BAR_ROWS))
    return sum(band.histogram()[:DARK])


def picture(udid, out, name):
    """A screenshot once the screen has come to rest, and how many dark pixels its bar's band has."""
    path = out / f"{name}.png"
    _, rested = xctest.tool.settled(udid, path)
    dark = bar_pixels(path)
    signals.say(f"{name}: {dark} dark pixels in the bar's band" + ("" if rested else ", not at rest"))
    return dict(picture=path.name, darkPixels=dark, atRest=rested, barDrawn=None if dark is None else dark >= DRAWN)


def walk(udid, app, out, result, prefix=""):
    """The app installed afresh and opened with its bar, then asked to hide it and show it in turn: (a picture of each
    step, whether the bar followed the app in all of them)."""
    signals.step(result, f"{prefix}uninstall", "uninstall", udid, BUNDLE, limit=300)
    installed = signals.step(result, f"{prefix}install", "install", udid, str(app), limit=300)
    assert installed.returncode == 0, "the app was not installed"
    signals.step(result, f"{prefix}launch", "launch", udid, BUNDLE)
    assert signals.until(lambda: state(udid).get("step") == 0, 60), "the app wrote nothing after it was opened"
    pictures = [dict(step=0, hidden=False, animation="none", app=state(udid), **picture(udid, out, f"{prefix}0-shown"))]
    for step, (hidden, animation) in enumerate(STEPS, 1):
        ask(udid, step, hidden, animation)
        done = signals.until(lambda: state(udid).get("step") == step, 30, 0.25)
        found = picture(udid, out, f"{prefix}{step}-{'hidden' if hidden else 'shown'}-{animation}")
        pictures.append(dict(step=step, hidden=hidden, animation=animation, app=state(udid) if done else "no answer", **found))
    followed = [each["barDrawn"] == (not each["hidden"]) for each in pictures]
    signals.say(f"the bar followed the app in {sum(followed)} of {len(followed)} pictures")
    return pictures, all(followed)


def log(udid, out, began, name="device-log.txt"):
    minutes = int((time.time() - began) / 60) + 2
    said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{minutes}m", "--style", "compact", "--predicate",
                         'process == "StatusBar" OR process == "homescreen" OR process == "SpringBoard"', limit=600)
    (out / name).write_text(said.stdout[-40_000_000:])


def run(label, fixture, mode):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/StatusBar.app"
    assert app.exists(), f"build/{fixture} has no StatusBar.app; run `xctest_device.py build {fixture} experiments/statusbar --scheme=StatusBar`"
    name = xctest.NAMES[mode]
    udid, state_now = xctest.device(name)
    assert state_now == "Shutdown", f"{name} is {state_now}; shut it down first"
    result = dict(label=label, mode=mode, device=dict(name=name, udid=udid), steps={}, weights={}, pictures=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        if mode == "empty":
            xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        else:
            xctest.boot_real(udid, xctest.simslim_off(), out)
            booted = xctest.simctl("boot", udid, limit=600)
            assert booted.returncode == 0, f"simctl boot exited {booted.returncode}: {booted.stderr.strip()[:300]}"
            xctest.simctl("bootstatus", udid, limit=900)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        signals.say(f"{name} booted {mode}: {result['weights']['afterBoot']['megabytesInTheDevice']} MB")
        result["pictures"], result["barFollowedTheApp"] = walk(udid, app, out, result)
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        log(udid, out, began)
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


def home_screen_of(udid):
    """The program the device's home-screen process runs, or None: the child of the device's own launchd that runs a build
    of homescreen.m. Two devices may run one build, so the program alone does not say whose it is."""
    found = xctest.tool.processes()
    launchd = {pid for pid, (_, name, arguments) in found.items() if name == "launchd_sim" and f"/{udid}/" in arguments}
    for pid, (parent, _, _) in found.items():
        program = shared_device.program_of(pid) if parent in launchd else None
        if program and "/homescreen-shared-" in program:
            return program
    return None


def boot_as_made(udid, out, name):
    """The device booted as an agent's tool boots a light device, with nothing written for it, until its home-screen process
    takes requests: the program that runs it. What the process wrote at this boot is kept as `name`."""
    said = light_device.DEVICES / udid / "home.ndjson"
    if said.exists():
        said.write_text("")                          # only this boot's lines, which the wait below reads
    booted = xctest.simctl("boot", udid, limit=600)
    assert booted.returncode == 0, f"simctl boot exited {booted.returncode}: {booted.stderr.strip()[:300]}"
    host = dict(socket=str(light_device.switches(udid).with_name("attrapp.sock")))
    up = signals.until(lambda: xctest.tool.said(said, "root window") and shared_device.answers(host), 300, 2)
    if said.exists():
        shutil.copyfile(said, out / name)
    assert up, "the home-screen process did not come up: " + xctest.not_up(udid, said)
    return home_screen_of(udid)


def shut_down(udid, result, name):
    try:
        xctest.simctl("shutdown", udid, limit=300)
    except subprocess.TimeoutExpired:
        result[name] = "timed out"
    assert signals.until(lambda: (light_device.simulator(udid) or {}).get("state") == 1, 120), "the device did not shut down"


def renew(label, fixture, old):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/StatusBar.app"
    assert app.exists(), f"build/{fixture} has no StatusBar.app; run `xctest_device.py build {fixture} experiments/statusbar --scheme=StatusBar`"
    older = ROOT / "build" / old / "SpringBoard"
    assert older.exists(), f"build/{old} has no home-screen process"
    tool = shared_device.lab()
    udid, state_now = xctest.device(RENEW)
    assert state_now == "Shutdown", f"{RENEW} is {state_now}; shut it down first"
    result = dict(label=label, mode="renew", device=dict(name=RENEW, udid=udid), old=str(older), steps={}, weights={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        # Made light as `xcrun simctl create` makes a device here, and then as an older attrapp made it: its job names
        # that attrapp's home-screen process.
        result["madeLight"] = light_device.apply(udid, "empty")["level"]
        job = light_device.home_job(udid, tool)
        written = plistlib.loads(job.read_bytes())
        job.write_bytes(plistlib.dumps(dict(written, Program=str(older)), fmt=plistlib.FMT_XML))
        result["madeWith"] = light_device.made_with(udid, tool)

        result["before"] = dict(homeScreen=boot_as_made(udid, out, "home-before.ndjson"))
        result["weights"]["beforeAfterBoot"] = xctest.weight(udid, before)
        signals.say(f"{RENEW} booted with {pathlib.Path(result['before']['homeScreen'] or '?').parent.name}: "
                    f"{result['weights']['beforeAfterBoot']['megabytesInTheDevice']} MB")
        result["before"]["pictures"], result["before"]["barFollowedTheApp"] = walk(udid, app, out, result, "before-")
        log(udid, out, began, "device-log-before.txt")
        shut_down(udid, result, "firstShutdown")

        # What CoreSimulator wrote into the device at its first boot, which a device made light before it boots has on.
        own = sorted(path.stem for path in job.parent.glob("*.plist") if not path.stem.startswith((tool.HOME_IDENTIFIER, tool.LAZY_LABEL)))
        result["renewal"] = light_device.renew([udid])
        signals.say("renewed:", result["renewal"]["said"])
        switched = plistlib.loads(light_device.switches(udid).read_bytes())
        result["ownJobs"] = {label: "off" if switched.get(label) else "on" for label in own}
        result["madeWithAfter"] = light_device.made_with(udid, tool)
        assert result["renewal"]["renewed"] == [dict(udid=udid, name=RENEW)], f"not renewed: {result['renewal']}"

        result["after"] = dict(homeScreen=boot_as_made(udid, out, "home-after.ndjson"))
        result["weights"]["afterAfterBoot"] = xctest.weight(udid, before)
        signals.say(f"{RENEW} booted with {pathlib.Path(result['after']['homeScreen'] or '?').parent.name}: "
                    f"{result['weights']['afterAfterBoot']['megabytesInTheDevice']} MB")
        result["after"]["pictures"], result["after"]["barFollowedTheApp"] = walk(udid, app, out, result, "after-")
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        log(udid, out, began, "device-log-after.txt")
        result["renewed"] = (result["before"]["homeScreen"] == str(older) and not result["before"]["barFollowedTheApp"]
                             and result["after"]["homeScreen"] == result["renewal"]["home"] and result["after"]["barFollowedTheApp"]
                             and "off" not in result["ownJobs"].values())
    except (AssertionError, subprocess.SubprocessError, OSError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        signals.say("stopped:", result["stopped"])
    finally:
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        launchd = xctest.BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
        if launchd.exists():
            shutil.copyfile(launchd, out / "launchd.log")
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(RENEW)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        signals.say(f"{RENEW} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def main():
    arguments = sys.argv[1:]
    if len(arguments) == 4 and arguments[0] == "run" and arguments[3] in ("slim", "empty"):
        result = run(*arguments[1:])
        raise SystemExit(0 if "stopped" not in result and result.get("barFollowedTheApp") else 1)
    if len(arguments) == 4 and arguments[0] == "renew":
        result = renew(*arguments[1:])
        raise SystemExit(0 if "stopped" not in result and result.get("renewed") else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
