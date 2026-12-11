#!/usr/bin/env python3
"""How long an agent's work takes in a light device and in a whole Simulator (TODO T61).

    timing_device.py run LABEL [--rounds=3] [--modes=whole,slim,light] [--fixture=xctest-fixture-1] [--shots=10]

One lab device, "SIMULACRUM TIMING", an iPhone 18 Pro on iOS 27.2, made when it is missing, is booted in each MODE
in turn, ROUNDS times, the order turned by one each round so that a Mac that grows busier or quieter weighs on every
mode alike:

    whole   a Simulator as Apple's simctl boots one, every launch job of the runtime on
    slim    as `attrapp light DEVICE slim` leaves it: SpringBoard and all, 168 background jobs off
    light   as `attrapp light DEVICE empty` and the stand-in's `create` leave it on this Mac: the lab's home-screen
            process in SpringBoard's place, the rest by this Mac's simctl.light* settings (light_device.apply)

Each run does what an agent does, with the calls an agent makes, each timed: `simctl boot`, `simctl bootstatus`,
`simctl install` of the fixture's app (experiments/xctest, built with `xctest_device.py build`), `simctl launch`,
SHOTS screenshots with `simctl io screenshot`, the fixture's unit tests and its UI test that taps
(testTappingCounts) with `xcodebuild test-without-building`, and `simctl shutdown`. Before the shutdown, untimed, the
device is weighed and the app and its test runner are uninstalled, so that every run installs afresh. A first boot,
whole and untimed, comes before the rounds, since a device's first boot migrates its data. The Mac's load average is
kept beside each step, and a run during which the Mac slept says so. evidence/LABEL keeps every run's xcodebuild
output, result bundles and pictures, and result.json the seconds, with each mode's medians.

It boots a Simulator device, whole among them, ROUNDS times three: ask first.
"""
import json
import os
import pathlib
import plistlib
import statistics
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # simctl, weighing, xcodebuild and the lab's helpers

ROOT, light_device, say = xctest.ROOT, xctest.light_device, xctest.say
NAME = "SIMULACRUM TIMING"
MODES = ("whole", "slim", "light")
UI_TEST = "testTappingCounts"
STEPS = ("boot", "bootstatus", "install", "launch", "screenshots", "unit tests", "UI test", "shutdown")


class Unwatched:
    """What xctest_device.xcodebuild asks of a watch, for a run that is timed and not weighed while it runs."""
    too_heavy = False


def prepare(udid, mode, out):
    """The device's files for MODE, written while it is shut down: what the level writes, or for whole nothing of the
    lab's and every job on. The record light_device keeps, or the mode alone."""
    light_device.remove(udid)                        # what an earlier run's level wrote, and the list before it back
    if mode == "whole":
        xctest.boot_real(udid, [], out)
        return dict(level="whole")
    return light_device.apply(udid, "slim" if mode == "slim" else "empty")


def order(modes, index):
    """The modes of round INDEX: turned by one each round, so that each comes first, second and last in turn."""
    turn = index % len(modes)
    return [*modes[turn:], *modes[:turn]]


def slept(began, clock):
    """Whether the Mac slept since: its monotonic clock stops while it sleeps, the wall clock does not."""
    return (time.time() - began) - (time.monotonic() - clock) > 5


def one(out, udid, mode, app, bundle, runner, xctestrun, shots):
    """One run of an agent's work in the device booted as MODE: the seconds of each step, and what went wrong."""
    out.mkdir(parents=True)
    run = dict(mode=mode, round=out.name, steps={}, said={}, tests={})
    steps = run["steps"]
    before, began, clock = set(xctest.tool.processes()), time.time(), time.monotonic()

    def step(name, call):
        load, start = os.getloadavg()[0], time.monotonic()
        outcome = call()
        steps[name] = dict(seconds=round(time.monotonic() - start, 2), load=round(load))
        return outcome

    def simctl(name, *arguments, limit=600):
        done = step(name, lambda: xctest.simctl(*arguments, limit=limit))
        steps[name]["exit"] = done.returncode
        if done.returncode:
            run["said"][name] = (done.stderr or done.stdout).strip()[-300:]
        return done

    try:
        run["level"] = prepare(udid, mode, out)
        simctl("boot", "boot", udid)
        simctl("bootstatus", "bootstatus", udid, limit=900)
        simctl("install", "install", udid, str(app))
        simctl("launch", "launch", udid, bundle, limit=180)
        taken = []

        def pictures():
            for index in range(shots):
                start = time.monotonic()
                done = xctest.simctl("io", udid, "screenshot", str(out / f"shot-{index + 1}.png"), limit=120)
                taken.append(dict(seconds=round(time.monotonic() - start, 2), exit=done.returncode))
        step("screenshots", pictures)
        steps["screenshots"]["each"] = [shot["seconds"] for shot in taken]
        steps["screenshots"]["exit"] = max(shot["exit"] for shot in taken) if taken else 1
        for name, test, label in (("unit", None, "unit tests"), ("ui", UI_TEST, "UI test")):
            outcome = step(label, lambda: xctest.xcodebuild(out, name, xctestrun, udid, 600, Unwatched, test))
            steps[label]["exit"] = 0 if outcome["verdict"] == "succeeded" else 1
            run["tests"][label] = dict(verdict=outcome["verdict"], seconds=outcome["seconds"], ending=outcome["ending"],
                                       cases=[(case["test"].split()[-1], case["result"], case["seconds"]) for case in outcome["cases"]],
                                       said=outcome["said"][:6])
        run["weight"] = {key: value for key, value in xctest.weight(udid, before).items() if key.startswith("megabytes") or key == "processesInTheDevice"}
        for each in (bundle, runner):
            xctest.simctl("uninstall", udid, each, limit=180)
    except (AssertionError, ValueError, subprocess.SubprocessError, OSError) as error:
        run["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", run["stopped"])
    finally:
        try:
            simctl("shutdown", "shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            run["said"]["shutdown"] = "timed out"
        run["macSlept"] = slept(began, clock)
        run["seconds"] = round(sum(steps[name]["seconds"] for name in STEPS if name in steps), 1)
        run["complete"] = all(name in steps and steps[name].get("exit") == 0 for name in STEPS) and "stopped" not in run
    return run


def medians(runs):
    """Each mode's median seconds for every step and for the whole of a run, from its complete runs."""
    found = {}
    for mode in dict.fromkeys(run["mode"] for run in runs):
        done = [run for run in runs if run["mode"] == mode and run["complete"] and not run["macSlept"]]
        if done:
            found[mode] = dict(runs=len(done), seconds=round(statistics.median(run["seconds"] for run in done), 1),
                               steps={name: round(statistics.median(run["steps"][name]["seconds"] for run in done), 2) for name in STEPS},
                               megabytesInTheDevice=round(statistics.median(run["weight"]["megabytesInTheDevice"] for run in done)))
    return found


def run(label, rounds=3, modes=MODES, fixture="xctest-fixture-1", shots=10):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    products = ROOT / "build" / fixture / "DerivedData/Build/Products"
    xctestrun = next(iter(sorted(products.glob("*.xctestrun"))), None)
    apps = sorted(products.glob("*-iphonesimulator/*.app"))
    app = next((each for each in apps if not each.name.endswith("-Runner.app")), None)
    tester = next((each for each in apps if each.name.endswith("-Runner.app")), None)
    assert xctestrun and app and tester, f"build/{fixture} has no fixture built for testing; `xctest_device.py build {fixture}`"
    bundle, runner = (plistlib.loads((each / "Info.plist").read_bytes())["CFBundleIdentifier"] for each in (app, tester))
    udid, state = xctest.device(NAME)
    assert state == "Shutdown", f"{NAME} is {state}; shut it down first"
    result = dict(label=label, device=dict(name=NAME, udid=udid, model=xctest.MODEL, runtime=xctest.RUNTIME), fixture=fixture,
                  app=bundle, shots=shots, uiTest=UI_TEST, modes=list(modes), runs=[], checks={})
    began = time.time()
    try:
        # The first boot of a device migrates its data, which no later boot does: whole, untimed, and the app gone after it.
        say(f"{NAME}: a first boot, whole")
        light_device.remove(udid)
        xctest.boot_real(udid, [], out)
        first = time.monotonic()
        for arguments, limit in ((("boot", udid), 600), (("bootstatus", udid), 1200)):
            done = xctest.simctl(*arguments, limit=limit)
            assert done.returncode == 0, f"simctl {arguments[0]} exited {done.returncode}: {(done.stderr or done.stdout).strip()[-300:]}"
        for each in (bundle, runner):
            xctest.simctl("uninstall", udid, each, limit=180)
        xctest.simctl("shutdown", udid, limit=300)
        result["firstBoot"] = round(time.monotonic() - first, 1)
        for index in range(rounds):
            for mode in order(modes, index):
                say(f"round {index + 1}: {mode}")
                done = one(out / f"{index + 1}-{mode}", udid, mode, app, bundle, runner, xctestrun, shots)
                result["runs"].append(done)
                (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
                say(f"round {index + 1}: {mode} in {done['seconds']} s, " + ", ".join(f"{name} {done['steps'][name]['seconds']}" for name in STEPS if name in done["steps"])
                    + f"; {(done.get('weight') or {}).get('megabytesInTheDevice')} MB" + ("" if done["complete"] else f"; not complete: {done['said'] or done.get('stopped')}"))
    except (AssertionError, ValueError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if xctest.device(NAME)[1] != "Shutdown":
            xctest.simctl("shutdown", udid, limit=300)
        light_device.remove(udid)                    # whole again, as the lab's devices are left
        xctest.boot_real(udid, [], out)
        result["medians"] = medians(result["runs"])
        whole = result["medians"].get("whole", {}).get("seconds")
        for mode, found in result["medians"].items():
            if whole and mode != "whole":
                found["ofWhole"] = round(found["seconds"] / whole, 2)
        checks = result["checks"]
        checks["every run did every step"] = bool(result["runs"]) and all(done["complete"] for done in result["runs"])
        checks["the light runs were booted empty"] = all((done.get("level") or {}).get("level") == "empty" for done in result["runs"] if done["mode"] == "light")
        checks["the Mac did not sleep in a run"] = not any(done["macSlept"] for done in result["runs"])
        checks["every mode has a complete run"] = all(mode in result["medians"] for mode in modes)
        result["passed"] = all(checks.values()) and "stopped" not in result
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(NAME)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        for mode, found in result["medians"].items():
            say(f"{mode}: {found['seconds']} s a run (median of {found['runs']})" + (f", {found['ofWhole']} of whole" if "ofWhole" in found else "")
                + f", {found['megabytesInTheDevice']} MB; " + ", ".join(f"{name} {seconds}" for name, seconds in found["steps"].items()))
        for name, ok in checks.items():
            say("ok  " if ok else "FAIL", name)
        say(f"{NAME} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def main():
    arguments = sys.argv[1:]
    options = dict(part[2:].split("=", 1) for part in arguments if part.startswith("--") and "=" in part)
    words = [part for part in arguments if not part.startswith("--")]
    if len(words) != 2 or words[0] != "run":
        print(__doc__)
        return 2
    modes = tuple(options.get("modes", ",".join(MODES)).split(","))
    if not modes or set(modes) - set(MODES):
        print(f"modes are among {', '.join(MODES)}")
        return 2
    result = run(words[1], int(options.get("rounds", 3)), modes, options.get("fixture", "xctest-fixture-1"), int(options.get("shots", 10)))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
