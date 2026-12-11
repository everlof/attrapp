#!/usr/bin/env python3
"""A booted device that runs almost nothing: the Mac's Simulator plumbing without iOS around it.

    empty_device.py create                  make the lab's own device, "SIMULACRUM EMPTY", an iPhone 18 Pro
    empty_device.py boot LABEL [JOB …]      switch every launch job off but the named ones, boot, and write
                                            to evidence/LABEL what runs and what it weighs
    empty_device.py full LABEL              every job on, boot until the device says it has booted, weigh,
                                            shut down: a whole Simulator for a minute or two, for
                                            comparison. Whether a new device needs this once for its data
                                            migration is not settled (TODO T31)
    empty_device.py share LABEL COUNTS PROGRAM [ARG …]
                                            only the compositor on; start PROGRAM in the device until COUNTS
                                            (say 1,3,5) copies run, weigh at each step, stop them, shut down.
                                            {n} and {out} in an argument become the copy's number and the
                                            evidence folder; a copy counts as up when it prints "staying"
    empty_device.py home LABEL [--as-springboard] [--alert] [--tap=X,Y] [ENTITLEMENT …]
                                            build the test program as a home-screen process, start it in
                                            the device, and keep the device's own screenshot from before
                                            and after. Its identity is a bundle identifier of the lab's and
                                            the entitlements named (default: the two it needs);
                                            --as-springboard gives it SpringBoard's identifier and all of
                                            SpringBoard's entitlements; --alert has it present an alert
                                            over its screen; --tap sends a tap once the screen is up, X
                                            and Y from 0 to 1 (0.882,0.717 is the test screen's switch),
                                            and says where the screen changed. A device that is shut down is
                                            booted with the compositor and the preferences daemon only and
                                            shut down again; a booted one is used as it is.
                                            HOME_JOBS=JOB,JOB leaves more jobs on at that boot;
                                            HOME_KEEP=SECONDS leaves device and program up that long
    empty_device.py app LABEL APP [--tap=X,Y] [--env=NAME=VALUE …] [--status-bar="ARGS"] [--against=PNG] [--no-status-bar-overrides] [ENTITLEMENT …]
                                            the lab's own home-screen process (device/homescreen.m) as a launch
                                            job of the device, RunningBoard's daemon beside it, and APP, a
                                            Simulator-built .app, started in the device: its scene is put on
                                            the screen by FrontBoard in the home-screen process, under the
                                            status bar that process draws. Keeps the device's screenshot
                                            before and after, what both processes said, and the weights.
                                            --env gives the app an environment variable. --status-bar sets
                                            status-bar values the built-in way before the last screenshot
                                            (`simctl status_bar DEVICE override ARGS`, say "--time 9:41");
                                            the three jobs that command needs in the device are on unless
                                            --no-status-bar-overrides is given: the bar is then the same
                                            real one, its clock runs, and it keeps its default values
                                            because nothing in the device takes the command.
                                            --against says where the last screenshot differs from PNG, a
                                            whole Simulator's. Memory with ThreadingMobile's demo
                                            (docs/knowledge/measurements.md has every option): 0.35 GB by
                                            default, 0.25 GB with --no-status-bar-overrides, 10 MB more
                                            once values have been set, 20 MB for the three logging jobs.
                                            The app has a home of its own, evidence/LABEL/home, as an
                                            installed app has its data container. The device has to be
                                            shut down; HOME_JOBS and HOME_KEEP as for home (a file
                                            evidence/LABEL/release ends the keeping early), and with
                                            com.apple.logd, diagnosticd and logd_helper among HOME_JOBS the
                                            device's log of the run is kept too
    empty_device.py installations LABEL APP [--env=NAME=VALUE …] [APP [--env=NAME=VALUE …] …] [--tap=X,Y] [--no-status-bar-overrides]
                                            several apps in the one device at once, the same app twice or
                                            more among them (TODO T32). Each APP is an installation: a clone
                                            of the bundle in a folder of its own under build/, and a home of
                                            its own, evidence/LABEL/installation-N/home. --env after an APP
                                            is for that installation, before the first APP for all. Weighs
                                            after each start; puts each in front in turn, twice, by asking
                                            the home-screen process on its socket, and keeps the screenshot;
                                            asks for each scene's own picture, which needs no screen; and
                                            says what each wrote into its home and where its preferences
                                            went. --tap goes into the first installation between the two
                                            rounds, and the others have to look as before. Five copies of
                                            ThreadingMobile's demo: 0.51 GB in all, about 40 MB for each
                                            after the first. HOME_JOBS and HOME_KEEP as for app
    empty_device.py stream LABEL APP [--env=NAME=VALUE …] [APP …] [--rates=60,15] [--seconds=15] [--no-status-bar-overrides]
                                            an app that is not in front, watched from the Mac (TODO T32). The
                                            lab's ticker (audit/ticker.m, which shows the number of each of
                                            its frames) and each APP are installations in the one device, and
                                            the last APP stays in front. The home-screen process then draws
                                            the ticker, status bar and all, into one surface as often as each
                                            of RATES says, and the tool opens that surface on the Mac by its
                                            number and reads which frames arrive, SECONDS for each rate:
                                            frames a second, readings that were not a whole frame, processor
                                            time and memory. Then each APP's whole picture is taken without
                                            the screen and compared with its screenshot, and FrontBoard's own
                                            picture of a scene is asked for as fast as it comes. 60 pictures a
                                            second took 4 ms each and about a quarter of one core; an app that
                                            is watched keeps a surface of 13 MB on the Mac
    empty_device.py preferences LABEL       ask the device's preferences daemon where a program's own
                                            preferences are kept (audit/prefsask.m, with a home of its own
                                            and with the device's, the daemon and nothing else on): under
                                            its own home, and a key it has not set is read from the device's
                                            own file for the same bundle identifier
    empty_device.py referee LABEL APP [--tap=X,Y] [--env=NAME=VALUE …] [--against=PNG] [--hold=SECONDS]
                                            the same device as a whole Simulator, every job of the runtime on:
                                            install APP, launch it with simctl, keep the screenshot (and one
                                            after a tap), weigh, shut down. With --against it says in which
                                            bands of rows that screenshot differs from PNG, which is how a
                                            screenshot of `app` is checked against the real thing. --hold keeps
                                            it up that long before the shutdown, or until there is a file
                                            evidence/LABEL/release, for questions to the whole Simulator
    empty_device.py tap LABEL X Y           send a tap to the booted device's screen, X and Y from 0 to 1,
                                            and keep its screenshot from before and after
    empty_device.py weigh LABEL             the same list for the device as it is now
    empty_device.py spawn PROGRAM [ARG …]   run a Simulator-built program inside the device
    empty_device.py shutdown                shut the device down; the job switches stay

A process outside a booted device finds no service at all (docs/knowledge/techniques.md), the graphics
card included. A booted device gives its processes those names, and which of the runtime's jobs run in
it is a list in one file. This starts from the empty list. It boots a Simulator device, the
lab's own, which nothing else uses. On the
lab's first Mac a cleanup job deletes it an hour after its last use (techniques.md, "Traps"); `create`
makes it again, and `app` and `installations` give a device that has never booted its first boot themselves.
"""
import contextlib
import ctypes
import json
import os
import pathlib
import plistlib
import re
import signal
import socket
import subprocess
import sys
import time
import types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import runtimes

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAME = "SIMULACRUM EMPTY"
SIMCTL = ["/usr/bin/xcrun", "simctl"]
RUNTIME = "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
# Helpers that CoreSimulator starts on the Mac for a booted device; they are not under the device's launchd_sim.
MAC_SIDE = ("SimRenderServer", "SimMetalHost", "SimAudioProcessorService", "SimStreamProcessorService", "SimLaunchHost", "MTLSimDriverHost", "launchd_sim")
libproc = ctypes.CDLL("/usr/lib/libproc.dylib")


def footprint(pid):
    """phys_footprint in MB, as Activity Monitor counts it; None when the process is gone."""
    buffer = ctypes.create_string_buffer(512)
    if libproc.proc_pid_rusage(pid, 2, buffer) != 0:
        return None
    return round(int.from_bytes(buffer.raw[72:80], "little") / 1e6, 1)


def started(pid):
    """When a process started, in seconds since 1970 to the microsecond (proc_bsdinfo's pbi_start_tvsec and
    pbi_start_tvusec); None when it is gone."""
    buffer = ctypes.create_string_buffer(136)
    if libproc.proc_pidinfo(pid, 3, 0, buffer, 136) != 136:     # PROC_PIDTBSDINFO
        return None
    return int.from_bytes(buffer.raw[120:128], "little") + int.from_bytes(buffer.raw[128:136], "little") / 1e6


# CoreSimulator starts a device's render server and its three Metal hosts on the Mac just before the device's
# launchd_sim, all four within a quarter of a second of it (four devices on 9 December: 0.21 to 0.23 s), and says
# nowhere else whose they are: not in their arguments, their environment or their open files.
BOOT_HELPERS = ("SimRenderServer", "SimMetalHost")
DEVICE_PATH = re.compile(r"/(?:CoreSimulator/Devices|XCTestDevices)/([0-9A-F]{8}-(?:[0-9A-F]{4}-){3}[0-9A-F]{12})/")


def owners(everything, start=None):
    """Whose each of CoreSimulator's helpers on the Mac is: {pid: udid}, or None for a helper that is no running
    device's. A render server and its Metal hosts are the device whose launchd_sim started within a second after them.
    Another helper (sound, a stream, a launch host) starts when it is first wanted, so it is put down to a device only
    when a single one runs. `start` gives a process's start time; `started` unless given."""
    start = start or started
    devices = {}
    for pid, (_, name, arguments) in everything.items():
        found = DEVICE_PATH.search(arguments) if name.startswith("launchd_sim") else None
        booted = start(pid) if found else None
        if booted is not None:
            devices[found.group(1)] = booted
    whose = {}
    for pid, (_, name, _) in everything.items():
        if not name.startswith(MAC_SIDE) or name.startswith("launchd_sim"):
            continue
        if name.startswith(BOOT_HELPERS):
            at = start(pid)
            after = [(booted - at, udid) for udid, booted in devices.items() if at is not None and 0 <= booted - at <= 1.0]
            whose[pid] = min(after)[1] if after else None
        else:
            whose[pid] = next(iter(devices)) if len(devices) == 1 else None
    return whose


class Timebase(ctypes.Structure):
    _fields_ = [("numer", ctypes.c_uint32), ("denom", ctypes.c_uint32)]


def processor_seconds(pid):
    """The processor time a process has used since it started, user and system, in seconds; None when it is gone."""
    buffer = ctypes.create_string_buffer(512)
    if libproc.proc_pid_rusage(pid, 2, buffer) != 0:
        return None
    ticks = int.from_bytes(buffer.raw[16:24], "little") + int.from_bytes(buffer.raw[24:32], "little")
    base = Timebase()
    ctypes.CDLL(None).mach_timebase_info(ctypes.byref(base))      # the two times are in the Mac's own ticks, 125/3 ns on Apple silicon
    return ticks * base.numer / base.denom / 1e9


def device():
    """The lab's device: (udid, state), or (None, None) when it has not been made."""
    listing = json.loads(subprocess.check_output(SIMCTL + ["list", "devices", "-j"], timeout=180))
    found = [d for group in listing["devices"].values() for d in group if d["name"] == NAME]
    assert len(found) < 2, f"more than one device is called {NAME}"
    return (found[0]["udid"], found[0]["state"]) if found else (None, None)


# Launch jobs as parsed, by file and its last change: the runtime's thousand are read each time a device is made light,
# and a process that makes many, as the recorder does, need not parse them again (recorder.md).
_JOBS = {}


def launch_job(path):
    """A launch job's plist, parsed once for as long as its file stays as it is. What it returns is not to be changed."""
    found = path.stat()
    key = (str(path), found.st_mtime_ns, found.st_size)
    if key not in _JOBS:
        _JOBS[key] = plistlib.loads(path.read_bytes())
    return _JOBS[key]


def jobs(udid):
    """Every launch job the runtime and the device define: {label: program}.

    LaunchAngels are the processes that draw system interface for others: the keyboard (InputUI), accessibility,
    sheets of other apps. The device's launchd starts one when somebody looks its Mach service up, and UIKit
    in a home-screen process does look up the keyboard's.
    """
    root = pathlib.Path(runtimes.newest()[0])
    data = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / udid / "data"
    found = {}
    for folder in (root / "System/Library/LaunchDaemons", root / "System/Library/LaunchAgents", root / "System/Library/LaunchAngels", data / "Library/LaunchDaemons"):
        for path in sorted(folder.glob("*.plist")) if folder.exists() else []:
            try:
                job = launch_job(path)
            except Exception:
                continue
            if job.get("Label"):
                found[job["Label"]] = pathlib.Path(job.get("Program") or (job.get("ProgramArguments") or ["?"])[0]).name
    return found


# What makes launchd start a job by itself, at boot or on a timer, rather than when something asks for it.
SELF_STARTING = ("RunAtLoad", "KeepAlive", "StartInterval", "StartCalendarInterval", "WatchPaths", "QueueDirectories")
# Jobs that are never left on to be asked for, though nothing starts them by themselves: the scheduler of
# background work, which once up starts the many daemons whose activities it holds (3.1 GB, asks-empty-3);
# SpringBoard's wallpapers, which something asked for right after boot and which started some twenty poster
# extensions (1.8 GB, asks-empty-4); and the accessibility interface server, asked for right after boot in every
# such device and never idle (74 MB, lazy-fixture-1), which the tests that pass in the almost-empty device do
# without.
NOT_ON_DEMAND = ("com.apple.dasd", "com.apple.PosterBoard", "com.apple.AccessibilityUIServer")
# Jobs that launch events start as well, but that an app asks for itself: calendars (EventKit's calaccessd) and
# contacts. Left on to be asked for without `events`, which leaves the other event-started jobs off: with them
# on, daemons that notifications started at boot asked for one another until the device weighed 3.1 GB
# (asks-empty-5).
ASKED_FOR = ("com.apple.calaccessd", "com.apple.contactsd")


def on_demand(udid, events=True, asked=True):
    """The launch jobs that start only when they are asked for: {label: "service" or "event"}.

    A job of the device that is switched off has no Mach service at all, and whoever looks it up is told
    so at once. One that is left on with a service and nothing of SELF_STARTING is started by launchd
    when something sends to that service, and not before: off until it is wanted. With `events`, jobs that
    a launch event starts as well (a Darwin notification posted, an activity scheduled) are among them, as
    "event": something in the device has to post that event first; without it, those of ASKED_FOR unless `asked`
    is false, as where lazy_copies stand in for them (TODO T38).
    """
    root = pathlib.Path(runtimes.newest()[0])
    data = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / udid / "data"
    found = {}
    for folder in (root / "System/Library/LaunchDaemons", root / "System/Library/LaunchAgents", root / "System/Library/LaunchAngels", data / "Library/LaunchDaemons"):
        for path in sorted(folder.glob("*.plist")) if folder.exists() else []:
            try:
                job = launch_job(path)
            except Exception:
                continue
            if not job.get("Label") or not (job.get("MachServices") or job.get("Sockets")) or job["Label"] in NOT_ON_DEMAND:
                continue
            if any(job.get(key) not in (None, False, {}, []) for key in SELF_STARTING):
                continue
            if job.get("LaunchEvents"):
                if events or (asked and job["Label"] in ASKED_FOR):
                    found[job["Label"]] = "event"
            else:
                found[job["Label"]] = "service"
    return found


# Copies of the runtime's launch daemons that start only when they are asked for (TODO T38). A daemon that starts
# by itself or on launch events is off in the almost-empty device, and left on with its events it made daemons start
# one another to 3.1 GB (asks-empty-3). Its copy has the same program and Mach services and none of SELF_STARTING
# or LaunchEvents, under a label of the lab's, so that launchd starts it only when something sends to one of its
# services; the runtime's job stays off, launchd letting only one job have a service. Never copied: what is never
# on demand, and SpringBoard, whose services the device has are the home-screen process's. Copies of every such
# daemon were no answer either: daemons ask for one another as they start, and the device went to 4.8 GB with 133
# processes, widgets and Live Activities among them (asks-empty-14). So FRAMEWORK_DAEMONS are copied, the ones an
# app's own frameworks ask for, and a daemon they ask for in turn finds nothing there unless it is one of them.
LAZY_LABEL = "dev.scratch.simulacrum.lazy."
NEVER_COPIED = (*NOT_ON_DEMAND, "com.apple.SpringBoard")
# sharingd for the share sheet, which an app and the sheet's view service ask for at com.apple.sharing.sharesheet, and
# the file provider daemon, which the photo and document pickers ask for (views-empty-2). mediaremoted for an app's
# remote command centre and what it says is playing, which the media keys go to (homescreen.m, MediaKey): started by
# the app that asks, with an AppIntents service of its own, 87 MB together (mediakeys-7; TODO T74).
FRAMEWORK_DAEMONS = ("com.apple.assetsd", "com.apple.geod", "com.apple.storekitd", "com.apple.healthd", "com.apple.remindd", "com.apple.calaccessd",
                     "com.apple.contactsd", "com.apple.medialibraryd", "com.apple.devicecheckd", "com.apple.CoreAuthentication.daemon",
                     "com.apple.sharingd", "com.apple.FileProvider", "com.apple.mediaremoted")


def lazy_copies(besides=(), only=FRAMEWORK_DAEMONS):
    """{label: job} for each launch daemon of the runtime that has a Mach service and starts by itself or on events,
    as its copy that starts only when asked for: those `only` names, or with None all of them; none for the labels
    `besides`, which are on as they are."""
    root = pathlib.Path(runtimes.newest()[0])
    found = {}
    for path in sorted((root / "System/Library/LaunchDaemons").glob("*.plist")):
        try:
            job = launch_job(path)
        except Exception:
            continue
        label = job.get("Label")
        if not label or not job.get("MachServices") or label in NEVER_COPIED or label in besides or (only is not None and label not in only):
            continue
        if job.get("LaunchEvents") or any(job.get(key) not in (None, False, {}, []) for key in SELF_STARTING):
            copy = {key: value for key, value in job.items() if key not in (*SELF_STARTING, "LaunchEvents")}
            # Two of the runtime's daemons name the same services; the first keeps them.
            copy["MachServices"] = {name: value for name, value in job["MachServices"].items()
                                    if not any(name in other["MachServices"] for other in found.values())}
            if copy["MachServices"]:
                copy["Label"] = LAZY_LABEL + label
                found[copy["Label"]] = copy
    return found


def processes():
    """Every process on the Mac: {pid: (parent, name, arguments)}."""
    names = {}
    for line in subprocess.check_output(["ps", "-axwwo", "pid=,ppid=,comm="], text=True, timeout=180).splitlines():
        pid, parent, command = line.strip().split(None, 2)
        names[int(pid)] = (int(parent), pathlib.Path(command).name)
    found = {}
    for line in subprocess.check_output(["ps", "-axwwo", "pid=,args="], text=True, timeout=180).splitlines():
        pid, _, arguments = line.strip().partition(" ")
        if int(pid) in names:
            found[int(pid)] = (*names[int(pid)], arguments.strip())
    return found


def weigh(udid, before=None):
    """What runs for the device: under its launchd_sim, and the helpers on the Mac that are its own.

    The helpers do not say whose they are. A render server and its three Metal hosts are the device's whose
    launchd_sim started just after them (`owners`), so another device booted meanwhile, by another session or by
    xcodebuild, no longer counts here: until 9 December the helpers that were not there before the boot were taken,
    which twice added another device's four to the shared route's journey (TODO T57). A helper that starts when it is
    wanted, for sound or a stream, is taken when it is this device's or, with several devices up, when it is new
    since `before`.
    """
    everything = processes()
    whose = owners(everything)
    roots = [pid for pid, (_, name, arguments) in everything.items() if name.startswith("launchd_sim") and f"/Devices/{udid}/" in arguments]
    inside, queue = {}, list(roots)
    while queue:
        parent = queue.pop()
        for pid, (owner, name, _) in everything.items():
            if owner == parent and pid not in inside:
                inside[pid] = name
                queue.append(pid)
    outside = {pid: name for pid, (_, name, arguments) in everything.items()
               if pid in roots or (pid in whose and pid not in inside
                                   and (whose[pid] == udid or (whose[pid] is None and not name.startswith(BOOT_HELPERS)
                                                               and (before is None or pid not in before))))
               or (udid in arguments and pid not in inside and not name.startswith(("ps", "python", "Python", "simctl", "xcrun"))
                   and name not in ("bash", "zsh", "sh"))}     # a shell whose command line names the device is whoever is asking
    rows = lambda group: sorted(({"name": name, "megabytes": footprint(pid) or 0, "pid": pid} for pid, name in group.items()), key=lambda r: -r["megabytes"])
    return {"inTheDevice": rows(inside), "onTheMac": rows(outside)}


def report(out, weights, extra=None):
    total = lambda rows: round(sum(row["megabytes"] for row in rows), 1)
    summary = {"inTheDevice": {"processes": len(weights["inTheDevice"]), "megabytes": total(weights["inTheDevice"])},
               "onTheMac": {"processes": len(weights["onTheMac"]), "megabytes": total(weights["onTheMac"])}}
    (out / "weights.json").write_text(json.dumps({"summary": summary, **weights, **(extra or {})}, indent=1) + "\n")
    for side in ("inTheDevice", "onTheMac"):
        print(f"{side}: {summary[side]['processes']} processes, {summary[side]['megabytes']} MB: " +
              ", ".join(f"{row['name']} {row['megabytes']}" for row in weights[side])[:900])


def share(udid, out, before, counts, program, arguments):
    """Start copies of a program in the device step by step and weigh the device at each step."""
    name = pathlib.Path(program).name
    total = lambda rows: round(sum(row["megabytes"] for row in rows), 1)

    def step(copies):
        weights = weigh(udid, before)
        own = [row["megabytes"] for row in weights["inTheDevice"] if row["name"] == name]
        helpers = [row for row in weights["onTheMac"] if row["name"].startswith("SimMetalHost")]
        row = {"copies": copies, "running": len(own), "each": own, "inTheDevice": total(weights["inTheDevice"]), "onTheMac": total(weights["onTheMac"]),
               "restOfTheDevice": round(total(weights["inTheDevice"]) - sum(own), 1), "graphicsHelpers": len(helpers), "graphicsHelpersMegabytes": total(helpers),
               "renderHelper": total([r for r in weights["onTheMac"] if r["name"].startswith("SimRenderServer")]), "weights": weights}
        print(json.dumps({key: value for key, value in row.items() if key != "weights"}), flush=True)
        return row

    steps, children = [step(0)], []
    try:
        for count in sorted(int(part) for part in counts.split(",")):
            while len(children) < count:
                number = len(children) + 1
                log = out / f"copy-{number}.txt"
                with open(log, "w") as handle:
                    children.append(subprocess.Popen(SIMCTL + ["spawn", udid, program, *[a.replace("{n}", str(number)).replace("{out}", str(out)) for a in arguments]],
                                                     stdout=handle, stderr=subprocess.STDOUT))
                deadline = time.time() + float(os.environ.get("SHARE_WAIT", "90"))     # for a program that never says "staying"
                while time.time() < deadline and children[-1].poll() is None and '"staying"' not in log.read_text(errors="replace"):
                    time.sleep(0.5)
            time.sleep(5)
            steps.append(step(count))
    finally:
        for child in children:
            child.terminate()
        time.sleep(2)
        for row in weigh(udid, before)["inTheDevice"]:
            if row["name"] == name:              # a copy that outlived the simctl that started it
                try:
                    os.kill(row["pid"], signal.SIGKILL)
                except OSError:
                    pass
    time.sleep(6)
    steps.append(step("stopped"))
    (out / "sharing.json").write_text(json.dumps(steps, indent=1) + "\n")
    subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
    print(f"{NAME}: {device()[1]}")


# What a process needs to be taken for the home-screen process: the compositor asks for the first, and with
# the second UIKit behaves as the process that owns the screen (docs/knowledge/techniques.md).
HOME_ENTITLEMENTS = ("com.apple.backboard.client", "com.apple.private.xpc.launchd.app-server")
HOME_IDENTIFIER = "dev.scratch.simulacrum.homescreen"
# The bundle identifier the home-screen process goes by, SpringBoard's: RunningBoard names a process by it, and XCTest finds
# the system's alerts by it, as a UI test's XCUIApplication(bundleIdentifier: "com.apple.springboard") asks (TODO T41).
# The launchd job keeps the lab's label, which the stand-in and the journeys know it by.
HOME_BUNDLE = "com.apple.springboard"


def build_home(folder, identifier, entitlements):
    """uikitdraw with an identity: in the Simulator a bundle identifier and entitlements are data in the binary."""
    folder.mkdir(parents=True)                   # a label is used once
    (folder / "entitlements.plist").write_bytes(plistlib.dumps(entitlements, fmt=plistlib.FMT_XML))
    (folder / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": identifier, "CFBundleName": "uikitdraw", "CFBundleExecutable": "uikitdraw", "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0", "CFBundleVersion": "1", "MinimumOSVersion": "17.0", "UIDeviceFamily": [1]}, fmt=plistlib.FMT_XML))
    subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
                    "-framework", "UIKit", "-framework", "QuartzCore", "-framework", "Metal", "-framework", "IOSurface", "-framework", "CoreGraphics",
                    "-framework", "ImageIO", "-framework", "Foundation",
                    f"-Wl,-sectcreate,__TEXT,__entitlements,{folder / 'entitlements.plist'}", f"-Wl,-sectcreate,__TEXT,__info_plist,{folder / 'Info.plist'}",
                    str(ROOT / "experiments/audit/uikitdraw.m"), "-o", str(folder / "uikitdraw")], check=True)
    return folder / "uikitdraw"


def section(binary, name):
    """The bytes of one section of a Mach-O file's __TEXT segment, or None."""
    for block in subprocess.check_output(["/usr/bin/otool", "-l", str(binary)], text=True, timeout=120).split("Section\n")[1:]:
        if re.search(rf"sectname {name}\n", block):
            size, offset = int(re.search(r"size (0x[0-9a-f]+)", block).group(1), 16), int(re.search(r"offset (\d+)", block).group(1))
            with open(binary, "rb") as handle:
                handle.seek(offset)
                return handle.read(size)
    return None


def springboard_entitlements():
    """SpringBoard's entitlements as the Simulator reads them: the section of the binary. Its code signature
    carries none, and `codesign -d --entitlements` answered with an empty list as often as with these."""
    binary = pathlib.Path(runtimes.newest()[0]) / "System/Library/CoreServices/SpringBoard.app/SpringBoard"
    return plistlib.loads(section(binary, "__entitlements"))


def boot_with(udid, known, keep):
    """Switch every launch job off but those kept, and boot. Returns the processes that ran before."""
    store = pathlib.Path("/private/var/tmp") / f"com.apple.CoreSimulator.SimDevice.{udid}" / "disabled.plist"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_bytes(plistlib.dumps({label: label not in keep for label in known}))
    before = set(processes())
    boot = subprocess.run(SIMCTL + ["boot", udid], capture_output=True, text=True, timeout=600)
    return before, boot


# The compositor, and the preferences daemon: without it the data migrator cannot record that it has run,
# runs again at every boot, and the compositor holds the screen for the 40 seconds that takes.
HOME_JOBS = ("com.apple.backboardd", "com.apple.cfprefsd.xpc.daemon", "com.apple.cfprefsd.xpc.daemon.system")


def screenshot(udid, path):
    """The device's own picture of its screen, and how many colours it has; (None, reason) when it failed."""
    shot = subprocess.run(SIMCTL + ["io", udid, "screenshot", str(path)], capture_output=True, text=True, timeout=120)
    if shot.returncode != 0 or not path.exists():
        return None, shot.stderr.strip()[:200]
    from PIL import Image                        # only this action needs it
    image = Image.open(path).convert("RGB")
    return image.tobytes(), len(image.getcolors(maxcolors=1 << 24) or [])


def tap(udid, folder, out, x, y):
    """Send one tap from inside the device (audit/hidtap.m) and say where the device's screen changed."""
    program = folder / "hidtap"
    if not program.exists():
        folder.mkdir(parents=True, exist_ok=True)
        subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
                        "-framework", "Foundation", str(ROOT / "experiments/audit/hidtap.m"), "-o", str(program)], check=True)
    before, _ = screenshot(udid, out / "tap-before.png")
    run = subprocess.run(SIMCTL + ["spawn", udid, str(program), f"{x:g}", f"{y:g}"], capture_output=True, text=True, timeout=120)
    (out / "tap.ndjson").write_text(run.stdout + run.stderr)
    time.sleep(1.5)                              # the control's own animation
    after, _ = screenshot(udid, out / "tap-after.png")
    where = None
    if before and after and before != after:
        from PIL import Image, ImageChops
        where = ImageChops.difference(Image.open(out / "tap-before.png").convert("RGB"), Image.open(out / "tap-after.png").convert("RGB")).getbbox()
    sent = '"up"' in run.stdout
    print(f"tap at {x:g}, {y:g}: {'sent' if sent else 'not sent: ' + (run.stdout + run.stderr).strip()[-200:]}; "
          f"the screen {'changed within pixels ' + str(where) if where else 'did not change'}")
    return {"x": x, "y": y, "sent": sent, "changedWithin": where}


def home(udid, state, label, arguments):
    """Run the test program as the device's home-screen process and keep what the device's screen shows."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                      # a label is used once
    if "--as-springboard" in arguments:
        identifier, entitlements = "com.apple.springboard", springboard_entitlements()
    else:
        names = [a for a in arguments if not a.startswith("--")] or HOME_ENTITLEMENTS
        identifier, entitlements = HOME_IDENTIFIER, {name: True for name in names}
    point = next((tuple(float(part) for part in a[6:].split(",")) for a in arguments if a.startswith("--tap=")), None)
    program = build_home(ROOT / "build" / f"uikitdraw-{label}", identifier, entitlements)
    print(f"identity: {identifier}, {len(entitlements)} entitlements{'' if len(entitlements) > 6 else ': ' + ', '.join(sorted(entitlements))}")
    booted_here, before, started = state == "Shutdown", None, time.time()
    if booted_here:
        known = jobs(udid)
        keep = {*HOME_JOBS, *filter(None, os.environ.get("HOME_JOBS", "").split(","))}
        assert keep <= set(known), f"no such jobs: {sorted(keep - set(known))}"
        before, boot = boot_with(udid, known, keep)
        time.sleep(5)                            # nothing announces that an empty device has settled
        print(f"boot: exit {boot.returncode} {boot.stderr.strip()[:200]}; state {device()[1]}; left on: {sorted(keep)}")
    waiting, colours = screenshot(udid, out / "device-screen-before.png")
    print(f"the device's screen before: {colours if waiting else 'no screenshot: ' + str(colours)} colours")
    keep_seconds = float(os.environ.get("HOME_KEEP", "0"))
    steps = out / "steps.ndjson"
    with open(steps, "w") as handle, open(out / "stderr.txt", "w") as errors:
        child = subprocess.Popen(SIMCTL + ["spawn", udid, str(program), "cpu", str(out / "own-picture.png"), "window", "root", "app", "checkin", "unveil",
                                           *(["alert"] if "--alert" in arguments else []), f"stay:{keep_seconds + 180:g}"], stdout=handle, stderr=errors)
    try:
        deadline = time.time() + 90
        while time.time() < deadline and child.poll() is None and '"staying"' not in steps.read_text(errors="replace"):
            time.sleep(0.5)
        up = '"staying"' in steps.read_text(errors="replace")
        for line in steps.read_text(errors="replace").splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if record["step"] in ("application launched", "window made", "context", "alert", "shell check-in", "interstitial overlays dismissed", "footprint"):
                print(f"{record['step']}: {json.dumps(record['detail'], ensure_ascii=False)[:260]}")
        print(f"the program {'is up' if up else 'did not come up' + ('' if child.poll() is None else f' (exit {child.returncode})')}")
        # The compositor takes its waiting screen away when it is ready to, not when the program is.
        changed, deadline = None, time.time() + 70
        while up and time.time() < deadline:
            picture, colours = screenshot(udid, out / "device-screen.png")
            if picture and picture != waiting:
                changed = time.time() - started
                break
            time.sleep(1.5)
        if changed:
            time.sleep(2)                        # whatever was still fading
            _, colours = screenshot(udid, out / "device-screen.png")
            print(f"the device's screen changed {changed:.0f} s after the start and has {colours} colours: {out / 'device-screen.png'}")
        elif up:
            print("the device's screen did not change in 70 seconds")
        tapped = tap(udid, program.parent, out, *point) if point and changed else None
        report(out, weigh(udid, before), {"identifier": identifier, "entitlements": sorted(entitlements), "programUp": up, "screenChangedAfterSeconds": changed,
                                          "tap": tapped})
        if keep_seconds:
            print(f"device and program stay up for {keep_seconds:g} s")
            time.sleep(keep_seconds)
    finally:
        child.terminate()
        for row in weigh(udid)["inTheDevice"]:
            if row["name"] == program.name:      # a copy that outlived the simctl that started it
                try:
                    os.kill(row["pid"], signal.SIGKILL)
                except OSError:
                    pass
        if booted_here:
            subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
        print(f"{NAME}: {device()[1]}")


# The home-screen process that hosts an app (device/homescreen.m). It is a launch job of the device, because
# an app looks for its scene at a Mach service and only a job can own one. To the two of HOME_ENTITLEMENTS it
# adds the three that RunningBoard's daemon asks for, by name, when it refuses: process-state to look a process
# up and follow it, assertions.frontboard (or primitiveattribute) to hold it awake, and terminateprocess to end
# it. Without the last, `simctl terminate` reached FrontBoard here, RunningBoard refused ("Client not entitled",
# 5 December 2026, terminate-1), FrontBoard took the app's scene away all the same, and the app ran on with
# nothing on the screen. A fourth is SpringBoard's for the keyboard's arbiter (below). SpringBoard has all four.
# Fewer were not tried one by one. NOTIFICATION_ENTITLEMENTS are SpringBoard's too: fourteen for the two
# notification servers it runs (below; TODO T37), taken from its list as they stand, and FrontBoard's for opening
# apps, which the server asks of FrontBoard to hand a notification to the app in front; without it FrontBoard turned
# the home-screen process's own request down ("Un-trusted clients may not open applications", signals-empty-5).
NOTIFICATION_ENTITLEMENTS = ("com.apple.bulletinboard", "com.apple.bulletinboard.dataprovider", "com.apple.bulletinboard.observer",
                             "com.apple.bulletinboard.serverconduit", "com.apple.bulletinboard.settings", "com.apple.bulletinboard.systemstate",
                             "com.apple.bulletinboard.utilities", "com.apple.private.usernotifications.coreservice",
                             "com.apple.private.usernotifications.event-service", "com.apple.private.usernotifications.subscriber-service",
                             "com.apple.remotenotification.access", "com.apple.remotenotification.preferences", "aps-connection-initiate",
                             "com.apple.usernotificationsvendor.listener", "com.apple.frontboard.launchapplications")
# SpringBoard's for Live Activities and widgets: liveactivitiesd tells a listener of the activities there are, and the
# host of an activity's or a widget's views asks chronod and the system's renderer for them (TODO T43). Used only when
# the studio's library is loaded (experiments/studio/livehost.m).
ACTIVITY_ENTITLEMENTS = ("com.apple.private.sessionkit.listener", "com.apple.private.sessionkit.alertPresenter",
                         "com.apple.private.sessionkit.assertionRequester", "com.apple.private.sessionkit.presentationAssertionRequester",
                         "com.apple.private.sessionkit.prominenceObserver", "com.apple.private.sessionkit.sessionFinisher",
                         "com.apple.private.sessionkit.custom-platter-target", "com.apple.private.activitykit.activityAuthorizer",
                         "com.apple.chronoservices", "com.apple.chronod.toolservices", "com.apple.developer.extension-host.widget-extension")
# com.apple.multitasking.systemappassertions is SpringBoard's for RunningBoard's legacy assertions on apps: the
# home-screen process wakes an app for Bluetooth with the reason bluetoothd's would have (homescreen.m, "An app in the
# background"; RunningBoard asks it for that reason, -[RBSLegacyAttribute _isOriginatorValidForContext:errorReason:]).
SHELL_ENTITLEMENTS = (*HOME_ENTITLEMENTS, "com.apple.runningboard.process-state", "com.apple.runningboard.assertions.frontboard",
                      "com.apple.runningboard.terminateprocess", "com.apple.runningboard.UIKitKeyboardManagement",
                      "com.apple.multitasking.systemappassertions", *NOTIFICATION_ENTITLEMENTS, *ACTIVITY_ENTITLEMENTS)
# The keyboard, which is optional (simctl.lightKeyboard; --keyboard in xctest_device.py): the Mach service that Apple's
# keyboard arbiter listens at, which SpringBoard's job owns, and InputUI, the keyboard's own process. A home-screen job
# that owns the service is told to start the arbiter (HOMESCREEN_KEYBOARD); the entitlement is SpringBoard's, for the
# arbiter's dealings with RunningBoard (TODO T35).
KEYBOARD_SERVICE = "com.apple.UIKit.KeyboardManagement.hosted"
# assistantd too: the keyboard asks Siri's preferences for the dictation language, which only that daemon saves, and
# without it the app asked again without end ("No language code saved, but Assistant is enabled", kb-empty-1 and -2;
# Siri marked off in the device's preferences was read by `defaults` there and not by the app).
# And ManagedConfiguration's daemon, which writes the restrictions every keyboard reads: without its MCMeta.plist each
# drawing of the keyboard read for it in vain and the first keyboard in a new device did not settle (TODO T35, T37).
KEYBOARD_JOBS = ("com.apple.InputUI", "com.apple.assistantd", "com.apple.managedconfiguration.profiled")
# Notifications, optional as well (--notifications in signals_device.py): the Mach services SpringBoard's job owns
# for BulletinBoard's server and Apple's notification server, which SpringBoard runs in its own process and a
# home-screen job that owns them is told to start (HOMESCREEN_NOTIFICATIONS), and usernotificationsd, the daemon an
# app's notification centre talks to (TODO T37).
NOTIFICATION_SERVICES = ("com.apple.bulletinboard.dataproviderconnection", "com.apple.bulletinboard.observerconnection",
                         "com.apple.bulletinboard.serverconduitconnection", "com.apple.bulletinboard.settingsconnection",
                         "com.apple.usernotifications.usernotificationservice", "com.apple.usernotifications.usernotificationsettingsservice",
                         "com.apple.usernotifications.remotenotificationservice", "com.apple.usernotifications.systemservice",
                         "com.apple.aps.usernotifications", "com.apple.aps.usernotifications.dev")
NOTIFICATION_JOBS = ("com.apple.usernotificationsd",)
# The daemon that starts an Apple Watch's companion daemons on the phone. nanoregistryd asks for it at boot, and it then
# started NPKCompanionAgent, companionappd, bulletindistributord, addressbooksyncd, nanosystemsettingsd, nanomapscd and
# five more, though their own jobs were off: some 0.4 GB in a device that has no watch paired (costs-before-1). The
# shared device never had it on.
WATCH_LAUNCHER = ("com.apple.nanoregistrylaunchd",)
# SpringBoard's service for the system's alerts (CFUserNotification), through which tccd and locationd ask their
# permission questions; a home-screen job that owns it takes them (HOMESCREEN_ALERTS, TODO T38).
ALERT_SERVICE = "com.apple.SBUserNotification"
# Entitlements that carry a value: systemstatusd hands a domain's data only to a process that names the domain, and
# this one holds what `simctl status_bar override` set; SystemStatusUI reads it for the bar. Notification settings
# are read and written by SpringBoard's notification server.
SHELL_ENTITLEMENT_VALUES = {"com.apple.systemstatus.domains": ["status-bar-overrides"],
                            "com.apple.private.usernotifications.settings": ["read", "write"],
                            # Contacts' second question, answered for an app when nobody has (TODO T41).
                            "com.apple.private.tcc.manager.access.modify": ["kTCCServiceAddressBook"]}
SHELL_SERVICES = ("com.apple.frontboard.systemappservices", "PurpleSystemAppPort")
# FrontBoard finds the Mach service for its listeners in the main bundle's Info.plist, as it does in SpringBoard's.
# So does Apple's notification server for the one it opens to system processes, and without it the server stopped
# the process as it started (signals-empty-4); the job owns that service only with notifications.
SHELL_DOMAINS = {"com.apple.frontboard": {"MachName": "com.apple.frontboard.systemappservices", "Services": {
    "com.apple.frontboard.workspace-service": {"Options": {"DefaultWorkspace": "FBSceneManager", "InjectEndpoint": False}},
    "com.apple.frontboard.system-service": {}, "com.apple.frontboard.layout-monitor": {}, "com.apple.frontboard.orientation-observer": {},
    # SpringBoard's service for remote alerts, through which tccd asks contacts' second question (TODO T38, T41).
    "com.apple.springboard.remote-alert-service": {}}},
    "com.apple.usernotifications.systemservice": {"MachName": "com.apple.usernotifications.systemservice", "Services": {
        "com.apple.usernotifications.systemservice": {"Options": {"isAutomatic": True}}}}}
APP_JOBS = (*HOME_JOBS, "com.apple.runningboardd")
# What `simctl status_bar` needs in the device: CoreSimulator's bridge takes the command, publishes the values to
# systemstatusd, and SystemStatusUI in the home-screen process lays them over the bar. The bridge does not
# answer anything until NanoRegistry's daemon answers it (it asks for paired watches first, and waits).
STATUS_JOBS = ("com.apple.CoreSimulator.bridge", "com.apple.systemstatusd", "com.apple.nanoregistryd")
LOG_JOBS = ("com.apple.logd", "com.apple.diagnosticd", "com.apple.logd_helper")


def display_shapes():
    """Where each iPhone model's screen is cut out, the Dynamic Island or the notch: {screen type: rectangle}.

    UIKit lays the status bar out around it, and an app is told of it at launch. The table is code in
    SpringBoard's own framework, which refuses to load into any other process. So it is asked once per
    runtime in a throwaway process under the debugger, where the framework's code stays readable after the
    refusal (experiments/audit/disassemble.py), and the answer is kept in build/. Nothing is booted for it.
    """
    kept = ROOT / "build" / f"display-shapes-ios-{runtimes.newest()[1]}.json"
    if not kept.exists():
        # The debugger knows no types in this process, so every call is one it can be told the type of.
        ask = ('({ NSMutableString *found = (NSMutableString *)[NSMutableString string]; for (long type = 0; type < 80; type++) { '
               'id shape = (id)[(Class)NSClassFromString(@"UISDisplaySingleRectShape") sb_displayShapeForScreenType:type]; if (shape) { '
               '(void)[found appendString:(id)[(id)[NSNumber numberWithLong:type] stringValue]]; (void)[found appendString:@"="]; '
               '(void)[found appendString:(id)[(id)[shape valueForKey:@"rect"] description]]; (void)[found appendString:@";"]; } } found; })')
        run = subprocess.run([sys.executable, str(ROOT / "experiments/audit/disassemble.py"), "shapes", "ios",
                              '!expr (void*)dlopen("/System/Library/PrivateFrameworks/SpringBoard.framework/SpringBoard", 2)', f"!expr -l objc -O -- {ask}"],
                             capture_output=True, text=True, timeout=900)
        found = dict(re.findall(r"(\d+)=NSRect: (\{\{[^;]*\}\});", run.stdout))
        assert found, f"SpringBoard's table of display shapes did not answer: {run.stdout[-400:]} {run.stderr[-400:]}"
        kept.write_text(json.dumps(found, indent=1, sort_keys=True) + "\n")
    return json.loads(kept.read_text())


def build_shell(folder, entitlements):
    """homescreen.m with its identity, entitlements, service domains and the display shapes built in."""
    folder.mkdir(parents=True)                   # a label is used once
    (folder / "entitlements.plist").write_bytes(plistlib.dumps(entitlements, fmt=plistlib.FMT_XML))
    (folder / "Info.plist").write_bytes(plistlib.dumps({
        # Named as SpringBoard is, as it goes by SpringBoard's identifier: a session with Threading's simulator tools saw
        # an app named "homescreen" in front on the home screen, where a Simulator has SpringBoard (threading-1).
        "CFBundleIdentifier": HOME_BUNDLE, "CFBundleName": "SpringBoard", "CFBundleExecutable": "SpringBoard", "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0", "CFBundleVersion": "1", "MinimumOSVersion": "17.0", "UIDeviceFamily": [1],
        "BSServiceDomains": SHELL_DOMAINS,
        # UIKit asks this class of the home-screen process what its own screen is like, as it asks SpringBoard's.
        "UIApplicationInitializationContextFactoryClass": "HomeScreenContext", "SimulacrumDisplayShapes": display_shapes()}, fmt=plistlib.FMT_XML))
    subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
                    "-framework", "UIKit", "-framework", "Foundation", "-framework", "CoreGraphics", "-framework", "QuartzCore", "-framework", "IOSurface",
                    "-framework", "CoreImage", f"-Wl,-sectcreate,__TEXT,__entitlements,{folder / 'entitlements.plist'}", f"-Wl,-sectcreate,__TEXT,__info_plist,{folder / 'Info.plist'}",
                    str(ROOT / "device/homescreen.m"), "-o", str(folder / "SpringBoard")], check=True)
    return folder / "SpringBoard"


class TooHeavy(Exception):
    pass


def child_environment(arguments):
    """This process's environment with each --env=NAME=VALUE as simctl hands it to what it starts in a device."""
    return dict(os.environ, **{"SIMCTL_CHILD_" + a[6:].split("=", 1)[0]: a[6:].split("=", 1)[1] for a in arguments if a.startswith("--env=")})


def own_home(home, given=None):
    """The environment for `simctl spawn` that gives a program a home of its own, with `given` on top.

    An installed app's home in a Simulator is its data container, not the device's: its files go there, and
    the preferences daemon writes its preferences there. A program started with `simctl spawn` has the
    device's home unless it is told otherwise, and what an app writes into the device's own
    Library/Preferences every later copy of it reads (docs/knowledge/techniques.md, "Several apps").
    The folders are the ones a data container starts with.
    """
    for folder in ("Documents", "Library/Caches", "Library/Preferences", "tmp"):
        (home / folder).mkdir(parents=True, exist_ok=True)
    own = {"HOME": str(home), "CFFIXED_USER_HOME": str(home), "TMPDIR": str(home / "tmp"), **(given or {})}
    return dict(os.environ, **{"SIMCTL_CHILD_" + name: value for name, value in own.items()})


def device_own_preferences(udid, identifier):
    """The keys the device's own Library/Preferences holds for an app: what every copy of it reads where it has none."""
    path = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / udid / "data/Library/Preferences" / f"{identifier}.plist"
    try:
        return sorted(plistlib.loads(path.read_bytes()))
    except (OSError, ValueError):
        return []


def guard(udid, limit=600):
    """Stop the run when a process in the device has grown past `limit` MB: something is going round in circles.

    An app that finds the home-screen process's Mach service, and no listener for the service it wants there,
    asks again without pause and keeps what it allocates: the probe was at 3.7 GB after three minutes.
    """
    heavy = [row for row in weigh(udid)["inTheDevice"] if row["megabytes"] > limit]
    if heavy:
        raise TooHeavy(", ".join(f"{row['name']} {row['megabytes']:.0f} MB" for row in heavy))


def said(path, *steps):
    """The steps a program of the lab's wrote to a file, one line of JSON each: [(step, detail)]."""
    found = []
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and (not steps or record.get("step") in steps):
            found.append((record.get("step"), record.get("detail")))
    return found


@contextlib.contextmanager
def shell(udid, label, out, names, settable):
    """The device booted with the lab's home-screen process as a launch job of its own, and little else.

    Hands out what a run needs to know of it: program (the built home-screen process), keep (the jobs left
    on), before (the processes on the Mac before the boot), started, up (whether its window came), requests
    (the socket it takes requests on) and logged (the processes whose log is kept when the logging jobs are
    on; a run adds its app). At the end the device is shut down and the job taken out again.
    """
    program = build_shell(ROOT / "build" / f"homescreen-{label}", {**{name: True for name in names}, **SHELL_ENTITLEMENT_VALUES})
    # Beside the files CoreSimulator keeps for the booted device; a socket's path may be 103 characters, and this is 100.
    requests = pathlib.Path("/private/var/tmp") / f"com.apple.CoreSimulator.SimDevice.{udid}" / "attrapp.sock"
    keep = {*APP_JOBS, *(STATUS_JOBS if settable else ()), HOME_IDENTIFIER, *filter(None, os.environ.get("HOME_JOBS", "").split(","))}
    # The device loads the jobs in its own Library/LaunchDaemons beside the runtime's; CoreSimulator's are there.
    job = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / udid / "data/Library/LaunchDaemons" / f"{HOME_IDENTIFIER}.plist"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_bytes(plistlib.dumps({
        "Label": HOME_IDENTIFIER, "Program": str(program), "RootedSimulatorPath": True, "ProgramArguments": ["SpringBoard"],
        "MachServices": {name: True for name in SHELL_SERVICES}, "RunAtLoad": True, "POSIXSpawnType": "App",
        "EnvironmentVariables": {"HOMESCREEN_CONTROL": str(requests)},
        "StandardOutPath": str(out / "home.ndjson"), "StandardErrorPath": str(out / "home-stderr.txt")}, fmt=plistlib.FMT_XML))
    started = time.time()
    running = types.SimpleNamespace(program=program, keep=keep, before=None, started=started, up=False, requests=requests,
                                    logged=["SpringBoard", "homescreen", "runningboardd", "backboardd"])
    try:
        known = jobs(udid)
        if "com.apple.CoreSimulator.bridge" not in known:
            # CoreSimulator writes its own nine jobs, the bridge among them, into a device when it first boots: a
            # device that has never booted is booted once with every job of the runtime off, and shut down again.
            boot_with(udid, known, set())
            until = time.time() + 120
            while time.time() < until and "com.apple.CoreSimulator.bridge" not in jobs(udid):
                time.sleep(1)
            subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
            known = jobs(udid)
            print(f"the device had never booted: booted once for CoreSimulator's own jobs, {time.time() - started:.0f} s; {len(known)} jobs known now")
        assert keep <= set(known), f"no such jobs: {sorted(keep - set(known))}"
        running.before, boot = boot_with(udid, known, keep)
        print(f"boot: exit {boot.returncode} {boot.stderr.strip()[:200]}; left on: {sorted(keep)}")
        deadline = time.time() + 240             # a new device migrates its data at the first boot
        while time.time() < deadline and not said(out / "home.ndjson", "root window", "leaving") and len(said(out / "home.ndjson", "start")) < 3:
            time.sleep(0.5)
        if len(said(out / "home.ndjson", "start")) > 2:      # launchd starts a job again when it has stopped
            errors = [line for line in (out / "home-stderr.txt").read_text(errors="replace").splitlines() if not line.startswith("objc[")]
            raise SystemExit("the home-screen process stops and is started again: " + " | ".join(errors[:12])[:900])
        for step, detail in said(out / "home.ndjson"):
            print(f"home: {step}: {json.dumps(detail, ensure_ascii=False)[:300]}")
        running.up = bool(said(out / "home.ndjson", "root window"))
        print(f"the home-screen process {'is up' if running.up else 'did not come up'} {time.time() - started:.0f} s after the start")
        yield running
    finally:
        if set(LOG_JOBS) <= keep:                # what the device's processes logged, while it can still be asked
            for name in running.logged:
                show = subprocess.run(SIMCTL + ["spawn", udid, "log", "show", "--last", f"{int(time.time() - started) + 30}s", "--info", "--debug", "--style", "compact",
                                                "--predicate", f'process == "{name}"'], capture_output=True, text=True, timeout=300)
                (out / f"log-{name}.txt").write_text(show.stdout + show.stderr)
        subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
        job.unlink(missing_ok=True)              # a boot with every job on must not find it beside SpringBoard
        launchd_log = pathlib.Path("/private/var/tmp") / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
        if launchd_log.exists():
            (out / "launchd.log").write_bytes(launchd_log.read_bytes())
        print(f"{NAME}: {device()[1]}")


def end_left(udid, names):
    """End what still runs in the device under those names: a copy can outlive the simctl that started it."""
    for row in weigh(udid)["inTheDevice"]:
        if row["name"] in names:
            try:
                os.kill(row["pid"], signal.SIGKILL)
            except OSError:
                pass


def app(udid, state, label, arguments):
    """The lab's home-screen process as a job of the device, and an app whose scene it puts on the screen."""
    assert state == "Shutdown", "the home-screen process is loaded at boot: shut the device down first"
    bundle = pathlib.Path(next(a for a in arguments if not a.startswith("--") and a.endswith(".app"))).resolve()
    executable = bundle / plistlib.loads((bundle / "Info.plist").read_bytes())["CFBundleExecutable"]
    point = next((tuple(float(part) for part in a[6:].split(",")) for a in arguments if a.startswith("--tap=")), None)
    names = [a for a in arguments if not a.startswith("--") and not a.endswith(".app")] or SHELL_ENTITLEMENTS
    given = dict(a[6:].split("=", 1) for a in arguments if a.startswith("--env="))
    status_bar = next((a[13:].split() for a in arguments if a.startswith("--status-bar=")), None)
    against = next((pathlib.Path(a[10:]) for a in arguments if a.startswith("--against=")), None)
    settable = "--no-status-bar-overrides" not in arguments
    assert settable or not status_bar, "--status-bar sets values with simctl, and --no-status-bar-overrides leaves out what takes them"
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                      # a label is used once
    keep_seconds = float(os.environ.get("HOME_KEEP", "0"))
    with shell(udid, label, out, names, settable) as running:
        running.logged.insert(1, executable.name)
        child = None
        try:
            time.sleep(3)
            home_screen, colours = screenshot(udid, out / "device-screen-home.png")
            print(f"the device's screen with no app: {colours if home_screen else 'no screenshot: ' + str(colours)} colours")
            told = len(said(out / "home.ndjson"))
            with open(out / "app-stdout.txt", "w") as handle, open(out / "app-stderr.txt", "w") as errors:
                child = subprocess.Popen(SIMCTL + ["spawn", udid, str(executable)], stdout=handle, stderr=errors, env=own_home(out / "home", given))
            launched, changed, deadline = time.time(), None, time.time() + 90
            while time.time() < deadline:
                picture, colours = screenshot(udid, out / "device-screen.png")
                if picture and picture != home_screen:
                    changed = time.time() - launched
                    break
                guard(udid)
                time.sleep(1.5)
            if changed:
                time.sleep(3)                    # the launch animation, and whatever the app still loads
                _, colours = screenshot(udid, out / "device-screen.png")
                print(f"the device's screen changed {changed:.0f} s after the app was started and has {colours} colours: {out / 'device-screen.png'}")
            else:
                print(f"the device's screen did not change in 90 seconds; the app is {'running' if child.poll() is None else f'gone (exit {child.returncode})'}")
            for step, detail in said(out / "home.ndjson")[told:]:
                print(f"home: {step}: {json.dumps(detail, ensure_ascii=False)[:420]}")
            tapped = tap(udid, running.program.parent, out, *point) if point and changed else None
            if status_bar and changed:
                os.replace(out / "device-screen.png", out / "device-screen-before-status-bar.png")
                try:
                    run = subprocess.run(SIMCTL + ["status_bar", udid, "override", *status_bar], capture_output=True, text=True, timeout=60)
                    print(f"simctl status_bar override {' '.join(status_bar)}: exit {run.returncode} {(run.stdout + run.stderr).strip()[:200]}")
                except subprocess.TimeoutExpired:
                    print(f"simctl status_bar override {' '.join(status_bar)}: no answer in 60 s")
                time.sleep(3)                    # the bar animates a change
                screenshot(udid, out / "device-screen.png")
            differing = bands(out / "device-screen.png", against) if against and changed else None
            if against and changed:
                print(f"against {against}: " + ("sizes differ" if differing is None else "the same, pixel for pixel" if not differing else
                                               f"{sum(band[4] for band in differing)} pixels differ, in {len(differing)} bands of rows"))
                for top, bottom, left, right, pixels in differing or []:
                    print(f"   rows {top} to {bottom}, columns {left} to {right}: {pixels} pixels")
            report(out, weigh(udid, running.before), {"app": str(bundle), "entitlements": sorted(names), "leftOn": sorted(running.keep), "homeScreenUp": running.up,
                                                      "screenChangedAfterSeconds": changed, "tap": tapped, "statusBar": status_bar,
                                                      "against": str(against) if against else None, "differingBands": differing})
            if keep_seconds:
                print(f"device, home-screen process and app stay up for {keep_seconds:g} s, or until there is a file {out / 'release'}", flush=True)
                until = time.time() + keep_seconds
                while time.time() < until and not (out / "release").exists():
                    guard(udid)
                    time.sleep(min(3, max(0.1, until - time.time())))
        except TooHeavy as heavy:
            print(f"stopped: {heavy}")
            report(out, weigh(udid, running.before), {"app": str(bundle), "stoppedFor": str(heavy)})
        finally:
            if child:
                child.terminate()
            end_left(udid, {executable.name})


BAR_ROWS = 162       # the status bar in a screenshot of this device: 54 points at three pixels each. The clock turns there.


def ask_home(requests, request, limit=20):
    """One request to the home-screen process on its socket, and its answer (homescreen.m, "Requests from the Mac")."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(limit)
        connection.connect(str(requests))
        connection.sendall(json.dumps(request).encode() + b"\n")
        answer = b""
        while not answer.endswith(b"\n"):
            piece = connection.recv(65536)
            if not piece:
                break
            answer += piece
    return json.loads(answer)


def settled(udid, path, limit=30):
    """Screenshots at path until two in a row are the same: (the last one's pixels, whether it came to rest)."""
    previous, until = None, time.time() + limit
    while time.time() < until:
        picture, _ = screenshot(udid, path)
        if picture and picture == previous:
            return picture, True
        previous = picture
        time.sleep(0.5)
    return previous, False


def differing(first, second):
    """In how many pixels two screenshots differ; None when one is missing or the sizes differ."""
    if not first.exists() or not second.exists():
        return None
    found = bands(first, second)
    return None if found is None else sum(band[4] for band in found)


def differing_under_bar(first, second):
    """In how many pixels two screenshots differ under the status bar; None when one is missing or the sizes differ."""
    if not first.exists() or not second.exists():
        return None
    found = bands(first, second)
    return None if found is None else sum(band[4] for band in found if band[1] >= BAR_ROWS)


def under_bar(first, second):
    """Whether two screenshots are the same under the status bar; None when they cannot be compared."""
    differing = differing_under_bar(first, second)
    return None if differing is None else not differing


def install(udid, label, out, installed):
    """What installing is in a Simulator, for each of `installed`: a copy of the bundle in a folder of its own, and a
    folder for its data. Fills in each one's number, folders, bundle identifier and executable."""
    for number, each in enumerate(installed, 1):
        each["number"], each["folder"] = number, out / f"installation-{number}"
        each["bundle"] = ROOT / "build" / f"installation-{label}-{number}" / each["source"].name
        each["bundle"].parent.mkdir(parents=True)        # a label is used once
        subprocess.run(["/bin/cp", "-Rc", str(each["source"]), str(each["bundle"])], check=True)     # clones: the bytes are on the disk once
        info = plistlib.loads((each["bundle"] / "Info.plist").read_bytes())
        each["identifier"], each["executable"] = info["CFBundleIdentifier"], each["bundle"] / info["CFBundleExecutable"]
        each["home"] = each["folder"] / "home"
        each["deviceOwnPreferences"] = device_own_preferences(udid, each["identifier"])
    for identifier, keys in sorted({each["identifier"]: each["deviceOwnPreferences"] for each in installed}.items()):
        if keys:                                 # left by a program that ran with the device's home, or by `defaults write`
            print(f"the device's own Library/Preferences holds {len(keys)} keys for {identifier} ({', '.join(keys)[:200]}): every installation reads them "
                  f"where it has set none itself; `simctl spawn DEVICE defaults delete {identifier}` in the booted device empties it")


def start(udid, out, each, installed, children, still=True):
    """Start one installation in the booted device, with its home, and wait for its scene: fills in its process,
    what it was started with and when the scene came. `still` says that its picture comes to rest."""
    environment = own_home(each["home"], each["environment"])
    presented = len(said(out / "home.ndjson", "scene presented"))
    with open(each["folder"] / "stdout.txt", "w") as handle, open(each["folder"] / "stderr.txt", "w") as errors:
        children.append(subprocess.Popen(SIMCTL + ["spawn", udid, str(each["executable"])], stdout=handle, stderr=errors, env=environment))
    began, until = time.time(), time.time() + 120
    while time.time() < until and len(said(out / "home.ndjson", "scene presented")) == presented and children[-1].poll() is None:
        guard(udid)
        time.sleep(1)
    each["presentedAfterSeconds"] = round(time.time() - began, 1) if len(said(out / "home.ndjson", "scene presented")) > presented else None
    taken = {other.get("pid") for other in installed}
    each["pid"] = (next((pid for pid, (_, _, line) in processes().items() if line.startswith(str(each["executable"]))), None)
                   or next((row["pid"] for row in weigh(udid)["inTheDevice"] if row["name"] == each["executable"].name and row["pid"] not in taken), None))
    if each["pid"]:                              # what it was started with; only the names this run set, and the Simulator's own
        given = subprocess.run(["ps", "-wwE", "-p", str(each["pid"]), "-o", "command="], capture_output=True, text=True, timeout=120).stdout
        each["startedWith"] = {name: value for name, value in re.findall(r" ([A-Z_a-z0-9]+)=(\S*)", given)
                               if "SIMCTL_CHILD_" + name in environment or name.startswith("SIMULATOR_") and name.endswith(("_HOME", "_ROOT", "_UDID"))}
    calm = settled(udid, each["folder"] / "started.png")[1] if still else bool(screenshot(udid, each["folder"] / "started.png")[0])
    print(f"installation {each['number']}, {each['identifier']} from {each['source'].parent.name}: process {each['pid']}, "
          f"its scene {'on the screen after ' + str(each['presentedAfterSeconds']) + ' s' if each['presentedAfterSeconds'] else 'did not come'}"
          f"{'' if calm else '; the screen did not come to rest'}", flush=True)


def installations(udid, state, label, arguments):
    """Several installations in the one device, two of one app among them, each with a home of its own (TODO T32)."""
    assert state == "Shutdown", "the home-screen process is loaded at boot: shut the device down first"
    installed, shared = [], {}
    for argument in arguments:
        if argument.startswith("--env="):
            name, value = argument[6:].split("=", 1)
            (installed[-1]["environment"] if installed else shared)[name] = value
        elif not argument.startswith("--"):
            assert argument.endswith(".app"), f"not an app: {argument}"
            installed.append({"source": pathlib.Path(argument).resolve(), "environment": dict(shared)})
    assert installed, "installations LABEL APP [--env=NAME=VALUE …] [APP …]"
    point = next((tuple(float(part) for part in a[6:].split(",")) for a in arguments if a.startswith("--tap=")), None)
    settable = "--no-status-bar-overrides" not in arguments
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                      # a label is used once
    keep_seconds = float(os.environ.get("HOME_KEEP", "0"))
    install(udid, label, out, installed)
    names = {each["executable"].name for each in installed}
    data = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / udid / "data"
    with shell(udid, label, out, SHELL_ENTITLEMENTS, settable) as running:
        running.logged[1:1] = sorted(names)
        children, steps = [], []

        def weighed(what):
            """The weights now, kept as a step, with what each process gained since the step before."""
            weights = weigh(udid, running.before)
            total = lambda rows: round(sum(row["megabytes"] for row in rows), 1)
            earlier = {row["pid"]: row["megabytes"] for row in steps[-1]["inTheDevice"]} if steps else {}
            steps.append({"after": what, "megabytesInTheDevice": total(weights["inTheDevice"]), "megabytesOnTheMac": total(weights["onTheMac"]), **weights})
            gained = ", ".join(f"{row['name']} {row['megabytes'] - earlier.get(row['pid'], 0):+.1f}" for row in weights["inTheDevice"]
                               if abs(row["megabytes"] - earlier.get(row["pid"], 0)) >= 0.5) if earlier else "the first weighing"
            print(f"{what}: {len(weights['inTheDevice'])} processes and {steps[-1]['megabytesInTheDevice']} MB in the device, "
                  f"{steps[-1]['megabytesOnTheMac']} MB on the Mac; since the step before: {gained or 'nothing moved by half a megabyte'}", flush=True)

        try:
            time.sleep(3)
            screenshot(udid, out / "screen-home.png")
            weighed("the home-screen process and no app")
            for each in installed:
                start(udid, out, each, installed, children)
                weighed(f"installation {each['number']} started")
            # Each in front in turn, twice round. With --tap, a tap between the rounds into the first while it is in front.
            for turn in (1, 2):
                for each in installed:
                    began = time.time()
                    answer = ask_home(running.requests, {"ask": "front", "pid": each["pid"]}) if each["pid"] else {"error": "no process"}
                    each[f"front{turn}"] = {"answer": answer, "answeredAfterMilliseconds": round((time.time() - began) * 1000)}
                    _, calm = settled(udid, each["folder"] / f"front-{turn}.png")
                    each[f"front{turn}"]["cameToRest"] = calm
                if turn == 1 and point and installed[0]["pid"]:
                    ask_home(running.requests, {"ask": "front", "pid": installed[0]["pid"]})
                    settled(udid, out / "tap-before.png")
                    tapped = tap(udid, running.program.parent, out, *point)
            # A picture of each one's scene that does not need the screen: FrontBoard's own, drawn by the compositor from
            # the scene's layers, asked for while the last installation is in front. The status bar is not in it.
            for each in installed:
                answer = ask_home(running.requests, {"ask": "picture", "pid": each["pid"], "path": str(each["folder"] / "scene.png")}) if each["pid"] else {"error": "no process"}
                each["scenePicture"] = {**answer, "inFrontThen": each is installed[-1],
                                        "pixelsUnlikeItsScreenshotUnderTheBar": differing_under_bar(each["folder"] / "scene.png", each["folder"] / "front-2.png")}
                unlike = each["scenePicture"]["pixelsUnlikeItsScreenshotUnderTheBar"]
                print(f"installation {each['number']}'s scene pictured {'in front' if each is installed[-1] else 'behind another'}: "
                      + (answer["error"] if "error" in answer else f"{answer.get('width')} by {answer.get('height')} in {answer.get('milliseconds')} ms; under the status bar "
                         + ("it cannot be compared with its screenshot" if unlike is None else "the same as its screenshot" if not unlike else f"{unlike} pixels unlike its screenshot")), flush=True)
            weighed("each scene pictured")
            # A picture is a surface as large as the screen, 12.6 MB, held by the helpers on the Mac. When they let go:
            before_pictures, pictured = steps[-2]["megabytesOnTheMac"], time.time()
            if steps[-1]["megabytesOnTheMac"] > before_pictures + 5:
                while time.time() < pictured + 90 and sum(row["megabytes"] for row in weigh(udid, running.before)["onTheMac"]) > before_pictures + 5:
                    time.sleep(5)
                weighed(f"{time.time() - pictured:.0f} s after the pictures")
            for each in installed:
                others = [other for other in installed if other is not each]
                each["sameBothTimes"] = under_bar(each["folder"] / "front-1.png", each["folder"] / "front-2.png")
                each["sameAsAnother"] = [other["number"] for other in others if under_bar(each["folder"] / "front-1.png", other["folder"] / "front-1.png")]
                print(f"installation {each['number']} in front: asked in {each['front1']['answeredAfterMilliseconds']} and {each['front2']['answeredAfterMilliseconds']} ms; "
                      f"its picture is {'the same' if each['sameBothTimes'] else 'not the same'} both times under the status bar"
                      f"{' and the same as that of installation ' + str(each['sameAsAnother']) if each['sameAsAnother'] else ' and no other installation has it'}"
                      f"{' (' + str(each['front1']['answer'].get('error')) + ')' if 'error' in each['front1']['answer'] else ''}", flush=True)
            # What each wrote, and where the preferences daemon put what it was told: the app's home, or the device's.
            device_wide = {identifier: data / "Library/Preferences" / f"{identifier}.plist" for identifier in {each["identifier"] for each in installed}}
            own = lambda each: each["home"] / "Library/Preferences" / f"{each['identifier']}.plist"
            fresh = lambda path: path.exists() and path.stat().st_mtime >= running.started
            until = time.time() + 30             # the daemon writes some seconds after it was told
            while time.time() < until and not all(own(each).exists() for each in installed) and not any(fresh(path) for path in device_wide.values()):
                time.sleep(1)
            for each in installed:
                written = sorted(path for path in each["home"].rglob("*") if path.is_file())
                each["written"] = [{"path": str(path.relative_to(each["home"])), "bytes": path.stat().st_size} for path in written][:200]
                each["preferences"] = "in its home" if own(each).exists() else "in the device's own Library" if fresh(device_wide[each["identifier"]]) else "none written"
                each["deviceOwnPreferencesAfter"] = device_own_preferences(udid, each["identifier"])
                print(f"installation {each['number']}: {len(written)} files in its home ({', '.join(row['path'] for row in each['written'][:6])}{' …' if len(written) > 6 else ''}); "
                      f"preferences {each['preferences']}"
                      f"{'; the device has ' + str(len(each['deviceOwnPreferencesAfter'])) + ' keys of its own for this app' if each['deviceOwnPreferencesAfter'] else ''}", flush=True)
            apart = [(one["number"], other["number"]) for index, one in enumerate(installed) for other in installed[index + 1:]
                     if one["identifier"] == other["identifier"] and own(one).exists() and own(other).exists() and own(one).read_bytes() != own(other).read_bytes()]
            if apart:
                print(f"preferences of the same app that differ between two installations: {apart}")
            weighed("at the end")
            keys = ("number", "identifier", "pid", "presentedAfterSeconds", "startedWith", "front1", "front2", "scenePicture", "sameBothTimes", "sameAsAnother", "written",
                    "preferences", "deviceOwnPreferences", "deviceOwnPreferencesAfter")
            report(out, weigh(udid, running.before), {
                "installations": [{"app": str(each["source"]), "bundle": str(each["bundle"]), "home": str(each["home"]), "given": each["environment"],
                                   **{key: each.get(key) for key in keys}} for each in installed],
                "preferencesApart": apart, "tap": tapped if point and installed[0]["pid"] else None, "leftOn": sorted(running.keep), "steps": steps})
            if keep_seconds:
                print(f"device, home-screen process and apps stay up for {keep_seconds:g} s, or until there is a file {out / 'release'}", flush=True)
                until = time.time() + keep_seconds
                while time.time() < until and not (out / "release").exists():
                    guard(udid)
                    time.sleep(min(3, max(0.1, until - time.time())))
        except TooHeavy as heavy:
            print(f"stopped: {heavy}")
            report(out, weigh(udid, running.before), {"stoppedFor": str(heavy), "steps": steps})
        finally:
            for child in children:
                child.terminate()
            end_left(udid, names)


class Surface:
    """A surface of another process on this Mac, opened by its number, to read its pixels.

    The home-screen process draws an app into a surface that can be opened this way (homescreen.m, "An app's
    whole picture without the screen"): a device's processes are the Mac's, and their surfaces are too.
    """

    def __init__(self, number):
        self.library = ctypes.CDLL("/System/Library/Frameworks/IOSurface.framework/IOSurface")
        size, pointer = ctypes.c_size_t, ctypes.c_void_p
        for name, result, takes in (("IOSurfaceLookup", pointer, [ctypes.c_uint32]), ("IOSurfaceGetBaseAddress", pointer, [pointer]), ("IOSurfaceGetWidth", size, [pointer]),
                                    ("IOSurfaceGetHeight", size, [pointer]), ("IOSurfaceGetBytesPerRow", size, [pointer]), ("IOSurfaceGetSeed", ctypes.c_uint32, [pointer]),
                                    ("IOSurfaceLock", ctypes.c_int, [pointer, ctypes.c_uint32, pointer]), ("IOSurfaceUnlock", ctypes.c_int, [pointer, ctypes.c_uint32, pointer])):
            getattr(self.library, name).restype, getattr(self.library, name).argtypes = result, takes
        self.reference = self.library.IOSurfaceLookup(number)
        if not self.reference:
            raise LookupError(f"surface {number} cannot be opened by a process on the Mac")
        self.width, self.height = self.library.IOSurfaceGetWidth(self.reference), self.library.IOSurfaceGetHeight(self.reference)
        self.row = self.library.IOSurfaceGetBytesPerRow(self.reference)

    def rows(self, first, count):
        """The bytes of `count` rows from row `first` on, four to a pixel: blue, green, red, alpha."""
        self.library.IOSurfaceLock(self.reference, 1, None)           # 1: to read only
        try:
            return ctypes.string_at(self.library.IOSurfaceGetBaseAddress(self.reference) + first * self.row, count * self.row)
        finally:
            self.library.IOSurfaceUnlock(self.reference, 1, None)

    def seed(self):
        """A number the system changes when the surface has been written to."""
        return self.library.IOSurfaceGetSeed(self.reference)

    def save(self, path):
        from PIL import Image
        Image.frombuffer("RGBA", (self.width, self.height), self.rows(0, self.height), "raw", "BGRA", self.row, 1).convert("RGB").save(path)


def ticker_number(surface):
    """The number of the frame that the lab's ticker shows in a picture of it (audit/ticker.m), or None when the
    picture is not one whole frame of the ticker: a square and its opposite have to differ."""
    rows = surface.rows(381, 61)                 # the squares' two rows are 60 pixels apart
    number = 0
    for bit in range(24):
        at = (48 + 48 * bit) * 4 + 2             # the red of the pixel in the middle of square `bit`
        one, opposite = rows[at] > 127, rows[60 * surface.row + at] > 127
        if one == opposite:
            return None
        number |= one << bit
    return number


def frames_seen(samples):
    """What readings of the ticker's stream say: `samples` are (when, the ticker's number or None, the surface's seed)."""
    whole = [(at, number) for at, number, _ in samples if number is not None]
    numbers = [number for _, number in whole]
    distinct = sorted(set(numbers))
    span = whole[-1][0] - whole[0][0] if len(whole) > 1 else 0
    return {"readings": len(samples), "notAWholeFrame": len(samples) - len(whole), "framesSeen": len(distinct),
            "framesSeenASecond": round((len(distinct) - 1) / span, 1) if span else 0,
            "theAppsOwnFramesASecond": round((numbers[-1] - numbers[0]) / span, 1) if span else 0,
            "mostOfTheAppsFramesBetweenTwoSeen": max((later - earlier for earlier, later in zip(distinct, distinct[1:])), default=0),
            "olderAfterNewer": sum(1 for earlier, later in zip(numbers, numbers[1:]) if later < earlier),
            "seedChanges": len({seed for _, _, seed in samples}) - 1}


def build_ticker(folder):
    """audit/ticker.m as an app bundle: the test app that shows the number of each of its frames."""
    bundle = folder / "Ticker.app"
    bundle.mkdir(parents=True)                   # a label is used once
    (bundle / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": "dev.scratch.simulacrum.ticker", "CFBundleName": "Ticker", "CFBundleExecutable": "Ticker", "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0", "CFBundleVersion": "1", "CFBundleShortVersionString": "1", "MinimumOSVersion": "17.0", "UIDeviceFamily": [1],
        "UILaunchScreen": {}, "UIApplicationSceneManifest": {"UIApplicationSupportsMultipleScenes": False, "UISceneConfigurations": {
            "UIWindowSceneSessionRoleApplication": [{"UISceneConfigurationName": "Ticker", "UISceneDelegateClassName": "TickerScene"}]}}}, fmt=plistlib.FMT_XML))
    subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
                    "-framework", "UIKit", "-framework", "Foundation", "-framework", "QuartzCore", str(ROOT / "experiments/audit/ticker.m"), "-o", str(bundle / "Ticker")], check=True)
    return bundle


def stream(udid, state, label, arguments):
    """An app that is not in front, watched from the Mac: its whole picture drawn again and again into one surface (TODO T32)."""
    assert state == "Shutdown", "the home-screen process is loaded at boot: shut the device down first"
    rates = [float(part) for part in next((a[8:] for a in arguments if a.startswith("--rates=")), "60,15").split(",")]
    seconds = float(next((a[10:] for a in arguments if a.startswith("--seconds=")), "15"))
    settable = "--no-status-bar-overrides" not in arguments
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                      # a label is used once
    keep_seconds = float(os.environ.get("HOME_KEEP", "0"))
    installed, shared = [{"source": build_ticker(ROOT / "build" / f"ticker-{label}"), "environment": {}}], {}
    for argument in arguments:
        if argument.startswith("--env="):
            name, value = argument[6:].split("=", 1)
            (installed[-1]["environment"] if len(installed) > 1 else shared)[name] = value
        elif not argument.startswith("--"):
            assert argument.endswith(".app"), f"not an app: {argument}"
            installed.append({"source": pathlib.Path(argument).resolve(), "environment": dict(shared)})
    assert len(installed) > 1, "stream LABEL APP [--env=NAME=VALUE …] [APP …]: at least one app to be in front of the ticker"
    install(udid, label, out, installed)
    ticker, apps = installed[0], installed[1:]
    names = {each["executable"].name for each in installed}
    megabytes = lambda rows: round(sum(row["megabytes"] for row in rows), 1)
    with shell(udid, label, out, SHELL_ENTITLEMENTS, settable) as running:
        running.logged[1:1] = sorted(names)
        children, steps, found = [], [], {"streams": []}
        ask = lambda **request: ask_home(running.requests, request)

        def weighed(what):
            weights = weigh(udid, running.before)
            steps.append({"after": what, "megabytesInTheDevice": megabytes(weights["inTheDevice"]), "megabytesOnTheMac": megabytes(weights["onTheMac"]), **weights})
            print(f"{what}: {steps[-1]['megabytesInTheDevice']} MB in the device, {steps[-1]['megabytesOnTheMac']} MB on the Mac", flush=True)
            return weights

        def processor(run, watched):
            """What `run` returns, and the share of one core that each watched process used while it ran, in percent."""
            before, began = {pid: processor_seconds(pid) or 0 for pid in watched}, time.time()
            result = run()
            took = time.time() - began
            used = {f"{watched[pid]} {pid}": round(((processor_seconds(pid) or 0) - before[pid]) / took * 100, 1) for pid in watched}
            return result, dict(sorted(((name, share) for name, share in used.items() if share >= 0.5), key=lambda item: -item[1]))

        try:
            time.sleep(3)
            start(udid, out, ticker, installed, children, still=False)
            for each in apps:
                start(udid, out, each, installed, children)
            if settable:                         # one time on every bar, so that a picture and a screenshot can be the same to the pixel
                run = subprocess.run(SIMCTL + ["status_bar", udid, "override", "--time", "9:41"], capture_output=True, text=True, timeout=60)
                print(f"simctl status_bar override --time 9:41: exit {run.returncode} {(run.stdout + run.stderr).strip()[:200]}")
                time.sleep(3)                    # the bar animates a change
            for each in apps:                    # each app in front once: the screenshot its picture is compared with
                ask(ask="front", pid=each["pid"])
                settled(udid, each["folder"] / "front.png")
            rows = weighed(f"the ticker and {len(apps)} apps up, installation {apps[-1]['number']} in front")
            watched = {row["pid"]: row["name"] for side in ("inTheDevice", "onTheMac") for row in rows[side]}
            _, found["processorPercentWithNoStream"] = processor(lambda: time.sleep(10), watched)
            print(f"with no stream, of one core: {found['processorPercentWithNoStream'] or 'nothing used half a percent'}", flush=True)
            for rate in rates:
                answer = ask(ask="stream", pid=ticker["pid"], rate=rate)
                if "surface" not in answer:
                    print(f"no stream at {rate:g} a second: {answer}")
                    found["streams"].append({"rate": rate, "answer": answer})
                    continue
                surface = Surface(answer["surface"])
                time.sleep(1)

                def read():
                    samples, until = [], time.time() + seconds
                    while time.time() < until:
                        samples.append((time.time(), ticker_number(surface), surface.seed()))
                        time.sleep(0.002)
                    return samples

                samples, used = processor(read, watched)
                surface.save(out / f"stream-{rate:g}.png")       # one picture of the stream, as the Mac read it
                screen, _ = screenshot(udid, out / f"screen-during-{rate:g}.png")     # and what the device's screen showed meanwhile
                during = weighed(f"the ticker streamed {rate:g} times a second")
                went = ask(ask="stream", pid=ticker["pid"], rate=0)
                found["streams"].append({
                    "rate": rate, "answer": answer, **frames_seen(samples), "homeScreenSays": went, "processorPercent": used,
                    "megabytesInTheDevice": megabytes(during["inTheDevice"]), "megabytesOnTheMac": megabytes(during["onTheMac"]),
                    "screenShowedTheAppInFront": not differing(out / f"screen-during-{rate:g}.png", apps[-1]["folder"] / "front.png") if screen else None})
                last = found["streams"][-1]
                print(f"asked for {rate:g} a second: the home-screen process drew {went.get('frames')} pictures in {went.get('seconds')} s, {went.get('aSecond')} a second, "
                      f"{went.get('millisecondsEach')} ms each and {went.get('worstMilliseconds')} at worst, {went.get('failed')} failed. Read on the Mac {last['readings']} times: "
                      f"{last['framesSeen']} different frames of the ticker, {last['framesSeenASecond']} a second, where the ticker made {last['theAppsOwnFramesASecond']} a second; "
                      f"{last['notAWholeFrame']} readings were not a whole frame, {last['olderAfterNewer']} showed an older frame after a newer one, and at most "
                      f"{last['mostOfTheAppsFramesBetweenTwoSeen']} of the ticker's frames lay between two that were seen. The device's screen "
                      f"{'showed the app in front' if last['screenShowedTheAppInFront'] else 'did not show the app in front as it was'} meanwhile. "
                      f"Of one core: {used}", flush=True)
            # Two apps watched at once while the front changes hands: the ticker and the first app, each drawn into its
            # own surface, and every half second another app is put in front.
            both = [ask(ask="stream", pid=ticker["pid"], rate=30), ask(ask="stream", pid=apps[0]["pid"], rate=15)]
            if all("surface" in answer for answer in both):
                surfaces, turns = [Surface(answer["surface"]) for answer in both], []
                time.sleep(1)

                def read():
                    samples, until = [], time.time() + seconds
                    while time.time() < until:
                        samples.append((time.time(), ticker_number(surfaces[0]), surfaces[0].seed()))
                        if not turns or time.time() >= turns[-1] + 0.5:
                            ask(ask="front", pid=apps[len(turns) % len(apps)]["pid"])
                            turns.append(time.time())
                        time.sleep(0.002)
                    return samples

                samples, used = processor(read, watched)
                surfaces[1].save(apps[0]["folder"] / "streamed.png")       # the first app as its stream had it at the end
                went = [ask(ask="stream", pid=ticker["pid"], rate=0), ask(ask="stream", pid=apps[0]["pid"], rate=0)]
                ask(ask="front", pid=apps[-1]["pid"])
                found["twoStreamsWhileTheFrontChanges"] = {
                    **frames_seen(samples), "frontChanged": len(turns), "homeScreenSays": went, "processorPercent": used,
                    "pixelsOfTheSecondStreamUnlikeItsScreenshot": differing(apps[0]["folder"] / "streamed.png", apps[0]["folder"] / "front.png")}
                last = found["twoStreamsWhileTheFrontChanges"]
                print(f"the ticker at 30 a second and installation {apps[0]['number']} at 15, while the front changed {len(turns)} times: {last['framesSeen']} different frames of "
                      f"the ticker, {last['framesSeenASecond']} a second; {last['notAWholeFrame']} of {last['readings']} readings were not a whole frame, {last['olderAfterNewer']} showed "
                      f"an older frame after a newer one. The home-screen process drew {went[0].get('frames')} and {went[1].get('frames')} pictures, {went[0].get('millisecondsEach')} "
                      f"and {went[1].get('millisecondsEach')} ms each. Installation {apps[0]['number']}'s stream at the end: "
                      + ("it cannot be compared with its screenshot" if last["pixelsOfTheSecondStreamUnlikeItsScreenshot"] is None else
                         "the same as its screenshot, status bar and all" if not last["pixelsOfTheSecondStreamUnlikeItsScreenshot"] else
                         f"{last['pixelsOfTheSecondStreamUnlikeItsScreenshot']} pixels unlike its screenshot") + f". Of one core: {used}", flush=True)
            else:
                print(f"no two streams at once: {both}")
            weighed("the streams stopped")
            # Every app's whole picture, status bar and all, without the screen: the same as its screenshot from when it was in front?
            for each in apps:
                answer = ask(ask="picture", pid=each["pid"], path=str(each["folder"] / "whole.png"), whole=True)
                unlike = bands(each["folder"] / "whole.png", each["folder"] / "front.png") if (each["folder"] / "whole.png").exists() else None
                each["wholePicture"] = {**answer, "inFrontThen": each is apps[-1], "pixelsUnlikeItsScreenshot": None if unlike is None else sum(band[4] for band in unlike),
                                        "unlikeInRows": [band[:4] for band in unlike or []][:20]}
                print(f"installation {each['number']}'s whole picture, {'in front' if each is apps[-1] else 'behind another'}: "
                      + (str(answer.get("error")) if "error" in answer else f"{answer.get('width')} by {answer.get('height')} in {answer.get('milliseconds')} ms; "
                         + ("it cannot be compared with its screenshot" if unlike is None else "the same as its screenshot, status bar and all" if not unlike else
                            f"{each['wholePicture']['pixelsUnlikeItsScreenshot']} pixels unlike its screenshot, in rows {[band[:2] for band in unlike][:6]}")), flush=True)
            weighed("every app's whole picture taken, each into a surface that is kept")
            # The other way to a picture, FrontBoard's own of a scene, asked for as fast as it comes: each is a new surface.
            before_burst, began, count = steps[-1]["megabytesOnTheMac"], time.time(), 0
            while time.time() < began + 5:
                if "error" in ask(ask="picture", pid=ticker["pid"]):
                    break
                count += 1
            took = time.time() - began
            after_burst = weighed(f"{count} pictures of the ticker's scene in {took:.1f} s, each a surface of its own")
            found["sceneBurst"] = {"pictures": count, "seconds": round(took, 1), "megabytesOnTheMacBefore": before_burst, "megabytesOnTheMacAfter": megabytes(after_burst["onTheMac"])}
            if found["sceneBurst"]["megabytesOnTheMacAfter"] > before_burst + 5:
                while time.time() < began + took + 120 and megabytes(weigh(udid, running.before)["onTheMac"]) > before_burst + 5:
                    time.sleep(5)
                found["sceneBurst"]["secondsUntilGivenBack"] = round(time.time() - began - took)
                weighed(f"{found['sceneBurst']['secondsUntilGivenBack']} s after those pictures")
            keys = ("number", "identifier", "pid", "presentedAfterSeconds", "startedWith", "wholePicture")
            report(out, weigh(udid, running.before), {
                "installations": [{"app": str(each["source"]), "bundle": str(each["bundle"]), "home": str(each["home"]), "given": each["environment"],
                                   **{key: each.get(key) for key in keys}} for each in installed],
                **found, "secondsRead": seconds, "leftOn": sorted(running.keep), "steps": steps})
            if keep_seconds:
                print(f"device, home-screen process and apps stay up for {keep_seconds:g} s, or until there is a file {out / 'release'}", flush=True)
                until = time.time() + keep_seconds
                while time.time() < until and not (out / "release").exists():
                    guard(udid)
                    time.sleep(min(3, max(0.1, until - time.time())))
        except TooHeavy as heavy:
            print(f"stopped: {heavy}")
            report(out, weigh(udid, running.before), {"stoppedFor": str(heavy), **found, "steps": steps})
        finally:
            for child in children:
                child.terminate()
            end_left(udid, names)


def preferences(udid, state, label):
    """Where the device's preferences daemon keeps a program's own values, and what a program reads that has set none.

    audit/prefsask.m reads and sets keys of its own domain, started in turn with a home of its own, as an
    installed app has, and with the device's home, as `simctl spawn` gives it and as `defaults` has. Only the
    daemon is on. The domain is new with every label and emptied at the end.
    """
    assert state == "Shutdown", "shut the device down first"
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                      # a label is used once
    folder = ROOT / "build" / f"prefsask-{label}"
    folder.mkdir(parents=True)                   # a label is used once
    identifier = "dev.scratch.simulacrum.prefsask." + label.lower()
    (folder / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleIdentifier": identifier, "CFBundleName": "prefsask", "CFBundleExecutable": "prefsask", "CFBundlePackageType": "APPL",
        "CFBundleInfoDictionaryVersion": "6.0", "CFBundleVersion": "1", "MinimumOSVersion": "17.0"}, fmt=plistlib.FMT_XML))
    subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation",
                    f"-Wl,-sectcreate,__TEXT,__info_plist,{folder / 'Info.plist'}", str(ROOT / "experiments/audit/prefsask.m"), "-o", str(folder / "prefsask")], check=True)
    device_file = pathlib.Path.home() / "Library/Developer/CoreSimulator/Devices" / udid / "data/Library/Preferences" / f"{identifier}.plist"
    homes = {"first": out / "home-first", "second": out / "home-second", "device": None}
    rows = []

    def ask(who, key, value=None):
        environment = own_home(homes[who]) if homes[who] else dict(os.environ)
        run = subprocess.run(SIMCTL + ["spawn", udid, str(folder / "prefsask"), key, *([value] if value else [])], capture_output=True, text=True, timeout=120, env=environment)
        try:
            answer = json.loads(run.stdout)
        except ValueError:
            answer = {"failed": (run.stdout + run.stderr).strip()[-300:]}
        rows.append({"home": who, **answer})
        where = "the device's home" if who == "device" else f"the {who} home of its own"
        print(f"from {where}: \"{key}\" read as {answer.get('before')!r}" + (f", set to {value!r}, read as {answer.get('after')!r}" if value else "")
              + (f"; {answer['failed']}" if "failed" in answer else ""), flush=True)
        return answer.get("after")

    def kept(path, key, value, limit=15):
        """Whether the file holds the value; the daemon writes a moment after it has answered."""
        until = time.time() + limit
        while time.time() < until:
            try:
                if plistlib.loads(path.read_bytes()).get(key) == value:
                    return True
            except (OSError, ValueError):
                pass
            time.sleep(0.5)
        return False

    known = jobs(udid)
    boot = boot_with(udid, known, {"com.apple.cfprefsd.xpc.daemon", "com.apple.cfprefsd.xpc.daemon.system"})[1]
    print(f"boot: exit {boot.returncode} {boot.stderr.strip()[:200]}; left on: the preferences daemon")
    try:
        own_file = lambda who: homes[who] / "Library/Preferences" / f"{identifier}.plist"
        ask("first", "one", "set under the first home")
        found = {"writtenUnderItsOwnHome": kept(own_file("first"), "one", "set under the first home"), "notInTheDeviceThen": not device_file.exists()}
        found["theDeviceDoesNotReadAHomesValue"] = ask("device", "one") is None
        ask("device", "one", "set with the device's home")
        found["theDeviceWritesItsOwnFile"] = kept(device_file, "one", "set with the device's home")
        found["anEmptyHomeReadsTheDevices"] = ask("second", "one") == "set with the device's home"
        found["aHomesOwnValueComesFirst"] = ask("first", "one") == "set under the first home"
        ask("device", "two", "only the device has this")
        found["aKeyAHomeLacksIsReadFromTheDevice"] = ask("first", "two") == "only the device has this"
        ask("second", "three", "set under the second home")
        found["oneHomeDoesNotReadAnothers"] = ask("first", "three") is None
        found["theDeviceDoesNotReadItLater"] = ask("device", "three") is None
        for name, value in found.items():
            print(f"   {name}: {value}")
        (out / "preferences.json").write_text(json.dumps({"identifier": identifier, "found": found, "asked": rows}, indent=1) + "\n")
    finally:
        subprocess.run(SIMCTL + ["spawn", udid, "defaults", "delete", identifier], capture_output=True, timeout=120)      # the daemon empties the device's file
        subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
        print(f"{NAME}: {device()[1]}")


def bands(first, second):
    """Where two screenshots differ: [(top, bottom, left, right, pixels)], rows closer than 4 px taken together."""
    from PIL import Image, ImageChops
    one, other = Image.open(first).convert("RGB"), Image.open(second).convert("RGB")
    if one.size != other.size:
        return None
    mask = ImageChops.difference(one, other).convert("L").point(lambda value: 255 if value else 0)
    found, start, last = [], None, None
    for y in range(mask.height + 1):
        differs = y < mask.height and mask.crop((0, y, mask.width, y + 1)).getbbox() is not None
        if differs:
            start, last = (y if start is None else start), y
        elif start is not None and (y == mask.height or y - last > 3):
            box = mask.crop((0, start, mask.width, last + 1))
            left, _, right, _ = box.getbbox()
            found.append((start, last, left, right - 1, box.histogram()[255]))
            start = None
    return found


def referee(udid, state, label, arguments):
    """The app in the same device booted as a whole Simulator: what the picture should be."""
    assert state == "Shutdown", "shut the device down first"
    bundle = pathlib.Path(next(a for a in arguments if not a.startswith("--") and a.endswith(".app"))).resolve()
    identifier = plistlib.loads((bundle / "Info.plist").read_bytes())["CFBundleIdentifier"]
    point = next((tuple(float(part) for part in a[6:].split(",")) for a in arguments if a.startswith("--tap=")), None)
    against = next((pathlib.Path(a[10:]) for a in arguments if a.startswith("--against=")), None)
    hold = next((float(a[7:]) for a in arguments if a.startswith("--hold=")), 0)
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                      # a label is used once
    known = jobs(udid)
    started = time.time()
    before, boot = boot_with(udid, known, set(known) - {HOME_IDENTIFIER})      # SpringBoard is the home-screen process here
    try:
        status = subprocess.run(SIMCTL + ["bootstatus", udid], capture_output=True, text=True, timeout=900)
        print(f"boot: exit {boot.returncode}; booted fully after {time.time() - started:.0f} s (bootstatus {status.returncode})")
        for command in (["install", udid, str(bundle)], ["launch", udid, identifier]):
            run = subprocess.run(SIMCTL + command, capture_output=True, text=True, timeout=300, env=child_environment(arguments))
            print(f"simctl {command[0]}: exit {run.returncode} {(run.stdout + run.stderr).strip()[:160]}")
        previous, deadline = None, time.time() + 90
        while time.time() < deadline:            # until two screenshots in a row are the same
            time.sleep(3)
            picture, colours = screenshot(udid, out / "device-screen.png")
            if picture and picture == previous:
                break
            previous = picture
        print(f"the device's screen has {colours} colours: {out / 'device-screen.png'}")
        tapped = tap(udid, ROOT / "build" / f"hidtap-{label}", out, *point) if point else None
        differing = bands(out / "device-screen.png", against) if against else None
        if against:
            print(f"against {against}: " + ("sizes differ" if differing is None else "the same, pixel for pixel" if not differing else
                                           f"{sum(band[4] for band in differing)} pixels differ, in {len(differing)} bands of rows"))
            for top, bottom, left, right, pixels in differing or []:
                print(f"   rows {top} to {bottom}, columns {left} to {right}: {pixels} pixels")
        report(out, weigh(udid, before), {"app": str(bundle), "leftOn": "all", "tap": tapped, "against": str(against) if against else None, "differingBands": differing})
        if hold:
            print(f"the whole Simulator stays up for {hold:g} s, or until there is a file {out / 'release'}", flush=True)
            until = time.time() + hold
            while time.time() < until and not (out / "release").exists():
                time.sleep(1)
            print(f"held for {time.time() - until + hold:.0f} s; up for {time.time() - started:.0f} s in all")
    finally:
        subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
        print(f"{NAME}: {device()[1]}")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("create", "boot", "full", "share", "home", "app", "installations", "stream", "preferences", "referee", "tap", "weigh",
                                                "spawn", "shutdown"):
        raise SystemExit(__doc__)
    action = sys.argv[1]
    udid, state = device()
    if action == "create":
        if udid:
            raise SystemExit(f"{NAME} exists: {udid} ({state})")
        udid = subprocess.check_output(SIMCTL + ["create", NAME, "iPhone 18 Pro", RUNTIME], text=True, timeout=300).strip()
        print(f"{NAME}: {udid}")
        return
    if not udid:
        raise SystemExit(f"There is no device called {NAME}; make it with `empty_device.py create`")
    if action == "shutdown":
        if state != "Shutdown":
            subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
        print(f"{NAME}: {device()[1]}")
        return
    if action == "spawn":
        run = subprocess.run(SIMCTL + ["spawn", udid, *sys.argv[2:]], timeout=600)
        raise SystemExit(run.returncode)
    assert len(sys.argv) > 2 and sys.argv[2].replace("-", "").isalnum(), "a label, please"
    if action == "home":
        return home(udid, state, sys.argv[2], sys.argv[3:])
    if action == "app":
        return app(udid, state, sys.argv[2], sys.argv[3:])
    if action == "installations":
        return installations(udid, state, sys.argv[2], sys.argv[3:])
    if action == "stream":
        return stream(udid, state, sys.argv[2], sys.argv[3:])
    if action == "preferences":
        return preferences(udid, state, sys.argv[2])
    if action == "referee":
        return referee(udid, state, sys.argv[2], sys.argv[3:])
    out = ROOT / "evidence" / sys.argv[2]
    out.mkdir(parents=True)                      # a label is used once
    if action == "tap":
        assert state == "Booted" and len(sys.argv) == 5, "tap LABEL X Y, in a booted device"
        tap(udid, ROOT / "build" / f"hidtap-{sys.argv[2]}", out, float(sys.argv[3]), float(sys.argv[4]))
        return
    if action == "weigh":
        report(out, weigh(udid))
        return
    # boot: every job off but the named ones, written where the device's launchd keeps its switches.
    known = jobs(udid)
    keep = set(known) - {HOME_IDENTIFIER} if action == "full" else {"com.apple.backboardd"} if action == "share" else set(sys.argv[3:])
    unknown = keep - set(known)
    assert not unknown, f"no such jobs: {sorted(unknown)}"
    if state != "Shutdown":
        subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
    started = time.time()
    before, boot = boot_with(udid, known, keep)
    time.sleep(12)                               # nothing announces that an empty device has settled
    state = device()[1]
    print(f"boot: exit {boot.returncode} {boot.stderr.strip()[:200]}; state {state} after {time.time() - started:.0f} s; "
          f"{len(known)} jobs known, {len(keep)} left on{'' if action == 'full' else ': ' + str(sorted(keep))}")
    if action == "full":
        try:
            status = subprocess.run(SIMCTL + ["bootstatus", udid], capture_output=True, text=True, timeout=900)
            print(f"booted fully after {time.time() - started:.0f} s: {status.stdout.strip().splitlines()[-1][:120] if status.stdout.strip() else status.returncode}")
        except subprocess.TimeoutExpired:
            print("did not finish booting in 15 minutes")
        report(out, weigh(udid, before), {"jobsKnown": len(known), "leftOn": "all", "state": device()[1]})
        subprocess.run(SIMCTL + ["shutdown", udid], capture_output=True, timeout=300)
        print(f"{NAME}: {device()[1]}")
        return
    if action == "share":
        assert len(sys.argv) > 4, "share LABEL COUNTS PROGRAM [ARG …]"
        return share(udid, out, before, sys.argv[3], sys.argv[4], sys.argv[5:])
    listing = subprocess.run(SIMCTL + ["spawn", udid, "launchctl", "print-disabled", "system"], capture_output=True, text=True, timeout=120)
    switched = len(re.findall(r"=> disabled", listing.stdout))
    print(f"the device's launchd reports {switched} jobs switched off{'' if listing.returncode == 0 else ' (spawn failed: ' + listing.stderr.strip()[:160] + ')'}")
    report(out, weigh(udid, before), {"jobsKnown": len(known), "leftOn": sorted(keep), "state": state, "launchdReportsOff": switched})


if __name__ == "__main__":
    main()
