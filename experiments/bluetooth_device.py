#!/usr/bin/env python3
"""Bluetooth for an app in the lab's almost-empty device, which has none, as no Simulator has (TODO T36).

    bluetooth_device.py build LABEL         attrapp's Bluetooth library (bluetooth/attrapp-bluetooth.m),
                                            built for the iOS Simulator into build/bluetooth-LABEL. Boots nothing
    bluetooth_device.py serve [FILE] [--port=5810]
                                            the peripherals of FILE (bluetooth/heart-rate-strap.json),
                                            played over TCP until it is stopped. Boots nothing
    bluetooth_device.py run LABEL LIBRARY FIXTURE [--port=5811]
                                            boot the lab's almost-empty device, install FIXTURE's app (a build of
                                            bluetooth/app by `xctest_device.py build`) and open it twice:
                                            as it is, and with the library of build LIBRARY in it
                                            (SIMCTL_CHILD_DYLD_INSERT_LIBRARIES) and a server of peripherals on
                                            the Mac. A picture of each, every line the app and the server said to
                                            each other, the device's weight; the device is shut down again.
                                            evidence/LABEL keeps them
    bluetooth_device.py tests LABEL LIBRARY FIXTURE [--port=5811] [--server=HOST:PORT] [--install=APP] [--keyboard]
                                            the app's own tests through `xcodebuild test-without-building`, in the
                                            almost-empty device booted with Bluetooth in every app it opens: the
                                            home-screen process puts the library into each (HOMESCREEN_BLUETOOTH),
                                            the app XCTest opens for its UI tests among them. The test's own picture,
                                            the server's record and the weights go to evidence/LABEL. With --server
                                            a host already running is used (a bridge to firmware), --install puts an app
                                            in first for tests that open it by its bundle identifier, and
                                            --keyboard gives the device its keyboard
    bluetooth_device.py app LABEL LIBRARY APP HOST:PORT [--args="-key value …"] [--seconds=60]
                                            somebody's app as it was built (APP, a .app for the Simulator) in the
                                            almost-empty device with the keyboard and Bluetooth, against a host
                                            that is already running at HOST:PORT (a bridge to a simulated
                                            watch). Launched with --args; a picture every ten seconds, the app's
                                            own log and the weights go to evidence/LABEL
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
BLUETOOTH = ROOT / "bluetooth"                     # the library's source, the host and its peripherals
LIBRARY = "attrapp-bluetooth.dylib"


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def build(label):
    folder = ROOT / "build" / f"bluetooth-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator",
                           "-dynamiclib", "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation", "-framework", "CoreBluetooth",
                           str(BLUETOOTH / "attrapp-bluetooth.m"), "-o", str(folder / LIBRARY)],
                          capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr)
    say(f"clang exited {made.returncode}; build/bluetooth-{label}/{LIBRARY if made.returncode == 0 else 'build.txt'}")
    return made.returncode


def lines(path):
    """The server's record so far, a line of JSON each."""
    found = []
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            found.append(json.loads(line))
        except ValueError:
            pass
    return found


def until(test, limit, step=0.5):
    """Waits for a condition with a limit: this Mac is busy, and a launch can take half a minute."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def library_of(build_label):
    dylib = ROOT / "build" / f"bluetooth-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/bluetooth-{build_label} has no library; run `build` first"
    return dylib


def serve(record, port):
    """The server of peripherals for a run, its record in `record`; running once it says where it serves."""
    with record.open("w") as log:
        server = subprocess.Popen([sys.executable, str(BLUETOOTH / "peripherals.py"), f"--port={port}"],
                                  stdout=log, stderr=subprocess.STDOUT)
    assert until(lambda: any("serving" in line for line in lines(record)), 30), "the server of peripherals did not start"
    return server


def asked(record):
    ops = [line["message"].get("op") for line in lines(record) if "message" in line]
    return {op: ops.count(op) for op in dict.fromkeys(ops)}


def end(result, out, udid, name, began, server):
    if server:
        server.terminate()
    try:
        xctest.simctl("shutdown", udid, limit=300)
    except subprocess.TimeoutExpired:
        result["shutdown"] = "timed out"
    xctest.leave_empty(udid)
    result["secondsUp"] = round(time.time() - began, 1)
    result["stateAtTheEnd"] = xctest.device(name)[1]
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{out.name}/result.json")


def run(label, library, fixture, port):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = library_of(library)
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} bluetooth/app` first"
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=name, udid=udid), weights={})
    before, began, server = set(xctest.tool.processes()), time.time(), None
    record = out / "server.log"
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        # As it is: CoreBluetooth in a Simulator, with no radio. What the screen says after the app has had time to ask.
        launched = xctest.simctl("launch", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        time.sleep(8)
        xctest.simctl("io", udid, "screenshot", str(out / "without.png"), limit=60)
        say("as it is: without.png")
        # With the library and a strap played on the Mac.
        server = serve(record, port)
        environment = dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(dylib), SIMCTL_CHILD_ATTRAPP_BLUETOOTH=f"127.0.0.1:{port}")
        launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle], env=environment,
                                  capture_output=True, text=True, timeout=120)
        assert launched.returncode == 0, f"launch with the library exited {launched.returncode}: {launched.stderr.strip()[:300]}"

        def beats():
            return sum(1 for line in lines(record) if line.get("event", {}).get("event") == "value" and line["event"].get("notification"))
        until(lambda: beats() >= 3, 90)
        result["notificationsSent"] = beats()
        time.sleep(1.5)                              # the last value on the screen
        xctest.simctl("io", udid, "screenshot", str(out / "with.png"), limit=60)
        say("with the library:", result["notificationsSent"], "notifications sent; with.png")
        result["weights"]["withTheStrap"] = xctest.weight(udid, before)
        result["appAsked"] = asked(record)
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, name, began, server)
    return result


def tests(label, library, fixture, port, server=None, install=None, keyboard=False):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = library_of(library)
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing; run `xctest_device.py build {fixture} bluetooth/app` first"
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, device=dict(name=name, udid=udid), tests=[], weights={},
                  server=server or f"127.0.0.1:{port}", installed=install, keyboard=keyboard)
    before, began, process = set(xctest.tool.processes()), time.time(), None
    record = out / "server.log"
    try:
        if not server:                               # the lab's own peripherals, unless a host is already running
            process = serve(record, port)
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=keyboard,
                          environment={"HOMESCREEN_BLUETOOTH": server or f"127.0.0.1:{port}", "HOMESCREEN_BLUETOOTH_LIBRARY": str(dylib)})
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        if install:                                  # an app the tests open by its bundle identifier
            installed = xctest.simctl("install", udid, str(pathlib.Path(install).expanduser()), limit=600)
            assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        say(f"booted with Bluetooth: {result['weights']['afterBoot']['megabytesInTheDevice']} MB in the device")
        for run_name in [each for each in ("unit", "ui") if each in xctest.targets(xctestrun)]:
            watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
            watch.start()
            outcome = xctest.xcodebuild(out, run_name, xctestrun, udid, 420, watch)
            watch.stop()
            outcome["heaviestDuring"] = watch.heaviest
            result["tests"].append(outcome)
            say(f"{run_name}: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
                f"heaviest {watch.heaviest and watch.heaviest['megabytesInTheDevice']} MB")
        pictures = out / "attachments"
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(pictures)], capture_output=True, timeout=300)
        result["appAsked"] = asked(record)
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, name, began, process)
    return result


def app(label, library, path, server, arguments, seconds):
    """Somebody's app as it was built, with the library, against a host that is already running at `server`."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = library_of(library)
    bundle_path = pathlib.Path(path).expanduser()
    info = plistlib.loads((bundle_path / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), app=str(bundle_path), bundle=bundle, server=server, arguments=arguments,
                  device=dict(name=name, udid=udid), weights={}, pictures=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True,
                          environment={"HOMESCREEN_BLUETOOTH": server, "HOMESCREEN_BLUETOOTH_LIBRARY": str(dylib)})
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(bundle_path), limit=600)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        launched = xctest.simctl("launch", udid, bundle, *arguments, limit=180)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        say(f"{bundle} launched with {' '.join(arguments) or 'no arguments'}")
        for index in range(max(1, seconds // 10)):
            time.sleep(10)
            picture = out / f"screen-{index:02d}.png"
            xctest.simctl("io", udid, "screenshot", str(picture), limit=60)
            result["pictures"].append(picture.name)
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - began) / 60) + 2}m", "--style", "compact",
                             "--predicate", f'process == "{executable}"', limit=600)
        (out / "app-log.txt").write_text(said.stdout[-40_000_000:])
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, name, began, None)
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["serve"] and len(arguments) in (1, 2):
        os.execv(sys.executable, [sys.executable, str(BLUETOOTH / "peripherals.py"), *arguments[1:],
                                  f"--port={options.get('port', 5810)}"])
    if arguments[:1] == ["run"] and len(arguments) == 4:
        result = run(arguments[1], arguments[2], arguments[3], int(options.get("port", 5811)))
        raise SystemExit(0 if "stopped" not in result and result.get("notificationsSent", 0) >= 3 else 1)
    if arguments[:1] == ["app"] and len(arguments) == 5:
        result = app(arguments[1], arguments[2], arguments[3], arguments[4], options.get("args", "").split(), int(options.get("seconds", 60)))
        raise SystemExit(0 if "stopped" not in result else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 4:
        result = tests(arguments[1], arguments[2], arguments[3], int(options.get("port", 5811)), options.get("server"), options.get("install"),
                       "--keyboard" in sys.argv[1:])
        raise SystemExit(0 if "stopped" not in result and result["tests"] and all(t["verdict"] == "succeeded" for t in result["tests"]) else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
