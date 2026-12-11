#!/usr/bin/env python3
"""Can `xcodebuild test` run in a device that is lighter than a whole Simulator? (TODO T35)

    xctest_device.py build LABEL [FOLDER] [--scheme=NAME]
                                            the fixture (experiments/xctest: an app, a unit test that runs
                                            inside it, two UI tests), or another project with a project.yml in
                                            FOLDER, copied to build/LABEL, made into a project by xcodegen and
                                            built for testing. The scheme is the project's name unless NAME
                                            says otherwise. Boots nothing
    xctest_device.py run LABEL FIXTURE MODE [JOB …] [--only=unit|ui] [--test=NAME] [--limit=SECONDS] [--boots=xcodebuild] [--keyboard]
                     [--notifications[=allow|deny|ask]] [--lazy[=services|events|copies|all-copies]] [--idle-exit=SECONDS]
                     [--alerts=observe|allow|deny] [--extensions=PAYLOAD]
                                            boot the lab's device in MODE, run the fixture's tests in it with
                                            `xcodebuild test-without-building`, the unit test and the UI tests
                                            in a run each, weigh the device before, during and after, and shut
                                            it down. FIXTURE is the label of a build. evidence/LABEL keeps what
                                            xcodebuild said, the result bundles, the weights, and what
                                            CoreSimulator's log has of the device for those minutes
    xctest_device.py created LABEL FIXTURE LEVEL [MODEL] [--boots=simctl] [--limit=SECONDS]
                                            the way a session's device gets light: `xcrun simctl create` through a
                                            stand-in of this run's own with ATTRAPP_LIGHT=LEVEL (slim or empty)
                                            makes a new device "SIMULACRUM LABEL", an iPhone 18 Pro unless MODEL
                                            says otherwise. It is left shut down, xcodebuild boots it for the
                                            tests as it does a session's (in an empty device without the keyboard
                                            the test that types is left out), and `attrapp light DEVICE off` makes
                                            it a whole Simulator again, which is checked in its files and not by a
                                            boot. With --boots=simctl it is booted by `simctl boot` before the
                                            tests, as the fifth agent booted its own (agent-experiment-5), and the
                                            device's whole log of those minutes is kept before it is shut down.
                                            --limit gives each run of xcodebuild that long instead of 420 s,
                                            for a project with more tests than the fixture
    xctest_device.py shutdown               shut both of the lab's devices for this down

MODE is how the device is booted:

    whole   a real Simulator as Apple's simctl boots one, every launch job of the runtime on (6 December, the
            referee for what slim leaves out)
    slim    a real Simulator, SpringBoard and all, with the jobs off that SimSlim's default profile switches
            off (`simslim profiles --json`: 168 labels in 15 categories, less the three it always leaves on).
            The list is the device's own file and is read at its boot, whoever boots. A JOB named here stays on
    floor   slim, and once it has booted the jobs of the lab's earlier floor (evidence/sim-floor-disable-1,
            TODO T29) are unloaded for that boot, but the JOBs named here
    empty   every job of the runtime off but the lab's handful, and the lab's home-screen process in
            SpringBoard's place (TODO T31, device/empty_device.py). A JOB named here is left on as well,
            and the word `tests` stands for the 25 that an install, a launch and a test were found to need
            (TEST_JOBS below)

--extensions=PAYLOAD is for a fixture with app extensions (experiments/extprobe): while the tests run, the push in
PAYLOAD is sent each time the app writes push-now.txt into its app group, and afterwards the device's extensions are
listed (pluginkit.txt). --keyboard, --notifications, --lazy, --idle-exit and --alerts give an empty device what `simctl.lightKeyboard`,
`simctl.lightNotifications`, `simctl.lightLazy`, `simctl.lightIdleExit` and `simctl.lightPermissionAnswer` give one
that the stand-in makes (boot_empty). --test=NAME runs one of the UI tests only (testTappingCounts or
testTyping). --boots=xcodebuild leaves the device shut down with its list written, and in empty mode with the
home-screen job in it, so that xcodebuild boots it itself: that is what a session's `xcodebuild test` does when
its device is not up. Not for floor.

The two devices are the lab's own: "SIMULACRUM XCTEST" for slim and floor, "SIMULACRUM XCTEST EMPTY" for
empty, both an iPhone 18 Pro on iOS 27.2, made when they are missing. Every run boots one of them.
A run ends with the device shut down, also when it fails or is interrupted.
"""
import json
import os
import pathlib
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "device"), str(ROOT / "experiments")]
import empty_device as tool
import light_device
import settings
import shared_device

NAMES = {"whole": "SIMULACRUM XCTEST", "slim": "SIMULACRUM XCTEST", "floor": "SIMULACRUM XCTEST", "empty": "SIMULACRUM XCTEST EMPTY"}
MODEL, RUNTIME = "iPhone 18 Pro", tool.RUNTIME
SIMCTL = ["/usr/bin/xcrun", "simctl"]
SIMULATORS = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices"
BOOTED = pathlib.Path("/private/var/tmp")
LOG = pathlib.Path.home() / "Library/Logs/CoreSimulator/CoreSimulator.log"
RUNS = {"unit": "XCTProbeTests", "ui": "XCTProbeUITests"}

# The 25 jobs a test needs left on in the almost-empty device, and how each was found: light_device.py.
TEST_JOBS = light_device.TEST_JOBS
# A device that weighs more than this, in megabytes, is not what the mode says it is: the run stops.
HEAVIEST = {"whole": 16000, "slim": 7000, "floor": 7000, "empty": 2500}


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def simctl(*arguments, limit=300):
    return subprocess.run(SIMCTL + list(arguments), capture_output=True, text=True, timeout=limit)


def device(name, make=True):
    """The lab's device of that name: (udid, state). Made when it is missing, as it is an hour after its last use."""
    listing = json.loads(subprocess.check_output(SIMCTL + ["list", "devices", "-j"], timeout=180))
    found = [each for group in listing["devices"].values() for each in group if each["name"] == name]
    assert len(found) < 2, f"more than one device is called {name}"
    if found:
        return found[0]["udid"], found[0]["state"]
    if not make:
        return None, None
    return subprocess.check_output(SIMCTL + ["create", name, MODEL, RUNTIME], text=True, timeout=180).strip(), "Shutdown"


def insert(udid, dylib):
    """A stand-in's library where the device's home-screen process finds it for every app it opens from then on
    (homescreen.m, WithStandIns): a link to the build, under the library's own name, in Library/attrapp/insert of the
    device's data. False where the device has no such folder, since its home screen makes it: a whole Simulator, whose
    home screen is SpringBoard, or an attrapp device whose home-screen process is older than the folder."""
    folder, dylib = SIMULATORS / udid / "data/Library/attrapp/insert", pathlib.Path(dylib).resolve()
    if not folder.is_dir():
        return False
    link = folder / dylib.name
    if not (link.is_symlink() and link.resolve() == dylib):
        beside = folder / f".{dylib.name}.{os.getpid()}"
        os.symlink(dylib, beside)
        os.replace(beside, link)                     # in one move: an app that is being opened gets the old or the new
    return True


def into_apps(udid, dylib):
    """`insert`, and what became of it in words for whoever asked for the stand-in."""
    if insert(udid, dylib):
        return dict(path=str(dylib), inApps="those opened from now on in this device")
    return dict(path=str(dylib), inApps=f"none by itself: this device's home screen does not put libraries into apps. Open the app with "
                                        f"SIMCTL_CHILD_DYLD_INSERT_LIBRARIES={dylib} set for `xcrun simctl launch`")


def switches(udid):
    """The device's own list of the launch jobs that are off; its launchd reads it at boot."""
    return BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "disabled.plist"


def home_job(udid):
    return SIMULATORS / udid / "data/Library/LaunchDaemons" / f"{tool.HOME_IDENTIFIER}.plist"


def leave_empty(udid):
    """Take the home-screen job and the copies of lazy start out of the device, so that a whole boot finds neither."""
    home_job(udid).unlink(missing_ok=True)
    for copy in home_job(udid).parent.glob(f"{tool.LAZY_LABEL}*.plist"):
        copy.unlink()


def simslim_off():
    """The labels SimSlim's default profile switches off: every category's, less the ones it always leaves on."""
    categories = json.loads(subprocess.check_output(["simslim", "profiles", "--json"], timeout=120))
    always = {entry["label"] for category in categories for entry in category.get("alwaysEnabled", [])}
    return sorted({label for category in categories for label in category["labels"]} - always)


def total(rows):
    return round(sum(row["megabytes"] for row in rows), 1)


def weight(udid, before):
    weights = tool.weigh(udid, before)
    return dict(megabytesInTheDevice=total(weights["inTheDevice"]), processesInTheDevice=len(weights["inTheDevice"]),
                megabytesOnTheMac=total(weights["onTheMac"]),
                inTheDevice=[f"{row['name']} {row['megabytes']}" for row in weights["inTheDevice"]],
                onTheMac=[f"{row['name']} {row['megabytes']}" for row in weights["onTheMac"]])


class Watch(threading.Thread):
    """Weighs the device every few seconds while something runs in it, and keeps the heaviest moment."""

    def __init__(self, udid, before, limit):
        super().__init__(daemon=True)
        self.udid, self.before, self.limit, self.done = udid, before, limit, threading.Event()
        self.heaviest, self.samples, self.too_heavy = None, [], False

    def run(self):
        while not self.done.wait(4):
            try:
                now = weight(self.udid, self.before)
            except Exception:
                continue                             # a process that left while it was being asked
            self.samples.append((round(time.time()), now["megabytesInTheDevice"], now["processesInTheDevice"]))
            if not self.heaviest or now["megabytesInTheDevice"] > self.heaviest["megabytesInTheDevice"]:
                self.heaviest = now
            if now["megabytesInTheDevice"] > self.limit:
                self.too_heavy = True

    def stop(self):
        self.done.set()
        self.join(60)


class Pusher(threading.Thread):
    """Sends a push to the app under test each time it asks for one, by writing push-now.txt into its app group (TODO
    T44, experiments/extprobe): a UI test cannot run simctl. The payload names the app ("Simulator Target Bundle")."""

    def __init__(self, udid, payload):
        super().__init__(daemon=True)
        self.udid, self.payload, self.done, self.pushes = udid, payload, threading.Event(), []
        self.bundle = json.loads(pathlib.Path(payload).read_text())["Simulator Target Bundle"]

    def run(self):
        while not self.done.wait(2):
            try:
                said = simctl("get_app_container", self.udid, self.bundle, "groups", limit=30).stdout
            except subprocess.TimeoutExpired:
                continue
            for line in said.splitlines():
                asked = pathlib.Path(line.split("\t")[-1].strip()) / "push-now.txt"
                if asked.exists():
                    asked.unlink()
                    sent = simctl("push", self.udid, self.bundle, str(self.payload), limit=60)
                    self.pushes.append({"at": time.strftime("%H:%M:%S"), "exit": sent.returncode, "said": (sent.stdout + sent.stderr).strip()[-300:]})
                    say("pushed:", self.pushes[-1])

    def stop(self):
        self.done.set()
        self.join(60)


def boot_real(udid, off, out):
    """A real Simulator with those jobs off. The lab's home-screen job must not be found beside SpringBoard."""
    leave_empty(udid)
    switches(udid).parent.mkdir(parents=True, exist_ok=True)
    switches(udid).write_bytes(plistlib.dumps({label: True for label in off}))
    (out / "switched-off.json").write_text(json.dumps(off, indent=1) + "\n")


def boot_empty(udid, extra, out, boot=True, keyboard=False, environment=None, notifications=None, lazy=None, idle_exit=None, alerts=None,
               watch=True, copies=()):
    """The device as empty_device.py and the stand-in's shared route boot theirs, with `extra` jobs left on.
    Without `boot` everything is written and the device is left shut down for somebody else to boot. With `keyboard`
    the home-screen job owns the keyboard arbiter's Mach service, starts the arbiter and tells backboardd where keys go,
    and InputUI's and assistantd's jobs are on (empty_device.KEYBOARD_JOBS). With `notifications` it owns
    SpringBoard's services for notifications and starts the two servers behind them, usernotificationsd is on, and
    the permission question gets that answer: `allow`, `deny`, or `ask` for none (empty_device.NOTIFICATION_SERVICES).
    `environment` goes into the home-screen job's as well (HOMESCREEN_BLUETOOTH and its library for
    bluetooth_device.py). With `lazy`, `services` or `events`, every job that starts only when it is asked for
    is left on as well, and launchd starts it when something asks (empty_device.on_demand); with `copies` the
    daemons that an app's frameworks ask for are copied into the device to start only when asked for too, and with
    `all-copies` every daemon that starts by itself or on events (empty_device.lazy_copies). With `lazy` and not `watch`
    the launcher of an Apple Watch's companion daemons stays off, as in a light device without simctl.lightWatch
    (empty_device.WATCH_LAUNCHER). `copies` names daemons to copy so without the rest of `lazy`: the photo library's
    com.apple.assetsd for an app that saves to it, where every job left on to be asked for would weigh 0.7 GB more in
    a test run (camera-tests-28). With `idle_exit` the
    home-screen process ends a daemon that allows it once it has been clean that many seconds. With `alerts` it
    takes SpringBoard's service for the system's alerts and answers the permission questions so (homescreen.m)."""
    out = pathlib.Path(out).absolute()          # the device's launchd takes a job's relative output path from / (not_up)
    program = shared_device.home_screen(tool)
    requests = BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "attrapp.sock"
    said, errors = out / "home.ndjson", out / "home-stderr.txt"
    for path in (said, errors):
        path.write_text("")
    home_job(udid).parent.mkdir(parents=True, exist_ok=True)
    home_job(udid).write_bytes(plistlib.dumps({
        "Label": tool.HOME_IDENTIFIER, "Program": str(program), "RootedSimulatorPath": True, "ProgramArguments": ["homescreen"],
        "MachServices": {name: True for name in (*tool.SHELL_SERVICES, *((tool.KEYBOARD_SERVICE,) if keyboard else ()),
                                                 *(tool.NOTIFICATION_SERVICES if notifications else ()), *((tool.ALERT_SERVICE,) if alerts else ()))},
        "RunAtLoad": True, "POSIXSpawnType": "App",
        "EnvironmentVariables": {"HOMESCREEN_CONTROL": str(requests), "HOMESCREEN_HEAVY": "2048", "HOMESCREEN_ONE_APP": "1",
                                 **({"HOMESCREEN_KEYBOARD": "1"} if keyboard else {}),
                                 **({"HOMESCREEN_NOTIFICATIONS": "1", "HOMESCREEN_NOTIFICATION_ANSWER": notifications} if notifications else {}),
                                 **({"HOMESCREEN_IDLE_EXIT": str(idle_exit)} if idle_exit else {}),
                                 **({"HOMESCREEN_ALERTS": alerts} if alerts else {}),
                                 **(environment or {})},
        "StandardOutPath": str(said), "StandardErrorPath": str(errors)}, fmt=plistlib.FMT_XML))
    keep = {*tool.APP_JOBS, *tool.STATUS_JOBS, *tool.LOG_JOBS, tool.HOME_IDENTIFIER, *extra, *(tool.KEYBOARD_JOBS if keyboard else ()),
            *(tool.NOTIFICATION_JOBS if notifications else ())}
    switches(udid).parent.mkdir(parents=True, exist_ok=True)
    if "com.apple.CoreSimulator.bridge" not in tool.jobs(udid):
        # CoreSimulator writes its own jobs into a device when it first boots: once with everything off.
        switches(udid).write_bytes(plistlib.dumps({label: True for label in tool.jobs(udid)}))
        simctl("boot", udid, limit=600)
        until = time.time() + 120
        while time.time() < until and "com.apple.CoreSimulator.bridge" not in tool.jobs(udid):
            time.sleep(1)
        simctl("shutdown", udid)
    for copy in home_job(udid).parent.glob(f"{tool.LAZY_LABEL}*.plist"):
        copy.unlink()                                # an earlier boot's
    if lazy:
        keep |= set(tool.on_demand(udid, events=lazy == "events", asked=lazy not in ("copies", "all-copies")))
        if not watch:
            keep -= set(tool.WATCH_LAUNCHER)
    if lazy in ("copies", "all-copies") or copies:
        only = None if lazy == "all-copies" else (*(tool.FRAMEWORK_DAEMONS if lazy == "copies" else ()), *copies)
        for label, job in tool.lazy_copies(besides=keep, only=only).items():
            (home_job(udid).parent / f"{label}.plist").write_bytes(plistlib.dumps(job, fmt=plistlib.FMT_XML))
            keep.add(label)
    known = tool.jobs(udid)
    assert not keep - set(known), f"the runtime has no such jobs: {sorted(keep - set(known))}"
    switches(udid).write_bytes(plistlib.dumps({label: label not in keep for label in known}))
    (out / "left-on.json").write_text(json.dumps(sorted(keep), indent=1) + "\n")
    if not boot:
        return
    run = simctl("boot", udid, limit=600)
    assert run.returncode == 0, f"simctl boot exited {run.returncode}: {run.stderr.strip()[:300]}"
    host, until = dict(socket=str(requests)), time.time() + 300
    while time.time() < until and not (tool.said(said, "root window") and shared_device.answers(host)):
        time.sleep(0.5)
    assert shared_device.answers(host), "the home-screen process did not come up: " + not_up(udid, said)


def not_up(udid, said):
    """What a home-screen process that did not come up wrote, or, where it wrote nothing, what the device's launchd wrote
    of its job in this boot: it does not start a job whose output files it cannot open, and takes a relative path from
    /, which cannot be written ("Read-only file system", flight-har-1 and -2)."""
    steps = ", ".join(step for step, _ in tool.said(said))
    if steps:
        return steps[-300:]
    try:
        lines = (BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log").read_text(errors="replace").splitlines()
    except OSError:
        lines = []
    errors = [line.split("<Error>: ", 1)[1] for line in lines if f"/{tool.HOME_IDENTIFIER}" in line and "<Error>: " in line]
    return "it wrote nothing; the device's launchd: " + ("; ".join(errors) or "nothing of its job")[:300]


def unload(udid, labels, out):
    """Jobs taken out of the booted device for this boot; which went and which launchd would not let go."""
    gone, stayed = [], []
    for label in labels:
        run = simctl("spawn", udid, "launchctl", "bootout", f"system/{label}", limit=120)
        (gone if run.returncode == 0 else stayed).append(label)
    (out / "unloaded.json").write_text(json.dumps(dict(unloaded=gone, notUnloaded=stayed), indent=1) + "\n")
    return gone


def targets(xctestrun):
    """The build's first unit test bundle and first UI test bundle, by the names the .xctestrun gives them: {run: bundle}."""
    plan = plistlib.loads(pathlib.Path(xctestrun).read_bytes())
    # Format 1 keeps one test target a key, format 2 a list of them under each test configuration
    listed = ([target for configuration in plan.get("TestConfigurations", []) for target in configuration.get("TestTargets", [])]
              or [target for target in plan.values() if isinstance(target, dict) and "BlueprintName" in target])
    found = {}
    for target in sorted(listed, key=lambda target: target.get("RunOrder", 0)):
        found.setdefault("ui" if target.get("IsUITestBundle") else "unit", target["BlueprintName"])
    return {name: found[name] for name in RUNS if name in found}


def xcodebuild(out, name, xctestrun, udid, limit, watch, test=None, allowance=120):
    """One `xcodebuild test-without-building` for one of the fixture's test bundles, or one test of it; what became of it.
    `allowance` is the seconds XCTest gives a test before it fails it."""
    bundle = targets(xctestrun)[name]
    command = ["/usr/bin/xcodebuild", "test-without-building", "-xctestrun", str(xctestrun), "-destination", f"platform=iOS Simulator,id={udid}",
               "-destination-timeout", "60", "-parallel-testing-enabled", "NO", "-resultBundlePath", str(out / f"{name}.xcresult"),
               "-test-timeouts-enabled", "YES", "-default-test-execution-time-allowance", str(allowance),
               "-maximum-test-execution-time-allowance", str(allowance),
               f"-only-testing:{bundle}" + (f"/{bundle}/{test}" if test and name == "ui" else "")]
    began = time.monotonic()
    with open(out / f"xcodebuild-{name}.txt", "w") as output:
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        ending = None
        while process.poll() is None:
            if time.monotonic() - began > limit:
                ending = f"ended by this tool after {limit} s"
            elif watch.too_heavy:
                ending = "ended by this tool: the device grew past its limit"
            if ending:
                for sign in (signal.SIGTERM, signal.SIGKILL):
                    try:
                        os.killpg(process.pid, sign)
                        process.wait(20)
                        break
                    except (OSError, subprocess.TimeoutExpired):
                        continue
                break
            time.sleep(1)
    text = (out / f"xcodebuild-{name}.txt").read_text(errors="replace")
    cases = [dict(test=f"{suite} {case}", result=result, seconds=float(seconds))
             for suite, case, result, seconds in re.findall(r"Test Case '-\[(\S+) (\w+)\]' (passed|failed) \(([\d.]+) seconds\)", text)]
    # Swift Testing's own lines, for a project whose unit tests are written with it
    cases += [dict(test=f"{bundle} {case}", result=result, seconds=float(seconds))
              for case, result, seconds in re.findall(r"Test (\w+)\(\) (passed|failed) after ([\d.]+) seconds", text)]
    verdict = "succeeded" if "** TEST EXECUTE SUCCEEDED **" in text else "failed" if "** TEST EXECUTE FAILED **" in text else "no verdict"
    wrong = [line.strip()[:300] for line in text.splitlines() if re.search(r"error:|Testing failed|failed to|Unable to|timed out|Timed out|not booted", line)]
    return dict(run=name, verdict=verdict, exit=process.returncode, ending=ending, seconds=round(time.monotonic() - began, 1), cases=cases,
                said=list(dict.fromkeys(wrong))[:14])


def core_simulator(udid, since):
    """What CoreSimulator's own log has of the device from `since`: who asked it for what, counted."""
    stamp, counts = time.strftime("%b %e %H:%M:%S", time.localtime(since)), {}
    for line in LOG.read_text(errors="replace").splitlines():
        found = re.search(rf"^(\w{{3}} [ \d]\d \d\d:\d\d:\d\d) .*Received request for device {udid} from peer (.+)\[\d+\]: (\w+)", line)
        # The same month and day sort as text; a run does not cross midnight.
        if found and found.group(1) >= stamp:
            key = f"{found.group(2)} {found.group(3)}"
            counts[key] = counts.get(key, 0) + 1
    return counts


def run(label, fixture, mode, extra, only, limit, boots, test=None, keyboard=False, notifications=None, lazy=None, idle_exit=None, alerts=None,
        extensions=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    products = ROOT / "build" / fixture / "DerivedData/Build/Products"
    xctestrun = next(iter(sorted(products.glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has no fixture built for testing; run `build` first"
    udid, state = device(NAMES[mode])
    assert state == "Shutdown", f"{NAMES[mode]} is {state}; shut it down first"
    result = dict(label=label, mode=mode, jobsNamed=extra, device=dict(name=NAMES[mode], udid=udid, model=MODEL, runtime=RUNTIME), fixture=fixture,
                  bootedBy=boots, onlyTest=test, keyboard=keyboard, notifications=notifications, lazy=lazy, idleExit=idle_exit, alerts=alerts,
                  extensions=extensions, tests=[], weights={})
    extra = [job for name in extra for job in (TEST_JOBS if name == "tests" else (name,))]
    before, began, watch = set(tool.processes()), time.time(), None
    try:
        if mode == "empty":
            boot_empty(udid, extra, out, boot=boots != "xcodebuild", keyboard=keyboard, notifications=notifications, lazy=lazy, idle_exit=idle_exit,
                       alerts=alerts)
        else:
            boot_real(udid, [] if mode == "whole" else [label for label in simslim_off() if label not in extra], out)
            if boots != "xcodebuild":
                started = simctl("boot", udid, limit=600)
                assert started.returncode == 0, f"simctl boot exited {started.returncode}: {started.stderr.strip()[:300]}"
                status = simctl("bootstatus", udid, limit=900)
                (out / "bootstatus.txt").write_text(status.stdout + status.stderr)
                assert status.returncode == 0, f"the device did not finish booting: {status.stderr.strip()[-300:]}"
        if boots != "xcodebuild":
            result["secondsToBoot"] = round(time.time() - began, 1)
            say(f"booted {mode} in {result['secondsToBoot']} s")
            time.sleep(10)                           # the first seconds after a boot are not what a device weighs
            result["weights"]["afterBoot"] = weight(udid, before)
            say(f"after boot: {result['weights']['afterBoot']['processesInTheDevice']} processes, {result['weights']['afterBoot']['megabytesInTheDevice']} MB in the device, "
                f"{result['weights']['afterBoot']['megabytesOnTheMac']} MB beside it")
            assert result["weights"]["afterBoot"]["megabytesInTheDevice"] < HEAVIEST[mode], "the device is heavier than its mode allows; shutting it down"
        if mode == "floor":
            floor = json.loads((ROOT / "evidence/sim-floor-disable-1/disabled-labels.json").read_text())["disabled"]
            gone = unload(udid, [label for label in floor if label not in extra], out)
            time.sleep(20)
            result["weights"]["afterUnloading"] = weight(udid, before)
            say(f"unloaded {len(gone)} jobs: {result['weights']['afterUnloading']['processesInTheDevice']} processes, "
                f"{result['weights']['afterUnloading']['megabytesInTheDevice']} MB in the device")
        if mode != "empty" and boots != "xcodebuild":
            slim = subprocess.run(["simslim", "status", udid], capture_output=True, text=True, timeout=300)
            (out / "simslim-status.txt").write_text(slim.stdout + slim.stderr)
        pusher = Pusher(udid, extensions) if extensions else None
        if pusher:
            pusher.start()
        for name in [name for name in RUNS if only in (None, name)]:
            watch = Watch(udid, before, HEAVIEST[mode])
            watch.start()
            outcome = xcodebuild(out, name, xctestrun, udid, limit, watch, test)
            watch.stop()
            outcome["heaviestDuring"], outcome["samples"] = watch.heaviest, watch.samples
            result["tests"].append(outcome)
            say(f"{name}: {outcome['verdict']} in {outcome['seconds']} s, exit {outcome['exit']}" + (f", {outcome['ending']}" if outcome["ending"] else "") +
                f"; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; heaviest "
                f"{watch.heaviest and watch.heaviest['megabytesInTheDevice']} MB in the device")
            for line in outcome["said"][:6]:
                say("   ", line)
        if pusher:
            pusher.stop()
            result["pushes"] = pusher.pushes
        current = device(NAMES[mode])[1]
        result["stateAfterTheTests"] = current
        if extensions and current == "Booted":
            # Which extensions the device knows, the app's among them, as PlugInKit lists them.
            listed = simctl("spawn", udid, "pluginkit", "-m", "-A", "-v", limit=120)
            (out / "pluginkit.txt").write_text(listed.stdout + listed.stderr)
            result["extensionsKnown"] = [line.strip() for line in listed.stdout.splitlines() if "extprobe" in line]
        if current == "Booted":
            result["weights"]["afterTests"] = weight(udid, before)
            say(f"after the tests: {result['weights']['afterTests']['processesInTheDevice']} processes, {result['weights']['afterTests']['megabytesInTheDevice']} MB in the device")
            try:
                simctl("io", udid, "screenshot", str(out / "screen-after.png"), limit=60)
                # What the processes that an install, a launch and a test go through said, while the device still has it.
                # In a slim device it is what a run that works looks like, for comparing.
                # With extensions, the whole log: what starts an extension is not known beforehand.
                chosen = [] if extensions else ["--predicate", " OR ".join(
                    f'process == "{name}"' for name in ("runningboardd", "homescreen", "SpringBoard", "testmanagerd", "CoreSimulatorBridge", "installd", "installcoordinationd",
                                                        "dtappserviced", "lsd", "XCTProbe", "XCTProbeUITests-Runner", "SpringBoard", "backboardd",
                                                        "AccessibilityUIServer"))]
                said = simctl("spawn", udid, "log", "show", "--last", "6m", "--style", "compact", *chosen, limit=300)
                (out / "device-log.txt").write_text(said.stdout[-12_000_000:])
            except subprocess.TimeoutExpired:
                pass
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if watch:
            watch.stop()
        try:
            simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = device(NAMES[mode])[1]
        result["coreSimulator"] = core_simulator(udid, began)
        launchd = BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
        if launchd.exists():
            shutil.copyfile(launchd, out / "launchd.log")
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{NAMES[mode]} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def created(label, fixture, level, model, boots="xcodebuild", limit=420):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has no fixture built for testing; run `build` first"
    attrapp = [sys.executable, str(ROOT / "bin/attrapp")]
    subprocess.run([*attrapp, "simctl", "install", "--directory", str(out / "bin")], check=True, capture_output=True, timeout=120)
    environment = dict(os.environ, PATH=f"{out / 'bin'}:{os.environ['PATH']}", ATTRAPP_LIGHT=level)
    environment.pop("ATTRAPP_SIMCTL", None)
    name = f"SIMULACRUM {label}"
    made = subprocess.run(["xcrun", "simctl", "create", name, model, RUNTIME], env=environment, capture_output=True, text=True, timeout=300)
    udid = made.stdout.strip()
    result = dict(label=label, level=level, device=dict(name=name, udid=udid, model=model, runtime=RUNTIME), fixture=fixture, bootedBy=boots,
                  create=dict(exit=made.returncode, said=made.stderr.strip()), tests=[], checks={})
    say(f"create exited {made.returncode}: {udid}; {made.stderr.strip()[:160]}")
    before, began, watch = set(tool.processes()), time.time(), None
    try:
        assert made.returncode == 0 and re.fullmatch(r"[0-9A-F-]{36}", udid), made.stderr
        record = light_device.state(udid)
        result["checks"]["madeLight"] = record and dict(level=record["level"], jobsOff=record["jobsOff"], listWritten=light_device.switches(udid).exists())
        assert record and light_device.switches(udid).exists(), "the device was made and nothing was written for it"
        told = f"({record['level']})" in made.stderr and "attrapp light" in made.stderr
        assert told == settings.value("simctl.lightNote"), f"whoever made the device was {'' if told else 'not '}told what it is, and simctl.lightNote says otherwise"
        empty = record["level"] == "empty"
        # In an empty device without the keyboard (simctl.lightKeyboard off) the fixture's test that types is left out;
        # another project's UI tests run whole
        typing = not empty or record.get("keyboard")
        if boots == "simctl":
            booted = simctl("boot", udid, limit=600)
            assert booted.returncode == 0, booted.stderr
            simctl("bootstatus", udid, "-b", limit=600)
            say(f"booted by simctl in {time.time() - began:.1f} s")
        bundles = targets(xctestrun)
        for run, test in [(run, test) for run, test in (("unit", None), ("ui", "testTappingCounts" if not typing and bundles.get("ui") == RUNS["ui"] else None))
                          if run in bundles]:
            watch = Watch(udid, before, HEAVIEST["empty" if empty else "slim"])
            watch.start()
            outcome = xcodebuild(out, run, xctestrun, udid, limit, watch, test)
            watch.stop()
            outcome["heaviestDuring"], outcome["samples"] = watch.heaviest, watch.samples
            result["tests"].append(outcome)
            say(f"{run}: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; heaviest "
                f"{watch.heaviest and watch.heaviest['megabytesInTheDevice']} MB and {watch.heaviest and watch.heaviest['processesInTheDevice']} processes in the device")
        result["checks"]["testsPassed"] = all(test["verdict"] == "succeeded" for test in result["tests"])
        if boots == "simctl":
            # Every process's lines, while the device still has them: what went wrong is not known beforehand.
            minutes = int((time.time() - began) / 60) + 2
            said = simctl("spawn", udid, "log", "show", "--last", f"{minutes}m", "--style", "compact", limit=900)
            (out / "device-log.txt").write_text(said.stdout[-60_000_000:])
            say(f"the device's log of the last {minutes} minutes: {len(said.stdout.splitlines())} lines")
        else:
            result["checks"]["shutDownByXcodebuild"] = light_device.simulator(udid).get("state") == 1
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if watch:
            watch.stop()
        if re.fullmatch(r"[0-9A-F-]{36}", udid):
            simctl("shutdown", udid, limit=300)
            result["coreSimulator"] = core_simulator(udid, began)
            whole = subprocess.run([*attrapp, "light", udid, "off"], capture_output=True, text=True, timeout=120)
            result["checks"]["wholeAgain"] = (whole.returncode == 0 and light_device.state(udid) is None and not light_device.switches(udid).exists()
                                              and not light_device.home_job(udid, tool).exists())
        checked = ("madeLight", "testsPassed", "wholeAgain") + (("shutDownByXcodebuild",) if boots == "xcodebuild" else ())
        result["passed"] = bool(result["checks"]) and all(result["checks"].get(key) for key in checked)
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{'passed' if result['passed'] else 'FAILED'}: {result['checks']}; evidence/{label}/result.json")
    return result


def build(label, source=None, scheme=None):
    folder = ROOT / "build" / label
    if source:                                       # copytree refuses a folder that exists: a label is used once
        shutil.copytree(source, folder, ignore=shutil.ignore_patterns(".git", "build", "DerivedData", "*.xcodeproj"))
    else:
        folder.mkdir(parents=True)
        for name in ("project.yml", "App", "Tests", "UITests"):
            item = ROOT / "experiments/xctest" / name
            shutil.copytree(item, folder / name) if item.is_dir() else shutil.copyfile(item, folder / name)
    project = re.search(r"(?m)^name:\s*(\S+)", (folder / "project.yml").read_text()).group(1)
    subprocess.run(["xcodegen", "generate", "--spec", "project.yml"], cwd=folder, check=True, timeout=300)
    with open(folder / "build.txt", "w") as output:
        made = subprocess.run(["/usr/bin/xcodebuild", "build-for-testing", "-project", f"{project}.xcodeproj", "-scheme", scheme or project,
                               "-destination", "generic/platform=iOS Simulator", "-derivedDataPath", "DerivedData",
                               "ARCHS=arm64", "ONLY_ACTIVE_ARCH=NO", "COMPILER_INDEX_STORE_ENABLE=NO"],
                              cwd=folder, stdout=output, stderr=subprocess.STDOUT, timeout=3600)
    say(f"xcodebuild build-for-testing exited {made.returncode}; build/{label}/build.txt")
    return made.returncode


def main():
    arguments = [argument for argument in sys.argv[1:] if not argument.startswith("--")]
    options = dict(argument[2:].split("=", 1) for argument in sys.argv[1:] if argument.startswith("--") and "=" in argument)
    if arguments[:1] == ["build"] and len(arguments) in (2, 3):
        raise SystemExit(build(arguments[1], arguments[2] if len(arguments) == 3 else None, options.get("scheme")))
    if arguments[:1] == ["created"] and len(arguments) in (4, 5) and arguments[3] in light_device.LEVELS:
        assert options.get("boots", "xcodebuild") in ("xcodebuild", "simctl"), __doc__
        raise SystemExit(0 if created(arguments[1], arguments[2], arguments[3], arguments[4] if len(arguments) == 5 else MODEL,
                                      options.get("boots", "xcodebuild"), int(options.get("limit", 420)))["passed"] else 1)
    if arguments[:1] == ["shutdown"] and len(arguments) == 1:
        for name in sorted(set(NAMES.values())):
            udid, state = device(name, make=False)
            if udid and state != "Shutdown":
                simctl("shutdown", udid)
            if udid:
                leave_empty(udid)
                say(name, device(name, make=False)[1])
        return
    if arguments[:1] == ["run"] and len(arguments) >= 4 and arguments[3] in NAMES:
        only, boots = options.get("only"), options.get("boots")
        assert only in (None, *RUNS) and boots in (None, "xcodebuild") and (boots is None or arguments[3] != "floor"), __doc__
        notifications = next((a.partition("=")[2] or "allow" for a in sys.argv[1:] if a.partition("=")[0] == "--notifications"), None)
        lazy = next((a.partition("=")[2] or "services" for a in sys.argv[1:] if a.partition("=")[0] == "--lazy"), None)
        alerts = next((a.partition("=")[2] or "allow" for a in sys.argv[1:] if a.partition("=")[0] == "--alerts"), None)
        result = run(arguments[1], arguments[2], arguments[3], arguments[4:], only, int(options.get("limit", 420)), boots, options.get("test"),
                     "--keyboard" in sys.argv[1:], notifications, lazy, int(options["idle-exit"]) if "idle-exit" in options else None, alerts,
                     options.get("extensions"))
        raise SystemExit(0 if result["tests"] and all(test["verdict"] == "succeeded" for test in result["tests"]) else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
