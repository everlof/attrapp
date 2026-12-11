#!/usr/bin/env python3
"""The phone's motion for an app in a Simulator, which has no motion sensors: the accelerometer, the gyroscope, the
magnetometer, the attitude, steps, floors, height and the activity, a shake, AirPods' head motion, and the compass
that CoreLocation's heading comes from (TODO T50).

    motion_device.py build LABEL            attrapp's motion library (experiments/motion/attrapp-motion.m) and the probe
                                            tool, built for the iOS Simulator, into build/motion-LABEL. Boots nothing
    motion_device.py set DEVICE [WHAT …]    changes the motion of a Simulator device, the lab's or anybody's, and says
                                            what it is now; with no WHAT it only says. WHAT is any of, in turn:
                                              flat                 the phone lying face up
                                              tilt PITCH [ROLL]    degrees: pitch lifts its top edge, roll its left edge
                                              heading DEGREES      the compass heading its top points to, from
                                                                   magnetic north, CoreMotion's and CoreLocation's
                                              turn DPS             turning about the vertical, degrees a second,
                                                                   counter-clockwise seen from above; turn 0 stops
                                              walk [--pace SPM]    walking, at SPM steps a minute (110); and so
                                              run [--pace SPM]       running (165),
                                              cycle, drive, still    cycling, in a car, standing still
                                              steps N              N steps more, counted now
                                              floors UP [DOWN]     floors climbed and gone down, by the stairs
                                              height METRES        the phone moved to METRES above where it began,
                                                                   as in a lift: no floors are counted
                                              ground METRES        the altitude above the sea of where it began
                                              shake                UIKit's shake for the app in front, and a shake in
                                                                   the accelerometer when a motion is set
                                              play FILE [--loop]   a recording of timed samples played back
                                              headphones [left|right|off]
                                                                   AirPods put on, the left bud's sensors
                                                                   unless right; off takes them off
                                              head PITCH [ROLL [YAW]]
                                                                   the head's pose, degrees: pitch lifts the
                                                                   chin, roll the left ear, yaw turns it left
                                                                   of where the body heads
                                              nod, head-shake      the head nods or shakes for a second
                                              none                 no motion: the device is as any Simulator again
                                            The motion is a file in the device; any change but `shake` and `none` also
                                            puts the library where the device's home-screen process puts it into every
                                            app it opens from then on, if the device is one of attrapp's. A shake needs
                                            the device booted; the rest does not. Boots nothing
    motion_device.py probe LABEL LIBRARY    build LIBRARY's probe tool run against the Simulator runtime with the
                                            library in it, as an ordinary process with no device, while the motion is
                                            changed a step at a time, then again with the process's clock moved back
                                            by attrapp's clock library; each step checked, into evidence/LABEL. Boots
                                            nothing
    motion_device.py run LABEL LIBRARY FIXTURE
                                            boot the lab's almost-empty device "SIMULACRUM MOTION", install FIXTURE's
                                            app (a build of experiments/motion/app by `xctest_device.py build`) and open
                                            it as it is, shake it, then set a motion and open it again, so that the
                                            home-screen process puts build LIBRARY's library into it, and change the
                                            motion a step at a time. What the app said after each step, a picture and
                                            the device's weight go to evidence/LABEL; the device is shut down again
    motion_device.py tests LABEL FIXTURE    boot the same device, give the app Motion & Fitness and the location, tilt
                                            the phone, turn it to 120 degrees and set it walking, and let `xcodebuild`
                                            run the app's UI test, which expects that motion; into evidence/LABEL, the
                                            device shut down again

What a Simulator answers without the library, read in CoreMotion's code and measured on 8 December 2026 (motion-1):
every sensor and every class unavailable, decided in the app's own process from MobileGestalt's IsSimulator, so that
nothing in the device can change it; the pedometer, the activity and the altimeter ask for Motion & Fitness and then
answer error 104 (CMErrorMotionActivityNotAvailable). A shake is UIKit's own: the Simulator's UIKit listens for the
Darwin notification com.apple.UIKit.SimulatorShake, which Simulator.app's menu item posts, and hands the app in front
motionBegan and motionEnded(.motionShake). `shake` posts it with the device's own notifyutil. CoreLocation's compass
comes from locationd, which has no magnetometer in a Simulator: +headingAvailable says no and no heading comes.

The motion is a file in the device, Library/attrapp/motion/motion.json under its data folder, written in one move and
read again by the library whenever it has changed. Its times are seconds since 1970; its angles degrees.
"""
import json
import math
import os
import pathlib
import plistlib
import shutil
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
# A lab device of its own, made like xctest_device's almost-empty one, so that a journey here need not wait for the
# journeys that hold that one.
DEVICE = "SIMULACRUM MOTION"
LIBRARY = "attrapp-motion.dylib"
SHAKE = "com.apple.UIKit.SimulatorShake"           # UIKit's own, in the Simulator (-[UIApplication _simulatorShakeNotificationToken])
CLANG = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
         "-framework", "Foundation", "-framework", "CoreMotion"]
# Each gait's steps a minute and stride in metres; a cycle's cadence is the pedals'.
GAITS = dict(walk=(110, 0.75), run=(165, 1.15), cycle=(80, 0.0), drive=(0, 0.0), still=(0, 0.0))
FLOOR = 3.0                                        # metres a floor, as the library counts them
STAIRS, LIFT = 0.4, 1.0                            # metres a second up or down, by the stairs and by a lift
SHAKE_SECONDS = 0.8
HISTORY = 500                                      # gaits kept for the pedometer's and the activity's queries


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True, file=sys.stderr)


def until(test, limit, step=0.5):
    """Waits for a condition with a limit: this Mac is busy, and a launch can take half a minute."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def build(label):
    folder = ROOT / "build" / f"motion-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(CLANG + ["-dynamiclib", str(HERE / "motion" / "attrapp-motion.m"), "-o", str(folder / LIBRARY)],
                          capture_output=True, text=True, timeout=600)
    tool = subprocess.run(CLANG + ["-framework", "CoreLocation", str(HERE / "motion" / "probe.m"), "-o", str(folder / "probe")], capture_output=True,
                          text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr + tool.stdout + tool.stderr)
    say(f"clang exited {made.returncode} for the library and {tool.returncode} for the probe; build/motion-{label}")
    return made.returncode or tool.returncode


def newest():
    """The newest build of the library, built now if there is none or its source is newer."""
    builds = sorted((ROOT / "build").glob(f"motion-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    if builds and builds[-1].stat().st_mtime >= (HERE / "motion" / "attrapp-motion.m").stat().st_mtime:
        return builds[-1]
    label = time.strftime("auto-%Y%m%d-%H%M%S")
    if build(label):
        raise RuntimeError(f"the motion library did not build; build/motion-{label}/build.txt says why")
    return ROOT / "build" / f"motion-{label}" / LIBRARY


def in_apps(udid):
    """The library where the device's home-screen process puts it into every app it opens, or what to do where the
    home screen is not attrapp's."""
    return xctest.into_apps(udid, newest())


# The motion, as a file in the device.

def folder(udid):
    return xctest.SIMULATORS / udid / "data/Library/attrapp/motion"


def held(home):
    """The motion that is set, or None."""
    try:
        motion = json.loads((home / "motion.json").read_text())
        return motion if isinstance(motion, dict) else None
    except (OSError, ValueError):
        return None


def keep(home, motion):
    """The motion written in one move, so that the library never reads half a file; None takes it away, and the
    library steps aside."""
    if motion is None:
        (home / "motion.json").unlink(missing_ok=True)
        for recording in home.glob("recording-*.json"):
            recording.unlink()
        return
    home.mkdir(parents=True, exist_ok=True)
    temporary = home / "motion.json.new"
    temporary.write_text(json.dumps(motion, indent=1) + "\n")
    os.replace(temporary, home / "motion.json")


def number(word, what):
    try:
        value = float(word)
    except (TypeError, ValueError):
        raise ValueError(f"{what} takes a number, not {word!r}") from None
    if not math.isfinite(value):
        raise ValueError(f"{what} takes a number, not {word!r}")
    return value


WORDS = ("flat, tilt PITCH [ROLL], heading DEGREES, turn DPS, walk [--pace SPM], run [--pace SPM], cycle, drive, still, steps N, "
         "floors UP [DOWN], height METRES, ground METRES, shake, play FILE [--loop], headphones [left|right|off], head PITCH [ROLL [YAW]], "
         "nod, head-shake, none")
GESTURE_SECONDS = 1.0                              # a nod or a shake of the head: twice each way in that long


def parse(words):
    """WHAT … as (what, value) steps, in the order given."""
    steps, words = [], list(words)

    def numeric(name):
        return bool(words) and words[0].lstrip("-+").replace(".", "", 1).isdigit()

    while words:
        word = words.pop(0)
        if word == "flat":
            steps.append(("pose", (0.0, 0.0)))
        elif word == "tilt":
            pitch = number(words.pop(0) if words else None, "tilt")
            roll = number(words.pop(0), "tilt's roll") if numeric("roll") else 0.0
            if abs(pitch) > 90 or abs(roll) > 180:
                raise ValueError("tilt takes a pitch from -90 to 90 degrees and a roll from -180 to 180")
            steps.append(("pose", (pitch, roll)))
        elif word == "heading":
            steps.append(("heading", number(words.pop(0) if words else None, "heading") % 360))
        elif word == "turn":
            steps.append(("turn", number(words.pop(0) if words else None, "turn")))
        elif word in GAITS:
            cadence, stride = GAITS[word]
            if words[:1] == ["--pace"] or (words and words[0].startswith("--pace=")):
                given = words.pop(0)
                pace = number(given.partition("=")[2] if "=" in given else (words.pop(0) if words else None), "--pace")
                if word not in ("walk", "run", "cycle") or not 0 < pace <= 300:
                    raise ValueError("--pace is for walk, run and cycle: steps (or turns of the pedals) a minute, up to 300")
                cadence = pace
            steps.append(("gait", (word, cadence, stride)))
        elif word == "steps":
            count = number(words.pop(0) if words else None, "steps")
            if count < 0 or count != int(count):
                raise ValueError("steps takes a whole number of steps")
            steps.append(("steps", int(count)))
        elif word == "floors":
            up = number(words.pop(0) if words else None, "floors")
            down = number(words.pop(0), "floors' down") if numeric("down") else 0.0
            if min(up, down) < 0 or up != int(up) or down != int(down):
                raise ValueError("floors takes whole numbers of floors up and down")
            steps.append(("floors", (int(up), int(down))))
        elif word == "height":
            steps.append(("height", number(words.pop(0) if words else None, "height")))
        elif word == "ground":
            steps.append(("ground", number(words.pop(0) if words else None, "ground")))
        elif word == "shake":
            steps.append(("shake", SHAKE_SECONDS))
        elif word == "play":
            if not words:
                raise ValueError("play takes a file of timed samples")
            given = pathlib.Path(words.pop(0))
            loop = words[:1] == ["--loop"] and bool(words.pop(0))
            steps.append(("play", (str(given), loop)))
        elif word == "headphones":
            which = words.pop(0) if words[:1] in (["left"], ["right"], ["off"]) else "left"
            steps.append(("headphones", which))
        elif word == "head":
            pitch = number(words.pop(0) if words else None, "head")
            roll = number(words.pop(0), "head's roll") if numeric("roll") else 0.0
            yaw = number(words.pop(0), "head's yaw") if numeric("yaw") else 0.0
            if abs(pitch) > 90 or abs(roll) > 90 or abs(yaw) > 180:
                raise ValueError("head takes a pitch and a roll from -90 to 90 degrees and a yaw from -180 to 180")
            steps.append(("head", (pitch, roll, yaw)))
        elif word in ("nod", "head-shake"):
            steps.append(("gesture", "nod" if word == "nod" else "shake"))
        elif word == "none":
            steps.append(("none", None))
        else:
            raise ValueError(f"{word!r} is none of: {WORDS}")
    return steps


# The motion at a time, as the library works it out (attrapp-motion.m: HeightAt, MomentAt, WalkedBetween).

def height_at(motion, at):
    height = (motion or {}).get("height")
    if not isinstance(height, dict):
        return 0.0
    start, to, began, rate = height.get("from", 0.0), height.get("to", 0.0), height.get("at", at), abs(height.get("rate", 1.0))
    moved = max(at - began, 0) * rate if rate > 0 else abs(to - start)
    return to if abs(to - start) <= moved else start + (moved if to > start else -moved)


def yaw_at(motion, at):
    """Degrees counter-clockwise from magnetic north."""
    heading = (motion or {}).get("heading") or {}
    return (heading.get("yaw", 0.0) + heading.get("rate", 0.0) * max(at - heading.get("at", at), 0)) % 360


def segments(motion):
    listed = [each for each in (motion or {}).get("history", []) if isinstance(each, dict) and "since" in each]
    return listed or [(motion or {}).get("gait") or dict(kind="still", since=0)]


def walked(motion, start, end):
    """What the pedometer counts between two times: steps at each gait's cadence while walking or running, and the steps
    and floors that were added."""
    steps = distance = up = down = 0.0
    listed = segments(motion)
    for index, segment in enumerate(listed):
        begins = segment.get("since", end)
        ends = listed[index + 1].get("since", end) if index + 1 < len(listed) else end
        overlap = min(ends, end) - max(begins, start)
        if segment.get("kind") in ("walk", "run") and overlap > 0:
            counted = segment.get("cadence", 0) / 60 * overlap
            steps += counted
            distance += counted * segment.get("stride", 0.7)
    for event in (motion or {}).get("events", []):
        if start <= event.get("at", -1) <= end:
            steps += event.get("steps", 0)
            distance += event.get("steps", 0) * event.get("stride", 0.7)
            up += event.get("up", 0)
            down += event.get("down", 0)
    return dict(steps=int(steps), distance=round(distance, 1), floorsUp=int(up), floorsDown=int(down))


def fresh(at):
    """A motion that starts still, lying flat with its top to magnetic north."""
    still = dict(kind="still", cadence=0, stride=0.0, since=at)
    return dict(version=1, began=at, pose=dict(pitch=0.0, roll=0.0), heading=dict(yaw=270.0, rate=0.0, at=at), gait=still, history=[still],
                height={"from": 0.0, "to": 0.0, "at": at, "rate": LIFT}, ground=0.0, events=[])


def apply(motion, step, at, home=None):
    """The motion after one step, at a time; None is no motion. A recording is copied into `home`, beside the motion,
    since the file that was given may change or go."""
    what, value = step
    if what == "none":
        return None
    if what == "shake" and motion is None:
        return None                                  # UIKit's shake alone: nothing is set
    motion = json.loads(json.dumps(motion)) if motion else fresh(at)
    if what == "pose":
        motion["pose"] = dict(pitch=value[0], roll=value[1])
    elif what == "heading":
        # The compass heading is where the top points, clockwise from north; the yaw is CoreMotion's, counter-clockwise
        # from north to the phone's x axis, a quarter turn back from the top.
        motion["heading"] = dict(yaw=(270 - value) % 360, rate=motion.get("heading", {}).get("rate", 0.0), at=at)
    elif what == "turn":
        motion["heading"] = dict(yaw=yaw_at(motion, at), rate=value, at=at)
    elif what == "gait":
        kind, cadence, stride = value
        motion["gait"] = dict(kind=kind, cadence=cadence, stride=stride, since=at)
        motion["history"] = (motion.get("history") or [])[-(HISTORY - 1):] + [motion["gait"]]
    elif what == "steps":
        stride = motion.get("gait", {}).get("stride") or GAITS["walk"][1]
        motion.setdefault("events", []).append(dict(at=at, steps=value, stride=stride))
    elif what == "floors":
        up, down = value
        motion.setdefault("events", []).append(dict(at=at, up=up, down=down))
        now = height_at(motion, at)
        motion["height"] = {"from": now, "to": now + FLOOR * (up - down), "at": at, "rate": STAIRS}
    elif what == "height":
        motion["height"] = {"from": height_at(motion, at), "to": value, "at": at, "rate": LIFT}
    elif what == "ground":
        motion["ground"] = value
    elif what == "shake":
        motion["shake"] = dict(at=at, seconds=value)
    elif what in ("headphones", "head", "gesture"):
        headphones = motion.setdefault("headphones", dict(connected=False, location="left", pose=dict(pitch=0.0, roll=0.0, yaw=0.0)))
        if what == "headphones":
            headphones["connected"] = value != "off"
            headphones["location"] = value if value != "off" else headphones.get("location", "left")
            headphones["since"] = at
        elif what == "head":
            headphones["pose"] = dict(pitch=value[0], roll=value[1], yaw=value[2])
        else:
            headphones["gesture"] = dict(kind=value, at=at, seconds=GESTURE_SECONDS)
    elif what == "play":
        given, loop = value
        source = pathlib.Path(given).expanduser()
        samples = json.loads(source.read_text())
        listed = samples.get("samples") if isinstance(samples, dict) else samples
        if not isinstance(listed, list) or not all(isinstance(each, dict) and isinstance(each.get("t"), (int, float)) for each in listed):
            raise ValueError(f"{given} is not a recording: a list of samples, each with its time `t` in seconds, or {{\"samples\": [...]}}")
        name = f"recording-{int(at * 1000)}.json"
        if home is not None:
            home.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, home / name)
        motion["play"] = dict(file=name, at=at, loop=loop, samples=len(listed), seconds=max((each["t"] for each in listed), default=0))
    return motion


def shifted(motion, seconds):
    """The motion with each of its times moved on by SECONDS, as a flight's replay is given the motion the flight began
    with (flight_device.py): a walk that had gone on a minute when the flight began has gone on a minute when its replay
    begins, with the same steps and floors behind it."""
    if motion is None:
        return None
    motion = json.loads(json.dumps(motion))
    if isinstance(motion.get("began"), (int, float)):
        motion["began"] += seconds
    for key, name in (("heading", "at"), ("gait", "since"), ("height", "at"), ("shake", "at"), ("play", "at")):
        if isinstance(motion.get(key), dict) and isinstance(motion[key].get(name), (int, float)):
            motion[key][name] += seconds
    for key, name in (("history", "since"), ("events", "at")):
        for each in motion.get(key) or []:
            if isinstance(each, dict) and isinstance(each.get(name), (int, float)):
                each[name] += seconds
    headphones = motion.get("headphones")
    for each, name in ((headphones, "since"), ((headphones or {}).get("gesture"), "at")):
        if isinstance(each, dict) and isinstance(each.get(name), (int, float)):
            each[name] += seconds
    return motion


def describe(motion, at):
    """What the device holds, in words an agent reads."""
    if motion is None:
        return dict(motion="none: CoreMotion answers as in any Simulator, every sensor unavailable")
    gait = motion.get("gait") or {}
    heading = motion.get("heading") or {}
    said = dict(pose=motion.get("pose"), heading=round((270 - yaw_at(motion, at)) % 360, 1),
                turning=heading.get("rate", 0), gait=gait.get("kind"), heightMetres=round(height_at(motion, at), 2), ground=motion.get("ground", 0),
                sinceSet=walked(motion, motion.get("began", at), at))
    if gait.get("kind") in ("walk", "run", "cycle"):
        said["pace"] = gait.get("cadence")
    play = motion.get("play")
    if play:
        said["playing"] = dict(file=play["file"], secondsIn=round(at - play["at"], 1), of=play.get("seconds"), loop=play.get("loop"))
    headphones = motion.get("headphones")
    if isinstance(headphones, dict):
        said["headphones"] = dict(on=bool(headphones.get("connected")), sensors=headphones.get("location", "left"), head=headphones.get("pose"))
    return said


def find(device):
    """The UDID and state of the Simulator device of that UDID or name."""
    listing = json.loads(subprocess.check_output(xctest.SIMCTL + ["list", "devices", "-j"], timeout=180))
    found = [each for group in listing["devices"].values() for each in group if device in (each["udid"], each["name"])]
    if not found:
        raise ValueError(f"no Simulator device is called {device}")
    if len(found) > 1:
        raise ValueError(f"{len(found)} devices are called {device}; give its UDID")
    return found[0]["udid"], found[0]["state"]


def shake(udid):
    """UIKit's shake, as Simulator.app's menu item gives it: the Darwin notification posted in the device."""
    done = xctest.simctl("spawn", udid, "notifyutil", "-p", SHAKE, limit=60)
    if done.returncode:
        raise RuntimeError(f"notifyutil in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
    return SHAKE


def linked(udid):
    return (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY).is_symlink()


def change(device, words):
    """`set DEVICE [WHAT …]`: each change in turn, then what the device holds."""
    steps = parse(words)
    udid, state = find(device)
    if any(what == "shake" for what, _ in steps) and state != "Booted":
        raise ValueError(f"{device} is {state.lower()}: a shake is UIKit's notification in the running device")
    home, at = folder(udid), time.time()
    motion, done = held(home), []
    for step in steps:
        entry = dict(what=step[0], value=step[1])
        if step[0] == "shake":
            entry["posted"] = shake(udid)
            entry["inTheAccelerometer"] = motion is not None
        motion = apply(motion, step, at, home)
        done.append(entry)
    if steps:
        keep(home, motion)
    result = dict(device=udid, state=state, changed=done, now=describe(motion, time.time()))
    if motion is not None and any(what not in ("shake", "none") for what, _ in steps):
        # An app is told of the motion only with the library in it; a shake needs nothing in the app.
        result["library"] = in_apps(udid)
    elif not steps:
        result["libraryInApps"] = linked(udid)
    return result


# The probe, with no device.

def close(seen, wanted, within):
    return isinstance(seen, list) and len(seen) == len(wanted) and all(abs(a - b) <= within for a, b in zip(seen, wanted))


def gravity_of(pitch, roll):
    """Gravity in the phone's frame for CoreMotion's pitch and roll, in degrees."""
    p, r = math.radians(pitch), math.radians(roll)
    return [math.sin(r) * math.cos(p), -math.sin(p), -math.cos(r) * math.cos(p)]


# The compass's true north: the World Magnetic Model that the runtime's CoreLocation carries for locationd, reckoned
# here as the library reckons it, to know what the library is to say.

# NOAA's test values for WMM-2025, the model iOS 27.2 carries (WMM2025_TEST_VALUES.txt, published with the model at
# https://www.ncei.noaa.gov/products/world-magnetic-model): the decimal year, the height above the ellipsoid in km, the
# geodetic latitude and longitude in degrees, then the field's north, east and down in nT and the declination.
WMM_TEST_VALUES = [
    (2025.0, 0.0, 80.0, 0.0, 6521.6, 145.9, 54791.5, 1.28),
    (2025.0, 0.0, 0.0, 120.0, 39677.8, -109.6, -10580.2, -0.16),
    (2025.0, 0.0, -80.0, 240.0, 6117.5, 15751.9, -52022.5, 68.78),
    (2025.0, 100.0, 80.0, 0.0, 6216.0, 92.4, 52598.8, 0.85),
    (2025.0, 100.0, 0.0, 120.0, 37688.6, -96.2, -10152.1, -0.15),
    (2025.0, 100.0, -80.0, 240.0, 5907.6, 14780.3, -49540.7, 68.21),
    (2027.5, 0.0, 80.0, 0.0, 6500.8, 294.5, 54869.4, 2.59),
    (2027.5, 0.0, 0.0, 120.0, 39701.6, -167.4, -10381.8, -0.24),
    (2027.5, 0.0, -80.0, 240.0, 6200.7, 15730.3, -51783.7, 68.49),
    (2027.5, 100.0, 80.0, 0.0, 6196.7, 233.8, 52670.5, 2.16),
    (2027.5, 100.0, 0.0, 120.0, 37711.5, -148.7, -9969.8, -0.23),
    (2027.5, 100.0, -80.0, 240.0, 5984.0, 14760.1, -49317.7, 67.93),
]
STOCKHOLM = (59.3293, 18.0686)                     # where `run` puts the device, for the compass's true north


def runtime_model():
    """The text of the World Magnetic Model in the newest Simulator runtime's CoreLocation, Support/WMM.dat."""
    runtimes = pathlib.Path("/Library/Developer/CoreSimulator/Volumes")
    found = sorted(runtimes.glob("*/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime/Contents/Resources/RuntimeRoot/"
                                 "System/Library/Frameworks/CoreLocation.framework/Support/WMM.dat"))
    assert found, "no Simulator runtime's CoreLocation with a World Magnetic Model (Support/WMM.dat)"
    return found[-1].read_text(encoding="ascii")


def magnetic_model(text):
    """A World Magnetic Model's coefficients read: its epoch, and by degree and order the Gauss coefficients g and h in
    nT and how much each changes in a year."""
    epoch, coefficients = None, {}
    for line in text.splitlines():
        words = line.split()
        if not words:
            continue
        if epoch is None:
            epoch = float(words[0])
        elif words[0].startswith("9999"):
            break
        elif len(words) >= 6:
            coefficients[int(words[0]), int(words[1])] = tuple(float(word) for word in words[2:6])
    return epoch, coefficients


def field_of_the_earth(model, latitude, longitude, kilometres, year):
    """The model's field at a place and time, as the WMM's report reckons it and the library does: north, east and down
    in nT, and the declination in degrees."""
    epoch, coefficients = model
    degree = max(n for n, _ in coefficients)
    a, flattening, reference = 6378.137, 1 / 298.257223563, 6371.2
    e2 = flattening * (2 - flattening)
    phi, lam = math.radians(latitude), math.radians(longitude)
    rc = a / math.sqrt(1 - e2 * math.sin(phi) ** 2)
    p, z = (rc + kilometres) * math.cos(phi), (rc * (1 - e2) + kilometres) * math.sin(phi)
    r = math.hypot(p, z)
    geocentric = math.asin(z / r)
    c, s = math.sin(geocentric), math.cos(geocentric)  # the cosine and the sine of the colatitude
    P, dP, S = {(0, 0): 1.0}, {(0, 0): 0.0}, {(0, 0): 1.0}
    for n in range(1, degree + 1):
        S[n, 0] = S[n - 1, 0] * (2 * n - 1) / n
        for m in range(n + 1):
            if m:
                S[n, m] = S[n, m - 1] * math.sqrt((n - m + 1) * (2 if m == 1 else 1) / (n + m))
            if n == m:
                P[n, m] = s * P[n - 1, m - 1]
                dP[n, m] = s * dP[n - 1, m - 1] + c * P[n - 1, m - 1]
            else:
                k = ((n - 1) ** 2 - m * m) / ((2 * n - 1) * (2 * n - 3)) if n > 1 else 0.0
                P[n, m] = c * P[n - 1, m] - k * P.get((n - 2, m), 0.0)
                dP[n, m] = c * dP[n - 1, m] - s * P[n - 1, m] - k * dP.get((n - 2, m), 0.0)
    t, ratio = year - epoch, reference / r
    radial = south = east = 0.0
    for (n, m), (g, h, dg, dh) in coefficients.items():
        power = ratio ** (n + 2)
        g, h = (g + t * dg) * S[n, m], (h + t * dh) * S[n, m]
        cm, sm = math.cos(m * lam), math.sin(m * lam)
        radial += power * (n + 1) * (g * cm + h * sm) * P[n, m]
        south -= power * (g * cm + h * sm) * dP[n, m]
        east += power * m * (g * sm - h * cm) * P[n, m]
    north, down, psi = -south, -radial, geocentric - phi
    x, y, z = north * math.cos(psi) - down * math.sin(psi), east / s, north * math.sin(psi) + down * math.cos(psi)
    return x, y, z, math.degrees(math.atan2(y, x))


def year_now():
    """The decimal year now, as the library reckons it for the model."""
    return 1970 + time.time() / (365.2425 * 86400)


def probe(label, build_label):
    """The probe tool against the Simulator runtime as an ordinary process, with the library in it, and the motion in a
    folder that ATTRAPP_MOTION names. With no tccd, ATTRAPP_MOTION_PERMISSION answers for Motion & Fitness."""
    sys.path.insert(0, str(HERE / "audit"))
    import ask_uikit                                 # what a process needs to find the runtime's frameworks
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    built = ROOT / "build" / f"motion-{build_label}"
    assert (built / LIBRARY).exists() and (built / "probe").exists(), f"build/motion-{build_label} has no library and probe; run `build` first"
    home = out / "motion"
    base = dict(ask_uikit.environment(out), DYLD_INSERT_LIBRARIES=str(built / LIBRARY), ATTRAPP_MOTION=str(home))
    result = dict(label=label, library=f"build/motion-{build_label}", rounds=[], checks=[])

    def check(what, passed, saw):
        result["checks"].append(dict(what=what, passed=bool(passed), saw=saw))
        say(("ok   " if passed else "FAIL ") + what + ("" if passed else f": {json.dumps(saw)[:400]}"))

    def once(environment, seconds=1.5):
        done = subprocess.run([str(built / "probe"), "ask", str(seconds)], env=environment, capture_output=True, text=True, timeout=90)
        return json.loads(done.stdout.splitlines()[-1]) if done.stdout.strip() else dict(exit=done.returncode, stderr=done.stderr[-2000:])

    def set_motion(*words):
        motion, at = held(home), time.time()
        for step in parse(words):
            motion = apply(motion, step, at, home)
        keep(home, motion)
        return motion

    tool = None
    try:
        # Not tried here: no motion set. With no device there is no locationd, and CoreMotion's own availability
        # questions for the pedometer, which go to locationd, hung in LocationSupport's reply wait (motion-2). What a
        # Simulator answers is measured in the device instead (motion-1, and `run` as it is and after `none`).
        # Denied: the pedometer, the activity and the altimeter refuse as on a phone.
        set_motion("flat", "walk", "headphones")
        came = once(dict(base, ATTRAPP_MOTION_PERMISSION="denied"))
        result["rounds"].append(dict(name="Motion & Fitness denied", came=came))
        check("with Motion & Fitness denied the pedometer and its query answer 105, not authorized",
              came["pedometer"].get("error", {}).get("code") == 105 and came["pedometerQuery"].get("error", {}).get("code") == 105,
              dict(pedometer=came["pedometer"], query=came["pedometerQuery"]))
        check("the activity's query answers 105 too, and no activity comes", came["activityQuery"] == [{"error": {"domain": "CMErrorDomain", "code": 105}}]
              and came["activity"]["count"] == 0, dict(query=came["activityQuery"], activity=came["activity"]))
        check("the sensors need no permission and come", came["accelerometer"]["count"] > 0, came["accelerometer"])
        check("with Motion & Fitness denied the AirPods neither connect nor send samples (a phone was not compared)",
              came["headphoneEvents"] == [] and came["headphones"]["count"] == 0, dict(events=came["headphoneEvents"], samples=came["headphones"]))

        # Granted, one process while the motion changes.
        keep(home, None)
        set_motion("flat")
        errors = open(out / "probe-stderr.txt", "w")
        tool = subprocess.Popen([str(built / "probe")], env=dict(base, ATTRAPP_MOTION_PERMISSION="granted"), stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=errors, text=True)
        assert "ready" in json.loads(tool.stdout.readline())

        def ask(name, seconds=1.5):
            tool.stdin.write(f"ask {seconds}\n")
            tool.stdin.flush()
            came = json.loads(tool.stdout.readline())
            result["rounds"].append(dict(name=name, motion=held(home), came=came))
            return came

        came = ask("flat", 2.0)
        motion = came["deviceMotion"].get("newest", {})
        check("flat: every sensor is available", all(came["available"][kind] for kind in ("accelerometer", "gyro", "magnetometer", "deviceMotion",
                                                                                          "steps", "floors", "relativeAltitude", "activity")), came["available"])
        check("flat: gravity straight down the phone's back, and the accelerometer reads it", close(motion.get("gravity"), [0, 0, -1], 0.001)
              and close(came["accelerometer"].get("newest", {}).get("g"), [0, 0, -1], 0.001), dict(motion=motion, accelerometer=came["accelerometer"]))
        intervals = {kind: came[kind].get("interval") for kind in ("accelerometer", "gyro", "magnetometer", "deviceMotion")}
        check("samples come at the intervals the app asked for: 0.02, 0.05, 0.1 and 0.02 s",
              all(abs(intervals[kind] - wanted) < wanted * 0.2 for kind, wanted in zip(intervals, (0.02, 0.05, 0.1, 0.02))), intervals)
        check("on the app's queue, with timestamps on systemUptime", all(came[kind]["offQueue"] == 0 and 0 <= came[kind].get("lag", 9) < 0.1
                                                                         for kind in intervals), {kind: came[kind] for kind in intervals})
        check("CoreMotion's own classes", {came[kind]["newest"]["class"] for kind in intervals} ==
              {"CMAccelerometerData", "CMGyroData", "CMMagnetometerData", "CMDeviceMotion"}, [came[kind]["newest"]["class"] for kind in intervals])
        check("the pull properties have the newest sample", close(came["pulled"]["accelerometer"], [0, 0, -1], 0.001)
              and came["pulled"]["deviceMotion"] not in (None, {}), came["pulled"])
        check("the magnetometer's interval is kept, as on a phone", came["intervals"][2] == 0.1, came["intervals"])
        check("every reference frame is offered", came["frames"] == 15, came["frames"])

        # AirPods (CMHeadphoneMotionManager), started with the probe as an app starts them, with a delegate.
        check("headphones: available while a motion is set, started, and nothing connects or comes until they are put on",
              came["available"]["headphones"] and came["headphoneState"]["active"] and came["headphoneEvents"] == [] and came["headphones"]["count"] == 0,
              dict(available=came["available"]["headphones"], state=came["headphoneState"], events=came["headphoneEvents"], samples=came["headphones"]))
        set_motion("heading", "290", "head", "20", "10", "0", "headphones")
        came = ask("AirPods put on, the head up 20 and rolled 10, the body heading 290", 1.5)
        head = came["headphones"].get("newest", {})
        check("headphones on: the delegate is told they connected, on the app's queue", came["headphoneEvents"] == [dict(event="connected", onQueue=True)],
              came["headphoneEvents"])
        check("headphones on: samples come 25 a second on the app's queue, as CMDeviceMotion from the left bud's sensors",
              came["headphones"]["count"] >= 30 and 0.038 < came["headphones"].get("interval", 0) < 0.042 and came["headphones"]["offQueue"] == 0
              and head.get("class") == "CMDeviceMotion" and head.get("sensorLocation") == 1, dict(samples=came["headphones"]))
        check("CoreMotion's own reference: pitch and roll as the head holds them, the yaw near nought where it pointed when they connected",
              close(head.get("attitude", [0, 0])[:2], [20, 10], 0.01) and abs(head["attitude"][2]) < 3 and close(head.get("gravity"), gravity_of(20, 10), 0.001)
              and head.get("heading") == -1 and close(came["headphoneState"]["pulled"]["attitude"], head["attitude"], 1), dict(head=head))
        connected = head["attitude"][2]
        set_motion("head", "20", "10", "30")
        came = ask("the head turned 30 to the left", 1.0)
        turned = came["headphones"]["newest"]["attitude"]
        check("head 20 10 30: the yaw 30 degrees on from where it was", abs(turned[2] - connected - 30) < 0.1 and close(turned[:2], [20, 10], 0.01),
              dict(connected=connected, turned=turned))
        set_motion("head", "0", "0", "0", "nod")
        came = ask("a nod", 1.5)
        peak = came["headphoneState"]["peakRotation"]
        check("nod: the head turns about the axis through the ears, both ways, and comes back level", peak[0] > 3 and peak[1] < 0.5 and peak[2] < 0.5
              and close(came["headphones"]["newest"]["gravity"], [0, 0, -1], 0.001), dict(peak=peak, newest=came["headphones"]["newest"]))
        set_motion("head-shake")
        came = ask("a shake of the head", 1.5)
        peak = came["headphoneState"]["peakRotation"]
        check("head-shake: about the vertical", peak[2] > 3 and peak[0] < 0.5 and peak[1] < 0.5, peak)
        set_motion("headphones", "off")
        came = ask("AirPods taken off", 1.0)
        check("headphones off: the delegate is told they disconnected, and samples stop", came["headphoneEvents"] == [dict(event="disconnected", onQueue=True)]
              and came["headphones"]["count"] <= 2, dict(events=came["headphoneEvents"], samples=came["headphones"]["count"]))
        set_motion("headphones", "right")
        came = ask("AirPods put on again, the right bud's sensors", 1.0)
        check("headphones on again: connected, the right bud's sensors, the yaw's reference set anew", came["headphoneEvents"] == [dict(event="connected", onQueue=True)]
              and came["headphones"].get("newest", {}).get("sensorLocation") == 2 and abs(came["headphones"]["newest"]["attitude"][2]) < 0.1,
              dict(events=came["headphoneEvents"], newest=came["headphones"].get("newest")))
        tool.stdin.write("headphones stop\n")
        tool.stdin.flush()
        assert json.loads(tool.stdout.readline()).get("headphones") == "stopped"
        came = ask("the app stopped the AirPods' updates", 1.0)
        check("stopped by the app: CoreMotion tells the delegate they disconnected itself, and nothing comes",
              came["headphoneEvents"] == [dict(event="disconnected", onQueue=True)] and came["headphones"]["count"] <= 1 and not came["headphoneState"]["active"]
              and came["headphoneState"]["pulled"] is None, dict(events=came["headphoneEvents"], state=came["headphoneState"]))
        tool.stdin.write("headphones start\n")
        tool.stdin.flush()
        assert json.loads(tool.stdout.readline()).get("headphones") == "started"
        came = ask("started again", 1.0)
        check("started again: connected again and samples come", came["headphoneEvents"] == [dict(event="connected", onQueue=True)]
              and came["headphones"]["count"] >= 15, dict(events=came["headphoneEvents"], samples=came["headphones"]["count"]))
        set_motion("headphones", "off", "heading", "0")

        for pitch, roll in ((30, 0), (0, -45), (20, 40)):
            set_motion("tilt", str(pitch), str(roll), "heading", "290")
            came = ask(f"tilt {pitch} {roll}, heading 290")
            pushed, pulled = came["deviceMotion"]["newest"], came["pulled"]["deviceMotion"]
            wanted = gravity_of(pitch, roll)
            check(f"tilt {pitch} {roll}: CoreMotion's own pitch and roll, and its gravity from the attitude",
                  close(pushed["attitude"][:2], [pitch, roll], 0.01) and close(pushed["gravity"], wanted, 0.001)
                  and close(came["accelerometer"]["newest"]["g"], wanted, 0.001), dict(pushed=pushed, wanted=wanted))
            check(f"tilt {pitch} {roll}: toward magnetic north the yaw is the x axis's, a quarter turn back from the top's 290, and the compass says 290",
                  abs(pulled["attitude"][2] + 20) < 0.01 and abs(pulled["heading"] - 290) < 0.01 and pulled["fieldAccuracy"] == 2, pulled)

        # The compass: CLLocationManager's heading, which the library hands on as locationd does on a phone. Three
        # managers: no filter, a filter of 10 degrees, and landscape left.
        set_motion("flat", "heading", "200")
        came = ask("compass: heading 200", 1.5)
        compass, newest = came["compass"], came["compass"]["compass"]["newest"] or {}
        check("compass: CoreLocation says a heading is available while a motion is set", came["compassAvailable"] is True, came["compassAvailable"])
        check("compass: the delegate is told 200 degrees from magnetic north in a CLHeading, on the main thread, about every 1/25 s with no filter",
              abs(newest.get("magnetic", -9) - 200) < 0.01 and newest.get("class") == "CLHeading" and compass["compass"]["offMain"] == 0
              and 15 <= compass["compass"]["count"] <= 40, compass["compass"])
        check("compass: with no device there is no location, so no true heading (-1); accuracy 5 degrees; timestamped now",
              newest.get("true") == -1 and newest.get("accuracy") == 5 and 0 <= newest.get("lag", 9) < 0.5, newest)
        check("compass: its x, y and z are the magnetometer's field", close(newest.get("field"), came["magnetometer"]["newest"]["field"], 0.01),
              dict(compass=newest.get("field"), magnetometer=came["magnetometer"]["newest"]["field"]))
        field = came["magnetometer"]["newest"]["field"]
        from_field = (math.degrees(math.atan2(field[1], field[0])) - 90) % 360
        check("compass: the heading is the one the field gives a phone lying flat, the top 200 degrees on from magnetic north, and CoreMotion's is the same",
              abs(from_field - 200) < 0.01 and abs(came["pulled"]["deviceMotion"]["heading"] - 200) < 0.01,
              dict(fromTheField=from_field, deviceMotion=came["pulled"]["deviceMotion"]["heading"]))
        check("compass: in landscape left it is referenced from the phone's right side, 90 degrees on",
              abs((compass["sideways"]["newest"] or {}).get("magnetic", -9) - 290) < 0.01, compass["sideways"])
        check("compass: with a filter of 10 degrees the delegate is told of the change once",
              compass["coarse"]["count"] == 1 and abs((compass["coarse"]["newest"] or {}).get("magnetic", -9) - 200) < 0.01, compass["coarse"])
        check("compass: the manager's heading property is the newest heading", abs((came["compassPulled"] or {}).get("magnetic", -9) - 200) < 0.01,
              came["compassPulled"])
        came = ask("compass: held still", 1.0)
        check("compass: held still, the one with the filter is told nothing more and the one with none goes on being told",
              came["compass"]["coarse"]["count"] == 0 and came["compass"]["compass"]["count"] >= 10, came["compass"])

        set_motion("flat", "turn", "90")
        came = ask("turn 90", 2.0)
        first = came["pulled"]["deviceMotion"]
        compass_first, coarse_turning = came["compass"]["compass"]["newest"] or {}, came["compass"]["coarse"]["count"]
        came = ask("turn 90, a second later", 1.0)
        second = came["pulled"]["deviceMotion"]
        seconds = max(came["uptime"] - result["rounds"][-2]["came"]["uptime"], 0.001)
        rate = ((second["attitude"][2] - first["attitude"][2]) % 360) / seconds
        check("turn 90: the gyroscope says 90 degrees a second about the vertical", close(came["gyro"]["newest"]["rate"], [0, 0, math.radians(90)], 0.001)
              and close(came["deviceMotion"]["newest"]["rotation"], [0, 0, math.radians(90)], 0.001), came["gyro"]["newest"])
        check("turn 90: and the attitude's yaw turns as much", 75 < rate < 105, dict(first=first["attitude"], second=second["attitude"], rate=rate))
        compass_second = came["compass"]["compass"]["newest"] or {}
        turned = ((compass_first.get("magnetic", 0) - compass_second.get("magnetic", 0)) % 360) / seconds
        check("turn 90: the compass turns as much, its heading going down as the yaw goes up, and the filter of 10 degrees is told every 10 or so",
              75 < turned < 105 and 8 <= coarse_turning <= 19, dict(first=compass_first.get("magnetic"), second=compass_second.get("magnetic"),
                                                                     turned=turned, coarse=coarse_turning))

        # The compass stopped and started again, as an app stops it.
        tool.stdin.write("compass stop\n")
        tool.stdin.flush()
        assert json.loads(tool.stdout.readline()).get("compass") == "stopped"
        came = ask("compass stopped", 1.0)
        check("compass: stopped, its delegate is told nothing", came["compass"]["compass"]["count"] == 0, came["compass"]["compass"])
        tool.stdin.write("compass start\n")
        tool.stdin.flush()
        assert json.loads(tool.stdout.readline()).get("compass") == "started"
        came = ask("compass started again", 1.0)
        check("compass: started again, it is told again", came["compass"]["compass"]["count"] >= 10, came["compass"]["compass"])

        # The World Magnetic Model as the library reckons it, against NOAA's test values for WMM-2025.
        worst, rows = [0.0, 0.0], []
        for year, kilometres, latitude, longitude, *published in WMM_TEST_VALUES:
            tool.stdin.write(f"field {latitude} {longitude} {kilometres} {year}\n")
            tool.stdin.flush()
            made = json.loads(tool.stdout.readline())
            reckoned = (made.get("field") or [math.inf] * 3) + [made.get("declination", math.inf)]
            worst = [max(worst[0], *(abs(a - b) for a, b in zip(reckoned[:3], published[:3]))), max(worst[1], abs(reckoned[3] - published[3]))]
            rows.append(dict(at=[year, kilometres, latitude, longitude], reckoned=[round(value, 2) for value in reckoned], published=published))
        result["magneticModel"] = rows
        check("the World Magnetic Model gives NOAA's test values for WMM-2025: the field within 0.1 nT, the declination within 0.01 degrees",
              worst[0] <= 0.1 and worst[1] <= 0.01, dict(worstNanotesla=worst[0], worstDegrees=worst[1]))

        set_motion("turn", "0", "tilt", "10", "0", "shake")
        came = ask("shake", 1.5)
        check("shake: the accelerometer throws past 2 g", came["peak"] > 2.0, came["peak"])
        came = ask("after the shake", 1.0)
        check("after the shake it is still again", came["peak"] < 1.01 and close(came["deviceMotion"]["newest"]["gravity"], gravity_of(10, 0), 0.001),
              dict(peak=came["peak"], motion=came["deviceMotion"]["newest"]))

        set_motion("flat", "walk")
        came = ask("walk", 4.0)
        steps = came["pedometer"].get("newest", {})
        check("walk: the activity is walking", came["activity"]["newest"].startswith("walking"), came["activity"])
        check("walk: the bounce is in the accelerometer, the user's acceleration and gravity apart",
              1.15 < came["peak"] < 1.4 and close(came["deviceMotion"]["newest"]["gravity"], [0, 0, -1], 0.001), dict(peak=came["peak"], motion=came["deviceMotion"]["newest"]))
        check("walk: the pedometer counts 110 a minute, with cadence and pace", 5 <= steps.get("steps", 0) <= 10 and abs(steps.get("cadence", 0) - 110 / 60) < 0.01
              and abs(steps.get("pace", 0) - 1 / (110 / 60 * 0.75)) < 0.01, steps)
        check("walk: a pedometer event resumes", came["pedometerEvents"] == [1], came["pedometerEvents"])
        check("the pedometer's dates are now's", steps.get("endedAgo", 99) < 2, steps)

        set_motion("run", "--pace", "170")
        came = ask("run", 3.0)
        check("run: running, at its cadence", came["activity"]["newest"].startswith("running") and abs(came["pedometer"]["newest"].get("cadence", 0) - 170 / 60) < 0.01
              and came["peak"] > 1.7, dict(activity=came["activity"], pedometer=came["pedometer"], peak=came["peak"]))

        set_motion("still", "floors", "2")
        came = ask("still, two floors up", 1.0)
        check("still: a pedometer event pauses and the activity is stationary", came["pedometerEvents"] == [0]
              and came["activity"]["newest"].startswith("stationary"), dict(events=came["pedometerEvents"], activity=came["activity"]))
        until(lambda: (ask("climbing", 2.0)["altitude"].get("newest") or {}).get("relative", 0) >= 5.99, 40, step=0)
        came = result["rounds"][-1]["came"]
        check("floors 2: the pedometer counts them, the altitude rises 6 m by the stairs", came["pedometerQuery"].get("up") == 2
              and abs(came["altitude"]["newest"]["relative"] - 6) < 0.01, dict(query=came["pedometerQuery"], altitude=came["altitude"]))
        check("floors 2: the pedometer's updates tell them too, with no step taken", came["pedometer"].get("newest", {}).get("up") == 2,
              came["pedometer"])
        wanted = 101.325 * (1 - 2.25577e-5 * 6) ** 5.25588
        check("the pressure is the standard atmosphere's, in kilopascals", abs(came["altitude"]["newest"]["pressure"] - wanted) < 0.001,
              dict(seen=came["altitude"]["newest"]["pressure"], wanted=wanted))

        set_motion("ground", "100", "height", "10")
        until(lambda: (ask("in the lift", 2.0)["altitude"].get("newest") or {}).get("relative", 0) >= 9.99, 30, step=0)
        came = result["rounds"][-1]["came"]
        check("height 10: up by a lift, no floors counted", abs(came["altitude"]["newest"]["relative"] - 10) < 0.01 and came["pedometerQuery"].get("up") == 2,
              dict(altitude=came["altitude"], query=came["pedometerQuery"]))
        check("the absolute altitude is the ground's and the height's", abs(came["absoluteAltitude"]["newest"]["altitude"] - 110) < 0.01,
              came["absoluteAltitude"])

        set_motion("drive")
        came = ask("drive", 1.0)
        check("drive: automotive", came["activity"]["newest"].startswith("automotive"), came["activity"])
        came = ask("queried", 0.5)
        check("the activity's query lists every gait in turn", came["activityQuery"][-5:] == ["walking (confidence 2)", "running (confidence 2)",
              "stationary (confidence 2)", "automotive (confidence 2)"][-5:] or came["activityQuery"][-4:] == ["walking (confidence 2)", "running (confidence 2)",
              "stationary (confidence 2)", "automotive (confidence 2)"], came["activityQuery"])

        recording = out / "recording.json"
        recording.write_text(json.dumps(dict(samples=[dict(t=t / 10, attitude=[t * 2, 0, 0], user=[0, 0, 0.1], height=t / 10) for t in range(0, 26)])))
        set_motion("still", "play", str(recording))
        came = ask("played", 3.5)
        check("play: the recording's last attitude, as CoreMotion reads it", close(came["deviceMotion"]["newest"]["attitude"][:2], [50, 0], 0.01)
              and close(came["deviceMotion"]["newest"]["user"], [0, 0, 0.1], 0.001), came["deviceMotion"]["newest"])

        # The app's clock eight hours back, moved by attrapp's clock library as a flight's replay moves it to the
        # flight's (TODO T55), in a process of its own: the motion file's times are the Mac's, the app's dates its own.
        tool.stdin.close()
        tool.wait(timeout=30)
        import clock_device
        behind, clock_library = 8 * 3600, clock_device.newest()
        result["clockLibrary"] = str(clock_library.relative_to(ROOT))
        (out / "data/Library/attrapp").mkdir(parents=True, exist_ok=True)
        (out / "data/Library/attrapp/clock.json").write_text(json.dumps(dict(device=dict(offset=-behind, anchor=time.time(), rate=1.0))) + "\n")
        keep(home, None)
        set_motion("flat")
        tool = subprocess.Popen([str(built / "probe")], env=dict(base, ATTRAPP_MOTION_PERMISSION="granted", DYLD_INSERT_LIBRARIES=f"{clock_library}:{built / LIBRARY}"),
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True)
        assert "ready" in json.loads(tool.stdout.readline())
        set_motion("walk")
        came = ask("walk, the app's clock back", 4.0)
        steps = came["pedometer"].get("newest", {})
        check("the app's clock is eight hours back", came.get("now") is not None and abs(came["now"] - time.time() + behind) < 60, came.get("now"))
        check("with the app's clock back, the walk's steps are counted, 110 a minute", 5 <= steps.get("steps", 0) <= 10
              and abs(steps.get("cadence", 0) - 110 / 60) < 0.01 and came["pedometerQuery"].get("steps", 0) >= 5, dict(pedometer=steps, query=came["pedometerQuery"]))
        check("and the pedometer's dates and the walk's start are on the app's clock", steps.get("endedAgo", 99) < 2
              and 0 <= (came["activity"].get("since") if came["activity"].get("since") is not None else -1) < 10, dict(pedometer=steps, activity=came["activity"]))
        set_motion("still", "turn", "90")
        first = ask("turn 90, the app's clock back", 2.0)["pulled"]["deviceMotion"]
        came = ask("turn 90 a second later, the app's clock back", 1.0)
        second = came["pulled"]["deviceMotion"]
        rate = ((second["attitude"][2] - first["attitude"][2]) % 360) / max(came["uptime"] - result["rounds"][-2]["came"]["uptime"], 0.001)
        check("with the app's clock back, a turn turns the attitude 90 degrees a second", 75 < rate < 105, dict(first=first["attitude"], second=second["attitude"], rate=rate))
        set_motion("turn", "0", "shake")
        came = ask("shake, the app's clock back", 1.5)
        check("with the app's clock back, a shake throws the accelerometer past 2 g", came["peak"] > 2.0, came["peak"])

    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, IndexError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if tool:
            tool.stdin.close()
            try:
                tool.wait(timeout=30)
            except subprocess.TimeoutExpired:
                tool.kill()
        result["passed"] = "stopped" not in result and all(each["passed"] for each in result["checks"])
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{sum(each['passed'] for each in result['checks'])} of {len(result['checks'])} checks passed; evidence/{label}/result.json")
    return result


# The journey in the device.

def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/motion/app` first"
    return app


def container(udid, bundle):
    found = xctest.simctl("get_app_container", udid, bundle, "data", limit=60)
    if found.returncode:
        raise RuntimeError(f"{bundle} is not installed in {udid}")
    return pathlib.Path(found.stdout.strip())


def said(udid, bundle):
    """What the app wrote the last time it read its motion, or None."""
    try:
        return json.loads((container(udid, bundle) / "Documents/moves.json").read_text())
    except (OSError, ValueError, RuntimeError):
        return None


def near(seen, wanted, within):
    return close(seen, wanted, within)


def watch(udid, bundle, test, limit):
    """Reads the app's moves.json until `test` holds of one, or the limit: what it read last, whether it held, and the
    largest acceleration it read on the way (the app keeps the peak between its reads)."""
    end, last, peak = time.time() + limit, None, 0.0
    while True:
        now = said(udid, bundle)
        if now:
            last, peak = now, max(peak, now.get("peak", 0))
            if test(now):
                return last, True, peak
        if time.time() > end:
            return last, False, peak
        time.sleep(0.15)


# What `run` changes in turn, and what the app is to show after it.
def head(said):
    return said.get("headphones") or {}


def pointed(said):
    return said.get("compass") or {}


def true_north(said, magnetic, model, place):
    """The compass at MAGNETIC degrees, and true north as the model has it at PLACE, where the app was told it is; with
    no PLACE the app knows none, and a phone's compass then has no true north (-1)."""
    compass = pointed(said)
    if abs(compass.get("magnetic", -9) - magnetic) > 0.5:
        return False
    if place is None:
        return compass.get("true") == -1
    told = compass.get("place") or [0, 0, 0]
    if not close(told[:2], list(place), 0.001):
        return False
    declination = field_of_the_earth(model, told[0], told[1], told[2] / 1000, year_now())[3]
    return abs(compass.get("true", -9) - (magnetic + declination) % 360) < 0.05


def tour(out, place=None):
    """The steps of `run` in turn: the words, what they mean, and what the app is to show after them. PLACE is where
    the app was told it is, if anywhere, for the compass's true north."""
    recording = out / "recording.json"
    recording.write_text(json.dumps(dict(samples=[dict(t=t / 10, attitude=[t * 2, 0, 0]) for t in range(0, 26)])))
    gravity_tilt = gravity_of(30, 0)
    gravity_roll = gravity_of(0, -45)
    model = magnetic_model(runtime_model())
    return [
        (["flat"], "gravity straight down", lambda s: near(s.get("gravity"), [0, 0, -1], 0.01) and near(s.get("acceleration"), [0, 0, -1], 0.01)),
        (["tilt", "30", "0"], "pitch 30", lambda s: abs(s.get("attitude", [0])[0] - 30) < 0.5 and near(s.get("gravity"), gravity_tilt, 0.01)),
        (["tilt", "0", "-45"], "roll -45", lambda s: abs(s.get("attitude", [0, 0])[1] + 45) < 0.5 and near(s.get("gravity"), gravity_roll, 0.01)),
        (["flat", "turn", "90"], "turning 90 a second", lambda s: near(s.get("deviceRotation"), [0, 0, math.radians(90)], 0.01)
         and near(s.get("rotation"), [0, 0, math.radians(90)], 0.01)),
        (["turn", "0"], "turned and still", lambda s: near(s.get("deviceRotation"), [0, 0, 0], 0.01)),
        (["heading", "290"], "the compass at 290 from magnetic north, and true north as the World Magnetic Model has it where the app was told "
         "it is, or none when it was told no place", lambda s: true_north(s, 290, model, place)),
        (["shake"], "shaken: UIKit's shake and the accelerometer's", None),
        (["walk"], "walking", lambda s: s.get("activity") == "walking" and abs(s.get("cadence", 0) - 110 / 60) < 0.01),
        (["run"], "running", lambda s: s.get("activity") == "running" and abs(s.get("cadence", 0) - 165 / 60) < 0.01),
        (["still", "floors", "2", "0"], "two floors up", lambda s: s.get("activity") == "stationary" and s.get("floorsUp") == 2
         and abs(s.get("altitude", 0) - 6) < 0.05),
        (["height", "10"], "up by a lift to 10 m", lambda s: abs(s.get("altitude", 0) - 10) < 0.05 and s.get("floorsUp") == 2),
        (["drive"], "in a car", lambda s: s.get("activity") == "automotive"),
        (["still", "play", str(recording)], "a recording played", lambda s: s.get("attitude") and abs(s["attitude"][0] - 50) < 0.5),
        (["headphones"], "AirPods put on: the delegate told, the head upright, the left bud's sensors",
         lambda s: head(s).get("connected") and head(s).get("events", [])[-1:] == ["connected"] and head(s).get("sensorLocation") == 1
         and near(head(s).get("attitude"), [0, 0, 0], 0.5)),
        (["head", "20", "0", "30"], "the head up 20 and turned 30 to the left of where it pointed when they connected",
         lambda s: near(head(s).get("attitude"), [20, 0, 30], 0.5) and near(head(s).get("gravity"), gravity_of(20, 0), 0.01)),
        (["headphones", "off"], "AirPods taken off: the delegate told", lambda s: not head(s).get("connected", True)
         and head(s).get("events", [])[-1:] == ["disconnected"]),
        (["none"], "no motion: as any Simulator", lambda s: not s.get("available", {}).get("accelerometer", True)
         and not pointed(s).get("available", True)),
    ]


def end(result, out, udid, began):
    try:
        xctest.simctl("shutdown", udid, limit=300)
    except subprocess.TimeoutExpired:
        result["shutdown"] = "timed out"
    xctest.leave_empty(udid)
    result["secondsUp"] = round(time.time() - began, 1)
    result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
    result.setdefault("passed", False)
    (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
    say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
        f"evidence/{out.name}/result.json")


def unlink_library(udid):
    """This library out of the device's folder of libraries, so that an app opened next is as built."""
    link = xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY
    if link.is_symlink():
        link.unlink()


def run(label, build_label, fixture):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"motion-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/motion-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    home = folder(udid)
    keep(home, None)
    unlink_library(udid)
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), weights={},
                  steps=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        # alerts=allow: the home-screen process answers the permission questions as a user who allows them, after 10 s.
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        # The place, which the compass's true north needs: the app may have it before it first opens, so it asks nothing.
        placed = [xctest.simctl("privacy", udid, "grant", "location", bundle, limit=60),
                  xctest.simctl("location", udid, "set", f"{STOCKHOLM[0]},{STOCKHOLM[1]}", limit=60)]
        result["place"] = dict(at=STOCKHOLM, given=[done.returncode == 0 or (done.stderr or done.stdout).strip()[:300] for done in placed])

        # As it is: the Simulator's CoreMotion, and UIKit's shake from the device's notifyutil with nothing in the app.
        # An app installed again keeps its data, and with it what an earlier journey's app wrote (motion-6).
        (container(udid, bundle) / "Documents/moves.json").unlink(missing_ok=True)
        launched = xctest.simctl("launch", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert until(lambda: said(udid, bundle) is not None, 90), "the app wrote nothing"
        asked, _, _ = watch(udid, bundle, lambda s: s.get("permission") != "not determined", 30)
        result["asItIs"] = asked
        say("as it is:", json.dumps(asked))
        before_shake = asked.get("shakes", 0)
        result["shakeAsItIs"] = dict(posted=shake(udid))
        shaken, seen, _ = watch(udid, bundle, lambda s: s.get("shakes", 0) > before_shake, 20)
        result["shakeAsItIs"].update(seen=seen, shakes=shaken.get("shakes"))
        say(f"as it is, shaken: {'seen' if seen else 'NOT seen'}; shakes {shaken.get('shakes')}")
        xctest.simctl("io", udid, "screenshot", str(out / "as-it-is.png"), limit=60)

        # With the library: the motion set in the device, which links the library where the home-screen process puts it
        # into the apps it opens; the app opened again as any app is.
        result["set"] = change(udid, ["flat"])
        assert result["set"]["library"]["inApps"].startswith("those opened"), f"the home screen takes no libraries: {result['set']['library']}"
        (container(udid, bundle) / "Documents/moves.json").unlink(missing_ok=True)
        launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        opened, seen, _ = watch(udid, bundle, lambda s: s.get("available", {}).get("accelerometer") and s.get("permission") == "authorized"
                                and s.get("activity"), 90)
        result["withTheLibraryAtLaunch"] = opened
        say("with the library:", json.dumps(opened))
        assert seen, f"the app did not see the motion with the library: {opened}"

        for index, (words, meaning, test) in enumerate(tour(out, STOCKHOLM)):
            started = time.time()
            count = (said(udid, bundle) or {}).get("shakes", 0)     # before the shake: UIKit hands it over at once (motion-5)
            entry = dict(words=words, meaning=meaning, set=change(udid, words)["now"])
            if words == ["shake"]:
                now, seen, peak = watch(udid, bundle, lambda s: s.get("shakes", 0) > count, 20)
                _, _, later = watch(udid, bundle, lambda s: False, 1.5)
                entry.update(seen=seen and max(peak, later) > 2.0, shakes=now.get("shakes"), peak=max(peak, later))
            else:
                now, seen, peak = watch(udid, bundle, test, 40)
                entry.update(seen=seen, peak=peak)
            if words == ["walk"]:
                # The steps counted while walking, against the cadence.
                first = said(udid, bundle) or {}
                time.sleep(4)                        # a fixed window to count steps over, not a wait for a condition
                second = said(udid, bundle) or {}
                rate = (second.get("steps", 0) - first.get("steps", 0)) / max(second.get("uptime", 0) - first.get("uptime", 0), 0.001)
                entry["stepsASecond"] = round(rate, 2)
                entry["seen"] = entry["seen"] and 1.2 < rate < 2.5 and peak > 1.1
                now = second
            entry["seconds"] = round(time.time() - started, 1)
            entry["app"] = now
            picture = out / f"step-{index}.png"
            xctest.simctl("io", udid, "screenshot", str(picture), limit=60)
            entry["picture"] = picture.name
            result["steps"].append(entry)
            say(f"{' '.join(words)}: {'seen' if entry['seen'] else 'NOT seen'} in {entry['seconds']} s; {json.dumps(now)[:400]}")
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        logged = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - began) / 60) + 2}m", "--style", "compact",
                               "--predicate", f'process == "{executable}" OR process == "tccd"', limit=600)
        (out / "app-log.txt").write_text(logged.stdout[-20_000_000:])
        result["libraryInTheApp"] = "attrapp-motion: in dev.scratch.simulacrum.moves" in logged.stdout
        result["passed"] = result["shakeAsItIs"]["seen"] and all(entry["seen"] for entry in result["steps"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        keep(home, None)
        end(result, out, udid, began)
    return result


def tests(label, fixture):
    """The motion as a fixture for an app's UI test: set in the device before the test runs. Nothing here hands the app
    the library: the device's home-screen process puts it into the app XCTest opens."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing"
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    home = folder(udid)
    keep(home, None)
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), weights={}, tests=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        granted = xctest.simctl("privacy", udid, "grant", "motion", bundle, limit=60)
        result["granted"] = granted.returncode == 0 or (granted.stderr or granted.stdout).strip()[:300]
        located = xctest.simctl("privacy", udid, "grant", "location", bundle, limit=60)
        result["grantedLocation"] = located.returncode == 0 or (located.stderr or located.stdout).strip()[:300]
        result["set"] = change(udid, ["tilt", "30", "0", "heading", "120", "walk"])
        assert result["set"]["library"]["inApps"].startswith("those opened"), f"the home screen takes no libraries: {result['set']['library']}"
        watcher = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watcher.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watcher)
        watcher.stop()
        outcome["heaviestDuring"] = watcher.heaviest
        result["tests"].append(outcome)
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
            f"heaviest {watcher.heaviest and watcher.heaviest['megabytesInTheDevice']} MB")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
        result["passed"] = outcome["verdict"] == "succeeded" and [case["result"] for case in outcome["cases"]] == ["passed"]
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        keep(home, None)
        end(result, out, udid, began)
    return result


def main():
    arguments = sys.argv[1:]
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["set"] and len(arguments) >= 2:
        try:
            print(json.dumps(change(arguments[1], arguments[2:]), indent=1))
        except (ValueError, RuntimeError, OSError) as error:
            raise SystemExit(f"motion_device.py: {error}")
        return
    if arguments[:1] == ["probe"] and len(arguments) == 3:
        raise SystemExit(0 if probe(arguments[1], arguments[2])["passed"] else 1)
    if arguments[:1] == ["run"] and len(arguments) == 4:
        raise SystemExit(0 if run(*arguments[1:])["passed"] else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 3:
        raise SystemExit(0 if tests(*arguments[1:])["passed"] else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
