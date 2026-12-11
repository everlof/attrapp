"""A Simulator device that boots light: which launch jobs it leaves off, written before anything boots it.

A device keeps a list of the launch jobs that are off, and its launchd reads the list at every boot,
whoever boots: simctl, xcodebuild for its tests, Xcode. So a device is made light once, while it is shut
down, and is light from then on for every tool that asks CoreSimulator for it. TODO.md T35 has how that
was found and what was measured.

Two levels. `slim` is a real Simulator, SpringBoard and all, with the 168 jobs off that SimSlim's default
profile switches off (profiles/light-slim.json): 2 to 3 GB where a stock device was 10, and the lab's test
fixture passes in it, typing too. `empty` has almost every job off: what is left on is the handful an app
needs, the status bar's, the log's and the 25 a test needs (location among them), with the lab's home-screen process in
SpringBoard's place (device/homescreen.m): 0.5 to 0.8 GB in a test, and no screens of the
system's own. With `simctl.lightKeyboard`, which is on unless it is turned off, it has the keyboard too:
keys typed in a test reach the app, for about 0.1 GB from boot on and 0.2 GB more while an app types. With
`simctl.lightNotifications`, on in the same way, it has notifications: the two servers SpringBoard runs for
them run in the home-screen process, an app asks for them and gets them as in a whole device, and the
question it asks is answered with `simctl.lightNotificationAnswer` when nobody taps (allow, or deny; anything
else, as the default `ask`, leaves it for a tap). About 5 MB, and 64 MB more once an app uses notifications.
With `simctl.lightLazy` the background services that start only when something asks for them are left on,
not started: launchd starts one when an app asks (accounts and the like), with the scheduler of background
work, SpringBoard's wallpapers and the accessibility interface server kept off (empty_device.on_demand); and the
daemons an app's own frameworks ask for (photos, maps, in-app purchase, health, reminders, calendars, contacts,
the media library, device check, Face ID), which start by themselves or on events in the runtime, are copied
into the device to start only when asked for (empty_device.lazy_copies). With `simctl.lightIdleExit`
the home-screen process ends a daemon that allows it once it has been idle that many seconds, as iOS does
when memory is wanted; launchd starts it again when it is next asked for. The home-screen process takes
SpringBoard's service for the system's alerts and shows the permission questions tccd and locationd ask there,
as SpringBoard does; with `simctl.lightPermissionAnswer` at allow or deny it answers one that nobody taps within
10 seconds so, and with anything else, as the default `ask`, the question waits for a tap as other alerts do.
Every iPhone on iOS 27.2 may be booted empty (EMPTY_FAMILY below, since 6 December 2026); another device that
is asked to be empty is made slim.

This file writes and removes the device's files and keeps a record of what it wrote, in the stand-in's
folder for the device. It boots nothing. When `simctl create` does this, and for which devices, is in
simctl.py; `attrapp light DEVICE LEVEL` does it for one device, and `attrapp update` for every empty device
whose home-screen process is another than the new code's (`renew`).
"""
import base64
import contextlib
import fcntl
import json
import os
from pathlib import Path
import plistlib
import subprocess
import time

import settings
import shared_device

ROOT = settings.ROOT
DEVICES = ROOT / "devices"
SIMULATORS = Path.home() / "Library/Developer/CoreSimulator/Devices"
# Where CoreSimulator keeps a device's own files beside its data, the list of jobs that are off among them.
BOOTED = Path("/private/var/tmp")
SLIM = ROOT / "profiles/light-slim.json"
LEVELS = ("slim", "empty")
# The one runtime a device has been booted light on, at either level. SimSlim's own notes say that a list of
# this kind does not hold on iOS 17 and 18.3; nothing older than 27.2 is installed here to try.
RUNTIME = "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
# What may be booted empty: every iPhone, since the evening of 6 December 2026 (an
# agent's iPhone 17 had been made slim, 4.2 GB against 1.9; agent-experiment-10). The home-screen process asks
# SpringBoard's tables for a model's screen and has every model's cut-out built in. Run empty: the 18 Pro and the
# 17 Pro on 5 December (light-created-empty-iphone17-1), and others on 6 December (TODO T35, "Every model").
EMPTY_FAMILY = ".SimDeviceType.iPhone-"


def empty_model(device_type):
    """Whether a device of that type may be booted empty: an iPhone, whose home screen this process is."""
    return EMPTY_FAMILY in str(device_type)
# What `xcodebuild test` needed left on in the almost-empty device, found one refusal at a time on 5 December 2026
# (each from the device's own launchd.log, which names every service that was asked for in vain, and from what
# xcodebuild said). To install: the install coordinator and installd, LaunchServices, the two container
# managers, and PlugInKit's daemon, which an install over an installed app waits for. For those to work at all:
# notifyd, distnoted, securityd, trustd, tccd, MobileGestalt's helper. Xcode's own way into a device: five of the
# CoreDevice daemons that CoreSimulator writes into a device, and the Instruments hub, without which xcodebuild
# waits for "com.apple.instruments.deviceservice.lockdown" until it is ended. For a UI test: the automation-mode
# writer. The rest were on in a device where the tests pass and were not tried one by one. And locationd, since
# 5 December, for an app that asks where it is and for `simctl location` and `simctl privacy grant
# location` (TODO T37, signals-empty-2): 35 MB once an app asks.
TEST_JOBS = ("com.apple.installcoordinationd", "com.apple.mobile.installd", "com.apple.lsd", "com.apple.containermanagerd",
             "com.apple.containermanagerd.system", "com.apple.pluginkit.pkd",
             "com.apple.notifyd", "com.apple.distnoted.xpc.daemon", "com.apple.securityd", "com.apple.trustd", "com.apple.tccd", "com.apple.mobilegestalt.xpc",
             "com.apple.coredevice.dtappserviced", "com.apple.coredevice.dtdeviceinfod", "com.apple.coredevice.dtuhidd", "com.apple.coredevice.dthidd",
             "com.apple.coredevice.dtconfigurationd", "com.apple.instruments.deviceservice", "com.apple.dt.automationmode-writer",
             "com.apple.gamed", "com.apple.pasteboard.pasted", "com.apple.fontservicesd", "com.apple.TextInput.kbd", "com.apple.FileCoordination",
             "com.apple.locationd")


def simulator(udid):
    """CoreSimulator's own record of a device, or None: its name, deviceType, runtime and state, where 1 is shut down."""
    try:
        record = plistlib.loads((SIMULATORS / udid / "device.plist").read_bytes())
    except (OSError, ValueError):
        return None
    return None if record.get("isDeleted") else record


def switches(udid):
    """The device's own list of the launch jobs that are off."""
    return BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "disabled.plist"


def home_job(udid, tool):
    """Where the lab's home-screen process is a launch job of the device: its launchd loads this folder beside the runtime's."""
    return SIMULATORS / udid / "data/Library/LaunchDaemons" / f"{tool.HOME_IDENTIFIER}.plist"


def state(udid):
    """What was written for the device and when, or None for a device this has not made light."""
    try:
        return json.loads((DEVICES / udid / "light.json").read_text())
    except (OSError, ValueError):
        return None


def listed():
    """The devices that are light by this file's doing and still exist: (UDID, name, record)."""
    found = []
    for path in sorted(DEVICES.glob("*/light.json")):
        device, record = simulator(path.parent.name), state(path.parent.name)
        if device and record:
            found.append((path.parent.name, device.get("name"), record))
    return found


def slim_jobs():
    """The labels a slim device leaves off."""
    return sorted({label for labels in json.loads(SLIM.read_text())["off"].values() for label in labels})


@contextlib.contextmanager
def held(udid):
    """One apply or remove at a time for a device, across processes: the stand-in's `create` and the recorder, which makes
    light what was made around the stand-in, can both come to one new device, and each takes back the other's files.
    A lock file of its own, beside simctl's: its callers may hold that one, and flock does not nest in one process."""
    (DEVICES / udid).mkdir(parents=True, exist_ok=True)
    with (DEVICES / udid / ".light.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def apply(udid, level, unless_light=False):
    """Write what makes the device boot at that level. It has to be shut down: its launchd reads the list at boot.

    Returns the record that is kept: the level it got, which is slim where empty was asked of a device that
    has not been booted empty, how many jobs are off, and one sentence for whoever made the device. With
    unless_light, a device that is light already is left as it is, and None is returned.
    """
    with held(udid):
        if unless_light and state(udid):
            return None
        return _apply_held(udid, level)


def _apply_held(udid, level):
    if level not in LEVELS:
        raise ValueError(f"a light device is one of {', '.join(LEVELS)}, not {level}")
    device = simulator(udid)
    if not device:
        raise ValueError(f"CoreSimulator has no device {udid}")
    if device.get("state") != 1:
        raise ValueError(f"{device.get('name')} is not shut down; a device's list of jobs is read when it boots")
    if device.get("runtime") != RUNTIME:
        raise ValueError(f"{device.get('name')} runs {str(device.get('runtime')).rsplit('.', 1)[-1]}; only iOS 27.2 has been booted light")
    asked = level
    if level == "empty" and not empty_model(device.get("deviceType")):
        level = "slim"
    keyboard = level == "empty" and bool(settings.value("simctl.lightKeyboard"))
    notifications = level == "empty" and bool(settings.value("simctl.lightNotifications"))
    lazy = level == "empty" and bool(settings.value("simctl.lightLazy"))
    # An Apple Watch's companions only with simctl.lightWatch: none is paired, and they were some 0.4 GB (TODO T45).
    watch = bool(settings.value("simctl.lightWatch"))
    idle_exit = int(settings.value("simctl.lightIdleExit")) if level == "empty" else 0
    answer = str(settings.value("simctl.lightPermissionAnswer") or "none") if level == "empty" else None
    _remove(udid)
    # What this call writes, and the list somebody else had made: a write that fails half way takes the rest away again
    # and puts that list back, so that the device is whole, as `create` then says, and not half light with no record
    # that `attrapp light … off` could undo (review of 6 December, partial-apply.json).
    written, before = [], switches(udid).read_bytes() if switches(udid).exists() else None
    # The list as it was is kept before the first file is written: a process ended between the writes, where no except
    # runs, left the home-screen job and SpringBoard off with no record, and `off` then took the job away and left
    # SpringBoard off, a device with no home screen at all (review of 10 December). `_remove` puts it back from here.
    _write(pending(udid), (json.dumps(dict(since=time.time(), previousSwitches=_encoded(before))) + "\n").encode())
    try:
        made = _apply(udid, level, asked, keyboard, notifications, lazy, idle_exit, answer, written, watch, before)
    except BaseException:
        for path in reversed(written):
            path.unlink(missing_ok=True)
        if before is not None:
            _write(switches(udid), before)
        pending(udid).unlink(missing_ok=True)
        raise
    pending(udid).unlink(missing_ok=True)
    return made


def _apply(udid, level, asked, keyboard, notifications, lazy, idle_exit, answer, written, watch=True, before=None):
    """The writing of `apply`; every file it writes goes into `written` before it is written."""
    switches(udid).parent.mkdir(parents=True, exist_ok=True)
    if level == "slim":
        off = {label: True for label in slim_jobs()}
        said = (f"{len(off)} background jobs of iOS are off, among them Siri, iCloud, push, StoreKit, widgets, Spotlight and Health"
                + ("; it is not almost empty, which only an iPhone on iOS 27.2 can be" if asked == "empty" else ""))
    else:
        tool = shared_device.lab()
        folder = DEVICES / udid
        folder.mkdir(parents=True, exist_ok=True)
        job = home_job(udid, tool)
        job.parent.mkdir(parents=True, exist_ok=True)
        written.append(job)
        _write(job, plistlib.dumps({
            "Label": tool.HOME_IDENTIFIER, "Program": str(shared_device.home_screen(tool)), "RootedSimulatorPath": True, "ProgramArguments": ["SpringBoard"],
            "MachServices": {name: True for name in (*tool.SHELL_SERVICES, *([tool.KEYBOARD_SERVICE] if keyboard else []),
                                                     *(tool.NOTIFICATION_SERVICES if notifications else ()), tool.ALERT_SERVICE)},
            "RunAtLoad": True, "POSIXSpawnType": "App",
            # HOMESCREEN_ONE_APP: one app in front at a time, the one before it in the background, as on an iPhone.
            "EnvironmentVariables": {"HOMESCREEN_CONTROL": str(switches(udid).with_name("attrapp.sock")), "HOMESCREEN_HEAVY": str(settings.value("simctl.sharedHeavy")),
                                     "HOMESCREEN_ONE_APP": "1",
                                     **({"HOMESCREEN_KEYBOARD": "1"} if keyboard else {}),
                                     **({"HOMESCREEN_NOTIFICATIONS": "1", "HOMESCREEN_NOTIFICATION_ANSWER": str(settings.value("simctl.lightNotificationAnswer"))}
                                        if notifications else {}),
                                     **({"HOMESCREEN_IDLE_EXIT": str(idle_exit)} if idle_exit > 0 else {}), "HOMESCREEN_ALERTS": answer},
            "StandardOutPath": str(folder / "home.ndjson"), "StandardErrorPath": str(folder / "home-stderr.txt")}, fmt=plistlib.FMT_XML))
        keep = {*tool.APP_JOBS, *tool.STATUS_JOBS, *tool.LOG_JOBS, *TEST_JOBS, tool.HOME_IDENTIFIER, *(tool.KEYBOARD_JOBS if keyboard else ()),
                *(tool.NOTIFICATION_JOBS if notifications else ()), *(tool.on_demand(udid, events=False, asked=False) if lazy else ())}
        if lazy and not watch:                       # the launcher is among the jobs left on to be asked for
            keep -= set(tool.WATCH_LAUNCHER)
        for label, copy in (tool.lazy_copies(besides=keep) if lazy else {}).items():
            written.append(job.parent / f"{label}.plist")
            _write(job.parent / f"{label}.plist", plistlib.dumps(copy, fmt=plistlib.FMT_XML))
            keep.add(label)
        # A device that has not booted yet has only the runtime's jobs; the ones CoreSimulator writes into it at its
        # first boot are not in the list then and are on, which is what a test needs of them. A device made light again
        # after it has booted, by `renew` or `attrapp light`, has them in its own folder, and they stay on there as well:
        # CoreDevice's daemons for Xcode's pasteboard, app icons and simulated location, which start only when asked.
        own = set()
        for path in job.parent.glob("*.plist"):
            try:
                own.add(plistlib.loads(path.read_bytes()).get("Label"))
            except (OSError, ValueError):
                continue
        off = {label: label not in keep and label not in own for label in tool.jobs(udid)}
        told = str(settings.value("simctl.lightNotificationAnswer"))
        said = (f"almost nothing of iOS runs in it: {sum(off.values())} jobs are off and the lab's home-screen process is in SpringBoard's place. "
                + ("Keys typed in a test reach the app; none of the system's own screens are there" if keyboard
                   else "It has no keyboard, so nothing can be typed, and none of the system's own screens")
                + ((f". An app's notifications reach it, and its question to send them is answered {told} when nobody taps" if told in ("allow", "deny")
                    else ". An app's notifications reach it, and its question to send them waits for a tap") if notifications
                   else ". Notifications do not reach an app")
                + (". Background services start when an app asks for them" if lazy else "")
                + (f" and end when they have been idle {idle_exit} s" if lazy and idle_exit > 0 else
                   f". Idle background services end after {idle_exit} s" if idle_exit > 0 else "")
                + (f". Questions for contacts, photos, calendars and location are answered {answer} when nobody taps" if answer in ("allow", "deny")
                   else ". Questions for contacts, photos, calendars and location wait for a tap"))
    written.append(switches(udid))
    _write(switches(udid), plistlib.dumps(off))
    record = dict(level=level, asked=asked, since=time.time(), jobsOff=sum(off.values()), said=said)
    # Keep the original bytes across successful applies too, including a change from one light level to another.
    record["previousSwitches"] = _encoded(before)
    if level == "empty":
        record["keyboard"] = keyboard
        record["notifications"] = notifications
        record["lazy"], record["idleExit"], record["permissionAnswer"] = lazy, idle_exit, answer
        record["watch"] = watch
    _keep(udid, record)
    return record


def pending(udid):
    """Where `apply` keeps the list a device had before it, while it writes: there only until its record is kept."""
    return DEVICES / udid / "light-pending.json"


def _encoded(before):
    return base64.b64encode(before).decode("ascii") if before is not None else None


def _write(path, data):
    """A file whole or not at all: launchd reads these at boot, and a process ended half way must not leave half a list."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_bytes(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _keep(udid, record):
    """The record of what was written, last of all, whole or not at all."""
    (DEVICES / udid).mkdir(parents=True, exist_ok=True)
    _write(DEVICES / udid / "light.json", (json.dumps(record, indent=2) + "\n").encode())


def made_with(udid, tool):
    """The home-screen process the device's job names, as a path; None where it has no job."""
    try:
        return plistlib.loads(home_job(udid, tool).read_bytes()).get("Program")
    except (OSError, ValueError):
        return None


def renew(udids=None):
    """Every empty device whose job names another home-screen process than this code's made light again with this code's,
    as `attrapp light DEVICE empty` makes it: what `attrapp update` does once the new code is in place (update.settled).

    A device's job names the build that was current when it was made light, and the device runs that one at every boot,
    whoever boots it, so a fix to the home-screen process reached new devices only (TODO T77). A device that is booted
    is left as it runs, as its list may only be written while it is shut down: it is `waiting`. With `udids`, those
    devices only. Returns the build (`home`, None where no device is empty), the devices `renewed`, `waiting` and
    `failed`, and a sentence for whoever updated."""
    empty = [(udid, name, record) for udid, name, record in listed() if record.get("level") == "empty" and (udids is None or udid in udids)]
    done = dict(home=None, renewed=[], waiting=[], failed=[])
    if not empty:
        return dict(done, said="")
    tool = shared_device.lab()
    done["home"] = str(shared_device.home_screen(tool))   # built here once, before any device is written
    for udid, name, record in empty:
        if made_with(udid, tool) == done["home"]:
            continue
        if (simulator(udid) or {}).get("state") != 1:
            done["waiting"].append(dict(udid=udid, name=name))
            continue
        try:
            apply(udid, record.get("asked") or record["level"])
            done["renewed"].append(dict(udid=udid, name=name))
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as error:
            done["failed"].append(dict(udid=udid, name=name, error=str(error)[:300]))
    said = []
    if done["renewed"]:
        said.append(f"{len(done['renewed'])} light devices have this copy's home-screen process from their next boot: "
                    + ", ".join(device["name"] for device in done["renewed"]) + ".")
    for device in done["waiting"] + done["failed"]:
        said.append(f"{device['name']} keeps the home-screen process it has" + (" while it is booted" if device in done["waiting"] else "")
                    + f"; once it is shut down, `attrapp light {device['udid']} empty` gives it this copy's.")
    return dict(done, said=" ".join(said))


def remove(udid):
    """Take away what `apply` wrote, so that the device boots as a whole Simulator again. True when there was something.

    Only what this file wrote: a list that somebody else made, SimSlim for one, is left where it is. The lab's home-screen
    job and its copies of jobs are the lab's whatever the record says, and go also where the record is missing.
    """
    with held(udid):
        return _remove(udid)


def _remove(udid):
    record, unfinished = state(udid), _pending(udid)
    if not record and not unfinished:
        return _remove_lab_jobs(udid)
    device = simulator(udid)
    if device and device.get("state") != 1:
        raise ValueError(f"{device.get('name')} is not shut down; shut it down before its list of jobs is taken away")
    # An apply that was ended before its record was kept wrote some of its files: the list it found is in its own file,
    # and what it wrote may be either level's, so the lab's jobs go as well.
    previous = (unfinished or record).get("previousSwitches")
    if previous is not None:
        original = base64.b64decode(previous, validate=True)
        switches(udid).parent.mkdir(parents=True, exist_ok=True)
        _write(switches(udid), original)
    else:
        switches(udid).unlink(missing_ok=True)
    if unfinished:
        _remove_lab_jobs(udid)
    elif record.get("level") == "empty":
        lab = shared_device.lab()
        home_job(udid, lab).unlink(missing_ok=True)
        for copy in home_job(udid, lab).parent.glob(f"{lab.LAZY_LABEL}*.plist"):
            copy.unlink()                            # a whole boot would find two jobs for one service
    (DEVICES / udid / "light.json").unlink(missing_ok=True)
    pending(udid).unlink(missing_ok=True)
    return True


def _pending(udid):
    """What an apply that was ended half way kept of the device's list before it wrote, or None."""
    try:
        found = json.loads(pending(udid).read_text())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and "previousSwitches" in found else None


def _remove_lab_jobs(udid):
    """The lab's home-screen job and its copies of jobs, where no record says the device is light. True when there were."""
    lab = shared_device.lab()
    found = [home_job(udid, lab), *home_job(udid, lab).parent.glob(f"{lab.LAZY_LABEL}*.plist")]
    found = [path for path in found if path.exists()]
    for path in found:
        path.unlink()
    return bool(found)
