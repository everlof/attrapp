#!/usr/bin/env python3
"""A flight recorder for an app in a Simulator: a session of it written down, its touches, its network and its clock, and
played into a new installation so that what happened happens again (TODO T55).

    flight_device.py build LABEL            attrapp's flight library (experiments/flight/attrapp-flight.m), its watcher
                                            (flightwatch.m) and its player (flightplay.m), built for the iOS Simulator,
                                            into build/flight-LABEL. Boots nothing
    flight_device.py record DEVICE BUNDLE [--minutes=60] [--env=NAME=VALUE …] [ARGUMENT …]
                                            begins a flight of the app in a booted device: the library where the device's
                                            home screen puts it into every app it opens, the network's recording on (as
                                            `attrapp network DEVICE on`), and the app opened again with the ARGUMENTs and
                                            the variables in its environment (as SIMCTL_CHILD_NAME gives them), so
                                            that the flight begins with its opening. From then on the app's touches are
                                            written down in the device, every touch and key the device is given, and each
                                            command of attrapp's that changes what the app is told (state, clock, motion,
                                            nfc, audio)
    flight_device.py stop DEVICE FOLDER     ends the flight and writes it to FOLDER, which must not exist: flight.json (the
                                            app, its version, the device, when the flight began, the clock the app saw then,
                                            the phone's state, what the device remembered of a hardware keyboard and the
                                            answers it held to "Open in …?" for the app), given.json (those commands, timed
                                            from when the app became active, with given/, the files they read), touches.json
                                            (each touch the app was given, timed so too), hands.json (every touch and key
                                            the device was given, the keyboard's among them, timed so too), network.har (its
                                            requests, as `attrapp network DEVICE har --app` gives them) and app/ (a copy of
                                            the app as it was installed)
    flight_device.py play DEVICE FOLDER [--fresh] [--real-clock]
                                            plays a flight into the app in a booted device: its network played from the
                                            flight alone, as `attrapp network DEVICE play --only --app` does, its clock set to
                                            when the flight began (not with --real-clock), the phone's state, the device's
                                            memory of a hardware keyboard and its answers to "Open in …?" made the flight's,
                                            the app opened as it was, and its touches, keys and commands given to the device
                                            at their times once it is active. With --fresh the app is installed again from
                                            the flight's copy first: a new installation with nothing in it. Then it says
                                            whether each touch began on the same control as in the flight and whether each
                                            request was answered from it. The rule and the clock are left, for looking
                                            further; `end` takes them away
    flight_device.py end DEVICE BUNDLE      what `play` left for the app taken away: its rules and its clock, and the
                                            phone's state, the device's memory of a hardware keyboard and its answers to
                                            "Open in …?" as they were before
    flight_device.py run LABEL FIXTURE [--port=5900]
                                            the journey: boot the lab's almost-empty device "SIMULACRUM NETWORK", install
                                            FIXTURE's app (experiments/flight/app, built by `xctest_device.py build`), record
                                            a flight of it while touching it (Next three times, each asking a server on the
                                            Mac, the switch, a drag of the slider, a word typed into the note on the screen's
                                            keyboard, Low Power Mode turned on with `attrapp state`, a URL of the app's
                                            opened with `xcrun simctl openurl` and Open tapped on the system's question
                                            that it brings), end the server, play
                                            the flight into a new installation of a device that remembers a hardware
                                            keyboard, and compare what the app showed after each.
                                            Evidence in evidence/LABEL; the device is shut down again, remembering none
    flight_device.py uitest LABEL FIXTURE   the second journey: the same device and app, a flight recorded while the
                                            fixture's UI test plays a session with XCTest's own taps and keys (testSession:
                                            Next three times, the switch, the slider, a word typed into the note), played
                                            into a new installation without the test, with the server on port 5900 gone

Real first. A touch is played as a finger on the screen sends it, to the compositor, which finds what is under it as it
always does (flightplay.m); the app is given it by UIKit as any other. What is played is what the device's HID event
system was given while the flight was recorded, written down by a monitor of it (flightwatch.m): every touch, on the
app and its keyboard, whose keys are views of the app's (flight-run-9), or on a question of the system's, which is
another process's, and every key of a hardware keyboard. The library writes down what the app was given and what each
touch began on (attrapp-flight.m), which the replay is compared by. The network is the network's library's
(network_device.py) and the clock the clock's (clock_device.py), each as its own command would set it.

What the other stand-ins tell the app is written down as the command that changed it: `attrapp state`, `clock`,
`motion`, `nfc` and `audio` each ask `given` after a change whether a flight of the device is being recorded, and it
keeps the command with when it began, and a copy of a file it read. So are simctl's own (SIMCTL_GIVEN): `stop` takes
the calls for the device from the simctl stand-in's journal, which has each call that came through it and when.
`play` gives each again at its time, as the command does, and sets the phone's state as it was when the flight began.

A hardware keyboard's key leaves a mark. iOS remembers it in the device's com.apple.keyboard.preferences and keeps the
screen's keyboard down from then on, across boots, until the preference goes: a flight typed on the screen's keyboard
types nothing in a device that remembers one. So a flight notes what the device remembered when it began, and `play`
sets it so (KEYBOARD_MODE).

The state is the device's file Library/attrapp/flight/flight.json, one flight at a time:
    {"id": "…", "kind": "recording" | "playing", "app": BUNDLE, "began": UNIX SECONDS, …}
and what the library writes, Library/attrapp/flight/touches.ndjson beside it, and the watcher, hands.ndjson.
"""
import datetime
import http.server
import json
import os
import pathlib
import plistlib
import shutil
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clock_device as clock                       # the app's clock (TODO T51)
import network_device as net                       # the app's network (TODO T48)
import state_device                                # the phone's state (TODO T47)
import xctest_device as xctest                     # the almost-empty device and how it is booted and shut down

ROOT = xctest.ROOT
LIBRARY, PLAYER, WATCHER = "attrapp-flight.dylib", "flightplay", "flightwatch"
SOURCES = ("attrapp-flight.m", "flightplay.m", "flightwatch.m", "flightwatch.entitlements")
# The network's lab device: a flight is as much its network as its touches.
DEVICE = net.DEVICE
# attrapp's commands whose changes a flight writes down and gives again, and what a file they read becomes in it.
GIVEN = ("state", "clock", "motion", "nfc", "audio")
KEPT = "flight:given/"
# simctl's own that tell an app something, which a flight takes from the stand-in's journal and gives again: where the
# phone is, a push, a URL opened, the look, a permission, a photo added.
SIMCTL_GIVEN = ("location", "push", "openurl", "ui", "privacy", "addmedia")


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
    folder = ROOT / "build" / f"flight-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    clang = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror"]
    library = subprocess.run(clang + ["-dynamiclib", "-framework", "Foundation", "-framework", "UIKit", str(HERE / "flight" / "attrapp-flight.m"),
                                      "-o", str(folder / LIBRARY)], capture_output=True, text=True, timeout=600)
    player = subprocess.run(clang + ["-framework", "Foundation", str(HERE / "flight" / "flightplay.m"), "-o", str(folder / PLAYER)],
                            capture_output=True, text=True, timeout=600)
    # A monitor of the HID event system is shown events only with its entitlement, which a Simulator reads from this
    # section of the executable (flightwatch-probe-1).
    watcher = subprocess.run(clang + ["-framework", "Foundation", str(HERE / "flight" / "flightwatch.m"), "-o", str(folder / WATCHER),
                                      f"-Wl,-sectcreate,__TEXT,__entitlements,{HERE / 'flight' / 'flightwatch.entitlements'}"],
                             capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(library.stdout + library.stderr + player.stdout + player.stderr + watcher.stdout + watcher.stderr)
    say(f"clang exited {library.returncode} for the library, {player.returncode} for the player and {watcher.returncode} for the watcher; "
        f"build/flight-{label}")
    return library.returncode or player.returncode or watcher.returncode


def newest():
    """The folder of the newest build, built now if there is none or its sources are newer."""
    builds = sorted((ROOT / "build").glob(f"flight-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    builds = [each.parent for each in builds if (each.parent / PLAYER).exists() and (each.parent / WATCHER).exists()]
    if builds and (builds[-1] / LIBRARY).stat().st_mtime >= max((HERE / "flight" / source).stat().st_mtime for source in SOURCES):
        return builds[-1]
    label = time.strftime("auto-%Y%m%d-%H%M%S")
    if build(label):
        raise RuntimeError(f"the flight library did not build; build/flight-{label}/build.txt says why")
    return ROOT / "build" / f"flight-{label}"


def folder(udid):
    """Where a device's flight is, and what the library writes of it."""
    return xctest.SIMULATORS / udid / "data/Library/attrapp/flight"


def held(udid):
    """The flight that is being recorded or played in the device, or None."""
    try:
        found = json.loads((folder(udid) / "flight.json").read_text())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) and found.get("id") else None


def hold(udid, flight):
    """The flight written in one move, so that the library never reads half a file, or taken away with None."""
    home = folder(udid)
    if flight is None:
        (home / "flight.json").unlink(missing_ok=True)
        return
    home.mkdir(parents=True, exist_ok=True)
    temporary = home / "flight.json.new"
    temporary.write_text(json.dumps(flight, indent=1) + "\n")
    os.replace(temporary, home / "flight.json")


def doing(flight):
    """What is being done with a held flight, in words."""
    return "recorded" if flight.get("kind") == "recording" else "played"


def written(udid, flight_id, name="touches.ndjson"):
    """What the library wrote of one flight, in the order written; with hands.ndjson, what the watcher wrote."""
    try:
        text = (folder(udid) / name).read_text()
    except OSError:
        return []
    found = []
    for line in text.splitlines():
        try:
            each = json.loads(line)
        except ValueError:
            continue
        if isinstance(each, dict) and each.get("flight") == flight_id:
            found.append(each)
    return found


def steps_of(lines):
    """The touches of a flight timed from the first time the app became active, as flightplay sends them, and that time
    (seconds of the Mac's monotonic clock). A touch's own time can come before the line that the app is active, which is
    written when the notification is handled: such a touch is kept, timed from zero."""
    active = next((each["uptime"] for each in lines if each.get("event") == "active"), None)
    if active is None:
        raise ValueError("the app never became active while the flight was recorded: the library was not in it, or it was not opened")
    steps = []
    for each in lines:
        if "phase" not in each:
            continue
        step = dict(at=round(max(0.0, each["uptime"] - active), 4), phase=each["phase"], finger=each["finger"], x=each["x"], y=each["y"])
        if each.get("target"):
            step["target"] = each["target"]
        steps.append(step)
    return active, steps


def hands_of(lines, active):
    """What the watcher wrote down of a flight (flightwatch.m), as flightplay sends it again: each hand of fingers, each
    key and each piece of text, timed from when the app became active. What came before is left out: the flight begins
    there."""
    steps = []
    for each in lines:
        at = round(each.get("uptime", 0) - active, 4)
        if at < 0:
            continue
        if each.get("kind") == "hand":
            steps.append(dict(at=at, hand=each.get("fingers", []), mask=each.get("mask", 0), x=each.get("x", 0), y=each.get("y", 0),
                              touch=each.get("touch", 0), range=each.get("range", 0), sender=each.get("sender")))
        elif each.get("kind") == "key":
            steps.append(dict(at=at, key=each["usage"], page=each.get("page", 7), down=bool(each.get("down")), sender=each.get("sender")))
        elif each.get("kind") == "text":
            steps.append(dict(at=at, text=each.get("text"), payload=each.get("payload", ""), encoding=each.get("encoding", 0),
                              quality=each.get("quality", 0), sender=each.get("sender")))
    return steps


def given_of(lines, active):
    """The commands written down in a flight, timed from when the app became active; one given before is given at
    once."""
    return [dict(at=round(max(0.0, each["uptime"] - active), 4), **{key: value for key, value in each.items() if key not in ("flight", "uptime")})
            for each in lines if each.get("operation") in GIVEN]


def recording(device):
    """The UDID of the booted device, by UDID or name, in which a flight is being recorded, and that flight; (None,
    None) if none is. Read from the devices' own files without asking CoreSimulator, since each of attrapp's commands
    that `given` is for asks it."""
    for state in sorted(xctest.SIMULATORS.glob("*/data/Library/attrapp/flight/flight.json")):
        udid = state.parents[4].name
        flight = held(udid)
        if not flight or flight.get("kind") != "recording":
            continue
        try:
            about = plistlib.loads((xctest.SIMULATORS / udid / "device.plist").read_bytes())
        except (OSError, plistlib.InvalidFileException):
            continue
        if about.get("state") == 3 and device in (udid, about.get("name")):  # 3: booted
            return udid, flight
    return None, None


def changes(operation, said):
    """Whether a command changes what an app is told, and is not one that only shows it."""
    what = list(said.get("what") or [])
    if operation == "nfc":
        return said.get("action") in ("present", "remove", "cancel", "seconds", "clear")
    if operation == "audio":
        return what[:1] == ["hear"]
    return operation in GIVEN and bool(what)


def files_of(operation, said):
    """Which of a command's words name files that it reads: what motion plays, what the app hears, the tags put near."""
    what = list(said.get("what") or [])
    if operation == "motion":
        return [index + 1 for index, word in enumerate(what[:-1]) if word == "play"]
    if operation == "audio":
        return [index + 1 for index, word in enumerate(what[:-1]) if word == "file" and index and what[index - 1] == "hear"]
    if operation == "nfc" and said.get("action") == "present":
        return [index for index, word in enumerate(what) if pathlib.Path(word).expanduser().is_file()]
    return []


def given(device, operation, said, began):
    """A command of attrapp's that changed what an app is told, written down in the flight being recorded in DEVICE, if
    one is: SAID is its words ({"what": […], "action", "app"}), BEGAN when it began, in seconds of the Mac's monotonic
    clock, which a flight is timed by. A file it read is kept in the flight, so that the replay reads the same."""
    said = {key: value for key, value in said.items() if value is not None}
    if not changes(operation, said):
        return None
    udid, flight = recording(device)
    if not flight:
        return None
    home = folder(udid)
    what = list(said.get("what") or [])
    for index in files_of(operation, said):
        source = pathlib.Path(what[index]).expanduser()
        if source.is_file():
            (home / "given").mkdir(exist_ok=True)
            kept = f"{len(list((home / 'given').iterdir())) + 1}-{source.name}"
            shutil.copy2(source, home / "given" / kept)
            what[index] = KEPT + kept
    line = dict(flight=flight["id"], uptime=round(began, 4), operation=operation, **dict(said, what=what))
    with open(home / "given.ndjson", "a") as out:
        out.write(json.dumps(line) + "\n")
    return line


def journal_calls(hours):
    """The calls of the last HOURS that the simctl stand-in's journal has (scripts/journal.py), oldest first."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import journal
    return journal.calls(hours)


def simctl_words(call):
    """A journal's call as (subcommand, device, the words after it); None for one with an option before them, which
    may name another set of devices."""
    asked = list(call.get("asked") or [])
    words = asked[asked.index("simctl") + 1:] if "simctl" in asked else []
    if len(words) < 2 or words[0].startswith("-") or words[1].startswith("-"):
        return None
    return words[0], words[1], words[2:]


def simctl_given(udid, began, active, out):
    """simctl's calls for the device from when the flight began, as steps timed from when the app became active, the
    files they read copied into OUT/given. The journal keeps the Mac's time, which is the monotonic clock plus what lies
    between them now. A call that failed, or whose payload came on its standard input, is left out and said."""
    name = plistlib.loads((xctest.SIMULATORS / udid / "device.plist").read_bytes()).get("name")
    between = time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW)
    steps, left = [], []
    for call in journal_calls((time.time() - began) / 3600 + 0.01):
        found = simctl_words(call)
        if call.get("at", 0) < began or not found or found[0] not in SIMCTL_GIVEN or found[1] not in (udid, name, "booted"):
            continue
        command, device, what = found
        if call.get("code") not in (None, 0):
            left.append(dict(command=command, what=what, why=f"it exited {call['code']} in the flight"))
            continue
        files = [len(what) - 1] if command == "push" and what else range(len(what)) if command == "addmedia" else []
        for index in files:
            if what[index] == "-":
                break
            source = pathlib.Path(call.get("folder") or ".") / pathlib.Path(what[index]).expanduser()
            if source.is_file():
                (out / "given").mkdir(exist_ok=True)
                kept = f"simctl-{len(list((out / 'given').iterdir())) + 1}-{source.name}"
                shutil.copy2(source, out / "given" / kept)
                what[index] = KEPT + kept
        if command == "push" and what[-1:] == ["-"]:
            left.append(dict(command=command, what=what, why="its payload came on simctl's standard input, which the journal does not keep"))
            continue
        steps.append(dict(at=round(max(0.0, call["at"] - between - active), 4), operation="simctl", command=command, what=what,
                          **({"device": device} if device == "booted" else {})))
    return steps, left


def give(udid, each, flight_folder):
    """One of a flight's commands given again to the device, as attrapp gives it, its kept files read from the flight."""
    what = [str(flight_folder / "given" / word[len(KEPT):]) if word.startswith(KEPT) else word for word in each.get("what", [])]
    operation = each["operation"]
    if operation == "simctl":
        done = xctest.simctl(each["command"], udid, *what, limit=120)
        if done.returncode:
            raise RuntimeError(f"simctl {each['command']} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
        return dict(exit=0)
    if operation == "state":
        return state_device.change(udid, what)
    if operation == "clock":
        return clock.change(udid, what, app=each.get("app"))
    if operation == "motion":
        import motion_device
        return motion_device.change(udid, what)
    if operation == "nfc":
        import nfc_device
        return nfc_device.command(udid, each["action"], what)
    if operation == "audio":
        import audio_device
        return audio_device.change(udid, what)
    raise ValueError(f"{operation} is not a command a flight gives")


def giving(udid, steps, start, flight_folder, done):
    """A flight's commands given again, each at START plus its time, while the player sends the touches; what became of
    each goes into DONE."""
    for each in steps:
        wait = start + each["at"] - time.clock_gettime(time.CLOCK_UPTIME_RAW)
        if wait > 0:
            time.sleep(wait)
        began = time.clock_gettime(time.CLOCK_UPTIME_RAW)
        line = dict(at=each["at"], operation=each["operation"], what=each.get("what", []), late=round(max(0.0, began - start - each["at"]) * 1000))
        try:
            give(udid, each, flight_folder)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            line["error"] = f"{type(error).__name__}: {error}"
        line["took"] = round(time.clock_gettime(time.CLOCK_UPTIME_RAW) - began, 2)
        done.append(line)


def phone_words(wanted, now):
    """The words of `attrapp state` that make the phone's state NOW into WANTED, as state_device.current says both."""
    words = []
    if wanted.get("battery") and wanted["battery"] != now.get("battery"):
        level, _, kind = wanted["battery"].partition(" ")
        words += ["battery", "none"] if wanted["battery"] == "none" else ["battery", level.rstrip("%"), kind or "unplugged"]
    if wanted.get("lowpower") in ("on", "off") and wanted["lowpower"] != now.get("lowpower"):
        words += ["lowpower", wanted["lowpower"]]
    if wanted.get("thermal") in state_device.THERMAL and wanted["thermal"] != now.get("thermal"):
        words += ["thermal", wanted["thermal"]]
    return words


def set_phone(udid, wanted):
    """The phone's state made WANTED where it differs; what it was before."""
    now = state_device.current(udid)
    words = phone_words(wanted, now)
    if words:
        state_device.change(udid, words)
    return now


def watch(udid, built, flight_id):
    """The watcher started for a flight being recorded (flightwatch.m): a process of the device's of its own, which ends
    with the recording. Whether it said that it watches."""
    home = folder(udid)
    with open(home / "watch.log", "a") as log:
        subprocess.Popen([*xctest.SIMCTL, "spawn", udid, str(built / WATCHER), str(home)], stdin=subprocess.DEVNULL, stdout=log,
                         stderr=subprocess.STDOUT, start_new_session=True)
    return until(lambda: any(each.get("event") == "watching" for each in written(udid, flight_id, "hands.ndjson")), 60)


def begun_in(hands):
    """How many touches began in what the device was given: a finger down that was not down in the hand before."""
    down, begun = set(), 0
    for step in hands:
        if "hand" in step:
            now = {each.get("finger") for each in step["hand"] if each.get("touch")}
            begun += len(now - down)
            down = now
    return begun


def touches_of(steps):
    """The touches of a flight, each from its finger's beginning to its end: where it began and ended, and how many
    moves the app was told of between. The compositor and UIKit join moves that come within one frame, so the moves
    are not compared one by one."""
    touches, going = [], {}
    for step in steps:
        if step["phase"] == "began":
            going[step["finger"]] = dict(began=step, ended=None, moves=0)
            touches.append(going[step["finger"]])
        elif step["finger"] in going:
            if step["phase"] == "moved":
                going[step["finger"]]["moves"] += 1
            else:
                going.pop(step["finger"])["ended"] = step
    return touches


def what(target):
    """What a touch began on, as it is compared: the control's identifier, else its label, else the view's class."""
    target = target or {}
    return target.get("identifier") or target.get("label") or target.get("class") or "nothing"


def answered_in(har):
    """Whether an archive holds an answer to play or a web socket with its messages; a flight with neither, its requests
    none or each failed before an answer, has nothing to answer from."""
    return any(int((entry.get("response") or {}).get("status") or 0) >= 100 or entry.get("_webSocketMessages")
               for entry in har.get("log", {}).get("entries", []))


# Requests begun within this many seconds of the one before are taken as asked for at once: an app that asks for two
# things together leaves it to the system which goes first (flight-real-1, whose two came in either order).
TOGETHER = 0.1


def requests_of(har):
    """An archive's requests in the order made, each as METHOD URL with who answered it and when it was begun."""
    return [dict(request=f"{entry['request']['method'].upper()} {entry['request']['url']}", served=entry.get("_served"), at=begun_at(entry))
            for entry in har.get("log", {}).get("entries", []) if isinstance(entry.get("request"), dict)]


def begun_at(entry):
    """When an archive's request was begun, in seconds of the epoch; None if the archive does not say."""
    try:
        return datetime.datetime.fromisoformat(entry["startedDateTime"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None


def in_turn(requests):
    """The requests as METHOD URL in the order begun, those begun within TOGETHER seconds of the one before in the order
    of their names; in the archive's order if a time is missing."""
    if any(each.get("at") is None for each in requests):
        return [each["request"] for each in requests]
    ordered, group, last = [], [], None
    for each in sorted(requests, key=lambda each: each["at"]):
        if group and each["at"] - last > TOGETHER:
            ordered += sorted(group)
            group = []
        group.append(each["request"])
        last = each["at"]
    return ordered + sorted(group)


def compare(flight_steps, replay_steps, flight_requests, replay_requests, screen=None):
    """Whether a replay did what the flight did: each touch began on the same thing, in turn, and each request the app
    made was one of the flight's, in turn, and was answered from it. With the screen's size in points, how far apart
    the app was told each touch began and ended in the two, at most."""
    began = [what(each.get("target")) for each in flight_steps if each["phase"] == "began"]
    again = [what(each.get("target")) for each in replay_steps if each["phase"] == "began"]
    different = [dict(touch=index + 1, flight=one, replay=two) for index, (one, two) in enumerate(zip(began, again)) if one != two]
    held_ones, made = in_turn(flight_requests), in_turn(replay_requests)
    not_held = [each for each in made if each not in held_ones]
    elsewhere = [each["request"] for each in replay_requests if each["served"] != "rule"]
    apart = None
    if screen:
        ends = [(one[end], two[end]) for one, two in zip(touches_of(flight_steps), touches_of(replay_steps)) for end in ("began", "ended")
                if one[end] and two[end]]
        apart = round(max([max(abs(one["x"] - two["x"]) * screen[0], abs(one["y"] - two["y"]) * screen[1]) for one, two in ends] or [0]), 2)
    return dict(touches=dict(flight=len(began), replay=len(again), sameOrder=began == again, different=different, steps=len(flight_steps),
                             stepsAgain=len(replay_steps), pointsApart=apart),
                requests=dict(flight=len(held_ones), replay=len(made), sameOrder=held_ones == made, notInTheFlight=not_held,
                              notAnsweredFromIt=elsewhere),
                same=began == again and held_ones == made and not elsewhere)


def network_on(udid):
    """Whether CFNetwork's recording is on in the device now: its preference holds a time still to come."""
    done = xctest.simctl("spawn", udid, "defaults", "read", net.DOMAIN, "har-capture-global", limit=60)
    try:
        return done.returncode == 0 and datetime.datetime.strptime(done.stdout.strip(), "%Y-%m-%d %H:%M:%S %z") > datetime.datetime.now(datetime.timezone.utc)
    except ValueError:
        return False


# What the device remembers of a hardware keyboard. Once a key of one has come, iOS writes both; with
# AutomaticMinimizationEnabled it keeps the screen's keyboard down, across boots, until the preference goes, and taken
# away in the booted device the keyboard is back at the app's next opening (flightwatch-probe-6).
# HardwareKeyboardLastSeen alone keeps nothing down (flight-run-8).
KEYBOARD_PREFERENCES = "com.apple.keyboard.preferences"
KEYBOARD_MODE = ("AutomaticMinimizationEnabled", "HardwareKeyboardLastSeen")


def keyboard_mode(udid):
    """What the booted device remembers of a hardware keyboard: each of KEYBOARD_MODE that it holds, and how."""
    mode = {}
    for key in KEYBOARD_MODE:
        read = xctest.simctl("spawn", udid, "defaults", "read", KEYBOARD_PREFERENCES, key, limit=60)
        if read.returncode == 0 and read.stdout.strip() in ("0", "1"):
            mode[key] = read.stdout.strip() == "1"
    return mode


def set_keyboard_mode(udid, mode):
    """The booted device made to remember what MODE says of a hardware keyboard, a key MODE has not taken away; what
    it remembered before."""
    was = keyboard_mode(udid)
    for key in KEYBOARD_MODE:
        if key in mode and was.get(key) != mode[key]:
            xctest.simctl("spawn", udid, "defaults", "write", KEYBOARD_PREFERENCES, key, "-bool", "YES" if mode[key] else "NO", limit=60)
        elif key not in mode and key in was:
            xctest.simctl("spawn", udid, "defaults", "delete", KEYBOARD_PREFERENCES, key, limit=60)
    return was


# LaunchServices' answers to "Open in …?", which it asks the first time a URL of an app's scheme comes from outside the
# app, `simctl openurl` among them, and keeps, as "OPENER-->SCHEME": the app; an app installed again keeps them
# (flightwatch-probe-8).
APPROVALS = "com.apple.launchservices.schemeapproval"


def approvals(udid, bundle):
    """The booted device's answers to "Open in …?" that name the app."""
    read = xctest.simctl("spawn", udid, "defaults", "export", APPROVALS, "-", limit=60)
    try:
        held = plistlib.loads(read.stdout.encode()) if read.returncode == 0 else {}
    except plistlib.InvalidFileException:
        held = {}
    return {key: value for key, value in held.items() if value == bundle}


def set_approvals(udid, bundle, wanted):
    """The booted device's answers to "Open in …?" for the app made WANTED; what they were before."""
    was = approvals(udid, bundle)
    for key in sorted(set(was) - set(wanted)):
        xctest.simctl("spawn", udid, "defaults", "delete", APPROVALS, key, limit=60)
    for key, value in sorted(wanted.items()):
        if was.get(key) != value:
            xctest.simctl("spawn", udid, "defaults", "write", APPROVALS, key, "-string", value, limit=60)
    return was


def seen_clock(udid, bundle):
    """The time the app sees now, as a moment with its offset, and the time zone it was given if any."""
    state = clock.held(udid, bundle)
    moment = datetime.datetime.fromtimestamp(clock.moved(state, time.time()), datetime.timezone.utc)
    return dict(time=moment.isoformat(timespec="seconds").replace("+00:00", "Z"), zone=state["zone"], moved=state["set"])


def launch(udid, bundle, arguments=(), environment=None):
    """The app opened again with ARGUMENTS and the variables of ENVIRONMENT, which `simctl launch` takes from its own
    as SIMCTL_CHILD_NAME; the caller's own SIMCTL_CHILD_ variables are left out, so that a replay is opened as its
    flight was."""
    given = {name: value for name, value in os.environ.items() if not name.startswith("SIMCTL_CHILD_")}
    given.update({f"SIMCTL_CHILD_{name}": value for name, value in (environment or {}).items()})
    launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle, *arguments], capture_output=True, text=True,
                              timeout=120, env=given)
    if launched.returncode:
        raise RuntimeError(f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}")


def device_of(udid):
    listing = json.loads(subprocess.check_output(xctest.SIMCTL + ["list", "devices", "-j"], timeout=180))
    for runtime, group in listing["devices"].items():
        for each in group:
            if each["udid"] == udid:
                return dict(udid=udid, name=each["name"], type=each.get("deviceTypeIdentifier"), runtime=runtime)
    return dict(udid=udid)


def installed(udid, bundle):
    found = xctest.simctl("get_app_container", udid, bundle, "app", limit=60)
    return pathlib.Path(found.stdout.strip()) if found.returncode == 0 and found.stdout.strip() else None


def record(device, bundle, minutes=60, arguments=(), environment=None):
    """`attrapp flight DEVICE record BUNDLE`: the flight begun, and the app opened again for it."""
    udid = clock.booted(device)
    if held(udid):
        raise ValueError(f"a flight is being {doing(held(udid))} in {device} already; `stop` or `end` it first")
    if not installed(udid, bundle):
        raise ValueError(f"{bundle} is not installed in {device}")
    built = newest()
    library = xctest.into_apps(udid, built / LIBRARY)
    flight_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{bundle}"
    for name in ("touches.ndjson", "hands.ndjson", "given.ndjson"):  # one flight at a time
        (folder(udid) / name).unlink(missing_ok=True)
    shutil.rmtree(folder(udid) / "given", ignore_errors=True)
    network_before = network_on(udid)
    network = net.command(udid, "on", minutes=minutes)
    began = time.time()
    hold(udid, dict(id=flight_id, kind="recording", app=bundle, began=began, arguments=list(arguments), environment=dict(environment or {}),
                    networkBefore=network_before, clock=seen_clock(udid, bundle), hardwareKeyboard=keyboard_mode(udid),
                    phone=state_device.current(udid), approvals=approvals(udid, bundle)))
    watched = watch(udid, built, flight_id)
    launch(udid, bundle, arguments, environment)
    active = until(lambda: any(each.get("event") == "active" for each in written(udid, flight_id)), 90)
    return dict(flight=flight_id, app=bundle, device=udid, active=active, watched=watched, library=library, network=network["recording"],
                **({} if active else dict(why="the app did not say it was active: the library is not in it")),
                **({} if watched else dict(watching="the watcher did not start, so only the app's own touches are kept: "
                                                    f"{folder(udid) / 'watch.log'} says why")))


def stop(device, out):
    """`attrapp flight DEVICE stop FOLDER`: the flight ended and written to FOLDER."""
    udid = clock.booted(device)
    flight = held(udid)
    if not flight or flight.get("kind") != "recording":
        raise ValueError(f"no flight is being recorded in {device}")
    out = pathlib.Path(out).expanduser()
    try:
        out.mkdir(parents=True)
    except FileExistsError:
        raise ValueError(f"{out} is there already; a flight goes into a new folder") from None
    hold(udid, None)                                 # the library and the watcher stop writing
    watched = until(lambda: any(each.get("event") == "done" for each in written(udid, flight["id"], "hands.ndjson")), 15)
    lines = written(udid, flight["id"])
    active, steps = steps_of(lines)
    hands = hands_of(written(udid, flight["id"], "hands.ndjson"), active)
    given_steps = given_of(written(udid, flight["id"], "given.ndjson"), active)
    if (folder(udid) / "given").is_dir():
        shutil.copytree(folder(udid) / "given", out / "given")
    from_simctl, left_out = simctl_given(udid, flight["began"], active, out)
    given_steps = sorted(given_steps + from_simctl, key=lambda each: each["at"])
    bundle, began = flight["app"], flight["began"]
    har, _ = net.archive(udid, f"{int(time.time() - began) + 60}s", bundle, since=began)
    app = installed(udid, bundle)
    info = plistlib.loads((app / "Info.plist").read_bytes()) if app else {}
    if app:
        (out / "app").mkdir()
        copied = subprocess.run(["/bin/cp", "-cR", str(app), str(out / "app" / app.name)], capture_output=True, text=True, timeout=600)
        if copied.returncode:                        # not on APFS: a plain copy
            shutil.copytree(app, out / "app" / app.name, symlinks=True)
    screen = next((each.get("screen") for each in lines if each.get("event") == "active"), None)
    about = dict(id=flight["id"], app=bundle, version=info.get("CFBundleShortVersionString"), build=info.get("CFBundleVersion"), device=device_of(udid),
                 began=datetime.datetime.fromtimestamp(began).astimezone().isoformat(timespec="milliseconds"), seconds=round(time.time() - began, 1),
                 arguments=flight.get("arguments", []), environment=flight.get("environment", {}), clock=flight.get("clock"),
                 phone=flight.get("phone"), hardwareKeyboard=flight.get("hardwareKeyboard", {}), approvals=flight.get("approvals", {}),
                 given=len(given_steps), notGiven=left_out,
                 screen=screen, activeUptime=active, processes=sorted({each["pid"] for each in lines if "pid" in each}), touches=len(steps),
                 hands=sum(1 for each in hands if "hand" in each), keys=sum(1 for each in hands if "key" in each),
                 texts=sum(1 for each in hands if "payload" in each), watched=watched,
                 begun=dict(app=sum(1 for each in steps if each["phase"] == "began"), device=begun_in(hands)),
                 requests=len(har["log"]["entries"]))
    (out / "flight.json").write_text(json.dumps(about, indent=1) + "\n")
    (out / "touches.json").write_text(json.dumps(steps, indent=1) + "\n")
    (out / "hands.json").write_text(json.dumps(hands, indent=1) + "\n")
    (out / "given.json").write_text(json.dumps(given_steps, indent=1) + "\n")
    (out / "network.har").write_text(json.dumps(har, indent=1) + "\n")
    if not flight.get("networkBefore"):
        net.command(udid, "off")
    return dict(about, folder=str(out), beganOn=[what(each.get("target")) for each in steps if each["phase"] == "began"])


def play(device, flight_folder, fresh=False, real_clock=False):
    """`attrapp flight DEVICE play FOLDER`: the flight played into the app, and how the replay compares."""
    flight_folder = pathlib.Path(flight_folder).expanduser()
    try:
        flight = json.loads((flight_folder / "flight.json").read_text())
        steps = json.loads((flight_folder / "touches.json").read_text())
        har = json.loads((flight_folder / "network.har").read_text())
    except (OSError, ValueError) as error:
        raise ValueError(f"{flight_folder} is not a flight ({type(error).__name__})") from error
    # What the device was given is played when the watcher wrote it down; else what the app was given.
    try:
        hands = json.loads((flight_folder / "hands.json").read_text())
    except (OSError, ValueError):
        hands = []
    sending = hands or steps
    try:
        given_steps = json.loads((flight_folder / "given.json").read_text())
    except (OSError, ValueError):
        given_steps = []
    bundle = flight["app"]
    udid = clock.booted(device)
    if held(udid):
        raise ValueError(f"a flight is being {doing(held(udid))} in {device} already; `stop` or `end` it first")
    built, home = newest(), net.folder(udid)
    if fresh:
        copy = next(iter(sorted((flight_folder / "app").glob("*.app"))), None)
        if not copy:
            raise ValueError(f"{flight_folder} has no copy of the app")
        xctest.simctl("terminate", udid, bundle, limit=60)
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(copy), limit=300)
        if done.returncode:
            raise RuntimeError(f"install exited {done.returncode}: {done.stderr.strip()[:300]}")
    elif not installed(udid, bundle):
        raise ValueError(f"{bundle} is not installed in {device}; --fresh installs the flight's copy")
    # The flight's network is the whole network for the app: what it holds is answered from it, anything else fails as
    # with no connection, and a flight with no answer in it leaves the app offline: ThreadingMobile's demo asks a host
    # that does not exist, and its requests failed in the flight before an answer (flight-real-1).
    if answered_in(har):
        rule = net.command(udid, "play", [str(flight_folder / "network.har")], app=bundle, only=True)["rule"]
    else:
        rule = net.command(udid, "bad", ["offline"], app=bundle)["rule"]
    left = dict(rules=[rule["id"]], clock=not real_clock)
    if not real_clock:
        wanted = flight.get("clock") or {}
        clock.change(udid, ["now", wanted["time"], *(["zone", wanted["zone"]] if wanted.get("zone") else [])], app=bundle)
    if "hardwareKeyboard" in flight:                 # a flight from before it was noted leaves the device's as it is
        left["hardwareKeyboard"] = set_keyboard_mode(udid, flight["hardwareKeyboard"])
    if flight.get("phone"):
        left["phone"] = set_phone(udid, flight["phone"])
    if "approvals" in flight:
        left["approvals"] = set_approvals(udid, bundle, flight["approvals"])
    folder(udid).mkdir(parents=True, exist_ok=True)
    try:
        everything = json.loads((folder(udid) / "left.json").read_text())
    except (OSError, ValueError):
        everything = {}
    (folder(udid) / "left.json").write_text(json.dumps(dict(everything, **{bundle: left})) + "\n")
    play_id = f"{time.strftime('%Y%m%d-%H%M%S')}-play-{bundle}"
    (folder(udid) / "touches.ndjson").unlink(missing_ok=True)
    gave = []
    library = xctest.into_apps(udid, built / LIBRARY)
    began = time.time()
    hold(udid, dict(id=play_id, kind="playing", app=bundle, of=flight["id"], began=began))
    try:
        launch(udid, bundle, flight.get("arguments", []), flight.get("environment"))
        if not until(lambda: any(each.get("event") == "active" for each in written(udid, play_id)), 90):
            raise RuntimeError(f"the app did not say it was active: the library is not in it ({library['inApps']})")
        lines = written(udid, play_id)
        start = next(each["uptime"] for each in lines if each.get("event") == "active")
        screen = next((each.get("screen") for each in lines if each.get("event") == "active"), None)
        plan = folder(udid) / f"{play_id}.steps.json"
        plan.write_text(json.dumps(sending) + "\n")
        last = max([each["at"] for each in sending + given_steps] or [0])
        giver = threading.Thread(target=giving, args=(udid, given_steps, start, flight_folder, gave), daemon=True)
        giver.start()
        sent = xctest.simctl("spawn", udid, str(built / PLAYER), str(plan), f"{start:.6f}", limit=int(last) + 300)
        (folder(udid) / f"{play_id}.sent.ndjson").write_text(sent.stdout + sent.stderr)
        giver.join(max(0.0, start + last - time.clock_gettime(time.CLOCK_UPTIME_RAW)) + 120)
        said = [json.loads(line) for line in sent.stdout.splitlines() if line.startswith("{")]
        time.sleep(2)                                # what the last touch set off
        replay = written(udid, play_id)
        _, replay_steps = steps_of(replay)
        replayed, _ = net.archive(udid, f"{int(time.time() - began) + 60}s", bundle, since=began)
    finally:
        hold(udid, None)
    compared = compare(steps, replay_steps, requests_of(har), requests_of(replayed), flight.get("screen"))
    late = sorted(each["late"] for each in said if "late" in each)
    return dict(flight=flight["id"], played=play_id, app=bundle, fresh=fresh, clock=None if real_clock else flight.get("clock"),
                sentAs="what the device was given" if hands else "what the app was given",
                hardwareKeyboard=dict(flight=flight.get("hardwareKeyboard"), before=left.get("hardwareKeyboard")),
                phone=dict(flight=flight.get("phone"), before=left.get("phone")),
                approvals=dict(flight=flight.get("approvals"), before=left.get("approvals")), given=dict(of=len(given_steps), done=gave),
                sent=next((each for each in said if "sent" in each), None), shifted=next((each["shifted"] for each in said if "shifted" in each), 0),
                services=next((each["services"] for each in said if "services" in each), None),
                realTime=next((each["realTime"] for each in said if "realTime" in each), None), lateMedian=late[len(late) // 2] if late else 0,
                sentLog=str(folder(udid) / f"{play_id}.sent.ndjson"),
                lateMost=max(late or [0]), screen=dict(flight=flight.get("screen"), replay=screen, same=flight.get("screen") == screen),
                compared=compared, archive=replayed, touchesAgain=replay_steps, left=dict(left, undo=f"attrapp flight {device} end {bundle}"))


def end(device, bundle):
    """`attrapp flight DEVICE end BUNDLE`: what `play` left for the app taken away, and the phone's state, the device's
    memory of a hardware keyboard and its answers to "Open in …?" given back."""
    udid = clock.booted(device)
    path = folder(udid) / "left.json"
    try:
        left = json.loads(path.read_text())
    except (OSError, ValueError):
        left = {}
    mine = left.pop(bundle, None)
    done = dict(app=bundle, rules=[], clock=False)
    if mine:
        held_ids = {each.get("id") for each in net.rules(net.folder(udid))[0]}
        ids = [each for each in mine.get("rules", []) if each in held_ids]
        if ids:
            done["rules"] = [each["id"] for each in net.clear(net.folder(udid), ids)]
        if mine.get("clock"):
            clock.change(udid, ["reset"], app=bundle, place=False)
            done["clock"] = True
        if "hardwareKeyboard" in mine:
            set_keyboard_mode(udid, mine["hardwareKeyboard"])
            done["hardwareKeyboard"] = mine["hardwareKeyboard"]
        if mine.get("phone"):
            set_phone(udid, mine["phone"])
            done["phone"] = mine["phone"]
        if "approvals" in mine:
            set_approvals(udid, bundle, mine["approvals"])
            done["approvals"] = mine["approvals"]
        path.write_text(json.dumps(left) + "\n")
    flight = held(udid)
    if flight and flight.get("app") == bundle:
        hold(udid, None)
        done["flight"] = f"{flight['id']} was being {doing(flight)}; it ended there, and nothing of it is kept"
    return done


def command(device, action, words):
    """`attrapp flight DEVICE ACTION …` with its words as given: record BUNDLE [--minutes=N] [--env=NAME=VALUE …]
    [ARGUMENT …], stop FOLDER, play FOLDER [--fresh] [--real-clock], end BUNDLE."""
    flags = [each for each in words if each in ("--fresh", "--real-clock") or each.startswith(("--minutes=", "--env="))]
    rest = [each for each in words if each not in flags]
    if action == "record" and rest:
        minutes = next((float(each.split("=", 1)[1]) for each in flags if each.startswith("--minutes=")), 60.0)
        variables = [each.removeprefix("--env=") for each in flags if each.startswith("--env=")]
        if any("=" not in each or each.startswith("=") for each in variables):
            raise ValueError("--env takes NAME=VALUE")
        return record(device, rest[0], minutes, rest[1:], dict(each.split("=", 1) for each in variables))
    if action == "stop" and len(rest) == 1:
        return stop(device, rest[0])
    if action == "play" and len(rest) == 1:
        played = play(device, rest[0], fresh="--fresh" in flags, real_clock="--real-clock" in flags)
        return {key: value for key, value in played.items() if key not in ("archive", "touchesAgain")}
    if action == "end" and len(rest) == 1:
        return end(device, rest[0])
    raise ValueError(dict(record="record takes the app's bundle identifier, then any arguments to open it with",
                          stop="stop takes the new folder that the flight goes into", play="play takes the flight's folder",
                          end="end takes the app's bundle identifier").get(action, f"{action} is not one of record, stop, play and end"))


# The journey.

class Items(http.server.BaseHTTPRequestHandler):
    """/item/N answers the name of item N, with the time the server gave it, so that an answer from the flight is told
    from one from the server."""
    asked = []

    def do_GET(self):
        number = self.path.rsplit("/", 1)[-1]
        body = json.dumps(dict(name=f"item {number} from the server at {time.strftime('%H:%M:%S')}")).encode()
        Items.asked.append(dict(at=time.time(), path=self.path))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *arguments):
        pass


def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("Flight.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/flight/app` first"
    return app


def shown(udid, bundle):
    """What the fixture wrote last: Documents/flight.json in its container."""
    container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
    try:
        return json.loads((pathlib.Path(container) / "Documents/flight.json").read_text()) if container else None
    except (OSError, ValueError):
        return None


def centre(frame):
    return frame[0] + frame[2] / 2, frame[1] + frame[3] / 2


def touching(said):
    """The fingers of whoever uses the app while the flight is recorded, as flightplay sends them: Next three times, a
    second apart from each answer, the switch, and the slider's knob dragged to seven tenths of its track."""
    frames = said["frames"]
    steps, at = [], 1.0
    for _ in range(3):
        x, y = centre(frames["next"])
        steps += [dict(at=at, phase="began", finger=1, x=x, y=y), dict(at=at + 0.08, phase="ended", finger=1, x=x, y=y)]
        at += 2.0
    x, y = centre(frames["keep"])
    steps += [dict(at=at, phase="began", finger=1, x=x, y=y), dict(at=at + 0.08, phase="ended", finger=1, x=x, y=y)]
    at += 2.0
    x, y = centre(frames["levelThumb"])
    to = frames["level"][0] + frames["level"][2] * 0.7
    steps.append(dict(at=at, phase="began", finger=1, x=x, y=y))
    for index in range(1, 31):
        steps.append(dict(at=round(at + index * 0.02, 3), phase="moved", finger=1, x=round(x + (to - x) * index / 30, 5), y=y))
    steps.append(dict(at=round(at + 0.7, 3), phase="ended", finger=1, x=to, y=y))
    return steps


# Where the letters are on the screen's keyboard of an iPhone in portrait, iOS 27.2, as fractions of the keyboard's frame:
# rows ten keys wide, the second indented by half a key and the third by a key and a half, at these heights
# (flightwatch-probe-2 found the rows by tapping the keyboard's middle at seven heights: t, y, g, g, v, v, space).
ROWS = (("qwertyuiop", 0.0, 0.16), ("asdfghjkl", 0.05, 0.32), ("zxcvbnm", 0.15, 0.48))
WORD = "flight"
# What a device remembers once a hardware keyboard's key has come (flightwatch-probe-6).
HARDWARE = {"AutomaticMinimizationEnabled": True, "HardwareKeyboardLastSeen": True}


def key_at(letter, keyboard):
    """Where LETTER's key is, from 0 to 1 of the screen, given the keyboard's frame there: [x, y, width, height]."""
    for row, indent, height in ROWS:
        if letter in row:
            return keyboard[0] + keyboard[2] * (indent + (row.index(letter) + 0.5) / 10), keyboard[1] + keyboard[3] * height
    raise ValueError(f"no key for {letter!r} on the keyboard")


URL = "attrappflight://flight/hello"
# The middle of Open on LaunchServices' question, as the home-screen process shows it over the fixture on an iPhone 18
# Pro in portrait, from 0 to 1 of the screen (flightwatch-probe-8's alert.png).
OPEN = (0.684, 0.542)


def asked_to_open(out):
    """How often the home-screen process showed LaunchServices' "Open in …?" in a journey, and how often Open answered it."""
    shown, opened = set(), 0
    for line in (out / "home.ndjson").read_text().splitlines():
        try:
            each = json.loads(line)
        except ValueError:
            continue
        said = each.get("detail") or {}
        if each.get("step") == "alert shown" and said.get("source") == "lsd":
            shown.add(said.get("token"))
        elif each.get("step") == "alert answered" and said.get("token") in shown and said.get("button") == 0:
            opened += 1
    return len(shown), opened


def told_url(said):
    """The first URL the fixture was asked to open, and when, in seconds after it became active; (None, None) if none."""
    active, first = said.get("active", -1), next(iter(said.get("urls", [])), None)
    return (first["url"], round(first["at"] - active, 3)) if first and active >= 0 else (None, None)


def told_low_power(said):
    """When the fixture was first told that Low Power Mode is on, in seconds after it became active; None if never."""
    active = said.get("active", -1)
    at = next((each[0] for each in said.get("powers", []) if each[1] == 1), None)
    return round(at - active, 3) if at is not None and active >= 0 else None


def slider_alike(recorded, replayed, compared):
    """Whether the slider ended where it ended, to 0.001; None when the app was told fewer moves in the flight than in
    the replay. iOS 27's slider carries on with the finger's last speed, which UIKit takes from the last moves, and
    UIKit hands an app one touch a frame: moves that reach a busy app close together reach it as one. The replay sends
    every move the device was given on time, so a flight whose app lost some cannot be played to the same end
    (flight-uitest-7 and -8: 0.7274 in the flight, 0.7192 in the replay, where it ends when nothing is lost)."""
    if compared["touches"]["stepsAgain"] > compared["touches"]["steps"]:
        return None
    return abs((recorded.get("level") or 0) - (replayed.get("level") or -1)) <= 0.001


def typing(keyboard, word):
    """The finger that types WORD on the screen's keyboard, a key a quarter of a second."""
    steps = []
    for index, letter in enumerate(word):
        x, y = (round(each, 5) for each in key_at(letter, keyboard))
        at = 0.5 + index * 0.25
        steps += [dict(at=at, phase="began", finger=1, x=x, y=y), dict(at=round(at + 0.06, 3), phase="ended", finger=1, x=x, y=y)]
    return steps


def run(label, fixture, port=5900):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Items)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)), checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began = time.time()
    try:
        # The system's questions shown as SpringBoard shows them, each waiting for a tap (homescreen.m).
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask")
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        # The word is typed on the screen's keyboard, which a hardware key sent to the lab's device before keeps down,
        # and the URL is to bring LaunchServices' question, which an earlier answer would keep away.
        result["hardwareKeyboardBefore"] = set_keyboard_mode(udid, {})
        result["approvalsBefore"] = set_approvals(udid, bundle, {})
        result["recording"] = record(udid, bundle, arguments=["-base", base])
        assert result["recording"]["active"], result["recording"]
        assert until(lambda: (shown(udid, bundle) or {}).get("frames", {}).get("levelThumb"), 60), "the app wrote no frames"
        result["opened"] = shown(udid, bundle)
        # The user's fingers, sent as the player sends any touch, timed from when each plan is sent.
        def fingers(name, steps):
            plan = out / f"{name}.json"
            plan.write_text(json.dumps(steps, indent=1) + "\n")
            start = time.clock_gettime(time.CLOCK_UPTIME_RAW) + 1.0
            sent = xctest.simctl("spawn", udid, str(newest() / PLAYER), str(plan), f"{start:.6f}", limit=300)
            (out / f"{name}.ndjson").write_text(sent.stdout + sent.stderr)
        fingers("fingers", touching(result["opened"]))
        until(lambda: len((shown(udid, bundle) or {}).get("items", [])) >= 3, 20)
        time.sleep(1)
        # The note tapped, and once the keyboard is up a word typed on it, a key at a time.
        x, y = centre(shown(udid, bundle)["frames"]["note"])
        fingers("note", [dict(at=0, phase="began", finger=1, x=x, y=y), dict(at=0.08, phase="ended", finger=1, x=x, y=y)])
        assert until(lambda: (shown(udid, bundle) or {}).get("frames", {}).get("keyboard"), 30), "the keyboard did not come up"
        fingers("typing", typing(shown(udid, bundle)["frames"]["keyboard"], WORD))
        until(lambda: (shown(udid, bundle) or {}).get("note") == WORD, 10)
        # Low Power Mode turned on while the flight is recorded, as anybody turns it on: with attrapp's own command.
        told = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "state", udid, "lowpower", "on"], capture_output=True, text=True,
                              timeout=300)
        result["lowPowerCommand"] = dict(exit=told.returncode, said=(told.stdout + told.stderr)[-400:])
        until(lambda: (shown(udid, bundle) or {}).get("lowPower"), 30)
        # A URL of the app's opened as anybody opens one: `xcrun simctl openurl` through the stand-in on PATH, whose
        # journal the flight takes it from.
        opened = subprocess.run(["xcrun", "simctl", "openurl", udid, URL], capture_output=True, text=True, timeout=300)
        result["openurlCommand"] = dict(exit=opened.returncode, said=(opened.stdout + opened.stderr)[-400:])
        # The first URL of its scheme from outside the app brings LaunchServices' "Open in …?", another process's,
        # which the user's finger answers: only the watcher has that touch.
        assert until(lambda: asked_to_open(out)[0] >= 1, 30), "LaunchServices did not ask to open the URL"
        time.sleep(1)
        fingers("open", [dict(at=0, phase="began", finger=1, x=OPEN[0], y=OPEN[1]), dict(at=0.08, phase="ended", finger=1, x=OPEN[0], y=OPEN[1])])
        until(lambda: (shown(udid, bundle) or {}).get("urls"), 30)
        time.sleep(1)
        result["recorded"] = shown(udid, bundle)
        say("recorded: the app shows", json.dumps({key: result["recorded"].get(key) for key in ("asked", "items", "kept", "level", "note", "lowPower", "opened")}),
            f"low power {told_low_power(result['recorded'])} s and the URL {told_url(result['recorded'])[1]} s after it became active")
        result["stopped"] = stop(udid, out / "flight")
        result["serverAsked"] = list(Items.asked)
        server.shutdown()
        server.server_close()
        say(f"the flight has {result['stopped']['touches']} touches of the app's, {result['stopped']['hands']} hands of the device's and "
            f"{result['stopped']['requests']} requests; the server is gone")
        # As if a hardware keyboard had been used since: `play` gives the device the flight's memory of none, and `end`
        # gives this back.
        set_keyboard_mode(udid, HARDWARE)
        result["played"] = play(udid, out / "flight", fresh=True)
        shutil.copyfile(result["played"]["sentLog"], out / "sent.ndjson")
        result["replayed"] = shown(udid, bundle)
        say("replayed: the app shows", json.dumps({key: (result["replayed"] or {}).get(key) for key in ("asked", "items", "kept", "level", "note", "lowPower", "opened")}),
            f"low power {told_low_power(result['replayed'] or {})} s and the URL {told_url(result['replayed'] or {})[1]} s after it became active")
        recorded, replayed = result["recorded"], result["replayed"] or {}
        opened = [datetime.datetime.fromisoformat(each["opened"].removeprefix("opened ")) for each in (recorded, replayed) if each.get("opened")]
        result["checks"] = {
            "the flight holds every touch and request": result["stopped"]["touches"] >= 10 and result["stopped"]["requests"] == 3
                                                        and result["stopped"]["watched"],
            "the device was given each touch the app was told, and Open on the system's question": result["stopped"]["begun"]["device"]
                                                                                                 == result["stopped"]["begun"]["app"] + 1,
            "the system asked to open the URL in the replay too, and the replayed finger answered": asked_to_open(out) == (2, 2),
            # The keyboard's keys are views of the app's (UIKeyboardLayoutStar), so the app is told their touches too.
            "the note was typed on the screen's keyboard": recorded.get("note") == WORD
                                                           and sum(each.startswith("UIKeyboard") for each in result["stopped"]["beganOn"]) == len(WORD),
            "the replay was a new installation, with the server gone": result["played"]["fresh"] and len(Items.asked) == len(result["serverAsked"]),
            "each touch began on the same control as in the flight": result["played"]["compared"]["touches"]["sameOrder"],
            "each request was answered from the flight": result["played"]["compared"]["requests"]["sameOrder"]
                                                         and not result["played"]["compared"]["requests"]["notAnsweredFromIt"],
            "the app shows what it showed": all(recorded.get(key) == replayed.get(key) for key in ("asked", "items", "item", "kept", "note", "lowPower")),
            "the flight holds what attrapp and simctl told the app, and gave it again": result["stopped"]["given"] == 2
                and not result["stopped"]["notGiven"] and len(result["played"]["given"]["done"]) == 2
                and not any("error" in each for each in result["played"]["given"]["done"]),
            # Each is given again at the moment it began in the flight; how long it takes to tell the app is its own,
            # a second or two on a busy Mac.
            "Low Power Mode came when it came": None not in (told_low_power(recorded), told_low_power(replayed))
                                                and abs(told_low_power(recorded) - told_low_power(replayed)) <= 2.0,
            "the URL came when it came": told_url(recorded)[0] == told_url(replayed)[0] == URL
                                         and abs(told_url(recorded)[1] - told_url(replayed)[1]) <= 2.0,
            # iOS 27's slider carries on with the finger's last speed, which UIKit takes from the events' stamps. Stamped
            # when sent, on a busy Mac, it ended 0.005 to 0.046 apart (flight-run-2 to -10); stamped with their moments
            # in the flight, at 0.7106 in flight and replay alike (flight-run-11 to -13).
            "the slider ended where it ended, where the flight's app was told every move":
                slider_alike(recorded, replayed, result["played"]["compared"]) is not False,
            "the app's clock began where it began": len(opened) == 2 and abs((opened[0] - opened[1]).total_seconds()) <= 15,
        }
        result["ended"] = end(udid, bundle)
        result["hardwareKeyboardAfterEnd"] = keyboard_mode(udid)
        set_approvals(udid, bundle, {})              # the lab's device left with no answer, for the next journey
        result["checks"]["the replay had the flight's keyboard, and the device its own again after end"] = (
            result["played"]["hardwareKeyboard"] == dict(flight={}, before=HARDWARE) and result["hardwareKeyboardAfterEnd"] == HARDWARE)
        set_keyboard_mode(udid, {})                  # the lab's device left remembering none
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        server.shutdown()
        server.server_close()
        if held(udid):
            hold(udid, None)                         # the watcher ends with it
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json")
    return result


# The fixture's UI test that plays a user's session with XCTest's own taps and keys, and the port of the journey's
# server, which the test names (experiments/flight/app/UITests).
SESSION_TEST, SESSION_PORT = "testSession", 5900


class Unwatched:
    """xctest_device.xcodebuild's watch, for a run whose weight nobody watches."""
    too_heavy = False


def uitest(label, fixture):
    """A flight recorded while the fixture's UI test plays a session, then played into a new installation without it."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} is not built for testing; `xctest_device.py build {fixture} experiments/flight/app`"
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", SESSION_PORT), Items)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)), checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began = time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask")
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        result["hardwareKeyboardBefore"] = set_keyboard_mode(udid, {})
        result["recording"] = record(udid, bundle, arguments=["-base", f"http://127.0.0.1:{SESSION_PORT}"])
        assert result["recording"]["active"], result["recording"]
        # XCTest opens the app again and plays the session in it; the flight is timed from the first opening, `record`'s.
        result["test"] = xctest.xcodebuild(out, "ui", xctestrun, udid, 900, Unwatched(), SESSION_TEST)
        time.sleep(2)
        result["recorded"] = shown(udid, bundle)
        result["hardwareKeyboardAfterTheTest"] = keyboard_mode(udid)
        result["stopped"] = stop(udid, out / "flight")
        hands = json.loads((out / "flight" / "hands.json").read_text())
        result["senders"] = {kind: sorted({each.get("sender") for each in hands if field in each})
                             for kind, field in (("hands", "hand"), ("keys", "key"), ("texts", "payload"))}
        result["serverAsked"] = list(Items.asked)
        server.shutdown()
        server.server_close()
        say(f"the test {result['test']['verdict']} in {result['test']['seconds']} s; the flight has {result['stopped']['touches']} touches of the "
            f"app's, {result['stopped']['hands']} hands, {result['stopped']['keys']} keys and {result['stopped']['texts']} pieces of text of the "
            f"device's from {len(set(sum(result['senders'].values(), [])))} services, and {result['stopped']['requests']} requests; the server is gone")
        result["played"] = play(udid, out / "flight", fresh=True)
        shutil.copyfile(result["played"]["sentLog"], out / "sent.ndjson")
        result["replayed"] = shown(udid, bundle)
        recorded, replayed = result["recorded"] or {}, result["replayed"] or {}
        for name, said in (("recorded", recorded), ("replayed", replayed)):
            say(f"{name}: the app shows", json.dumps({key: said.get(key) for key in ("asked", "item", "kept", "level", "note")}))
        result["checks"] = {
            "the UI test passed": result["test"]["verdict"] == "succeeded",
            # XCTest makes a HID service for each gesture it plays and takes it away after (flight-uitest-1).
            "the device was given each touch the app was told, XCTest's own": result["stopped"]["watched"]
                and result["stopped"]["begun"]["app"] >= 6 and result["stopped"]["begun"]["device"] == result["stopped"]["begun"]["app"],
            "the replay was a new installation, with the server gone": result["played"]["fresh"] and len(Items.asked) == len(result["serverAsked"]),
            "each touch began on the same control as in the flight": result["played"]["compared"]["touches"]["sameOrder"]
                                                                     and result["played"]["compared"]["touches"]["replay"] >= 6,
            "each request was answered from the flight": result["played"]["compared"]["requests"]["sameOrder"]
                                                         and not result["played"]["compared"]["requests"]["notAnsweredFromIt"],
            "the app shows what it showed": recorded.get("asked") == 3 and all(recorded.get(key) == replayed.get(key) for key in ("asked", "items", "item", "kept")),
            "the note was typed, in the flight and the replay": recorded.get("note") == replayed.get("note") == WORD,
            "the slider ended where it ended, where the flight's app was told every move":
                slider_alike(recorded, replayed, result["played"]["compared"]) is not False,
        }
        if slider_alike(recorded, replayed, result["played"]["compared"]) is None:
            say(f"the flight's app was told {result['played']['compared']['touches']['steps']} touch steps and the replay's "
                f"{result['played']['compared']['touches']['stepsAgain']}: the slider is not compared")
        result["ended"] = end(udid, bundle)
        set_keyboard_mode(udid, {})                  # the lab's device left remembering none
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        server.shutdown()
        server.server_close()
        if held(udid):
            hold(udid, None)                         # the watcher ends with it
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json")
    return result


def main():
    arguments = sys.argv[1:]
    try:
        if arguments[:1] == ["build"] and len(arguments) == 2:
            raise SystemExit(build(arguments[1]))
        if arguments[:1] == ["run"] and len(arguments) in (3, 4):
            port = next((int(each.split("=", 1)[1]) for each in arguments[3:] if each.startswith("--port=")), 5900)
            raise SystemExit(0 if run(arguments[1], arguments[2], port)["passed"] else 1)
        if arguments[:1] == ["uitest"] and len(arguments) == 3:
            raise SystemExit(0 if uitest(arguments[1], arguments[2])["passed"] else 1)
        if arguments[:1] in (["record"], ["stop"], ["play"], ["end"]) and len(arguments) >= 3:
            print(json.dumps(command(arguments[1], arguments[0], arguments[2:]), indent=1, default=str))
            return
    except ValueError as error:
        raise SystemExit(f"flight: {error}") from error
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
