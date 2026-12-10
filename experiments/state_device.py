#!/usr/bin/env python3
"""The phone's state for an app in a Simulator: the battery, Low Power Mode, heat and memory warnings (TODO T47).

    state_device.py build LABEL             attrapp's battery library (experiments/state/attrapp-battery.m), built for
                                            the iOS Simulator, into build/state-LABEL. Boots nothing
    state_device.py set DEVICE [WHAT …]     changes the state of a booted Simulator device, the lab's or anybody's, and
                                            says what it is now. WHAT is any of: battery PERCENT [unplugged|charging|full],
                                            battery none, lowpower on|off, thermal nominal|fair|serious|critical,
                                            memory-warning. A battery also puts the library where the device's home-screen
                                            process finds it for the apps it opens from then on, if the device is one of
                                            attrapp's. `disk BUNDLE full|free BYTES|normal` is one app's disk
                                            (disk_device.py). Boots nothing; `attrapp state` is this
    state_device.py run LABEL LIBRARY FIXTURE
                                            boot the lab's almost-empty device, install FIXTURE's app (a build of
                                            experiments/state/app by `xctest_device.py build`), open it as it is and with
                                            the library, and change the state a step at a time. What the app says after
                                            each step, a picture of the screen with the status bar battery's colour
                                            (yellow in Low Power Mode), the app's log and the device's weight go to
                                            evidence/LABEL; the device is shut down again
    state_device.py opened LABEL FIXTURE [DEVICE]
                                            boot the lab's almost-empty device (or the lab device named), set a battery,
                                            and open FIXTURE's app as any app is opened, with nothing handed to it: the
                                            device's home-screen process puts the library into it. What the app says then
                                            and after three changes goes to evidence/LABEL; the device is shut down again
    state_device.py tests LABEL FIXTURE     the app's UI test through `xcodebuild test-without-building`, in the
                                            almost-empty device with Low Power Mode on and the heat serious, set before
                                            the test runs. No library: neither needs one

Real first. Low Power Mode and heat are notify states that Foundation reads and listens for, set by the device's own
notifyutil. A memory warning is the file that CoreSimulator names to each process in SIMULATOR_MEMORY_WARNINGS,
touched, as Simulator.app's menu item does. The battery is not in the Simulator's UIKit at all: its notify state is set
where IOKit reads it, the status bar is made to say the same, and an app sees it only with the library in it.
"""
import json
import os
import pathlib
import plistlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
LIBRARY = "attrapp-battery.dylib"
KEYS = dict(battery="com.apple.system.powersources.percent", lowpower="com.apple.system.lowpowermode",
            thermal="com.apple.system.thermalpressurelevel")
# The pressure levels that Foundation's _NSSwiftProcessInfo turns into ProcessInfo.ThermalState (30, 40 and 50 are all
# critical; any other level is nominal). A state wider than 32 bits stops the app at a trap.
THERMAL = dict(nominal=0, fair=10, serious=20, critical=30)
# The battery's notify state as IOKit's IOPSGetPercentRemaining reads it: the percentage in the low byte.
CHARGING, VALID, FULL = 1 << 17, 1 << 19, 1 << 21
BATTERY = ("unplugged", "charging", "full")
STATUS_BAR = dict(unplugged="discharging", charging="charging", full="charged")
# What `run` changes in turn, and what the app is to say after it.
TOUR = [(["battery", "80", "charging"], dict(battery="battery: 80% charging")),
        (["battery", "12", "unplugged"], dict(battery="battery: 12% unplugged")),
        (["lowpower", "on"], dict(lowPower="low power: on")),
        (["thermal", "serious"], dict(thermal="thermal: serious")),
        (["thermal", "critical"], dict(thermal="thermal: critical")),
        (["memory-warning"], dict(memory="memory warnings: 1")),
        (["battery", "100", "full", "lowpower", "off", "thermal", "nominal"],
         dict(battery="battery: 100% full", lowPower="low power: off", thermal="thermal: nominal"))]


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def until(test, limit, step=0.5):
    """Waits for a condition with a limit: this Mac is busy, and a launch can take half a minute."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def build(label):
    folder = ROOT / "build" / f"state-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator",
                           "-dynamiclib", "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation", "-framework", "UIKit",
                           str(HERE / "state" / "attrapp-battery.m"), "-o", str(folder / LIBRARY)],
                          capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr)
    say(f"clang exited {made.returncode}; build/state-{label}")
    return made.returncode


def newest():
    """The newest build of the battery library, built now if there is none or its source is newer."""
    builds = sorted((ROOT / "build").glob(f"state-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    if builds and builds[-1].stat().st_mtime >= (HERE / "state" / "attrapp-battery.m").stat().st_mtime:
        return builds[-1]
    label = time.strftime("auto-%Y%m%d-%H%M%S")
    if build(label):
        raise RuntimeError(f"the battery library did not build; build/state-{label}/build.txt says why")
    return ROOT / "build" / f"state-{label}" / LIBRARY


def parse(words):
    """WHAT … as (what, value) steps, in the order given."""
    steps, words = [], list(words)
    while words:
        word = words.pop(0)
        if word == "battery":
            given = words.pop(0) if words else ""
            if given == "none":
                steps.append(("battery", None))
                continue
            if not given.rstrip("%").isdigit() or int(given.rstrip("%")) > 100:
                raise ValueError("battery takes a percentage from 0 to 100, then unplugged, charging or full; or none")
            level = int(given.rstrip("%"))
            state = words.pop(0) if words and words[0] in BATTERY else "full" if level == 100 else "unplugged"
            steps.append(("battery", (level, state)))
        elif word == "lowpower" and words[:1] in (["on"], ["off"]):
            steps.append(("lowpower", words.pop(0) == "on"))
        elif word == "thermal" and words[:1] and words[0] in THERMAL:
            steps.append(("thermal", words.pop(0)))
        elif word == "memory-warning":
            steps.append(("memory-warning", None))
        else:
            raise ValueError(f"{word!r} is none of: battery PERCENT [unplugged|charging|full], battery none, lowpower on|off, "
                             f"thermal {'|'.join(THERMAL)}, memory-warning")
    return steps


def booted(device):
    """The UDID of the booted Simulator device of that UDID or name."""
    listing = json.loads(subprocess.check_output(xctest.SIMCTL + ["list", "devices", "-j"], timeout=180))
    found = [each for group in listing["devices"].values() for each in group if device in (each["udid"], each["name"])]
    running = [each for each in found if each["state"] == "Booted"]
    if not found:
        raise ValueError(f"no Simulator device is called {device}")
    if not running:
        raise ValueError(f"{device} is not booted. The state is the device's own, so it has to be running; "
                         f"a device that attrapp serves has none of its own yet")
    if len(running) > 1:
        raise ValueError(f"{len(running)} booted devices are called {device}; give its UDID")
    return running[0]["udid"]


def notify(udid, key, value):
    """A notify state set and posted by the device's own notifyutil, as the daemon that owns it would on a phone."""
    done = xctest.simctl("spawn", udid, "notifyutil", "-s", key, str(value), "-p", key, limit=60)
    if done.returncode:
        raise RuntimeError(f"notifyutil in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")


def read(udid, key):
    got = xctest.simctl("spawn", udid, "notifyutil", "-g", key, limit=60).stdout.strip().rpartition(" ")[2]
    return int(got) if got.isdigit() else 0


def waiter(udid, key):
    """A notifyutil left in the device that waits on a name, and so keeps the name's state; it ends with the device."""
    subprocess.Popen(xctest.SIMCTL + ["spawn", udid, "notifyutil", "-w", key], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def hold(udid, key, value):
    """A notify state set so that it lasts. notifyd keeps a name's state only while something in the device is registered
    for the name: on a phone the daemon that owns it is. In a Simulator nothing is for the battery until an app with
    the library runs, so a battery set before the app is opened was gone when it started (state-opened-1). Where the
    state does not hold, a notifyutil that waits on the name is left in the device."""
    notify(udid, key, value)
    if not value or read(udid, key) == value:
        return {}
    waiter(udid, key)
    for _ in range(40):
        notify(udid, key, value)
        if read(udid, key) == value:
            return dict(keptBy="a notifyutil left waiting in the device")
        time.sleep(0.25)
    return dict(keptBy="nothing: the state is lost until an app that asks for it runs")


def memory_warning(udid):
    """What Simulator.app's menu item does: the file that libdispatch in each of the device's processes watches, touched."""
    named = xctest.simctl("getenv", udid, "SIMULATOR_MEMORY_WARNINGS", limit=60).stdout.strip()
    path = pathlib.Path(named) if named else xctest.SIMULATORS / udid / "data/var/run/memory_warning_simulation"
    if not path.exists():
        raise RuntimeError(f"the device has no {path.name} at {path}")
    os.utime(path)
    return str(path)


def apply(udid, step):
    what, value = step
    if what == "lowpower":
        return hold(udid, KEYS["lowpower"], int(value))
    elif what == "thermal":
        return hold(udid, KEYS["thermal"], THERMAL[value])
    elif what == "memory-warning":
        return dict(touched=memory_warning(udid))
    elif value is None:
        notify(udid, KEYS["battery"], 0)
        return dict(statusBar="left as it was")
    else:
        level, state = value
        kept = hold(udid, KEYS["battery"], VALID | level | (CHARGING if state == "charging" else 0) | (FULL if state == "full" else 0))
        bar = xctest.simctl("status_bar", udid, "override", "--batteryState", STATUS_BAR[state], "--batteryLevel", str(level), limit=60)
        return dict(kept, statusBar="set" if bar.returncode == 0 else f"not set: {(bar.stderr or bar.stdout).strip()[:200]}")


def current(udid):
    """The state the device holds now, as the frameworks would read it."""
    got = xctest.simctl("spawn", udid, "notifyutil", "-g", KEYS["battery"], "-g", KEYS["lowpower"], "-g", KEYS["thermal"], limit=60)
    values = {}
    for line in got.stdout.splitlines():
        key, _, value = line.strip().rpartition(" ")
        if value.isdigit():
            values[key] = int(value)
    packed, level = values.get(KEYS["battery"], 0), values.get(KEYS["thermal"], 0)
    battery = "none" if not packed & VALID else f"{min(packed & 0xff, 100)}% " + ("full" if packed & FULL else "charging" if packed & CHARGING else "unplugged")
    names = {number: name for name, number in THERMAL.items()} | {40: "critical", 50: "critical"}
    return dict(battery=battery, lowpower="on" if values.get(KEYS["lowpower"]) else "off", thermal=names.get(level, f"nominal ({level})"))


def change(device, words):
    """`attrapp state DEVICE [WHAT …]`: each change in turn, then what the device holds. `disk BUNDLE …` is one app's
    disk, which is disk_device.py's: full, with some bytes left, or the Mac's again."""
    if list(words[:1]) == ["disk"]:
        if len(words) < 2:
            raise ValueError("disk takes the app's bundle identifier, then full, free BYTES or normal; with the identifier alone, what the app has")
        import disk_device
        return disk_device.change(device, words[1], words[2:])
    steps = parse(words)
    udid = booted(device)
    done = []
    for step in steps:
        done.append(dict(what=step[0], value=step[1], **apply(udid, step)))
    result = dict(device=udid, changed=done, now=current(udid))
    if any(what == "battery" and value for what, value in steps):
        # An app is told of the battery only with the library in it; the rest of the state needs nothing in the app.
        result["batteryLibrary"] = xctest.into_apps(udid, newest())
    return result


def end(result, out, udid, name, began):
    try:
        xctest.simctl("shutdown", udid, limit=300)
    except subprocess.TimeoutExpired:
        result["shutdown"] = "timed out"
    xctest.leave_empty(udid)
    result["secondsUp"] = round(time.time() - began, 1)
    result["stateAtTheEnd"] = xctest.device(name)[1]
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{out.name}/result.json")


def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/state/app` first"
    return app


def gauges(udid, bundle):
    """What the app wrote of its gauges the last time it read them, or None."""
    container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
    try:
        return json.loads((pathlib.Path(container) / "Documents/gauges.json").read_text()) if container else None
    except (OSError, ValueError):
        return None


def says(udid, bundle, expected):
    now = gauges(udid, bundle)
    return bool(now) and all(now.get(key, "").startswith(value) for key, value in expected.items())


def battery_colour(picture):
    """What colour the status bar's battery has in a picture of the screen, the bar's last thing at the right: yellow
    for Low Power Mode, red for a low battery, green for charging, or plain."""
    from PIL import Image
    image = Image.open(picture).convert("RGB")
    counts = dict(yellow=0, red=0, green=0)
    for x in range(image.width * 4 // 5, image.width):
        for y in range(int(image.height * 0.06)):
            r, g, b = image.getpixel((x, y))
            if r > 200 and g > 150 and b < 100:
                counts["yellow"] += 1
            elif r > 200 and g < 100 and b < 100:
                counts["red"] += 1
            elif g > 150 and r < 120 and b < 150:
                counts["green"] += 1
    colour = max(counts, key=counts.get)
    return colour if counts[colour] > 50 else "plain"


def step(out, udid, bundle, index, words, expected, record):
    started = time.time()
    record.append(entry := dict(words=words, expected=expected, applied=[dict(what=s[0], value=s[1], **apply(udid, s)) for s in parse(words)]))
    entry["seen"] = until(lambda: says(udid, bundle, expected), 30)
    entry["seconds"] = round(time.time() - started, 1)
    entry["app"] = gauges(udid, bundle)
    picture = out / f"step-{index}.png"
    xctest.simctl("io", udid, "screenshot", str(picture), limit=60)
    entry["picture"] = picture.name
    entry["battery"] = battery_colour(picture) if picture.exists() else None
    say(f"{' '.join(words)}: {'seen' if entry['seen'] else 'NOT seen'} in {entry['seconds']} s, the battery {entry['battery']}; {entry['app']}")


def run(label, build_label, fixture):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"state-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/state-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=name, udid=udid),
                  weights={}, asItIs=[], withTheLibrary=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        result["deviceBefore"] = current(udid)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        # An app installed again keeps its Documents: what the last run's app wrote would be read as this one's.
        (pathlib.Path(xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()) / "Documents/gauges.json").unlink(missing_ok=True)
        # As it is: the Simulator's own UIKit and Foundation, with Low Power Mode turned on and off in the device.
        launched = xctest.simctl("launch", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert until(lambda: gauges(udid, bundle) is not None, 60), "the app wrote no gauges"
        result["asItIsAtLaunch"] = gauges(udid, bundle)
        say("as it is:", result["asItIsAtLaunch"])
        step(out, udid, bundle, "plain-0", ["lowpower", "on"], dict(lowPower="low power: on, told 1"), result["asItIs"])
        step(out, udid, bundle, "plain-1", ["lowpower", "off"], dict(lowPower="low power: off, told 2"), result["asItIs"])
        # With the library, which answers UIDevice's battery from the device's notify state.
        (pathlib.Path(xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()) / "Documents/gauges.json").unlink(missing_ok=True)
        environment = dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(dylib))
        launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle], env=environment,
                                  capture_output=True, text=True, timeout=120)
        assert launched.returncode == 0, f"launch with the library exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert until(lambda: gauges(udid, bundle) is not None, 60), "the app wrote no gauges with the library"
        result["withTheLibraryAtLaunch"] = gauges(udid, bundle)
        for index, (words, expected) in enumerate(TOUR):
            step(out, udid, bundle, index, words, expected, result["withTheLibrary"])
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        result["deviceAfter"] = current(udid)
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - began) / 60) + 2}m", "--style", "compact",
                             "--predicate", f'process == "{executable}"', limit=600)
        (out / "app-log.txt").write_text(said.stdout[-20_000_000:])
        # Low Power Mode turns the status bar's battery yellow, as on a phone (homescreen.m), with a battery of its own
        # or one that `simctl status_bar` set: green while charging, red at 12 %, yellow in Low Power Mode at any level.
        result["batteries"] = [entry["battery"] for entry in result["asItIs"] + result["withTheLibrary"]]
        result["lowPowerYellow"] = result["batteries"] == ["yellow", "plain", "green", "red", "yellow", "yellow", "yellow", "yellow", "green"]
        result["passed"] = all(entry["seen"] for entry in result["asItIs"] + result["withTheLibrary"]) and result["lowPowerYellow"]
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, name, began)
    return result


def opened(label, fixture, name):
    """The battery for an app that nothing hands the library: it is set in the device first, which links the library
    where the home-screen process finds it, and the app is then opened as any is."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=name, udid=udid), weights={}, steps=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        result["set"] = change(udid, ["battery", "40", "unplugged"])
        assert result["set"]["batteryLibrary"]["inApps"].startswith("those opened"), f"the home screen takes no libraries: {result['set']['batteryLibrary']}"
        launched = xctest.simctl("launch", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert until(lambda: says(udid, bundle, dict(battery="battery: 40% unplugged")), 60), f"the app said {gauges(udid, bundle)}"
        result["atLaunch"] = gauges(udid, bundle)
        say("opened as any app is:", result["atLaunch"])
        for index, (words, expected) in enumerate(TOUR[:3]):
            step(out, udid, bundle, index, words, expected, result["steps"])
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        result["passed"] = all(entry["seen"] for entry in result["steps"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, name, began)
    return result


def tests(label, fixture):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing; run `xctest_device.py build {fixture} experiments/state/app` first"
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, fixture=fixture, device=dict(name=name, udid=udid), tests=[], weights={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        result["set"] = change(udid, ["lowpower", "on", "thermal", "serious"])
        watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watch.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watch)
        watch.stop()
        outcome["heaviestDuring"] = watch.heaviest
        result["tests"].append(outcome)
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
            f"heaviest {watch.heaviest and watch.heaviest['megabytesInTheDevice']} MB")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, name, began)
    return result


def main():
    arguments = sys.argv[1:]
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["set"] and len(arguments) >= 2:
        try:
            print(json.dumps(change(arguments[1], arguments[2:]), indent=1))
        except (ValueError, RuntimeError) as error:
            raise SystemExit(f"state_device.py: {error}")
        return
    if arguments[:1] == ["run"] and len(arguments) == 4:
        result = run(*arguments[1:])
        raise SystemExit(0 if result.get("passed") else 1)
    if arguments[:1] == ["opened"] and len(arguments) in (3, 4):
        result = opened(arguments[1], arguments[2], arguments[3] if len(arguments) == 4 else xctest.NAMES["empty"])
        raise SystemExit(0 if result.get("passed") else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 3:
        result = tests(*arguments[1:])
        raise SystemExit(1 if "stopped" in result or any(outcome.get("verdict") != "succeeded" for outcome in result["tests"]) else 0)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
