#!/usr/bin/env python3
"""A clock of its own for an app in a Simulator: the wall clock moved, run faster or stopped, and the time zone set (TODO T51).

    clock_device.py build LABEL             attrapp's clock library (experiments/clock/attrapp-clock.m), built for the iOS
                                            Simulator, into build/clock-LABEL. Boots nothing
    clock_device.py set DEVICE [--app=BUNDLE] [WHAT …]
                                            changes the clock of a booted Simulator device, the lab's or anybody's, and
                                            says what it is now; without WHAT it only says. WHAT is any of:
                                              now 2027-03-28T01:59:50   the clock shows that, in the time zone the device
                                                                        is left with (or with an offset: …+01:00, …Z)
                                              shift +1d | -90m | +1h30m the clock moved by that much (s, m, h, d, w)
                                              rate 60 | 0.5 | 0         the clock runs that many times as fast; 0 stops it
                                              zone Europe/Stockholm     the time zone; `zone mac` gives the Mac's back
                                              reset                     the Mac's clock and time zone again
                                            With --app, for that app only; without, for every app with the library in
                                            the device. The newest build of the library is put where the device's home
                                            screen puts it into every app it opens from then on (a device of attrapp's);
                                            elsewhere an app gets it with SIMCTL_CHILD_DYLD_INSERT_LIBRARIES at launch.
                                            Boots nothing; `attrapp clock` is meant to be this
    clock_device.py run LABEL LIBRARY FIXTURE [--fetch=URL]
                                            boot the lab's almost-empty device "SIMULACRUM CLOCK", install FIXTURE's app (a
                                            build of experiments/clock/app by `xctest_device.py build`), see what the device
                                            itself does with the time as built, then open the app with build LIBRARY's
                                            library and change the clock a step at a time, and show which replacement moves
                                            which clock. What the app said after each step, a picture of the screen, what
                                            the status bar shows (the device's clock, given by its home-screen process),
                                            the app's log and the device's weight go to evidence/LABEL; the device is shut
                                            down again. URL is fetched over https with the clock a year ahead
    clock_device.py tests LABEL LIBRARY FIXTURE
                                            the app's UI tests through `xcodebuild test-without-building` in the same
                                            device: one app's time zone from its environment, without the library, and the
                                            change to summer time in Stockholm seen with the library, which the test puts
                                            into the app it launches

Real first. An app in a Simulator reads the Mac's clock from the kernel and the Mac's time zone from the link
/etc/localtime, and nothing in a device can move either for one app: the library answers the wall clock in the app and
puts the time zone into its TZ, where Foundation and the C library look first. What a phone posts when the time changes
is posted by the frameworks themselves: this tool posts the device's own Darwin notifications after the state, and
UIKit and CoreFoundation do the rest (experiments/clock/attrapp-clock.m says what was read where).

The state is kept in the device, in the file Library/attrapp/clock.json of its data folder, and dev.attrapp.clock is
posted in the device when it changes:
    {"device": {"offset": SECONDS, "anchor": UNIX SECONDS, "rate": 1.0, "zone": "Europe/Stockholm"}, "apps": {BUNDLE: {...}},
     "launchd": "Europe/Stockholm"}
    moved(real) = real + offset + (rate - 1) * (real - anchor)
Not in notify states, as the phone's state is: notifyd forgets a name's state when no process has it registered, and
until an app with the library runs, nobody has these. A time zone for every app is also set in the device's launchd as
TZ, which every process launched afterwards gets, with or without the library; "launchd" says which, so that the
library can tell it from a TZ the app was given itself.
"""
import datetime
import json
import math
import os
import pathlib
import plistlib
import re
import subprocess
import sys
import threading
import time
import zoneinfo

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
LIBRARY = "attrapp-clock.dylib"
BASE = "dev.attrapp.clock"
# A lab device of its own, made like xctest_device's almost-empty one, so that a journey here need not wait for the
# other journeys, which hold theirs for as long as they run.
DEVICE = "SIMULACRUM CLOCK"
# What a phone posts when its clock or time zone changes, and what the frameworks listen for: the C library's
# settimeofday posts clock_set, notifyd posts timezone when the link /etc/localtime changes, and SpringBoard posts
# SignificantTimeChangeNotification, which UIKit registers for in every app.
DARWIN = dict(clock="com.apple.system.clock_set", zone="com.apple.system.timezone", significant="SignificantTimeChangeNotification")
UNITS = dict(s=1, m=60, h=3600, d=86400, w=7 * 86400)
MOST_RATE = 1_000_000
UNSET = dict(set=False, offset=0.0, anchor=0, rate=1.0, zone=None)
WALL = ("Date()", "Date.now", "NSDate()", "CFAbsoluteTimeGetCurrent", "gettimeofday", "time", "clock_gettime(REALTIME)",
        "clock_gettime_nsec_np(REALTIME)", "TimelineView")
# Each monotonic reader of the app and the Mac's clock that it is: an app in a Simulator has the Mac's kernel.
MONOTONIC = {"systemUptime": time.CLOCK_UPTIME_RAW, "CACurrentMediaTime": time.CLOCK_UPTIME_RAW, "mach_absolute_time": time.CLOCK_UPTIME_RAW,
             "clock_gettime(UPTIME_RAW)": time.CLOCK_UPTIME_RAW, "SuspendingClock": time.CLOCK_UPTIME_RAW,
             "clock_gettime(MONOTONIC_RAW)": time.CLOCK_MONOTONIC_RAW, "ContinuousClock": time.CLOCK_MONOTONIC_RAW,
             "clock_gettime(MONOTONIC)": time.CLOCK_MONOTONIC}
REPLACEMENTS = ("clock_gettime", "gettimeofday", "time", "clock_gettime_nsec_np", "dispatch_walltime", "pthread_cond_timedwait")
FETCH = "https://www.apple.com/library/test/success.html"
FETCH_AGAIN = "dev.scratch.simulacrum.clock.fetch"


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
    folder = ROOT / "build" / f"clock-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator",
                           "-dynamiclib", "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation",
                           str(HERE / "clock" / "attrapp-clock.m"), "-o", str(folder / LIBRARY)],
                          capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr)
    say(f"clang exited {made.returncode}; build/clock-{label}")
    return made.returncode


def newest():
    """The newest build of the library, built now if there is none or its source is newer."""
    builds = sorted((ROOT / "build").glob(f"clock-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    if builds and builds[-1].stat().st_mtime >= (HERE / "clock" / "attrapp-clock.m").stat().st_mtime:
        return builds[-1]
    label = time.strftime("auto-%Y%m%d-%H%M%S")
    if build(label):
        raise RuntimeError(f"the clock library did not build; build/clock-{label}/build.txt says why")
    return ROOT / "build" / f"clock-{label}" / LIBRARY


def in_apps(udid, library=None):
    """The library where the device's home-screen process puts it into every app it opens, or what to do where the
    home screen is not attrapp's."""
    return xctest.into_apps(udid, library or newest())


def placed(udid):
    """The link `in_apps` leaves in the device."""
    return xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY


# The words.

def seconds(text):
    """+1d, -90m, +1h30m, 45s: seconds, signed."""
    found = re.fullmatch(r"([+-]?)((?:\d+(?:\.\d+)?[smhdw])+)", text or "")
    if not found:
        raise ValueError(f"{text!r} is not a shift such as +1d, -90m, +1h30m or 45s")
    total = sum(float(number) * UNITS[unit] for number, unit in re.findall(r"(\d+(?:\.\d+)?)([smhdw])", found.group(2)))
    return -total if found.group(1) == "-" else total


def zone_name(text):
    if text in ("mac", "none"):
        return None
    if not text or not text.isascii():
        raise ValueError(f"{text!r} is not a time zone such as Europe/Stockholm")
    try:
        zoneinfo.ZoneInfo(text)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"{text!r} is no time zone the Mac knows, such as Europe/Stockholm or America/New_York") from None
    return text


def moment(text):
    """2027-03-28T01:59:50, 2027-03-28 (midnight), with or without an offset or Z: a datetime, naive when no offset."""
    try:
        return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise ValueError(f"{text!r} is not a time such as 2027-03-28T01:59:50 or 2027-03-28T01:59:50+01:00") from None


def parse(words):
    """WHAT … as (what, value) steps, in the order given."""
    steps, words = [], list(words)
    while words:
        word = words.pop(0)
        given = words.pop(0) if words and word in ("now", "shift", "rate", "zone") else None
        if word == "now":
            steps.append(("now", moment(given)))
        elif word == "shift":
            steps.append(("shift", seconds(given)))
        elif word == "rate":
            try:
                rate = float(given)
            except (TypeError, ValueError):
                rate = -1
            if not 0 <= rate <= MOST_RATE:
                raise ValueError(f"rate takes a number from 0 (stopped) to {MOST_RATE:g}")
            steps.append(("rate", round(rate, 3)))
        elif word == "zone":
            steps.append(("zone", zone_name(given)))
        elif word == "reset":
            steps.append(("reset", None))
        else:
            raise ValueError(f"{word!r} is none of: now TIME, shift +1d, rate N, zone NAME|mac, reset")
    return steps


# The state.

def state_file(udid):
    return xctest.SIMULATORS / udid / "data/Library/attrapp/clock.json"


def load(udid):
    """The whole file: {"device": entry, "apps": {bundle: entry}}, or {} when nothing is set."""
    try:
        found = json.loads(state_file(udid).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def from_entry(entry):
    if not isinstance(entry, dict):
        return dict(UNSET)
    return dict(set=True, offset=float(entry.get("offset", 0)), anchor=int(entry.get("anchor", 0)), rate=float(entry.get("rate", 1)),
                zone=entry.get("zone") or None)


def held(udid, app=None):
    """What the device holds for every app, or what one app sees: its own entry, or else the device's."""
    whole = load(udid)
    own = (whole.get("apps") or {}).get(app) if app else None
    return dict(from_entry(own if own else whole.get("device")), perApp=bool(own))


def moved(state, real):
    """The clock the state gives at a real time, in Unix seconds."""
    if not state["set"]:
        return real
    return real + state["offset"] + (state["rate"] - 1) * (real - state["anchor"])


def latest(udid, real):
    """The latest time that a clock in the device shows at the real time REAL, in Unix seconds: the one for every app,
    an app's own, or the Mac's."""
    whole = load(udid)
    return max([real] + [moved(from_entry(each), real) for each in [whole.get("device"), *(whole.get("apps") or {}).values()]])


def local(when, zone):
    """A naive local time in a zone (None: the Mac's) as Unix seconds."""
    if when.tzinfo:
        return when.timestamp()
    if zone:
        return when.replace(tzinfo=zoneinfo.ZoneInfo(zone)).timestamp()
    return time.mktime((*when.timetuple()[:8], -1)) + when.microsecond / 1e6


def apply(state, steps, real):
    """The state after the steps, at a real time: the clock keeps running from where it was unless told otherwise."""
    state = {key: state[key] for key in UNSET}
    after_reset = steps[max((i for i, (what, _) in enumerate(steps) if what == "reset"), default=-1) + 1:]
    zones = [value for what, value in after_reset if what == "zone"]
    final_zone = zones[-1] if zones else None if len(after_reset) < len(steps) else state["zone"]
    for what, value in steps:
        shown, rate = moved(state, real), state["rate"]
        if what == "reset":
            state = dict(UNSET)
            continue
        if what == "zone":
            state = dict(state, set=True, zone=value)
            continue
        if what == "now":
            shown = local(value, final_zone)
        elif what == "shift":
            shown += value
        elif what == "rate":
            rate = value
        # The anchor is a whole second; the offset puts the clock where it is to be at `real`.
        anchor = math.floor(real)
        state = dict(state, set=True, rate=rate, anchor=anchor, offset=round(shown - anchor - rate * (real - anchor), 3))
    if not state["zone"] and abs(state["offset"]) < 0.001 and state["rate"] == 1:
        state = dict(UNSET)
    return state


def describe(state, real):
    shown = moved(state, real)
    zone = state["zone"]
    when = datetime.datetime.fromtimestamp(round(shown), zoneinfo.ZoneInfo(zone) if zone else None)
    when = when if zone else when.astimezone()
    return dict(clock="moved" if state["set"] and (state["offset"] or state["rate"] != 1) else "the Mac's", now=when.isoformat(timespec="seconds"),
                rate=state["rate"], zone=zone or "the Mac's", offsetSeconds=round(shown - real, 3), perApp=state.get("perApp", False))


# The device.

def booted(device):
    """The UDID of the booted Simulator device of that UDID or name."""
    listing = json.loads(subprocess.check_output(xctest.SIMCTL + ["list", "devices", "-j"], timeout=180))
    found = [each for group in listing["devices"].values() for each in group if device in (each["udid"], each["name"])]
    running = [each for each in found if each["state"] == "Booted"]
    if not found:
        raise ValueError(f"no Simulator device is called {device}")
    if not running:
        raise ValueError(f"{device} is not booted. The clock's state is the device's own, so it has to be running; "
                         f"a device that attrapp serves has none of its own yet")
    if len(running) > 1:
        raise ValueError(f"{len(running)} booted devices are called {device}; give its UDID")
    return running[0]["udid"]


def notifyutil(udid, *arguments):
    done = xctest.simctl("spawn", udid, "notifyutil", *arguments, limit=60)
    if done.returncode:
        raise RuntimeError(f"notifyutil in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
    return done.stdout


def write(udid, state, app=None, posts=()):
    """The state written into the device and dev.attrapp.clock posted; a time zone for every app also set in the device's
    launchd; then, once those have returned, the device's own notifications posted, so that the library has the new
    state before the frameworks read the clock again."""
    whole = load(udid)
    entry = {key: state[key] for key in ("offset", "anchor", "rate", "zone")} if state["set"] else None
    if app:
        apps = dict(whole.get("apps") or {})
        apps.pop(app, None)
        whole["apps"] = dict(apps, **({app: entry} if entry else {}))
    else:
        whole.pop("device", None)
        whole.update({"device": entry} if entry else {})
        # The zone given to the device's launchd, so that the library can tell it from an app's own TZ.
        whole.pop("launchd", None)
        whole.update({"launchd": entry["zone"]} if entry and entry["zone"] else {})
    path = state_file(udid)
    path.parent.mkdir(parents=True, exist_ok=True)
    spare = path.with_suffix(".writing")
    spare.write_text(json.dumps(whole, indent=1, sort_keys=True) + "\n")
    os.replace(spare, path)
    notifyutil(udid, "-p", BASE)
    if not app and "zone" in posts:
        zone = state["zone"] if state["set"] else None
        done = xctest.simctl("spawn", udid, "launchctl", *(["setenv", "TZ", zone] if zone else ["unsetenv", "TZ"]), limit=60)
        if done.returncode:
            raise RuntimeError(f"launchctl in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
    if posts:
        notifyutil(udid, *[part for name in posts for part in ("-p", DARWIN[name])])
    # CFNetwork in an app records until a date by the app's own clock, so a recording of attrapp's in the device is
    # dated again to reach the clocks as they are now.
    import network_device
    network_device.redate(udid)


def change(device, words, app=None, library=None, place=True):
    """`attrapp clock DEVICE [WHAT …]`: the changes, then what the device holds. With `app`, that app's own clock. The
    library (`library`, or the newest build) is put where the device's home screen puts it into every app it opens,
    unless `place` is false; an app that is running has to be opened again to get it."""
    steps = parse(words)
    udid = booted(device)
    before = held(udid, app)
    if not steps:
        return dict(device=udid, app=app, now=describe(before, time.time()))
    real = time.time()
    after = apply(before, steps, real)
    clock_moved = abs(moved(after, real) - moved(before, real)) > 0.5 or after["rate"] != before["rate"]
    zone_changed = after["zone"] != before["zone"]
    posts = [name for name, wanted in (("clock", clock_moved), ("zone", zone_changed), ("significant", clock_moved or zone_changed)) if wanted]
    write(udid, after, app, posts)
    done = dict(device=udid, app=app, changed=[dict(what=what, value=str(value) if value is not None else None) for what, value in steps], posted=posts,
                now=describe(held(udid, app), time.time()))
    if place:
        done["library"] = in_apps(udid, library)
    return done


# The journey.

def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/clock/app` first"
    return app


def said_path(udid, bundle):
    container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
    return pathlib.Path(container) / "Documents/clock.json" if container else None


def said(udid, bundle):
    """What the app wrote last, with what its clocks were by the Mac's clocks: `skew` is how far each reader is from
    the clock it should be, in seconds. The file's own modification time is the real wall clock, set by the kernel."""
    path = said_path(udid, bundle)
    try:
        text, written = path.read_text(), path.stat().st_mtime
    except (AttributeError, OSError):
        return None
    try:
        found = json.loads(text)
    except ValueError:
        return None
    since = time.time() - written
    skew = {}
    for name, value in found.get("readers", {}).items():
        if name in MONOTONIC:
            skew[name] = round(value - (time.clock_gettime(MONOTONIC[name]) - since), 2)
        elif name != "TimelineView":
            skew[name] = round(value - written, 2)
    found["skew"], found["writtenAt"] = skew, written
    return found


def launch(udid, bundle, library=None, extra=None, arguments=()):
    environment = dict(os.environ, **{f"SIMCTL_CHILD_{key}": value for key, value in (extra or {}).items()})
    if library:
        environment["SIMCTL_CHILD_DYLD_INSERT_LIBRARIES"] = str(library)
    path = said_path(udid, bundle)
    if path:
        path.unlink(missing_ok=True)
    began = time.time()
    launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle, *arguments], env=environment,
                              capture_output=True, text=True, timeout=120)
    assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
    assert until(lambda: (said(udid, bundle) or {}).get("readers"), 60), "the app wrote nothing"
    return round(time.time() - began, 1)


def checked(now, expected, before=None):
    """Whether what the app said meets every expectation: the start of a label (date, day, told, fetch), the time zone's
    identifier, offset (seconds from GMT) and summer time, each count grown by at least so many since `before`, or a
    reader's skew near a value."""
    if not now:
        return False
    zone = now.get("timeZone", {})
    for key, value in expected.items():
        if key == "counts":
            if any(now["counts"].get(name, 0) - (before or {}).get(name, 0) < least for name, least in value.items()):
                return False
        elif key == "skew":
            if any(abs(now["skew"].get(name, 1e12) - near) > tolerance for name, (near, tolerance) in value.items()):
                return False
        elif key == "zone":
            if zone.get("identifier") != value:
                return False
        elif key == "offset":
            if zone.get("secondsFromGMT") != value:
                return False
        elif key == "summer":
            if zone.get("summer") != value:
                return False
        elif not str(now.get(key, "")).startswith(value):
            return False
    return True


def bar_clocks(out):
    """What the device's home-screen process gave its status bar each time the clock changed (homescreen.m)."""
    return [detail for _, detail in xctest.tool.said(out / "home.ndjson", "status bar clock")]


def bar_shows(bar, app):
    """Whether the status bar's time, h:mm or hh:mm as the device's language writes it, is the minute of the app's
    clock (its date, YYYY-MM-DD HH:MM:SS) or the one before, which it was a moment earlier."""
    shown = re.fullmatch(r"(\d{1,2}):(\d{2})", str((bar or {}).get("time", "")).strip())
    read = re.match(r"\d{4}-\d{2}-\d{2} (\d{2}):(\d{2})", str((app or {}).get("date", "")))
    if not shown or not read:
        return False
    return (int(read[1]) % 12 * 60 + int(read[2]) - int(shown[1]) % 12 * 60 - int(shown[2])) % 720 in (0, 1)


def step(out, udid, bundle, index, planned, record, dylib, limit=40):
    started, words, expected = time.time(), planned.get("words", []), planned["expect"]
    before = (said(udid, bundle) or {}).get("counts", {})
    entry = dict(step=index, words=words, expected=expected, countsBefore=before)
    record.append(entry)
    bars = len(bar_clocks(out))
    if words:
        entry["set"] = change(udid, words, library=dylib)
        # The status bar is given the device's clock as the change is posted, a moment before the app reads it.
        entry["bar"] = bar_clocks(out)[-1] if until(lambda: len(bar_clocks(out)) > bars, 15) else None
    if planned.get("fetch"):
        notifyutil(udid, "-p", FETCH_AGAIN)
    entry["seen"] = until(lambda: checked(said(udid, bundle), expected, before), limit)
    entry["seconds"] = round(time.time() - started, 1)
    entry["app"] = said(udid, bundle)
    picture = out / f"step-{index}.png"
    xctest.simctl("io", udid, "screenshot", str(picture), limit=60)
    entry["picture"] = picture.name
    app = entry["app"] or {}
    if words and "rate" not in words:                # a clock run faster is minutes on by the time the app is read
        entry["barShows"] = bar_shows(entry["bar"], app)
    say(f"{index} {' '.join(words) or '(waiting)'}: {'seen' if entry['seen'] else 'NOT seen'} in {entry['seconds']} s; "
        f"{app.get('date')} {app.get('day')}; {app.get('zone')}; {app.get('told')}; {app.get('fetch')}"
        + (f"; the status bar {(entry['bar'] or {}).get('time')!r}" if words else ""))
    if planned.get("then"):
        time.sleep(planned["then"])                  # the clock left to run
    return entry


def as_built(out, udid, bundle, result):
    """What the device and the frameworks do with the time with nothing in the app."""
    result["asBuilt"] = found = dict(launchSeconds=launch(udid, bundle))
    found["atLaunch"] = said(udid, bundle)
    say("as built:", found["atLaunch"]["date"], found["atLaunch"]["zone"], "TZ", repr(found["atLaunch"]["environmentTZ"]))
    found["posted"] = []
    for name in ("zone", "clock", "significant"):
        before = said(udid, bundle)["counts"]
        notifyutil(udid, "-p", DARWIN[name])
        until(lambda: said(udid, bundle)["counts"] != before, 8)
        time.sleep(1)                                # other notifications of the same post, if any
        after = said(udid, bundle)["counts"]
        found["posted"].append(dict(darwin=DARWIN[name], told={key: after.get(key, 0) - before.get(key, 0) for key in set(after) | set(before)
                                                              if after.get(key, 0) != before.get(key, 0)}))
        say(f"  {DARWIN[name]}: the app was told {found['posted'][-1]['told']}")
    # One app's time zone, as POSIX gives it: TZ in its environment.
    found["tzLaunch"] = dict(launchSeconds=launch(udid, bundle, extra=dict(TZ="Asia/Tokyo")))
    found["tzLaunch"]["app"] = said(udid, bundle)
    say("  TZ=Asia/Tokyo at launch:", found["tzLaunch"]["app"]["zone"])
    # Every app's, through the device's launchd.
    setenv = xctest.simctl("spawn", udid, "launchctl", "setenv", "TZ", "America/New_York", limit=60)
    found["launchctl"] = dict(exit=setenv.returncode, said=(setenv.stdout + setenv.stderr).strip()[:300])
    xctest.simctl("terminate", udid, bundle, limit=60)
    found["launchctl"]["launchSeconds"] = launch(udid, bundle)
    found["launchctl"]["app"] = said(udid, bundle)
    found["launchctl"]["getenv"] = xctest.simctl("spawn", udid, "launchctl", "getenv", "TZ", limit=60).stdout.strip()
    xctest.simctl("spawn", udid, "launchctl", "unsetenv", "TZ", limit=60)
    say("  launchctl setenv TZ America/New_York, then a launch:", found["launchctl"]["app"]["zone"], found["launchctl"]["exit"])
    xctest.simctl("io", udid, "screenshot", str(out / "as-built.png"), limit=60)


def tour(mac_zone):
    """What `run` changes in turn while the app runs with the library, and what the app is to say after it. Counts are
    what each step adds."""
    return [
        dict(words=["zone", "America/New_York", "now", "2027-03-14T01:59:50"],
             expect=dict(date="2027-03-14 01:59:5", day="Sunday", zone="America/New_York", offset=-5 * 3600, summer=False,
                         counts=dict(zone=1, clock=1, significant=1))),
        # Summer time begins at 02:00 with nothing done; the library's own turn of the clock tells UIKit.
        dict(expect=dict(date="2027-03-14 03:00:", offset=-4 * 3600, summer=True, counts=dict(significant=1))),
        dict(words=["zone", "Europe/Stockholm", "now", "2027-03-28T23:59:52"],
             expect=dict(date="2027-03-28 23:59:5", day="Sunday", zone="Europe/Stockholm", offset=2 * 3600, summer=True,
                         counts=dict(zone=1, clock=1, significant=1))),
        # Midnight comes by itself: CoreFoundation's own midnight timer, armed through dispatch_walltime.
        dict(expect=dict(date="2027-03-29 00:00:", day="Monday", counts=dict(day=1, significant=1))),
        dict(words=["shift", "+1d"], expect=dict(date="2027-03-30 00:0", day="Tuesday", counts=dict(day=1, clock=1, significant=1))),
        dict(words=["rate", "60"], expect=dict(counts=dict(clock=1)), then=12),
        dict(expect=dict(date="2027-03-30 00:1")),
        dict(words=["rate", "1"], expect=dict(date="2027-03-30 00:", counts=dict(clock=1))),
        # A year ahead, then the Mac's clock again: an https request each time.
        dict(words=["shift", "+365d"], fetch=True, expect=dict(date="2028-03-29", fetch="fetch 2:")),
        dict(words=["reset"], fetch=True, expect=dict(fetch="fetch 3:", zone=mac_zone, skew={"Date()": (0, 5)})),
    ]


def matrix(udid, bundle, dylib, out):
    """Each replacement alone, none, and all, with the clock a day ahead: which of the app's clocks each one moves."""
    rows = []
    write(udid, apply(dict(set=False, offset=0.0, anchor=0, rate=1.0, zone=None), [("shift", 86400.0)], time.time()))
    for chosen in ("none", *REPLACEMENTS, ",".join(REPLACEMENTS)):
        seconds = launch(udid, bundle, dylib, extra=dict(ATTRAPP_CLOCK_FUNCTIONS=chosen))
        until(lambda: len((said(udid, bundle) or {}).get("timerSeconds", {})) >= 3, 8)
        now = said(udid, bundle)
        moved_ = sorted(name for name, skew in now["skew"].items() if abs(skew - 86400) < 60)
        still = sorted(name for name, skew in now["skew"].items() if abs(skew) < 60)
        rows.append(dict(replacements=chosen, launchSeconds=seconds, moved=moved_, notMoved=still, timers=now.get("timerSeconds"),
                         timeline=round(now["readers"].get("TimelineView", 0) - now["writtenAt"])))
        say(f"  {chosen}: moved {moved_}; timers {now.get('timerSeconds')}")
    xctest.simctl("io", udid, "screenshot", str(out / "matrix.png"), limit=60)
    write(udid, dict(set=False, offset=0.0, anchor=0, rate=1.0, zone=None))
    return rows


def run(label, build_label, fixture, fetch=FETCH):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"clock-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/clock-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid),
                  fetch=fetch, weights={}, withTheLibrary=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        # The state outlives the device's boots, as a phone's own setting does: a journey starts from none.
        result["deviceBefore"] = dict(held=load(udid), mac=datetime.datetime.now().astimezone().isoformat(timespec="seconds"))
        state_file(udid).unlink(missing_ok=True)
        placed(udid).unlink(missing_ok=True)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        as_built(out, udid, bundle, result)
        # With the library, the clock changed a step at a time while the app runs. The library goes where the device's
        # home screen puts it into the apps it opens, as `change` puts it, and the app is opened with a plain launch;
        # with it set at launch where the home screen is not attrapp's.
        result["inApps"] = in_apps(udid, dylib)
        given = None if placed(udid).is_symlink() else dylib
        result["withTheLibraryLaunchSeconds"] = launch(udid, bundle, given, arguments=("-fetch", fetch))
        result["withTheLibraryAtLaunch"] = said(udid, bundle)
        until(lambda: (said(udid, bundle) or {}).get("fetch", "").startswith("fetch 1:"), 30)
        say("with the library:", said(udid, bundle)["date"], said(udid, bundle)["zone"], said(udid, bundle)["fetch"])
        for index, planned in enumerate(tour(result["asBuilt"]["atLaunch"]["timeZone"]["identifier"])):
            step(out, udid, bundle, index, planned, result["withTheLibrary"], dylib)
            if index == 4:
                result["weights"]["withTheApp"] = xctest.weight(udid, before)
        # Which replacement moves which clock.
        result["matrix"] = matrix(udid, bundle, given, out)
        result["deviceAfter"] = dict(held=held(udid), launchdTZ=xctest.simctl("spawn", udid, "launchctl", "getenv", "TZ", limit=60).stdout.strip())
        log = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - began) / 60) + 2}m", "--style", "compact",
                            "--predicate", f'process == "{executable}"', limit=600)
        (out / "app-log.txt").write_text(log.stdout[-20_000_000:])
        rows = {row["replacements"]: row for row in result["matrix"]}
        wall = sorted(name for name in WALL if name != "TimelineView")
        result["matrixAsExpected"] = (rows["none"]["moved"] == [] and rows[",".join(REPLACEMENTS)]["moved"] == wall
                                      and set(MONOTONIC) <= set(rows[",".join(REPLACEMENTS)]["notMoved"]))
        # The status bar shows the device's clock, in its time zone, after each change of it.
        result["barFollows"] = [entry.get("barShows") for entry in result["withTheLibrary"] if "barShows" in entry]
        result["passed"] = all(entry["seen"] for entry in result["withTheLibrary"]) and bool(result["withTheLibrary"]) and result["matrixAsExpected"] \
            and bool(result["barFollows"]) and all(result["barFollows"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, began)
    return result


def end(result, out, udid, began):
    placed(udid).unlink(missing_ok=True)             # the lab's device is left without the library in its apps
    try:
        xctest.simctl("shutdown", udid, limit=300)
    except subprocess.TimeoutExpired:
        result["shutdown"] = "timed out"
    xctest.leave_empty(udid)
    result["secondsUp"] = round(time.time() - began, 1)
    result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
    (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
    say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{out.name}/result.json")


class Starter(threading.Thread):
    """Starts the stopped clock once the app with the library has written what it shows: a UI test cannot run simctl."""

    def __init__(self, udid, bundle):
        super().__init__(daemon=True)
        self.udid, self.bundle, self.done, self.started = udid, bundle, threading.Event(), None
        # Not put into every app: the test's runner is an app the home screen opens too, and its clock would stop.

    def run(self):
        while not self.done.wait(1):
            now = said(self.udid, self.bundle)
            if now and now.get("environmentTZ") == "Europe/Stockholm" and now.get("date", "").startswith("2027-03-28 01:59:50"):
                self.started = dict(at=time.strftime("%H:%M:%S"), set=change(self.udid, ["rate", "1"], place=False))
                say("started the clock:", self.started["set"]["now"])
                return

    def stop(self):
        self.done.set()
        self.join(60)


def tests(label, build_label, fixture):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"clock-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/clock-{build_label} has no {LIBRARY}; run `build` first"
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing; run `xctest_device.py build {fixture} experiments/clock/app` first"
    bundle = plistlib.loads((fixture_app(fixture) / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, device=dict(name=DEVICE, udid=udid), tests=[], weights={})
    before, began = set(xctest.tool.processes()), time.time()
    starter = None
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        result["deviceBefore"] = load(udid)
        state_file(udid).unlink(missing_ok=True)
        # A minute's worth of seconds before summer time, stopped until the app with the library shows it.
        placed(udid).unlink(missing_ok=True)
        result["set"] = change(udid, ["zone", "Europe/Stockholm", "now", "2027-03-28T01:59:50", "rate", "0"], place=False)
        os.environ["TEST_RUNNER_ATTRAPP_CLOCK_LIBRARY"] = str(dylib)
        starter = Starter(udid, bundle)
        starter.start()
        watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watch.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 600, watch)
        watch.stop()
        outcome["heaviestDuring"] = watch.heaviest
        result["tests"].append(outcome)
        result["clockStarted"] = starter.started
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
            f"heaviest {watch.heaviest and watch.heaviest['megabytesInTheDevice']} MB")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if starter:
            starter.stop()
        end(result, out, udid, began)
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["set"] and len(arguments) >= 2:
        try:
            print(json.dumps(change(arguments[1], arguments[2:], options.get("app")), indent=1))
        except (ValueError, RuntimeError) as error:
            raise SystemExit(f"clock_device.py: {error}")
        return
    if arguments[:1] == ["run"] and len(arguments) == 4:
        result = run(*arguments[1:], fetch=options.get("fetch", FETCH))
        raise SystemExit(0 if result.get("passed") else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 4:
        result = tests(*arguments[1:])
        raise SystemExit(1 if "stopped" in result or any(outcome.get("verdict") != "succeeded" for outcome in result["tests"]) else 0)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
