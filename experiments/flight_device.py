#!/usr/bin/env python3
"""A flight recorder for an app in a Simulator: a session of it written down, its touches, its network and its clock, and
played into a new installation so that what happened happens again (TODO T55).

    flight_device.py build LABEL            attrapp's flight library (experiments/flight/attrapp-flight.m), its watcher
                                            (flightwatch.m), its player (flightplay.m) and the tools that give the app's
                                            answers to notifications (flightnotify.m) and TCC's others (flightaccess.m),
                                            built for the iOS Simulator, into build/flight-LABEL. Boots nothing
    flight_device.py record DEVICE BUNDLE [--minutes=60] [--env=NAME=VALUE …] [ARGUMENT …]
                                            begins a flight of the app in a booted device: the library where the
                                            device's home screen puts it into every app it opens, the network's
                                            recording on (as `attrapp network DEVICE on`), the app's files kept as they
                                            are (its data container's and its app groups'), and the app opened again
                                            with the ARGUMENTs and the variables in its environment (as
                                            SIMCTL_CHILD_NAME gives them), so that the flight begins with its opening.
                                            From then on the app's touches are written down in the device, every touch
                                            and key the device is given, and each command of attrapp's that changes what
                                            the app is told (state, clock, motion, nfc, audio, camera), and what the app
                                            and the host of attrapp's Bluetooth say to each other, through a proxy
                                            between them, where the app has its library
    flight_device.py stop DEVICE FOLDER     ends the flight and writes it to FOLDER, which must not exist: flight.json
                                            (the app, its version, the device, when the flight began, the clock the app
                                            saw then, the phone's state, what the device remembered of a hardware
                                            keyboard, the answers it held to "Open in …?" for the app and the app's
                                            answers to the questions of permission and to notifications', the device's
                                            place, its appearance, text size and contrast, its motion, what its
                                            microphone heard and NFC's tags near, when the app was opened and with which
                                            of the stand-ins' libraries, and the system's questions that the home-screen
                                            process showed, when, and who answered them), given.json (those commands,
                                            timed from when the app became active, with given/, the files they read),
                                            touches.json (each touch the app was given, timed so too), hands.json (every
                                            touch and key the device was given, the keyboard's among them, timed so
                                            too), network.har (its requests, as `attrapp network DEVICE har --app` gives
                                            them), app/ (a copy of the app as it was installed), files/ (the app's files
                                            as they were when the flight began), motion/ and audio/ (the recording the
                                            device's motion played and the sound file its microphone heard, if any),
                                            keyboard/ (what the device's keyboard had learnt, as it began the flight),
                                            camera/ (a picture or film attrapp's camera showed as it began), bluetooth/
                                            (what the app and its Bluetooth host said, said.ndjson) and, when a fault
                                            ended the app, crash.ips (the Mac's crash report of it)
    flight_device.py play DEVICE FOLDER [--fresh] [--real-clock]
                                            plays a flight into the app in a booted device: its network played from the
                                            flight alone, as `attrapp network DEVICE play --only --app` does, its clock
                                            set to when the flight began (not with --real-clock), the phone's state, the
                                            device's memory of a hardware keyboard and what its keyboard had learnt, its
                                            answers to "Open in …?", the app's to the questions of permission and to
                                            notifications', the device's place, its appearance, text size and contrast,
                                            what its microphone hears, NFC's tags and what attrapp's camera shows made
                                            the flight's, the app's Bluetooth answered by a host of the flight's own as
                                            the flight's app was answered, the stand-ins' libraries the device lacks put
                                            where its apps get them and those the flight's app was not opened with set
                                            aside, and its motion and a route it was on, each as far gone on as when the
                                            flight's app was opened, the app opened as it was, and its touches, keys and
                                            commands given to the device at their times once it is active, what came
                                            after a question that a finger answered timed from when the question came.
                                            With --fresh the app is installed again from the flight's copy first: a new
                                            installation with the app's files as they were when the flight began. Then
                                            it says whether each touch began on the same control as in the flight and
                                            whether each request was answered from it, and, for a flight that a fault
                                            ended, whether the replay ended the same way, when, and at the same place by
                                            the Mac's crash report. The rule and the clock are left, for looking
                                            further; `end` takes them away
    flight_device.py end DEVICE BUNDLE      what `play` left for the app taken away: its rules and its clock, and the
                                            phone's state, the device's memory of a hardware keyboard and what its
                                            keyboard had learnt, its answers to "Open in …?", the app's to the questions
                                            of permission and to notifications', the device's place, a route as far
                                            along as it would be by now, its appearance, text size and contrast, its
                                            motion, what its microphone hears, NFC's tags and attrapp's camera as they
                                            were before, the flight's Bluetooth host ended, and the libraries it put
                                            there taken away and those it set aside put back
    flight_device.py run LABEL FIXTURE [--port=5900]
                                            the journey: boot the lab's almost-empty device "SIMULACRUM NETWORK",
                                            install FIXTURE's app (experiments/flight/app, built by `xctest_device.py
                                            build`), open it once to ask to send notifications quietly, which the system
                                            allows with no question, set the device on a route north with `xcrun simctl
                                            location start` with Increase Contrast on with `xcrun simctl ui` and walking
                                            with `attrapp motion`, hearing a tone with `attrapp audio` and a poster near
                                            with `attrapp nfc`, record a flight of the app opened into all three while
                                            touching it (Next three times, each asking a server on the Mac, the switch,
                                            a drag of the slider, a pinch of two fingers, a word typed into the note on
                                            the screen's keyboard and more on a hardware keyboard's keys, Low Power Mode
                                            turned on with `attrapp state`, a URL of the app's opened with `xcrun simctl
                                            openurl` and Open tapped on the system's question that it brings, a shake
                                            with `attrapp motion`, the app's clock moved a day with `attrapp clock`, the
                                            device moved with `xcrun simctl location` and turned dark with `xcrun simctl
                                            ui`, the walk turned to a run and the tone an octave up, which Listen hears
                                            when tapped, and with no tag near Read tapped and a sticker put near, with
                                            attrapp's commands, Ask tapped and Allow on the system's question whether
                                            the app may send notifications, a notification sent with `xcrun simctl
                                            push`, and last its text made larger and its contrast normal with `xcrun
                                            simctl ui`), end the server, play the flight into a new installation of a
                                            device that remembers a hardware keyboard and has small text and stands
                                            still in silence with no tag near and neither NFC's library nor audio's but
                                            the state's, and compare what the app showed after each. Evidence in
                                            evidence/LABEL; the device is shut down again, remembering none, with the
                                            motion, the sound and the tags it had
    flight_device.py uitest LABEL FIXTURE   the second journey: the same device and app, a flight recorded while the
                                            fixture's UI test plays a session with XCTest's own taps and keys (testSession:
                                            Next three times, the switch, the slider, a word typed into the note), played
                                            into a new installation without the test, with the server on port 5900 gone
    flight_device.py crash LABEL FIXTURE [--fault=trap|exception] [--again[=url|icon]]
                                            the third: a flight that the app ends at a fault (Next, the switch, Next, and
                                            Next for an item whose answer the fixture cannot take: at Swift's own trap, or
                                            at an exception nobody catches), played into a new installation with the server
                                            gone, to the same end. With --again the flight goes on: the app is opened again
                                            with `xcrun simctl launch`, asks for the first item again, its switch is
                                            turned on and it is ended with `xcrun simctl terminate`; with --again=url it
                                            is opened by a URL of its scheme, `xcrun simctl openurl`, and Open tapped on
                                            the system's question that it brings; with --again=icon by a tap on its icon
                                            on the lab's home screen, booted with its page of apps
    flight_device.py again LABEL KEPT       the fourth: whether a flight that an older attrapp wrote still plays. KEPT,
                                            a flight's folder or a journey's evidence folder with one, played into a
                                            fresh installation of its own copy of the app in the same device, then
                                            `end`: each touch on the same thing, each request answered from the flight,
                                            and, from a journey's folder, the app showing what it showed after the
                                            flight, told each command when it was told, and opened into the motion,
                                            the sound and the tag the flight's app was opened into
    flight_device.py real LABEL             the fifth: a real app's flight made and played again, ThreadingMobile's lab
                                            build in its demo conversation (compatibility.md): a finger opens a tool's
                                            row, scrolls, taps the feedback field and types "flightflight" on the screen's
                                            keyboard, as flight-real-1 was made by hand, and the flight is played into a
                                            fresh installation: each touch on the same thing, and the screen below the
                                            status bar as the flight's at its end, the keyboard's offer to split the word
                                            among it
    flight_device.py camera LABEL FIXTURE [--port=5826] [--film]
                                            the sixth: the fixture reads QR codes with attrapp's camera (a build of
                                            camera_device.py's), whose host on PORT shows a picture of one as the flight
                                            begins and a picture of another from `attrapp camera show` during it, with
                                            --film a film of that picture, two seconds over and over, made by ffmpeg.
                                            Between flight and replay both files go, and the host shows something else
                                            and goes; the flight is played into no host, which `play` starts and `end`
                                            stops, and then into a host that shows something else, which `end` gives
                                            back what it showed. Whether each replay's app read the codes in turn, the
                                            second at the flight's moment
    flight_device.py bluetooth LABEL FIXTURE [--port=5827]
                                            the seventh: the fixture follows a heart-rate strap through attrapp's
                                            Bluetooth (a build of bluetooth_device.py's), the strap played by
                                            bluetooth/peripherals.py on PORT, and the flight keeps what the app and that
                                            host said through a proxy. The host goes, and the flight is played with no
                                            host on the port and then with another strap's host there, each time from a
                                            host of the flight's own. Whether each replay's app was told what the
                                            flight's was, in turn, each rate within a second of the flight's moment, and
                                            asked what the flight's asked
    flight_device.py audio LABEL FIXTURE [--ambient]
                                            the eighth: the audio's fixture Ears (a build of experiments/audio/app)
                                            plays music from its start, begun with wired headphones in and the volume at
                                            half; during the flight its audio is interrupted and resumed, the volume
                                            turned down and the headphones taken out, with `attrapp audio`. Between
                                            flight and replay the device is given no headphones, a louder volume, an
                                            interruption and no audio library, and the flight is played into a new
                                            installation. Whether the replay's app began with the flight's headphones and
                                            volume, was told what the flight's was, each line within a second of the
                                            flight's moment, and `end` gave the device its own back. With --ambient its
                                            music is in the category Ambient, as a game's, begun on the speaker with the
                                            switch off; the silent switch is put on and off again, which tells an app
                                            nothing and is timed by what the audio's library kept of the music, and
                                            Bluetooth headphones are connected and taken away. Between flight and replay
                                            the device is given Bluetooth headphones, a louder volume and the switch on
    flight_device.py nfc LABEL FIXTURE      the tenth: the fixture opened with the poster near, which the session it
                                            begins once active reads; during the flight `attrapp nfc clear` takes the tag
                                            away, `seconds 5` makes the sessions begun after it end after five seconds,
                                            and Read is tapped twice: the first session ends after its five seconds with
                                            no tag near, the second at `attrapp nfc cancel`, as at a tap on the sheet's
                                            Cancel. Between flight and replay the device is given no tag, sessions of 30
                                            seconds and no NFC library. Whether the replay's app read the poster and its
                                            sessions ended as the flight's, with the same codes, each within a second of
                                            the flight's moment, and `end` gave the device its own NFC back
    flight_device.py clock LABEL FIXTURE    the eleventh: the clock's fixture Clock (a build of experiments/clock/app),
                                            given the clock's own tour during its flight, each for the whole device, as
                                            `attrapp clock DEVICE` is typed: New York's zone and a moment before summer
                                            time begins, which it then does by itself, Stockholm's and a moment before
                                            midnight, which comes by itself, a day on, sixty times as fast for twelve
                                            seconds and as fast as the Mac's again, and the Mac's clock again with
                                            `reset`. Between flight and replay the device is given Sydney's zone and
                                            three days on, and the flight is played into a new installation. Whether
                                            the replay's app began on the flight's clock, showed each step in turn within
                                            a second and a half of the flight's moment, after `reset` the time the
                                            flight's app saw, and `end` gave the device its own clock back
    flight_device.py motion LABEL FIXTURE   the ninth: the motion's fixture Moves (a build of experiments/motion/app),
                                            its flight begun lying flat, given motion's words that no flight had
                                            tried, with `attrapp motion` as a person gives them: tilted forward and to
                                            the side, turning and still again, pointed 290 degrees from magnetic
                                            north, two floors up the stairs, a lift to 10 m, a car, a recording played
                                            from a file, and AirPods put on, the head turned and taken off. Between
                                            flight and replay the device is given no motion and no motion library, and
                                            the flight is played into a new installation. Whether the replay's app
                                            began lying flat, read each in turn within a second and a half of the
                                            flight's moment, and `end` gave the device its own back
    flight_device.py photos LABEL FIXTURE   the twelfth: the fixture opened with -photos YES and no answer for the
                                            photo library; during the flight `xcrun simctl privacy` allows the
                                            library, which ends the app, `simctl launch` opens it again, and `simctl
                                            addmedia` adds a picture and then two. Between flight and replay the device
                                            is given a yes for the library. Whether the replay's app began with no
                                            answer, was ended and opened again allowed and told of the three pictures,
                                            as the flight's; whether the end, the opening and each picture in the
                                            device's library came within a second of the flight's moment, and `end` gave
                                            the device its own answer back

Real first. A touch is played as a finger on the screen sends it, to the compositor, which finds what is under it as it
always does (flightplay.m); the app is given it by UIKit as any other. What is played is what the device's HID event
system was given while the flight was recorded, written down by a monitor of it (flightwatch.m): every touch, on the
app and its keyboard, whose keys are views of the app's (flight-run-9), or on a question of the system's, which is
another process's, and every key of a hardware keyboard. The library writes down what the app was given and what each
touch began on (attrapp-flight.m), which the replay is compared by. The network is the network's library's
(network_device.py) and the clock the clock's (clock_device.py), each as its own command would set it.

What the other stand-ins tell the app is written down as the command that changed it: `attrapp state`, `clock`,
`motion`, `nfc` and `audio` each ask `given` after a change whether a flight of the device is being recorded, and it
keeps the command with when it began, and a copy of a file it read. The clock's and motion's libraries are put into
the app before it is opened for a flight or its replay (stand_ins), since an app that runs gets neither until it is
opened again. So are simctl's own (SIMCTL_GIVEN): `stop` takes
the calls for the device from the simctl stand-in's journal, which has each call that came through it and when.
`play` gives each again at its time, as the command does, and sets the phone's state, what the microphone hears and
NFC's tags as they were when the flight began, and the device's motion as it was when the flight's app was opened, as
far gone on when the replay's is.

A hardware keyboard's key leaves a mark. iOS remembers it in the device's com.apple.keyboard.preferences and keeps the
screen's keyboard down from then on, across boots, until the preference goes: a flight typed on the screen's keyboard
types nothing in a device that remembers one. So a flight notes what the device remembered when it began, and `play`
sets it so (KEYBOARD_MODE).

The state is the device's file Library/attrapp/flight/flight.json, one flight at a time:
    {"id": "…", "kind": "recording" | "playing", "app": BUNDLE, "began": UNIX SECONDS, …}
and what the library writes, Library/attrapp/flight/touches.ndjson beside it, and the watcher, hands.ndjson.

A fault that ends the app is written down by the library too, the signal, or the exception nobody caught, and when
(attrapp-flight.m), and the Mac's crash reporter writes its report of a Simulator's app as of any process, which `stop`
and `play` find by the app's process (REPORTS).
"""
import contextlib
import datetime
import http.server
import json
import math
import os
import pathlib
import plistlib
import re
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import clock_device as clock                       # the app's clock (TODO T51)
import motion_device as motion                     # the device's motion (TODO T50)
import network_device as net                       # the app's network (TODO T48)
import state_device                                # the phone's state (TODO T47)
import xctest_device as xctest                     # the almost-empty device and how it is booted and shut down

ROOT = xctest.ROOT
LIBRARY, PLAYER, WATCHER, NOTIFIER, ACCESS = "attrapp-flight.dylib", "flightplay", "flightwatch", "flightnotify", "flightaccess"
SOURCES = ("attrapp-flight.m", "flightplay.m", "flightwatch.m", "flightwatch.entitlements", "flightnotify.m", "flightnotify.entitlements",
           "flightaccess.m", "flightaccess.entitlements")
# The network's lab device: a flight is as much its network as its touches.
DEVICE = net.DEVICE
# attrapp's commands whose changes a flight writes down and gives again, and what a file they read becomes in it.
GIVEN = ("state", "clock", "motion", "nfc", "audio", "camera")
KEPT = "flight:given/"
# simctl's own that tell an app something, which a flight takes from the stand-in's journal and gives again: where the
# phone is, a push, a URL opened, the look, a permission, a photo added, an app opened or ended.
SIMCTL_GIVEN = ("location", "push", "openurl", "ui", "privacy", "addmedia", "launch", "terminate")
# Those that open an app that is not running: an opening of the app's in a flight that one of these brought is made again
# by the replay, which then times what came after from it (cuts_of).
OPENERS = ("launch", "openurl")
# How a flight says that a tap on the app's icon on the lab's home screen brought an opening of it (by_icon): the replay
# sends the tap again, and times what came after from the opening, as after OPENERS'.
ICON_TAP = "a tap on its icon"
# And that Xcode's launch brought one (by_xcode): an open request of the app's that waits for a debugger, as xcodebuild's
# does when a UI test's XCUIApplication.launch() asks for the app, and Xcode's when it runs it. The replay makes it again
# as a launch of the app with the arguments the flight's process had, at the moment of the request, and times what came
# after from the opening.
XCODE_LAUNCH = "Xcode's launch"
# The variables such a request names that are Xcode's own, not those of a test's launchEnvironment or a scheme's.
XCODE_VARIABLES = ("DYLD_", "__XPC_", "XCODE_", "__XCODE_", "PERFC_", "OS_ACTIVITY_", "CA_", "LLVM_PROFILE_FILE", "NSUnbufferedIO",
                   "IDE_CHOSEN_LOGGING_METHOD", "APP_DISTRIBUTOR_ID_OVERRIDE", "SWIFT_BACKTRACE", "TERM")
# How the device's launchd says that XCTest ended a process of the app's, as it does before it opens the app again for a
# test and at XCUIApplication.terminate() (process_ends): the replay ends the app's there with simctl's terminate.
XCTEST_ENDED = "Terminating for automation testing"
# launch's own options that a replay keeps; the others say where its output goes, or wait for a debugger.
LAUNCH_KEPT = ("--terminate-running-process",)
# Where the Mac's crash reporter writes its report of a process that a fault ended, a Simulator app's among them, and
# where it moves one later.
REPORTS = pathlib.Path.home() / "Library/Logs/DiagnosticReports"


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


def asleep():
    """How long the Mac has slept since it started, in seconds. Its uptime clock, which a flight's times and the
    device's processes count in, stands still while it sleeps; its wall clock, which the app shows, does not."""
    return time.clock_gettime(time.CLOCK_MONOTONIC_RAW) - time.clock_gettime(time.CLOCK_UPTIME_RAW)


def slept_since(before):
    """How long the Mac slept since `asleep()` said BEFORE, in seconds to a tenth; the two clocks are read a moment
    apart, so less than nothing is none."""
    return round(max(0.0, asleep() - before), 1)


def slept_words(seconds):
    """What a journey or a flight says of the Mac's sleep in it, when there was any to speak of."""
    return f"; the Mac slept {seconds} s meanwhile, when the device's times stood still and the wall clock did not" if seconds >= 1 else ""


def build(label):
    folder = ROOT / "build" / f"flight-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    clang = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror"]
    library = subprocess.run(clang + ["-dynamiclib", "-framework", "Foundation", "-framework", "UIKit", str(HERE / "flight" / "attrapp-flight.m"),
                                      "-o", str(folder / LIBRARY)], capture_output=True, text=True, timeout=600)
    # QuartzCore for the main display's touch screen (flightplay.m, TouchScreen).
    player = subprocess.run(clang + ["-framework", "Foundation", "-framework", "QuartzCore", str(HERE / "flight" / "flightplay.m"), "-o", str(folder / PLAYER)],
                            capture_output=True, text=True, timeout=600)
    # A monitor of the HID event system is shown events only with its entitlement, which a Simulator reads from this
    # section of the executable (flightwatch-probe-1).
    watcher = subprocess.run(clang + ["-framework", "Foundation", str(HERE / "flight" / "flightwatch.m"), "-o", str(folder / WATCHER),
                                      f"-Wl,-sectcreate,__TEXT,__entitlements,{HERE / 'flight' / 'flightwatch.entitlements'}"],
                             capture_output=True, text=True, timeout=600)
    # BulletinBoard's settings gateway answers only a client with Settings' entitlement (flight-notify-1 to -4).
    notifier = subprocess.run(clang + ["-framework", "Foundation", str(HERE / "flight" / "flightnotify.m"), "-o", str(folder / NOTIFIER),
                                       f"-Wl,-sectcreate,__TEXT,__entitlements,{HERE / 'flight' / 'flightnotify.entitlements'}"],
                              capture_output=True, text=True, timeout=600)
    # tccd changes an app's answers for a client with its manager's entitlements, for the services they name.
    access = subprocess.run(clang + ["-framework", "Foundation", str(HERE / "flight" / "flightaccess.m"), "-o", str(folder / ACCESS),
                                     f"-Wl,-sectcreate,__TEXT,__entitlements,{HERE / 'flight' / 'flightaccess.entitlements'}"],
                            capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(library.stdout + library.stderr + player.stdout + player.stderr + watcher.stdout + watcher.stderr
                                      + notifier.stdout + notifier.stderr + access.stdout + access.stderr)
    say(f"clang exited {library.returncode} for the library, {player.returncode} for the player, {watcher.returncode} for the watcher, "
        f"{notifier.returncode} for the notifier and {access.returncode} for the access tool; build/flight-{label}")
    return library.returncode or player.returncode or watcher.returncode or notifier.returncode or access.returncode


def newest():
    """The folder of the newest build, built now if there is none or its sources are newer."""
    builds = sorted((ROOT / "build").glob(f"flight-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    builds = [each.parent for each in builds if all((each.parent / name).exists() for name in (PLAYER, WATCHER, NOTIFIER, ACCESS))]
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


def giving_each_kind(udid, steps, due, flight_folder, done):
    """The flight's commands given again, each kind of them in a thread of its own and in its own order: one that
    takes long on a busy Mac holds back the next of its kind, as it did in the flight, and not the others'
    (flight-run-35: Low Power Mode took 10 s to set, and the URL given after it came 7.5 s late). The threads, started."""
    kinds = {}
    for each in steps:
        kinds.setdefault(each["operation"], []).append(each)
    threads = [threading.Thread(target=giving, args=(udid, mine, due, flight_folder, done), daemon=True) for mine in kinds.values()]
    for each in threads:
        each.start()
    return threads


def openings(lines):
    """The app's openings in what its library wrote: when each of its processes first became active, in turn, as
    (uptime, pid)."""
    seen, found = set(), []
    for each in lines:
        if each.get("event") == "active" and each.get("pid") not in seen:
            seen.add(each.get("pid"))
            found.append((each["uptime"], each.get("pid")))
    return found


def cuts_of(opened, given_steps):
    """Where a replay is timed afresh, in seconds of the flight: each opening of the app after the first that one of
    the flight's own commands brought (OPENERS, given after the opening before), or a tap on its icon on the lab's home
    screen (ICON_TAP). The replay makes such an opening again by giving that command or sending that tap, and what came
    after it is timed from when it came. Xcode's launch is given so too (by_xcode). An opening that nothing given or
    sent brought, the replay does not make, and keeps the flight's times."""
    return [opening["at"] for before, opening in zip(opened, opened[1:])
            if opening.get("by") == ICON_TAP
            or any(each.get("operation") == "simctl" and each.get("command") in OPENERS and before["at"] <= each["at"] <= opening["at"]
                   for each in given_steps)]


def parts_of(steps, cuts):
    """STEPS split at CUTS: those before the first, then those from it to the next, and so on."""
    parts = [[] for _ in range(len(cuts) + 1)]
    for each in steps:
        parts[sum(1 for cut in cuts if cut <= each["at"])].append(each)
    return parts


def timeline(start, cuts, limit=120):
    """When a step of the flight at AT is due in its replay: at START, when the replay's app became active, plus AT;
    and after a cut, when the replay came there, plus the time since the cut, so that what takes longer in the replay
    holds back what came after it: an opening again (this Mac's launches take from one second to 25), a question of
    the system's that a finger answered (lsd took up to 13 s to ask). CUTS are [(at, came)] in order, where
    came(limit) says when the replay came to that cut, in seconds of the uptime clock, or None if it did not within
    LIMIT seconds, and is asked once for all who wait; None then for what comes after it."""
    known, locks = {}, [threading.Lock() for _ in cuts]

    def due(at):
        index = sum(1 for cut, _ in cuts if cut <= at)
        if not index:
            return start + at
        cut, came = cuts[index - 1]
        with locks[index - 1]:
            if index not in known:
                known[index] = came(limit)
        return None if known[index] is None else known[index] + at - cut
    return due


def opening_came(udid, play_id, number):
    """When the replay's app was opened the NUMBERth time, its first being 0, as `timeline` asks of a cut."""
    def came(limit):
        if not until(lambda: len(openings(written(udid, play_id))) > number, limit):
            return None
        return openings(written(udid, play_id))[number][0]
    return came


# NSDate's reference date, the first of January 2001, in the Unix clock's seconds: the home-screen process writes the
# Mac's wall time so.
REFERENCE_DATE = 978307200


def home_said(udid):
    """What the lab's home-screen process in the device wrote of itself (homescreen.m), one line of JSON each, where its
    launch job says; None in a device without it, a whole one, whose SpringBoard says nothing of its questions."""
    try:
        path = plistlib.loads(xctest.home_job(udid).read_bytes()).get("StandardOutPath")
        text = pathlib.Path(path).read_text(errors="replace") if path else None
    except (OSError, plistlib.InvalidFileException):
        return None
    if text is None:
        return None
    found = []
    for line in text.splitlines():
        try:
            each = json.loads(line)
        except ValueError:
            continue
        if isinstance(each, dict):
            found.append(each)
    return found


def questions_of(lines, since, active):
    """The questions of the system's that the home-screen process put on the screen since SINCE (the Unix clock's), in
    turn: when each came on the screen and when it was answered, in seconds after ACTIVE (the uptime clock's), its
    source, header and buttons, the button and who answered it ("a tap", or "nobody in 10 s; allow"). The process writes
    the Mac's wall time, which is taken into the uptime clock as the two stand now: a Mac that slept since puts them that
    much apart."""
    offset = time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW)
    shown, found = {}, {}
    for each in lines or []:
        at, detail = each.get("at"), each.get("detail") or {}
        if not isinstance(at, (int, float)) or at + REFERENCE_DATE < since or not isinstance(detail, dict):
            continue
        token, moment = detail.get("token"), round(at + REFERENCE_DATE - offset - active, 3)
        if each.get("step") == "alert shown":
            shown[token] = dict(source=detail.get("source"), header=detail.get("header"), buttons=detail.get("buttons"))
        elif each.get("step") == "alert on the screen" and token in shown and token not in found:
            found[token] = dict(at=moment, **shown[token])
        elif each.get("step") == "alert answered" and token in found:
            found[token].update(answered=moment, button=detail.get("button"), by=detail.get("by"))
    return sorted(found.values(), key=lambda each: each["at"])


def icon_taps(lines, since, active, bundle):
    """When the app's icon was tapped on the lab's home screen since SINCE (the Unix clock's), as its process wrote it
    (homescreen.m, OpenApp), in seconds after ACTIVE (the uptime clock's), the Mac's wall time taken into the uptime
    clock as in questions_of."""
    offset = time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW)
    return [round(each["at"] + REFERENCE_DATE - offset - active, 3) for each in lines or []
            if each.get("step") == "home screen tap" and each.get("detail") == bundle
            and isinstance(each.get("at"), (int, float)) and each["at"] + REFERENCE_DATE >= since]


def by_icon(opened, taps):
    """OPENED, the app's openings in turn, with each after the first that a tap on its icon brought said to be so: one
    of TAPS came after the opening before it became active, and before it did."""
    return [dict(each, by=ICON_TAP) if index and any(opened[index - 1]["at"] <= tap <= each["at"] for tap in taps) else each
            for index, each in enumerate(opened)]


def tapped(questions):
    """The questions that a finger answered once the app was active: a replay waits for each before what came after it."""
    return [each for each in questions or [] if each.get("by") == "a tap" and each.get("at", -1) >= 0]


def question_came(udid, flight_questions, question, since, start, unshown):
    """When the replay's question like QUESTION came on the screen (the same source and header, as often before it as
    in the flight), as `timeline` asks of a cut; at the flight's own moment if it did not come within the limit, which
    UNSHOWN is told of, or at once in a device whose home-screen process says nothing."""
    alike = lambda each: (each.get("source"), each.get("header")) == (question.get("source"), question.get("header"))
    number = sum(1 for each in flight_questions if alike(each) and each["at"] < question["at"])

    def came(limit):
        replay = lambda: [each for each in questions_of(home_said(udid), since, start) if alike(each)]
        if home_said(udid) is not None and until(lambda: len(replay()) > number, limit):
            return start + replay()[number]["at"]
        unshown.append(question["at"])
        return start + question["at"]
    return came


def in_replay(played, at):
    """When the moment AT of a flight, in seconds after its app became active, is due in its replay as PLAYED (play's
    result): as long after the last cut before it as it came after that cut in the flight, where a cut is an opening that
    the replay made again or a question of the system's that a finger answered, which the replay times what came after
    from (timeline); AT itself before the first."""
    cuts = []
    openings = played.get("openings") or {}
    flown, again = [each["at"] for each in openings.get("flight") or []], [each["at"] for each in openings.get("replay") or []]
    for cut in openings.get("timedAfresh") or []:
        if cut in flown and flown.index(cut) < len(again):
            cuts.append((cut, again[flown.index(cut)]))
    questions = played.get("questions") or {}
    for cut in questions.get("timedAfresh") or []:
        question = next((each for each in questions.get("flight") or [] if each.get("at") == cut), None)
        if question is None or cut in questions.get("notShown", []):
            continue                                 # one that did not come was waited for no longer than the flight's moment
        alike = lambda each: (each.get("source"), each.get("header")) == (question.get("source"), question.get("header"))
        number = sum(1 for each in questions.get("flight") or [] if alike(each) and each["at"] < cut)
        same = [each for each in questions.get("replay") or [] if alike(each)]
        if number < len(same):
            cuts.append((cut, same[number]["at"]))
    last = max((each for each in cuts if each[0] <= at), default=None)
    return at if last is None else round(at + last[1] - last[0], 3)


def ending_of(lines, active):
    """How the app ended, as its library wrote it (attrapp-flight.m): when, in seconds after it became active, its
    process, and the signal, or the exception nobody caught and why; None if no fault ended it."""
    ended = next((each for each in lines if each.get("event") == "ended"), None)
    if not ended:
        return None
    return dict(at=round(ended["uptime"] - active, 3), pid=ended.get("pid"),
                **{key: ended[key] for key in ("signal", "exception", "reason") if key in ended})


# The start of each line of the device's launchd log; what it writes over several lines goes on without one.
STAMPED = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+ ")
# How launchd says `simctl terminate` ended an app: RunningBoard's termination, which nothing in the app hears.
TERMINATED = "explanation:Termination requested by simulator host"


def process_ends(udid, bundle, since, active):
    """How each of the app's processes that ended since SINCE (the Unix clock's) ended, as the device's launchd wrote it
    in its log of this boot: {pid: dict(at, how)}, AT in seconds after ACTIVE (the uptime clock's), HOW as launchd says
    it without process numbers: "due to SIGTRAP | sent by exc handler" at a fault, "with exit reason (namespace: 10
    code: 0xfbfbfbfb) - OS_REASON_SPRINGBOARD | … Termination requested by simulator host" at `simctl terminate`,
    "with exit reason (namespace: 11 code: 0x0) - OS_REASON_TCC | Access to service kTCCServiceCalendar changed." when
    an answer of permission was taken away. Ends that the app's library cannot write down, since nothing in the app
    runs at them. The log has the Mac's own time, taken into the uptime clock as the two stand now."""
    try:
        text = (xctest.BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log").read_text(errors="replace")
    except OSError:
        return {}
    entries = []
    for line in text.splitlines():
        if STAMPED.match(line) or not entries:
            entries.append(line)
        else:
            entries[-1] += "\n" + line
    exited = re.compile(r"(\S+ \S+) \(user/\d+/UIKitApplication:" + re.escape(bundle) + r"\[[^ ]*\] \[(\d+)\]\) <Notice>: exited (.*?)(?:, ran for \d+ms)?",
                        re.S)
    offset, found = time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW), {}
    for entry in entries:
        matched = exited.fullmatch(entry)
        if not matched:
            continue
        when = datetime.datetime.strptime(matched[1], "%Y-%m-%d %H:%M:%S.%f").timestamp()
        if when >= since:
            found[int(matched[2])] = dict(at=round(when - offset - active, 3), how=re.sub(r"\[\d+\]", "", matched[3].split("\n", 1)[0]).strip())
    return found


def xcode_opens(lines, since, active, bundle):
    """The app's open requests since SINCE (the Unix clock's) that waited for a debugger, as Xcode's launch of it does,
    from what the lab's home-screen process wrote (homescreen.m), in seconds after ACTIVE as in icon_taps: (at, the
    names of their variables that are not Xcode's own). The request names its variables but never their values."""
    offset, found = time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW), []
    for each in lines or []:
        detail = each.get("detail") if isinstance(each.get("detail"), dict) else {}
        options = detail.get("options") if isinstance(detail.get("options"), dict) else {}
        debugging = options.get("__DebugOptions") if isinstance(options.get("__DebugOptions"), dict) else {}
        if each.get("step") == "open request" and detail.get("bundle") == bundle and debugging.get("__WaitForDebugger") \
                and isinstance(each.get("at"), (int, float)) and each["at"] + REFERENCE_DATE >= since:
            names = [name for name in debugging.get("__Environment") or [] if isinstance(name, str) and not name.startswith(XCODE_VARIABLES)]
            found.append((round(each["at"] + REFERENCE_DATE - offset - active, 3), names))
    return found


def by_xcode(opened, requests, given_steps, bundle):
    """OPENED, the app's openings in turn, with each after the first that Xcode's launch brought said to be so: one of
    REQUESTS (xcode_opens) came after the opening before and before it, nothing given or sent brought it, and its
    process wrote the arguments it was started with (opened_of). And the steps that make what Xcode and XCTest did to
    the app's processes again in a replay, given as simctl's commands are: a launch at each such request's moment with
    those arguments and the names of the variables whose values the flight has not, and a terminate wherever XCTest
    ended a process of the app's (XCTEST_ENDED)."""
    marked, steps = [], []
    for index, each in enumerate(opened):
        if XCTEST_ENDED in (each.get("end") or {}).get("how", ""):
            steps.append(dict(at=each["end"]["at"], operation="simctl", command="terminate", what=[bundle], by=XCODE_LAUNCH))
        before = opened[index - 1] if index else None
        request = next((found for found in requests if before is not None and before["at"] <= found[0] <= each["at"]), None)
        brought = before is not None and (each.get("by") or any(
            step.get("operation") == "simctl" and step.get("command") in OPENERS and before["at"] <= step["at"] <= each["at"] for step in given_steps))
        if request is None or brought or "arguments" not in each:
            marked.append(each)
            continue
        marked.append(dict(each, by=XCODE_LAUNCH))
        steps.append(dict(at=request[0], operation="simctl", command="launch", what=[bundle, *each["arguments"]],
                          options=["--terminate-running-process"], variables=request[1], by=XCODE_LAUNCH))
    return marked, sorted(steps, key=lambda step: step["at"])


def opened_of(lines, active):
    """The app's openings in what its library wrote, as a flight keeps them: each in seconds after ACTIVE (the uptime
    clock's), with its process and the arguments that process was started with, where the library wrote them."""
    given = {each.get("pid"): each["arguments"] for each in lines if each.get("event") == "active" and isinstance(each.get("arguments"), list)}
    return [dict(at=round(uptime - active, 4), pid=pid, **({"arguments": given[pid]} if pid in given else {})) for uptime, pid in openings(lines)]


def with_ends(opened, ends):
    """The app's openings, each with how its process ended where the device's launchd said it did (process_ends)."""
    return [dict(each, end=ends[each["pid"]]) if each.get("pid") in ends else each for each in opened]


def ends_alike(flight, replay):
    """Whether each of the replay's processes ended as the flight's in turn did, or went on as it did, by what the
    device's launchd says, and for each that ended in both, how many seconds apart, each timed from its own opening."""
    pairs = [(flight[index] if index < len(flight) else {}, replay[index] if index < len(replay) else {})
             for index in range(max(len(flight), len(replay)))]
    alike = all((mine.get("end") or {}).get("how") == (theirs.get("end") or {}).get("how") for mine, theirs in pairs)
    return alike, [round(abs((theirs["end"]["at"] - theirs["at"]) - (mine["end"]["at"] - mine["at"])), 3)
                   for mine, theirs in pairs if mine.get("end") and theirs.get("end")]


def crash_report(bundle, pid, since, limit=0):
    """The Mac's crash report of the app's process PID written since SINCE (seconds of the epoch), waited for up to
    LIMIT seconds, since the crash reporter writes it in its own time; None if there is none."""
    end_at = time.time() + limit
    while True:
        for path in [*REPORTS.glob("*.ips"), *REPORTS.glob("Retired/*.ips")]:
            try:
                if path.stat().st_mtime < since:
                    continue
                header, _, body = path.read_text().partition("\n")
                about, report = json.loads(header), json.loads(body)
            except (OSError, ValueError):
                continue
            if about.get("bug_type") == "309" and report.get("pid") == pid and (report.get("bundleInfo") or {}).get("CFBundleIdentifier") == bundle:
                return path
        if time.time() >= end_at:
            return None
        time.sleep(2)


# What osanalyticshelper writes into the Mac's log when it refuses a report. After the fixture's 25th it refused each
# next one, with the reports taken out of the folder too (flight-crash-14, -15); when it lets go was not seen.
REFUSED = "not saved because the limit"


def not_kept(since):
    """Why the Mac has no crash report of a fault since SINCE (seconds of the epoch), as far as its log tells."""
    try:
        said = subprocess.run(["/usr/bin/log", "show", "--style", "compact", "--start",
                               datetime.datetime.fromtimestamp(since).strftime("%Y-%m-%d %H:%M:%S"),
                               "--predicate", f'process == "osanalyticshelper" AND eventMessage CONTAINS "{REFUSED}"'],
                              capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired:
        said = None
    refused = [line.split("(OSAnalytics) ", 1)[-1].strip() for line in (said.stdout if said else "").splitlines() if REFUSED in line]
    if refused:
        return f"the Mac kept none, and its crash reporter said meanwhile: {refused[-1]}"
    return "the Mac wrote none within two minutes"


def crashed(path):
    """What a crash report says of how the app ended: the exception and its signal, what the system was told first (a
    Swift trap's message, an exception's reason), and the frames of the thread that crashed that are the app's own, its
    bundle's, each as its image, its symbol and its line where the report has them."""
    report = json.loads(pathlib.Path(path).read_text().partition("\n")[2])
    images, threads = report.get("usedImages", []), report.get("threads", [])
    thread = next((each for each in threads if each.get("triggered")), None) or (threads[report.get("faultingThread", 0)] if threads else {})
    frames = []
    for frame in thread.get("frames", []):
        image = images[frame["imageIndex"]] if 0 <= frame.get("imageIndex", -1) < len(images) else {}
        if ".app/" in (image.get("path") or ""):
            where = f":{frame['sourceLine']}" if frame.get("sourceLine") else ""
            frames.append(f"{image.get('name')} {frame.get('symbol') or hex(frame.get('imageOffset', 0))}{where}")
    exception = report.get("exception") or {}
    return dict(type=exception.get("type"), signal=exception.get("signal"),
                said=[line for lines in (report.get("asi") or {}).values() for line in lines], frames=frames)


def endings(flight, replay, flight_crash=None, replay_crash=None):
    """Whether a replay ended as its flight did, each as ending_of has it: the same signal, or the same exception for
    the same reason, how many seconds apart, and, by the crash reports (crashed), whether both name the same exception
    at the same place, the app's own frames and what the system was told; None where there is nothing to compare."""
    def how(ended):
        return {key: ended.get(key) for key in ("signal", "exception", "reason")} if ended else None
    place = None
    if flight_crash or replay_crash:
        place = bool(flight_crash and replay_crash and flight_crash["frames"]) and all(
            flight_crash[key] == replay_crash[key] for key in ("type", "signal", "said", "frames"))
    return dict(same=how(flight) == how(replay), apart=round(abs(flight["at"] - replay["at"]), 3) if flight and replay else None,
                samePlace=place, flight=flight, replay=replay, flightCrash=flight_crash, replayCrash=replay_crash)


def given_of(lines, active):
    """The commands written down in a flight, timed from when the app became active; one given before is given at
    once."""
    return [dict(at=round(max(0.0, each["uptime"] - active), 4), **{key: value for key, value in each.items() if key not in ("flight", "uptime")})
            for each in lines if each.get("operation") in GIVEN]


def recordings():
    """Each booted device in which a flight is being recorded: its UDID, its name and the flight. Read from the
    devices' own files without asking CoreSimulator, since each of attrapp's commands that `given` is for asks it."""
    for state in sorted(xctest.SIMULATORS.glob("*/data/Library/attrapp/flight/flight.json")):
        udid = state.parents[4].name
        flight = held(udid)
        if not flight or flight.get("kind") != "recording":
            continue
        try:
            about = plistlib.loads((xctest.SIMULATORS / udid / "device.plist").read_bytes())
        except (OSError, plistlib.InvalidFileException):
            continue
        if about.get("state") == 3:                  # booted
            yield udid, about.get("name"), flight


def recording(device):
    """The UDID of the booted device, by UDID or name, in which a flight is being recorded, and that flight; (None,
    None) if none is."""
    return next(((udid, flight) for udid, name, flight in recordings() if device in (udid, name)), (None, None))


def given_camera(port, said, began):
    """`attrapp camera show`, written down in each flight being recorded whose app's camera asks the host on PORT: the
    host is the Mac's, not a device's, and shows every app that asks it the same. The lines written."""
    lines = []
    for udid, _, flight in list(recordings()):
        address = (flight.get("camera") or {}).get("address")
        if address and camera_port(address) == port:
            lines.append(given(udid, "camera", dict(said, port=port), began))
    return [line for line in lines if line]


def changes(operation, said):
    """Whether a command changes what an app is told, and is not one that only shows it."""
    what = list(said.get("what") or [])
    if operation == "nfc":
        return said.get("action") in ("present", "remove", "cancel", "seconds", "clear")
    if operation == "audio":
        return what[:1] in (["hear"], ["interrupt"], ["volume"], ["silent"], ["headphones"])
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
    if operation == "camera":                        # a source of a file's, image:PATH or video:PATH
        return [0] if what and what[0].partition(":")[0] in CAMERA_FILES else []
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
        kind, _, path = what[index].partition(":") if operation == "camera" else ("", "", what[index])
        source = pathlib.Path(path).expanduser()
        if source.is_file():
            (home / "given").mkdir(exist_ok=True)
            kept = f"{len(list((home / 'given').iterdir())) + 1}-{source.name}"
            shutil.copy2(source, home / "given" / kept)
            what[index] = (f"{kind}:" if kind else "") + KEPT + kept
    # The Mac's wall time as well, which a reset of the clock gave the app and its replay gives it again (`real_time_then`).
    wall = time.time() - (time.clock_gettime(time.CLOCK_UPTIME_RAW) - began)
    line = dict(flight=flight["id"], uptime=round(began, 4), wall=round(wall, 3), operation=operation, **dict(said, what=what))
    with open(home / "given.ndjson", "a") as out:
        out.write(json.dumps(line) + "\n")
    return line


def journal_calls(hours):
    """The calls of the last HOURS that the simctl stand-in's journal has (scripts/journal.py), oldest first."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import journal
    return journal.calls(hours)


def simctl_words(call):
    """A journal's call as (subcommand, device, the words after it, launch's own options before the device); None for
    one with an option before the subcommand, which may name another set of devices."""
    asked = list(call.get("asked") or [])
    words = asked[asked.index("simctl") + 1:] if "simctl" in asked else []
    options = []
    while words[:1] == ["launch"] and len(words) > 1 and words[1].startswith("-"):
        options.append(words.pop(1))
    if len(words) < 2 or words[0].startswith("-") or words[1].startswith("-"):
        return None
    return words[0], words[1], words[2:], options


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
        command, device, what, options = found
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
        step = dict(at=round(max(0.0, call["at"] - between - active), 4), operation="simctl", command=command, what=what,
                    **({"device": device} if device == "booted" else {}))
        if command == "launch":                      # the journal keeps the names of SIMCTL_CHILD_ variables, not their values
            step.update(options=[each for each in options if each in LAUNCH_KEPT],
                        variables=[each.removeprefix("SIMCTL_CHILD_") for each in call.get("environment") or []])
        steps.append(step)
    return steps, left


def give(udid, each, flight_folder):
    """One of a flight's commands given again to the device, as attrapp gives it, its kept files read from the flight."""
    what = [str(flight_folder / "given" / word[len(KEPT):]) if word.startswith(KEPT) else word for word in each.get("what", [])]
    operation = each["operation"]
    if operation == "simctl" and each["command"] == "launch" and what:
        # Opened as it was opened in the flight: its arguments as asked, and of the variables of its environment those
        # whose values the flight has, its own opening's (`record --env`).
        known = json.loads((flight_folder / "flight.json").read_text()).get("environment") or {}
        launch(udid, what[0], what[1:], {name: known[name] for name in each.get("variables", []) if name in known},
               terminate="--terminate-running-process" in each.get("options", []))
        unknown = [name for name in each.get("variables", []) if name not in known]
        return dict(exit=0, **({"variablesNotKnown": unknown} if unknown else {}))
    if operation == "simctl" and each["command"] == "location":
        done = set_place(udid, what)
        if done["exit"]:
            raise RuntimeError(f"simctl location exited {done['exit']}: {done.get('said', '')}")
        return dict(exit=0)
    if operation == "simctl":
        done = xctest.simctl(each["command"], udid, *what, limit=120)
        if done.returncode:
            raise RuntimeError(f"simctl {each['command']} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
        return dict(exit=0)
    if operation == "state":
        return state_device.change(udid, what)
    if operation == "clock":
        return clock.change(udid, real_time_then(what, each) if each.get("everyApp") else what, app=each.get("app"))
    if operation == "motion":
        return motion.change(udid, what)
    if operation == "nfc":
        import nfc_device
        return nfc_device.command(udid, each["action"], what)
    if operation == "audio":
        import audio_device
        return audio_device.change(udid, what)
    if operation == "camera":
        import camera_device as camera
        source = kept_camera((each.get("what") or ["pattern"])[0], flight_folder / "given")
        done = camera.show(source, each.get("position") or "both", int(each.get("port") or camera_port(CAMERA_ADDRESS)))
        if not done.get("ok"):
            raise RuntimeError(f"the camera's host did not show {source}: {done.get('problem')}")
        return done
    raise ValueError(f"{operation} is not a command a flight gives")


def giving(udid, steps, due, flight_folder, done):
    """A flight's commands given again, each when DUE says (timeline), while the player sends the touches; what became
    of each goes into DONE."""
    for each in steps:
        if each.get("notGiven"):
            done.append(dict(at=each["at"], operation=each["operation"], what=each.get("what", []), error=f"not given: {each['notGiven']}"))
            continue
        moment = due(each["at"])
        if moment is None:
            done.append(dict(at=each["at"], operation=each["operation"], what=each.get("what", []),
                             error="not given: the app was not opened again, as it was in the flight"))
            continue
        wait = moment - time.clock_gettime(time.CLOCK_UPTIME_RAW)
        if wait > 0:
            time.sleep(wait)
        began = time.clock_gettime(time.CLOCK_UPTIME_RAW)
        line = dict(at=each["at"], operation=each["operation"], what=each.get("what", []), late=round(max(0.0, began - moment) * 1000))
        try:
            give(udid, dict(each, due=moment), flight_folder)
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


# The app's answers to the system's questions of permission, as `simctl privacy` gives them: TCC keeps the answers in the
# device's TCC.db, and an app installed again in the device keeps them; locationd keeps its own in its list of clients,
# a few seconds after the answer and only while the app is installed (flight-perms-1).
TCC_SERVICES = {"kTCCServiceAddressBook": "contacts", "kTCCServiceCalendar": "calendar", "kTCCServiceReminders": "reminders",
                "kTCCServicePhotos": "photos", "kTCCServicePhotosAdd": "photos-add", "kTCCServiceMediaLibrary": "media-library",
                "kTCCServiceMicrophone": "microphone", "kTCCServiceMotion": "motion", "kTCCServiceSiri": "siri"}
LOCATION_ANSWERS = {1: ("location", "revoke"), 2: ("location", "grant"), 4: ("location-always", "grant")}
# TCC's answers by the value it keeps, as flightaccess.m gives them: 3 is the photo library's when a person chose some
# photos, which `simctl privacy` cannot give (tcc-limited-1).
TCC_ANSWERS = {0: "deny", 2: "allow", 3: "limited"}


def permissions(udid, bundle):
    """The app's answers in the device, {service: "grant" or "revoke"} as `simctl privacy` names them, and under "other"
    TCC's answers that simctl does not give, as TCC keeps them."""
    data = xctest.SIMULATORS / udid / "data"
    answers, other = {}, {}
    try:
        with contextlib.closing(sqlite3.connect((data / "Library/TCC/TCC.db").as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute("select service, auth_value from access where client = ? and client_type = 0", (bundle,)).fetchall()
    except sqlite3.Error:
        rows = []
    for service, value in rows:
        if service in TCC_SERVICES and value in (0, 2):
            answers[TCC_SERVICES[service]] = "grant" if value == 2 else "revoke"
        else:
            other[service] = value
    try:
        clients = plistlib.loads((data / "Library/Caches/locationd/clients.plist").read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        clients = {}
    where = LOCATION_ANSWERS.get((clients.get(f"i{bundle}:") or {}).get("Authorization"))
    if where:
        answers[where[0]] = where[1]
    return dict(answers, **({"other": other} if other else {}))


def set_permissions(udid, bundle, wanted):
    """The app's answers in the device made WANTED with `simctl privacy`, an answer it has and WANTED has not taken away
    first, and TCC's other answers, WANTED's "other", the camera's and speech recognition's among them, through TCC's
    own calls (`access`): a yes, a no or a limited answer, as TCC keeps them, 2, 0 or 3; one of another kind is left as
    the device has it. What they were before. A running app may be ended by `simctl privacy`."""
    was = permissions(udid, bundle)
    for service in sorted(set(was) - set(wanted) - {"other"}):
        xctest.simctl("privacy", udid, "reset", service, bundle, limit=300)
    for service, action in sorted(wanted.items()):
        if service != "other" and was.get(service) != action:
            xctest.simctl("privacy", udid, action, service, bundle, limit=300)
    had, given = was.get("other", {}), wanted.get("other", {})
    for service in sorted(set(had) - set(given)):
        access(udid, bundle, service, "reset")
    for service, value in sorted(given.items()):
        if value in TCC_ANSWERS and had.get(service) != value:
            access(udid, bundle, service, TCC_ANSWERS[value])
    return was


def access(udid, bundle, service, answer):
    """The app's answer to TCC's SERVICE made ANSWER, allow, deny, limited or reset, by flightaccess.m in the booted
    device, which tccd takes from it for its entitlements, and with no end of the app (`access-probe-1`); what it said."""
    done = xctest.simctl("spawn", udid, str(newest() / ACCESS), bundle, service, answer, limit=60)
    said = next((json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")), {})
    if done.returncode or not said.get("done"):
        raise RuntimeError(f"flightaccess {service} {answer} for {bundle}: {said.get('error') or (done.stdout + done.stderr).strip()[:300]}")
    return said


# The app's answer to whether it may send notifications, which `simctl privacy` does not give: the device's notification
# server keeps it in the app's section, makes the section when the question is answered or the app asks to send them
# quietly, and drops it when the app is uninstalled, so that a new installation is asked again (flight-notify-3 and -4).
# flightnotify.m reads and gives it as Settings does. BulletinBoard's settings service, which it asks, is SpringBoard's in
# a whole device and the lab's home-screen process's in a light one only with notifications (empty_device.py).
SETTINGS_SERVICE = "com.apple.bulletinboard.settingsconnection"
NO_ANSWER = dict(answer="ask", section=None)


def notifications(udid, bundle):
    """The app's answer to notifications' question in the device, {"answer": "ask" | "deny" | "allow" | "provisional" |
    "ephemeral", "section": the server's whole section of the app as flightnotify.m archives it, or None for an app never
    answered}; None in a device that runs no notification server."""
    try:
        job = plistlib.loads(xctest.home_job(udid).read_bytes())
    except (OSError, plistlib.InvalidFileException):
        job = None                                   # a whole device, whose SpringBoard runs one
    if job is not None and SETTINGS_SERVICE not in (job.get("MachServices") or {}):
        return None
    said = notifier(udid, bundle)
    return None if "error" in said else dict(answer=said["answer"], section=said["section"])


def set_notifications(udid, bundle, wanted):
    """The app's answer to notifications' question made WANTED, as `notifications` says it; what it was before. A
    section that is not there afterwards cannot be taken away, and the app is given the answer of one never asked."""
    was = notifications(udid, bundle)
    if was is not None and wanted is not None and was != wanted:
        notifier(udid, bundle, wanted["section"] or "none")
    return was


def notifier(udid, bundle, *words):
    """What flightnotify.m said in the booted device, or {"error"}."""
    done = xctest.simctl("spawn", udid, str(newest() / NOTIFIER), bundle, *words, limit=60)
    lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
    try:
        return json.loads(lines[-1]) if lines else dict(error=(done.stderr.strip() or f"exited {done.returncode}")[-300:])
    except ValueError:
        return dict(error=lines[-1][:300])


# The place a device was given with `simctl location`, which it holds only while it runs: no file of the device changes
# with it, and a boot forgets it (flight-place-1 to -3). A boot rewrites the device's launchd_bootstrap.plist. Of
# `location`'s actions these give or take away a place; `list` only says the scenarios.
PLACE_ACTIONS = ("set", "start", "run", "clear")


def placed_before(udid, moment):
    """The last `simctl location` the device was given since it was booted and before MOMENT, as the stand-in's journal
    has it: its words, ["set", "LAT,LON"] or a route's or a scenario's, and when it was given, in seconds since 1970, as
    the call ended; None for none, or `clear`."""
    try:
        booted = (xctest.SIMULATORS / udid / "data/var/run/launchd_bootstrap.plist").stat().st_mtime
        name = plistlib.loads((xctest.SIMULATORS / udid / "device.plist").read_bytes()).get("name")
    except (OSError, plistlib.InvalidFileException):
        return None
    last = None
    for call in journal_calls(max(0.0, time.time() - booted) / 3600 + 0.01):
        found = simctl_words(call)
        if (found and found[0] == "location" and found[1] in (udid, name, "booted") and found[2][:1]
                and found[2][0] in PLACE_ACTIONS and booted <= call.get("at", 0) < moment and call.get("code") in (None, 0)):
            last = (found[2], call.get("at", 0) + (call.get("lasted") or 0))
    return None if not last or not last[0] or last[0][0] == "clear" else last


def set_place(udid, words):
    """The device given the place WORDS, `simctl location`'s, or none, through the stand-in on PATH, so that its journal,
    which `placed_before` reads, knows."""
    done = subprocess.run(["xcrun", "simctl", "location", udid, *(words or ["clear"])], capture_output=True, text=True, timeout=120)
    return dict(exit=done.returncode, **({"said": (done.stderr or done.stdout).strip()[-300:]} if done.returncode else {}))


# The earth's mean radius, in metres, and the speed of `simctl location start` without --speed, in metres a second.
EARTH_RADIUS, ROUTE_SPEED = 6371008.8, 20.0


def metres_between(a, b):
    """The distance between two places, each (latitude, longitude), in metres along the earth's surface."""
    (lat1, lon1), (lat2, lon2) = [(math.radians(lat), math.radians(lon)) for lat, lon in (a, b)]
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS * math.asin(math.sqrt(h))


def route_from(words, seconds):
    """`simctl location`'s WORDS for a route begun SECONDS ago, `start` with its waypoints, given again from where the
    device had come along it by then, at its speed and with its own options: from a point between two waypoints, or
    `set` at the last one for a route that had ended. Anything else is as it was: a place, a scenario's `run`, whose
    waypoints are CoreSimulator's, and a route whose waypoints came on standard input, which the journal does not keep."""
    if not words or words[0] != "start" or seconds <= 0:
        return words
    options = [each for each in words[1:] if each.startswith("--")]
    points = [each for each in words[1:] if not each.startswith("--")]
    try:
        waypoints = [tuple(float(part) for part in each.split(",")) for each in points]
        speed = float(next((each.split("=", 1)[1] for each in options if each.startswith("--speed=")), ROUTE_SPEED))
    except ValueError:
        return words
    if len(waypoints) < 2 or any(len(each) != 2 for each in waypoints) or speed <= 0:
        return words
    left = speed * seconds
    for index, (a, b) in enumerate(zip(waypoints, waypoints[1:])):
        length = metres_between(a, b)
        if left < length:
            share = left / length
            return ["start", *options, f"{a[0] + (b[0] - a[0]) * share:.6f},{a[1] + (b[1] - a[1]) * share:.6f}", *points[index + 1:]]
        left -= length
    return ["set", points[-1]]


def appearance_of(udid):
    """The device's appearance, "light" or "dark", as `simctl ui DEVICE appearance` says it; None where it says neither."""
    said = xctest.simctl("ui", udid, "appearance", limit=60).stdout.strip()
    return said if said in ("light", "dark") else None


def set_appearance(udid, wanted):
    """The device given the appearance WANTED, as `simctl ui DEVICE appearance` gives it; the one it had before. In the
    lab's devices the home-screen process tells every app of it, as SpringBoard does (TODO T58)."""
    was = appearance_of(udid)
    if wanted and wanted != was:
        xctest.simctl("ui", udid, "appearance", wanted, limit=60)
    return was


# simctl's other looks of the device that a flight keeps as they were when it began: the text size, which moves what a
# touch lands on, and Increase Contrast.
LOOKS = ("content_size", "increase_contrast")


def look_of(udid):
    """The device's text size and contrast, {"content_size": "large", "increase_contrast": "disabled"}, as `simctl ui
    DEVICE content_size` and `increase_contrast` say them; each left out where simctl says unknown or unsupported.
    simctl says the two smallest sizes "extra-Small" and "Small", and its help spells them in lower case, as it says
    the others (size-probe-1)."""
    said = {name: xctest.simctl("ui", udid, name, limit=60).stdout.strip().lower() for name in LOOKS}
    return {name: value for name, value in said.items() if value and value not in ("unknown", "unsupported")}


def set_look(udid, wanted):
    """The device given the text size and contrast WANTED, as `simctl ui` gives them; the ones it had before."""
    was = look_of(udid)
    for name, value in (wanted or {}).items():
        if name in LOOKS and value != was.get(name):
            xctest.simctl("ui", udid, name, value, limit=60)
    return was


def began_at(flight, moment="began"):
    """When a flight began, or with "launched" when it opened the app (when it began, for a flight from before that was
    noted), in seconds since 1970, as its flight.json says it."""
    return datetime.datetime.fromisoformat(flight.get(moment) or flight["began"]).timestamp()


def set_motion(udid, wanted, kept, seconds):
    """The device's motion made WANTED with its times moved on by SECONDS (motion_device.shifted), and the recording it
    plays put beside it from the folder KEPT; the motion the device had before. None takes the motion away and leaves
    the device's recordings, so that `end` can give its own back."""
    home = motion.folder(udid)
    was = motion.held(home)
    if wanted is None:
        (home / "motion.json").unlink(missing_ok=True)
        return was
    wanted = motion.shifted(wanted, seconds)
    played = (wanted.get("play") or {}).get("file")
    if played and kept and (kept / played).is_file():
        home.mkdir(parents=True, exist_ok=True)
        shutil.copy2(kept / played, home / played)
    motion.keep(home, wanted)
    return was


# What the keyboard has learnt from what was typed on it, the corrections taken and refused among it, in the device's
# folder of it, which TextInput's daemon reads when it starts and keeps in memory from then on. In a replay in the same
# boot as its flight the daemon had learnt the flight's word, and offered no correction where the flight's had been
# offered one (flight-real-2); in a new boot it offered the flight's (flight-again-15). So `record` starts the daemon
# again and keeps the folder as it begins the flight with it, and `play` gives that copy and starts it again.
LEARNT, KEYBOARD_DAEMON = "Library/Keyboard", "com.apple.TextInput.kbd"


def keyboard_daemon(udid):
    """The process of the device's keyboard daemon, as the device's launchd lists it; None when none runs."""
    listed = xctest.simctl("spawn", udid, "launchctl", "list", limit=60).stdout
    return next((int(fields[0]) for fields in (line.split() for line in listed.splitlines())
                 if fields[-1:] == [KEYBOARD_DAEMON] and fields[0].isdigit()), None)


def restart_keyboard(udid, limit=10):
    """The device's keyboard daemon ended, a process on the Mac as each of the device's, so that the device's launchd
    starts it again, from its folder, when it is next asked for. What it learnt since it last wrote the folder is
    gone with it. Its process, None if none ran."""
    pid = keyboard_daemon(udid)
    if pid:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGTERM)
        until(lambda: not running(pid), limit, step=0.2)
    return pid


def running(pid):
    """Whether a process of the Mac's runs."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def set_learnt(udid, kept, aside):
    """The keyboard's folder of what it learnt made the copy in the folder KEPT, the device's own kept in the folder
    ASIDE first unless an earlier `play` kept it there, and its daemon started again from it: the processes of it that
    were ended, before the folder was changed and after; None where KEPT is no folder."""
    here = xctest.SIMULATORS / udid / "data" / LEARNT
    if not kept.is_dir():
        return None
    before = restart_keyboard(udid)
    if aside is not None and not aside.exists() and here.is_dir():
        shutil.copytree(here, aside, symlinks=True)
    shutil.rmtree(here, ignore_errors=True)
    shutil.copytree(kept, here, symlinks=True)
    return dict(ended=[before, restart_keyboard(udid)])  # one asked for meanwhile read the folder as it was


def set_audio(udid, wanted, kept, aside):
    """What the device's microphone hears made WANTED, with its sound file put beside it from the folder KEPT; None is
    silence. What it heard before is said, and its own sound file kept in the folder ASIDE, since the audio's `keep`
    takes away the files it no longer names. Where WANTED is a sound, the audio's library goes where the device's home
    screen puts it into the apps it opens, as `attrapp audio` puts it there, so that the app hears it."""
    import audio_device as audio
    home = audio.folder(udid)
    was = audio.held(home)
    if aside is not None and (was or {}).get("file") and (home / was["file"]).is_file():
        aside.mkdir(parents=True, exist_ok=True)
        shutil.copy2(home / was["file"], aside / was["file"])
    if (wanted or {}).get("file") and kept is not None and (kept / wanted["file"]).is_file():
        home.mkdir(parents=True, exist_ok=True)
        shutil.copy2(kept / wanted["file"], home / wanted["file"])
    audio.keep(home, wanted)
    if wanted:
        audio.in_apps(udid)
    return was


def audio_state(udid):
    """The rest of the device's audio as an app opened in it finds it (audio_device.py): the headphones in it, whether
    its audio is interrupted, and the volume and the silent switch as CoreSimulatorBridge last wrote them, where it
    has."""
    import audio_device as audio
    home = audio.folder(udid)
    found = dict(headphones=audio.plugged(home), interrupted=bool((audio.interruption(home) or {}).get("interrupted")))
    settings = audio.settings(udid) or {}
    if "sim_volume" in settings:
        found["volume"] = settings["sim_volume"]
    if "sim_ringer_state" in settings:
        found["silent"] = not settings["sim_ringer_state"]
    return found


def set_audio_state(udid, wanted):
    """The device's audio made as WANTED says (audio_state()), each part only where it differs, since the apps that run
    in the device are told of each change: the volume and the silent switch only where WANTED has them, as SpringBoard
    sets them in the running device. An interruption is made one or none, with no reason and no resuming: an app opened
    during one is not told of it. What the device had before. The volume and the switch are waited for up to a minute
    each, since an app reads them as it opens and CoreSimulatorBridge writes them late on a busy Mac (audio.md, "Traps")."""
    import audio_device as audio
    home, was = audio.folder(udid), audio_state(udid)
    if wanted.get("headphones") != was["headphones"]:
        audio.plug(home, wanted.get("headphones"))
    if bool(wanted.get("interrupted")) != was["interrupted"]:
        audio.interrupt(home, dict(interrupted=bool(wanted.get("interrupted"))))
    if "volume" in wanted and wanted["volume"] != was.get("volume"):
        audio.as_springboard(udid, audio.VOLUME_STATE, wanted["volume"], lambda now: now.get("sim_volume") == wanted["volume"], limit=60)
    if "silent" in wanted and wanted["silent"] != was.get("silent"):
        ringer = 0 if wanted["silent"] else 1
        audio.as_springboard(udid, audio.RINGER_STATE, ringer, lambda now: now.get("sim_ringer_state") == ringer, limit=60)
    return was


# attrapp's camera (camera_device.py, TODO T42): the library in an app asks a host on the Mac for its pictures, at the
# address the app was opened with (ATTRAPP_CAMERA), else the one the device's home screen gives every app it opens
# (HOMESCREEN_CAMERA), else its own. What that host showed as the flight began is kept, with a picture or film among it,
# and `play` has the host show it again, or starts one that does where none answers; `end` gives the host back what it
# showed, or stops the one `play` started. Another Simulator's screen and the Mac's webcam are shown live again.
CAMERA_LIBRARY, CAMERA_ADDRESS, CAMERA_FILES = "attrapp-camera.dylib", "127.0.0.1:5820", ("image", "video")


def home_environment(udid):
    """The variables of the device's home-screen job, which it gives the apps it opens as it sees fit (homescreen.m)."""
    try:
        return plistlib.loads(xctest.home_job(udid).read_bytes()).get("EnvironmentVariables") or {}
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}


def camera_port(address):
    return int(address.rsplit(":", 1)[1])


def stand_in_address(udid, environment, libraries, name, library, default):
    """Where an app opened with the variables ENVIRONMENT and the stand-ins' LIBRARIES (as `inserted` gives them) finds
    the host of attrapp's stand-in NAME, whose library is LIBRARY, host:port: ATTRAPP_NAME, else the home screen's
    HOMESCREEN_NAME, else DEFAULT; None where that stand-in is not in it."""
    home, environment = home_environment(udid), environment or {}
    from_home = bool(home.get(f"HOMESCREEN_{name}") and home.get(f"HOMESCREEN_{name}_LIBRARY"))
    if not (library in libraries or library in environment.get("DYLD_INSERT_LIBRARIES", "") or from_home):
        return None
    return environment.get(f"ATTRAPP_{name}") or (home[f"HOMESCREEN_{name}"] if from_home else default)


def camera_address(udid, environment, libraries):
    """Where an app opened with the variables ENVIRONMENT and the stand-ins' LIBRARIES (as `inserted` gives them) asks
    for its camera's pictures, host:port; None where attrapp's camera is not in it."""
    return stand_in_address(udid, environment, libraries, "CAMERA", CAMERA_LIBRARY, CAMERA_ADDRESS)


def camera_held(udid, environment, libraries, kept):
    """What attrapp's camera showed an app opened with ENVIRONMENT and LIBRARIES: its address and what the host there
    showed, {"back": SPEC, "front": SPEC}, None where none answered, with the files it showed copied into the folder
    KEPT, by their sources. None where the app has no such camera."""
    import camera_device as camera
    address = camera_address(udid, environment, libraries)
    if not address:
        return None
    shown, files = camera.sources(camera_port(address)), {}
    for spec in sorted(set((shown or {}).values())):
        kind, _, path = spec.partition(":")
        source = pathlib.Path(path).expanduser()
        if kind in CAMERA_FILES and source.is_file():
            kept.mkdir(parents=True, exist_ok=True)
            files[spec] = f"{len(files) + 1}-{source.name}"
            shutil.copy2(source, kept / files[spec])
    return dict(address=address, sources=shown, files=files)


def kept_camera(spec, kept, files=None):
    """A camera's source with a file it shows read from the folder KEPT: by FILES, its sources' names there, or as
    `given` wrote it into a command (KEPT)."""
    kind, _, path = spec.partition(":")
    if kind in CAMERA_FILES and path.startswith(KEPT):
        return f"{kind}:{kept / path[len(KEPT):]}"
    if files and spec in files and (kept / files[spec]).is_file():
        return f"{kind}:{kept / files[spec]}"
    return spec


def show_camera(port, back, front):
    """The host on PORT made to show BACK and FRONT, in one change where they are the same."""
    import camera_device as camera
    for source, position in ([(back, "both")] if back == front else [(back, "back"), (front, "front")]):
        done = camera.show(source, position, port)
        if not done.get("ok"):
            raise RuntimeError(f"the camera's host did not show {source}: {done.get('problem')}")


def set_camera(wanted, kept, log):
    """attrapp's camera made to show what WANTED, as `camera_held` gives it, says the flight's showed, its files read
    from the folder KEPT: the host at its address shows it, or one that does is started there, its output in the file
    LOG. What the host showed before, for `end`, or the process started; None where no host answered the flight."""
    import camera_device as camera
    if not wanted.get("sources"):
        return None
    port = camera_port(wanted["address"])
    back, front = (kept_camera(wanted["sources"].get(position) or "pattern", kept, wanted.get("files")) for position in ("back", "front"))
    before = camera.sources(port)
    if before is None:
        started = camera.start_newest(port, back, front, log)
        if not started:
            raise RuntimeError(f"no camera host came up on {wanted['address']}: {log} says why, or none is built")
        return dict(address=wanted["address"], started=started)
    show_camera(port, back, front)
    return dict(address=wanted["address"], before=before)


def camera_back(left):
    """What `set_camera` changed undone: the host it started stopped, or the one that ran made to show what it showed
    before. What became of it."""
    import camera_device as camera
    if left.get("started"):
        pid = left["started"]
        named = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, timeout=60).stdout.strip()
        if not named.endswith(camera.HOST):          # gone already, or the number is another's now
            return dict(stopped=None)
        os.kill(pid, signal.SIGTERM)
        until(lambda: gone(pid), 10, step=0.2)
        return dict(stopped=pid)
    if left.get("before"):
        show_camera(camera_port(left["address"]), left["before"].get("back") or "pattern", left["before"].get("front") or "pattern")
        return dict(shown=left["before"])
    return {}


# attrapp's Bluetooth (bluetooth/, TODO T36): the library in an app talks to a host of peripherals at the address the
# app was opened with (ATTRAPP_BLUETOOTH), else the one the device's home screen gives every app it opens
# (HOMESCREEN_BLUETOOTH), else its own. A flight opens the app with the address of a proxy of flight_bluetooth.py's
# instead, which passes every line on to that host and keeps it; `play` opens the replay's app with the address of a
# host of the flight's own that answers it from those lines, and `end` stops that host and says how what the replay's
# app asked compares. So a replay needs neither the peripherals nor their host, and what the host held as the flight
# began is in what it said. The app opened again by the home screen, after a tap on its icon or a crash, goes to its
# own host, in a flight and in its replay.
BLUETOOTH_LIBRARY, BLUETOOTH_ADDRESS, SAID = "attrapp-bluetooth.dylib", "127.0.0.1:5810", "said.ndjson"


def bluetooth_address(udid, environment, libraries):
    """Where an app opened with ENVIRONMENT and LIBRARIES, as for `camera_address`, asks for its peripherals, host:port;
    None where attrapp's Bluetooth is not in it."""
    return stand_in_address(udid, environment, libraries, "BLUETOOTH", BLUETOOTH_LIBRARY, BLUETOOTH_ADDRESS)


def opened_with(environment, bluetooth):
    """The variables an app is opened with for a flight or its replay: those of ENVIRONMENT, and the address of the
    proxy or of the flight's host where BLUETOOTH, as `bluetooth_proxy` or `play_bluetooth` gives it, says so."""
    return dict(environment or {}, ATTRAPP_BLUETOOTH=bluetooth["via"]) if bluetooth else environment


def bluetooth_started(mode, ready, *arguments, limit=30):
    """A proxy or a player of flight_bluetooth.py's started on its own, MODE with ARGUMENTS, its output beside the file
    READY, to which it writes the port it listens on: (process, port), or None where it did not come up in LIMIT s."""
    ready = pathlib.Path(ready)
    ready.unlink(missing_ok=True)
    with open(ready.with_suffix(".log"), "ab") as errors:
        started = subprocess.Popen([sys.executable, str(HERE / "flight_bluetooth.py"), mode, str(ready), *map(str, arguments)],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors, start_new_session=True)
    if not until(lambda: ready.is_file() or started.poll() is not None, limit, step=0.1) or not ready.is_file():
        with contextlib.suppress(OSError):
            started.kill()
        return None
    return started.pid, json.loads(ready.read_text())["port"]


def bluetooth_proxy(udid, environment, libraries, kept):
    """A proxy between an app opened with ENVIRONMENT and LIBRARIES and its Bluetooth host, what they say kept in the
    folder KEPT: the host's address, the proxy's process and the address the app is to be opened with (`opened_with`).
    None where the app has no attrapp Bluetooth."""
    address = bluetooth_address(udid, environment, libraries)
    if not address:
        return None
    kept.mkdir(parents=True, exist_ok=True)
    started = bluetooth_started("proxy", kept / "proxy.json", address, kept / SAID)
    if not started:
        raise RuntimeError(f"the Bluetooth proxy did not start: {kept / 'proxy.log'} says why")
    return dict(address=address, proxy=started[0], via=f"127.0.0.1:{started[1]}")


def bluetooth_ended(pid):
    """A proxy or a player of flight_bluetooth.py's ended, where the process PID is still one; whether it was."""
    if not pid:
        return False
    named = subprocess.run(["ps", "-p", str(pid), "-o", "args="], capture_output=True, text=True, timeout=60).stdout
    if "flight_bluetooth.py" not in named:           # gone already, or the number is another's now
        return False
    with contextlib.suppress(ProcessLookupError):
        os.kill(pid, signal.SIGTERM)
    until(lambda: gone(pid), 10, step=0.2)
    return True


def bluetooth_kept(held, kept):
    """What the proxy that `bluetooth_proxy` gave as HELD kept in the folder KEPT, once it is ended: the host's address,
    the connections the app made, those the host refused among them, and the lines that went both ways."""
    import flight_bluetooth as bt
    ended = bluetooth_ended(held.get("proxy"))
    (kept / "proxy.json").unlink(missing_ok=True)
    sessions = bt.sessions(kept / SAID)
    return dict(address=held["address"], connections=len(sessions), refused=sum(1 for each in sessions if each is None),
                lines=sum(len(each or []) for each in sessions), **({} if ended else {"proxyEnded": "before the flight's end"}))


def play_bluetooth(recording, kept):
    """A host of the flight's own for the replay's app, answering it from RECORDING, the proxy's lines, with what it was
    asked and said written into the folder KEPT: its process, the address the app is to be opened with, and both files."""
    kept.mkdir(parents=True, exist_ok=True)
    played = kept / f"played-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.ndjson"
    started = bluetooth_started("play", kept / "player.json", recording, played)
    if not started:
        raise RuntimeError(f"the flight's Bluetooth host did not start: {kept / 'player.log'} says why")
    return dict(player=started[0], via=f"127.0.0.1:{started[1]}", recording=str(recording), played=str(played))


def bluetooth_played(left):
    """The flight's Bluetooth host that `play` started, as LEFT says, ended, and what the replay's app asked it beside
    what the flight's asked."""
    import flight_bluetooth as bt
    return dict(stopped=left["player"] if bluetooth_ended(left["player"]) else None, compared=bt.compared(left["recording"], left["played"]))


def gone(pid):
    """Whether a process has ended; reaped here where it is a child of this one, as a host `play` started in a journey."""
    with contextlib.suppress(ChildProcessError, OSError):
        os.waitpid(pid, os.WNOHANG)
    return not running(pid)


def nfc_held(udid):
    """NFC as an app in the device finds it: the tags near, how long a session lasts where that was set, and what apps
    wrote to tags, by the tag's identifier. Not the count of the sheet's cancels, which a session compares with the
    count it began with, nor the numbers the tags came near with."""
    import nfc_device as nfc
    home = nfc.folder(udid)
    field = nfc.read_field(home)
    try:
        memory = json.loads((home / "memory.json").read_text())
    except (OSError, ValueError):
        memory = {}
    return dict(tags=field.get("tags", []), **({"sessionSeconds": field["sessionSeconds"]} if "sessionSeconds" in field else {}),
                memory=memory if isinstance(memory, dict) else {})


def set_nfc(udid, wanted):
    """NFC made WANTED, as `nfc_held` gives it, and what it was said. Its tags come near as `attrapp nfc present`
    puts them, each with a number no session has been told of yet; the count of cancels stays the device's, so that a
    session that runs is not cancelled by it."""
    import nfc_device as nfc
    home = nfc.folder(udid)
    with nfc.changing(home):                         # the lock a command of nfc_device.py and the library's Remember take
        was, field = nfc_held(udid), nfc.read_field(home)
        following = int(field.get("next", 1))
        tags = [dict(tag, presented=following + index) for index, tag in enumerate(wanted.get("tags", []))]
        nfc.keep_field(home, dict({key: field[key] for key in ("serial", "cancel") if key in field}, tags=tags, next=following + len(tags),
                                  **({"sessionSeconds": wanted["sessionSeconds"]} if "sessionSeconds" in wanted else {})))
        if wanted.get("memory"):
            # In one move, as the library reads it when a tag comes near, through a file of its own name.
            descriptor, temporary = tempfile.mkstemp(dir=home, prefix="memory.json.", suffix=".new")
            try:
                with os.fdopen(descriptor, "w") as file:
                    file.write(json.dumps(wanted["memory"], indent=1) + "\n")
                os.chmod(temporary, 0o644)
                os.replace(temporary, home / "memory.json")
            finally:
                pathlib.Path(temporary).unlink(missing_ok=True)
        else:
            (home / "memory.json").unlink(missing_ok=True)
    return was


def nfc_words(state):
    return dict(near=[tag.get("name") or tag.get("identifier") for tag in state.get("tags", [])], written=sorted(state.get("memory", {})),
                **({"sessionSeconds": state["sessionSeconds"]} if "sessionSeconds" in state else {}))


def inserted(udid):
    """The stand-ins' libraries that the device's home screen puts into the apps it opens: each one's name, and the
    build it leads to."""
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    return {each.name: str(each.resolve()) for each in sorted(insert.iterdir()) if each.is_symlink() and not each.name.startswith(".")} \
        if insert.is_dir() else {}


def put_libraries(udid, libraries):
    """Those of the stand-ins' LIBRARIES, as `inserted` gives them, that the device's home screen does not put into the
    apps it opens, put there: the build the flight had, else the newest of that name. Their names are said, for `end`
    to take away again. One that the device has and the flight's app had not stays."""
    insert, added = xctest.SIMULATORS / udid / "data/Library/attrapp/insert", []
    for name, build in sorted(libraries.items()):
        if (insert / name).is_symlink():
            continue
        builds = sorted((ROOT / "build").glob(f"*/{name}"), key=lambda path: path.stat().st_mtime)
        source = pathlib.Path(build) if pathlib.Path(build).is_file() else builds[-1] if builds else None
        if source and xctest.insert(udid, source):
            added.append(name)
    return added


def set_aside(udid, libraries, aside):
    """The stand-ins' libraries that the device's home screen puts into the apps it opens and the flight's app was not
    opened with, LIBRARIES as `inserted` gives them, moved to the folder ASIDE while the replay runs; their names, for
    `end` to put back. Those `play` gives the app its flight through stay: the flight's own, and the network's, the web
    views', the clock's and motion's."""
    import webinspector_device as wi
    insert, moved = xctest.SIMULATORS / udid / "data/Library/attrapp/insert", []
    for name in sorted(set(inserted(udid)) - set(libraries) - {LIBRARY, net.LIBRARY, wi.LIBRARY, clock.LIBRARY, motion.LIBRARY}):
        aside.mkdir(parents=True, exist_ok=True)
        os.replace(insert / name, aside / name)
        moved.append(name)
    return moved


def put_back(udid, names, aside):
    """The libraries `set_aside` moved to the folder ASIDE put back where the device's home screen finds them, unless one
    of that name was put there since."""
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    for name in names:
        if (aside / name).is_symlink() and not (insert / name).is_symlink():
            os.replace(aside / name, insert / name)


def seen_clock(udid, bundle):
    """The time the app sees now, as a moment with its offset, the time zone it was given if any, and whether it has a
    clock of its own (`attrapp clock --app`) rather than the device's."""
    state = clock.held(udid, bundle)
    moment = datetime.datetime.fromtimestamp(clock.moved(state, time.time()), datetime.timezone.utc)
    return dict(time=moment.isoformat(timespec="seconds").replace("+00:00", "Z"), zone=state["zone"], rate=state["rate"], moved=state["set"],
                own=state["perApp"])


def started_clock(wanted):
    """The words of `attrapp clock --app` that give a replay's app the clock its flight's app saw as it began: its time,
    pace and zone, the Mac's zone where it had none of its own. All three are given, since an app's new clock starts
    from the device's (clock_device.held), which may run at another pace or in another zone (`flight-clock-2` began in
    the device's Sydney)."""
    return ["now", wanted["time"], "rate", f"{wanted.get('rate', 1.0):g}", "zone", wanted.get("zone") or "mac"]


def for_own_clock(steps, bundle, own=False):
    """A flight's commands as its replay gives them, the replay's app on a clock of its own from the flight's (`play`),
    which a change for every app does not reach: one that the flight's app saw is given to the app alone, and one it
    did not see, for it had a clock of its own then (OWN as the flight began), and one of another app's clock, are not
    given. A reset of every app's clock is given as the clock it gave the app (`real_time_then`)."""
    replayed = []
    for each in steps:
        if each.get("operation") != "clock":
            replayed.append(each)
        elif each.get("app") == bundle:
            replayed.append(each)
            # Its own clock until a reset with nothing after it gives it the device's again.
            words = [what for what, _ in clock.parse(each.get("what") or [])]
            own = "reset" not in words or words[-1] != "reset"
        elif each.get("app"):
            replayed.append(dict(each, notGiven="it was another app's clock"))
        elif own:
            replayed.append(dict(each, notGiven="the app had a clock of its own in the flight, which this did not change"))
        else:
            replayed.append(dict(each, app=bundle, everyApp=True))
    return replayed


def real_time_then(words, each):
    """A reset among the WORDS of a command for every app's clock as the clock it gave the flight's app: the Mac's real
    time then, at its pace and in its zone. EACH has when the command began in the flight on the Mac's wall clock
    (`wall`) and when the replay was due to give it on the uptime clock (`due`), so that a command given late gives the
    time as late. A flight from before `wall` was kept gives the reset as it was."""
    if "reset" not in words or each.get("wall") is None or each.get("due") is None:
        return list(words)
    then = each["wall"] + max(0.0, time.clock_gettime(time.CLOCK_UPTIME_RAW) - each["due"])
    stamp = datetime.datetime.fromtimestamp(then, datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return [part for word in words for part in (["now", stamp, "rate", "1", "zone", "mac"] if word == "reset" else [word])]


def stand_ins(udid):
    """The clock's and motion's libraries where the device's home screen puts them into every app it opens, before the
    app is opened for a flight or its replay. An app that runs gets neither until it is opened again (clock.md,
    motion.md), so a command of theirs given during a flight would not reach the flight's app and would reach the
    replay's, opened after `play` set its clock. Neither changes anything until it is told to."""
    return dict(clock=clock.in_apps(udid), motion=motion.in_apps(udid))


def launch(udid, bundle, arguments=(), environment=None, terminate=True):
    """The app opened again with ARGUMENTS and the variables of ENVIRONMENT, which `simctl launch` takes from its own
    as SIMCTL_CHILD_NAME; the caller's own SIMCTL_CHILD_ variables are left out, so that a replay is opened as its
    flight was. With TERMINATE a process of the app that runs is ended first."""
    given = {name: value for name, value in os.environ.items() if not name.startswith("SIMCTL_CHILD_")}
    given.update({f"SIMCTL_CHILD_{name}": value for name, value in (environment or {}).items()})
    launched = subprocess.run(xctest.SIMCTL + ["launch", *(["--terminate-running-process"] if terminate else []), udid, bundle, *arguments],
                              capture_output=True, text=True, timeout=120, env=given)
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


# The file each of an installation's containers has of its own, which says whose it is.
CONTAINER_OWN = ".com.apple.mobile_container_manager.metadata.plist"


def containers(udid, bundle):
    """The app's containers of its files: its data container as "data" and each of its app groups' by the group's
    name, as simctl gives them."""
    found = {}
    data = xctest.simctl("get_app_container", udid, bundle, "data", limit=60)
    if data.returncode == 0 and data.stdout.strip():
        found["data"] = pathlib.Path(data.stdout.strip())
    groups = xctest.simctl("get_app_container", udid, bundle, "groups", limit=60)
    for line in groups.stdout.splitlines() if groups.returncode == 0 else []:
        name, _, path = line.partition("\t")
        if name.strip().startswith("group.") and path.strip():
            found[name.strip()] = pathlib.Path(path.strip())
    return found


def clone(source, target):
    """SOURCE copied to TARGET, an APFS clone where it can be; what cp said of what it could not copy, or ""."""
    done = subprocess.run(["/bin/cp", "-cR", str(source), str(target)], capture_output=True, text=True, timeout=600)
    if done.returncode and not target.exists():      # not on APFS: a plain copy
        if source.is_dir():
            shutil.copytree(source, target, symlinks=True)
        else:
            shutil.copy2(source, target, follow_symlinks=False)
        return ""
    return done.stderr.strip()


def counted(path):
    return sum(len(files) for _, _, files in os.walk(path))


def preferences_now(udid, path):
    """A preferences file of the app's as the device's cfprefsd holds it, or None. It writes a change to the disk in
    its own time: half a second after the app that set a value was ended, the file still had the value before in seven
    tries of eight, and `defaults export` of the file's path, without .plist, had the new one each time
    (flight-prefs-1). By the app's name `defaults` reads another domain, not the one in the app's container."""
    done = xctest.simctl("spawn", udid, "defaults", "export", str(path.with_suffix("")), "-", limit=60)
    try:
        held = plistlib.loads(done.stdout.encode()) if done.returncode == 0 else None
    except (ValueError, plistlib.InvalidFileException):
        return None
    return held if isinstance(held, dict) else None


def keep_files(udid, bundle, into):
    """The app's own files as they are, its data container's and its app groups', copied into INTO: a folder for
    each container, without the file that says whose it is. The app is ended first, so that none is half written, and
    its preferences are written as the device's cfprefsd holds them, which may not be on the disk yet."""
    xctest.simctl("terminate", udid, bundle, limit=60)
    kept = {}
    for name, path in containers(udid, bundle).items():
        if path.is_dir():
            into.mkdir(parents=True, exist_ok=True)
            said = clone(path, into / name)
            (into / name / CONTAINER_OWN).unlink(missing_ok=True)
            # The container's own domain, the app's or the group's, even before cfprefsd has written a file of it.
            preferences = path / "Library/Preferences"
            held = 0
            for each in sorted({*preferences.glob("*.plist"), preferences / f"{bundle if name == 'data' else name}.plist"}):
                now = preferences_now(udid, each)
                if now is not None:
                    copy = into / name / each.relative_to(path)
                    copy.parent.mkdir(parents=True, exist_ok=True)
                    copy.write_bytes(plistlib.dumps(now, fmt=plistlib.FMT_BINARY))
                    held += 1
            kept[name] = dict(files=counted(into / name), preferences=held, **({"notCopied": said[-300:]} if said else {}))
    return kept


def put_files(udid, bundle, kept):
    """The files a flight KEPT put into the app's containers in place of what they hold, each keeping the file that
    says whose it is: what a replay's new installation has instead of nothing. Before the app is opened."""
    xctest.simctl("terminate", udid, bundle, limit=60)
    now, put, missing = containers(udid, bundle), {}, []
    for each in sorted(kept.iterdir()):
        target = now.get(each.name)
        if not each.is_dir() or not target or not target.is_dir():
            missing.append(each.name)
            continue
        for child in target.iterdir():
            if child.name == CONTAINER_OWN:
                continue
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
        said = [clone(child, target / child.name) for child in sorted(each.iterdir())]
        said = "\n".join(each for each in said if each)
        put[each.name] = dict(files=counted(target) - (target / CONTAINER_OWN).exists(), **({"notCopied": said[-300:]} if said else {}))
    return dict(put=put, **({"notThere": missing} if missing else {}))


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
    # The app's own files as they are before it is opened for the flight, which a replay's new installation is given.
    shutil.rmtree(folder(udid) / "files", ignore_errors=True)
    files = keep_files(udid, bundle, folder(udid) / "files")
    # The device's motion as the flight begins with it, and the recording it plays, which a replay is given again.
    shutil.rmtree(folder(udid) / "motion", ignore_errors=True)
    moving = motion.held(motion.folder(udid))
    played = ((moving or {}).get("play") or {}).get("file")
    if played and (motion.folder(udid) / played).is_file():
        (folder(udid) / "motion").mkdir(parents=True)
        shutil.copy2(motion.folder(udid) / played, folder(udid) / "motion" / played)
    # And what its microphone hears, with the sound file it plays.
    import audio_device as audio
    shutil.rmtree(folder(udid) / "audio", ignore_errors=True)
    hearing = audio.held(audio.folder(udid))
    sound = (hearing or {}).get("file")
    if sound and (audio.folder(udid) / sound).is_file():
        (folder(udid) / "audio").mkdir(parents=True)
        shutil.copy2(audio.folder(udid) / sound, folder(udid) / "audio" / sound)
    # And the rest of its audio as the app finds it: the headphones, an interruption, the volume and the silent switch.
    sounding = audio_state(udid)
    # What attrapp's camera showed, where the app has it, with a picture or film it showed.
    shutil.rmtree(folder(udid) / "camera", ignore_errors=True)
    camera_state = camera_held(udid, environment, inserted(udid), folder(udid) / "camera")
    # What the keyboard learnt, as its daemon begins the flight with it: started again first, so that it holds no more
    # than its folder (LEARNT).
    shutil.rmtree(folder(udid) / "keyboard", ignore_errors=True)
    daemon = restart_keyboard(udid)
    if (xctest.SIMULATORS / udid / "data" / LEARNT).is_dir():
        shutil.copytree(xctest.SIMULATORS / udid / "data" / LEARNT, folder(udid) / "keyboard", symlinks=True)
    # And what the app and its Bluetooth host say, where it has attrapp's Bluetooth: a proxy between them keeps it.
    shutil.rmtree(folder(udid) / "bluetooth", ignore_errors=True)
    bluetooth = bluetooth_proxy(udid, environment, inserted(udid), folder(udid) / "bluetooth")
    began = time.time()
    place, placed = placed_before(udid, began) or (None, None)
    hold(udid, dict(id=flight_id, kind="recording", app=bundle, began=began, asleep=asleep(), files=files, arguments=list(arguments), environment=dict(environment or {}),
                    networkBefore=network_before, clock=seen_clock(udid, bundle), hardwareKeyboard=keyboard_mode(udid),
                    phone=state_device.current(udid), approvals=approvals(udid, bundle), permissions=permissions(udid, bundle),
                    notifications=notifications(udid, bundle), place=place, placed=placed, appearance=appearance_of(udid), look=look_of(udid),
                    motion=moving, audio=hearing, audioState=sounding, nfc=nfc_held(udid), camera=camera_state, bluetooth=bluetooth))
    watched = watch(udid, built, flight_id)
    libraries = stand_ins(udid)
    # When the app was opened, which a replay's motion is timed from, and the stand-ins' libraries it was opened with.
    hold(udid, dict(held(udid), launched=time.time(), libraries=inserted(udid)))
    launch(udid, bundle, arguments, opened_with(environment, bluetooth))
    active = until(lambda: any(each.get("event") == "active" for each in written(udid, flight_id)), 90)
    return dict(flight=flight_id, app=bundle, device=udid, active=active, watched=watched, library=library, standIns=libraries,
                network=network["recording"], files=files, learnt=dict(daemonEnded=daemon, kept=(folder(udid) / "keyboard").is_dir()),
                bluetooth=bluetooth,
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
    if flight.get("bluetooth"):                      # and the proxy between the app and its Bluetooth host
        flight["bluetooth"] = bluetooth_kept(flight["bluetooth"], folder(udid) / "bluetooth")
    watched = until(lambda: any(each.get("event") == "done" for each in written(udid, flight["id"], "hands.ndjson")), 15)
    lines = written(udid, flight["id"])
    active, steps = steps_of(lines)
    hands = hands_of(written(udid, flight["id"], "hands.ndjson"), active)
    given_steps = given_of(written(udid, flight["id"], "given.ndjson"), active)
    if (folder(udid) / "given").is_dir():
        shutil.copytree(folder(udid) / "given", out / "given")
    if (folder(udid) / "files").is_dir():
        shutil.move(str(folder(udid) / "files"), str(out / "files"))
    # What the motion played, the microphone heard, the keyboard knew, attrapp's camera showed and the app and its
    # Bluetooth host said.
    for name in ("motion", "audio", "keyboard", "camera", "bluetooth"):
        if (folder(udid) / name).is_dir():
            shutil.move(str(folder(udid) / name), str(out / name))
    from_simctl, left_out = simctl_given(udid, flight["began"], active, out)
    given_steps = sorted(given_steps + from_simctl, key=lambda each: each["at"])
    bundle, began = flight["app"], flight["began"]
    har, _ = net.archive(udid, f"{int(time.time() - began) + 60}s", bundle, since=began)
    # The loads CFNetwork began in the app's processes that the archive has no entry for, which a replay cannot answer
    # from the flight: one that had not ended when the flight stopped, or one of an app without attrapp's network
    # library, which CFNetwork records nothing of (network.md).
    unkept = net.not_archived(har, net.tasks(udid, f"{int(time.time() - began) + 60}s", bundle, since=began))
    app = installed(udid, bundle)
    info = plistlib.loads((app / "Info.plist").read_bytes()) if app else {}
    if app:
        (out / "app").mkdir()
        copied = subprocess.run(["/bin/cp", "-cR", str(app), str(out / "app" / app.name)], capture_output=True, text=True, timeout=600)
        if copied.returncode:                        # not on APFS: a plain copy
            shutil.copytree(app, out / "app" / app.name, symlinks=True)
    screen = next((each.get("screen") for each in lines if each.get("event") == "active"), None)
    home_lines = home_said(udid)
    opened = by_icon(with_ends(opened_of(lines, active), process_ends(udid, bundle, began, active)), icon_taps(home_lines, began, active, bundle))
    # Xcode's launches of the app and XCTest's ends of it, which the replay makes again with simctl's launch and terminate.
    opened, xcode_steps = by_xcode(opened, xcode_opens(home_lines, began, active, bundle), given_steps, bundle)
    given_steps = sorted(given_steps + xcode_steps, key=lambda each: each["at"])
    asked = questions_of(home_lines, began, active)
    ended = ending_of(lines, active)
    report = crash_report(bundle, ended["pid"], began - 5, limit=120) if ended else None
    if report:
        shutil.copyfile(report, out / "crash.ips")
    about = dict(id=flight["id"], app=bundle, version=info.get("CFBundleShortVersionString"), build=info.get("CFBundleVersion"), device=device_of(udid),
                 began=datetime.datetime.fromtimestamp(began).astimezone().isoformat(timespec="milliseconds"), seconds=round(time.time() - began, 1),
                 **({"launched": datetime.datetime.fromtimestamp(flight["launched"]).astimezone().isoformat(timespec="milliseconds")}
                    if "launched" in flight else {}),
                 arguments=flight.get("arguments", []), environment=flight.get("environment", {}), clock=flight.get("clock"),
                 phone=flight.get("phone"), hardwareKeyboard=flight.get("hardwareKeyboard", {}), approvals=flight.get("approvals", {}),
                 permissions=flight.get("permissions", {}), place=flight.get("place"),
                 **({"placed": datetime.datetime.fromtimestamp(flight["placed"]).astimezone().isoformat(timespec="milliseconds")}
                    if flight.get("placed") else {}),
                 appearance=flight.get("appearance"),
                 **{name: flight[name] for name in ("look", "notifications", "motion", "audio", "audioState", "nfc", "libraries", "camera",
                                                    "bluetooth")
                    if name in flight},
                 given=len(given_steps),
                 notGiven=left_out,
                 screen=screen, activeUptime=active, processes=sorted({each["pid"] for each in lines if "pid" in each}), touches=len(steps),
                 hands=sum(1 for each in hands if "hand" in each), keys=sum(1 for each in hands if "key" in each),
                 texts=sum(1 for each in hands if "payload" in each), watched=watched,
                 begun=dict(app=sum(1 for each in steps if each["phase"] == "began"), device=begun_in(hands)),
                 requests=len(har["log"]["entries"]), requestsNotKept=unkept, openings=opened, questions=asked, ended=ended,
                 crash=crashed(out / "crash.ips") if report else None,
                 macSlept=slept_since(flight["asleep"]) if "asleep" in flight else None, files=flight.get("files"),
                 **({"crashNotKept": not_kept(began - 5)} if ended and not report else {}))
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
    # The device's own answer to notifications' question, before a new installation's takes its place without one.
    notified = notifications(udid, bundle) if flight.get("notifications") else None
    if fresh:
        copy = next(iter(sorted((flight_folder / "app").glob("*.app"))), None)
        if not copy:
            raise ValueError(f"{flight_folder} has no copy of the app")
        xctest.simctl("terminate", udid, bundle, limit=60)
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(copy), limit=300)
        if done.returncode:
            raise RuntimeError(f"install exited {done.returncode}: {done.stderr.strip()[:300]}")
    # A new installation has the app's files as they were when the flight began; one that is there keeps its own.
    files = put_files(udid, bundle, flight_folder / "files") if fresh and (flight_folder / "files").is_dir() else None
    if not fresh and not installed(udid, bundle):
        raise ValueError(f"{bundle} is not installed in {device}; --fresh installs the flight's copy")
    # The flight's network is the whole network for the app: what it holds is answered from it, anything else fails as
    # with no connection, and a flight with no answer in it leaves the app offline: ThreadingMobile's demo asks a host
    # that does not exist, and its requests failed in the flight before an answer (flight-real-1).
    # One session over the app's openings: an app opened again goes on with the answers after those it was given.
    if answered_in(har):
        rule = net.command(udid, "play", [str(flight_folder / "network.har")], app=bundle, only=True, continued=True)["rule"]
    else:
        rule = net.command(udid, "bad", ["offline"], app=bundle)["rule"]
    left = dict(rules=[rule["id"]], clock=not real_clock)
    if not real_clock:
        wanted = flight.get("clock") or {}
        clock.change(udid, started_clock(wanted), app=bundle)
        given_steps = for_own_clock(given_steps, bundle, wanted.get("own", False))
    if "libraries" in flight:                        # the stand-ins the flight's app had, where the device lacks them
        left["libraries"] = put_libraries(udid, flight["libraries"])
        # and those it had not set aside, so that the replay's app is opened with the flight's alone
        left["setAside"] = set_aside(udid, flight["libraries"], folder(udid) / f"aside-{bundle}")
    if "hardwareKeyboard" in flight:                 # a flight from before it was noted leaves the device's as it is
        left["hardwareKeyboard"] = set_keyboard_mode(udid, flight["hardwareKeyboard"])
    if flight.get("phone"):
        left["phone"] = set_phone(udid, flight["phone"])
    if "approvals" in flight:
        left["approvals"] = set_approvals(udid, bundle, flight["approvals"])
    if "permissions" in flight:                      # a new installation in the device has TCC's from before
        left["permissions"] = set_permissions(udid, bundle, flight["permissions"])
    if notified is not None:                         # but none of the notification server's
        set_notifications(udid, bundle, flight["notifications"])
        left["notifications"] = notified
    placing = None
    if "place" in flight:                            # given just before the app is opened, below
        left["place"], left["placed"] = placed_before(udid, time.time()) or (None, None)
        # A route as far along as when the flight's app was opened; a flight from before that was noted begins it again.
        gone = began_at(flight, "launched") - began_at(flight, "placed") if flight.get("placed") else 0
        placing = route_from(flight["place"], gone)
    if flight.get("appearance"):
        left["appearance"] = set_appearance(udid, flight["appearance"])
    if flight.get("look"):
        left["look"] = set_look(udid, flight["look"])
    if "motion" in flight:                           # given just before the app is opened, below
        left["motion"] = motion.held(motion.folder(udid))
    if "audio" in flight:
        left["audio"] = set_audio(udid, flight["audio"], flight_folder / "audio", folder(udid) / f"left-{bundle}" / "audio")
    if flight.get("audioState"):                     # a flight from before it was kept leaves the device's as it is
        left["audioState"] = set_audio_state(udid, flight["audioState"])
    if "nfc" in flight:
        left["nfc"] = set_nfc(udid, flight["nfc"])
    learnt = set_learnt(udid, flight_folder / "keyboard", folder(udid) / f"left-{bundle}" / "keyboard")
    if learnt:                                       # a flight from before it was kept leaves the device's as it is
        left["learnt"] = learnt
    if flight.get("camera"):                         # an app with attrapp's camera
        left["camera"] = set_camera(flight["camera"], flight_folder / "camera", folder(udid) / f"camera-{bundle}.log")
    if flight.get("bluetooth"):                      # an app with attrapp's Bluetooth: a host of the flight's own
        if not bluetooth_address(udid, flight.get("environment"), inserted(udid)):   # the home screen gave the flight's its library
            left.setdefault("libraries", []).extend(put_libraries(udid, {BLUETOOTH_LIBRARY: ""}))
        left["bluetooth"] = play_bluetooth(flight_folder / "bluetooth" / SAID, folder(udid) / f"bluetooth-{bundle}")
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
    began, slept = time.time(), asleep()
    # The player's address in the flight that is played, which the library gives the app opened again (attrapp-flight.m).
    hold(udid, dict(id=play_id, kind="playing", app=bundle, of=flight["id"], began=began,
                    **({"bluetooth": dict(via=left["bluetooth"]["via"])} if left.get("bluetooth") else {})))
    try:
        stand_ins(udid)
        if "motion" in flight:                       # as far gone on as when the flight's app was opened
            set_motion(udid, flight["motion"], flight_folder / "motion", time.time() - began_at(flight, "launched"))
        if "place" in flight:
            set_place(udid, placing)
        launch(udid, bundle, flight.get("arguments", []), opened_with(flight.get("environment"), left.get("bluetooth")))
        if not until(lambda: any(each.get("event") == "active" for each in written(udid, play_id)), 90):
            raise RuntimeError(f"the app did not say it was active: the library is not in it ({library['inApps']})")
        lines = written(udid, play_id)
        start = next(each["uptime"] for each in lines if each.get("event") == "active")
        screen = next((each.get("screen") for each in lines if each.get("event") == "active"), None)
        cuts = cuts_of(flight.get("openings") or [], given_steps)
        asked, unshown = tapped(flight.get("questions")), []
        timed = sorted([(cut, opening_came(udid, play_id, number)) for number, cut in enumerate(cuts, 1)] +
                       [(each["at"], question_came(udid, flight.get("questions"), each, began, start, unshown)) for each in asked],
                       key=lambda each: each[0])
        due = timeline(start, timed)
        last = max([each["at"] for each in sending + given_steps] or [0])
        givers = giving_each_kind(udid, given_steps, due, flight_folder, gave)
        # What the device was given, a part for each opening and each question a finger answered: the player is started
        # at each part's own moment.
        said, log, unopened = [], "", None
        for index, part in enumerate(parts_of(sending, [cut for cut, _ in timed])):
            cut = timed[index - 1][0] if index else 0.0
            moment = due(cut)
            if moment is None:
                unopened = cut
                break
            if not part:
                continue
            plan = folder(udid) / f"{play_id}.steps{f'-{index + 1}' if index else ''}.json"
            plan.write_text(json.dumps([dict(each, at=round(each["at"] - cut, 4)) for each in part]) + "\n")
            sent = xctest.simctl("spawn", udid, str(built / PLAYER), str(plan), f"{moment:.6f}", limit=int(last) + 300)
            log += sent.stdout + sent.stderr
            said += [json.loads(line) for line in sent.stdout.splitlines() if line.startswith("{")]
        (folder(udid) / f"{play_id}.sent.ndjson").write_text(log)
        for each in givers:
            each.join(max(0.0, start + last - time.clock_gettime(time.CLOCK_UPTIME_RAW)) + 120)
        gave.sort(key=lambda each: each["at"])
        if flight.get("ended"):                      # a fault ended the flight's app: the replay's is given as long
            until(lambda: any(each.get("event") == "ended" for each in written(udid, play_id)),
                  max(30.0, start + flight["ended"]["at"] + 30 - time.clock_gettime(time.CLOCK_UPTIME_RAW)))
        time.sleep(2)                                # what the last touch set off
        replay = written(udid, play_id)
        _, replay_steps = steps_of(replay)
        replay_ended = ending_of(replay, start)
        home_lines = home_said(udid)
        replay_opened = by_icon(with_ends(opened_of(replay, start), process_ends(udid, bundle, began, start)), icon_taps(home_lines, began, start, bundle))
        replay_asked = questions_of(home_lines, began, start)
        replayed, _ = net.archive(udid, f"{int(time.time() - began) + 60}s", bundle, since=began)
    finally:
        hold(udid, None)
    report = crash_report(bundle, replay_ended["pid"], began - 5, limit=120) if replay_ended else None
    if report:
        shutil.copyfile(report, folder(udid) / f"{play_id}.crash.ips")
    ended = endings(flight.get("ended"), replay_ended, flight.get("crash"), crashed(report) if report else None)
    ended["report"] = str(folder(udid) / f"{play_id}.crash.ips") if report else None
    if replay_ended and not report:
        ended["replayCrashNotKept"] = not_kept(began - 5)
    compared = compare(steps, replay_steps, requests_of(har), requests_of(replayed), flight.get("screen"))
    late = sorted(each["late"] for each in said if "late" in each)
    alike, apart = ends_alike(flight.get("openings") or [], replay_opened)
    return dict(flight=flight["id"], played=play_id, app=bundle, fresh=fresh, files=files, clock=None if real_clock else flight.get("clock"),
                sentAs="what the device was given" if hands else "what the app was given",
                hardwareKeyboard=dict(flight=flight.get("hardwareKeyboard"), before=left.get("hardwareKeyboard")),
                phone=dict(flight=flight.get("phone"), before=left.get("phone")),
                approvals=dict(flight=flight.get("approvals"), before=left.get("approvals")),
                permissions=dict(flight=flight.get("permissions"), before=left.get("permissions")),
                notifications=dict(flight=flight["notifications"]["answer"], before=notified["answer"]) if notified is not None else None,
                place=dict(flight=flight.get("place"), before=left.get("place"), given=placing),
                appearance=dict(flight=flight.get("appearance"), before=left.get("appearance")),
                look=dict(flight=flight.get("look"), before=left.get("look")),
                motion=dict(flight=motion.describe(flight["motion"], began_at(flight, "launched")), before=motion.describe(left["motion"], time.time()))
                if "motion" in flight else None,
                audio=dict(flight=flight["audio"], before=left["audio"]) if "audio" in flight else None,
                audioState=dict(flight=flight["audioState"], before=left["audioState"]) if flight.get("audioState") else None,
                nfc=dict(flight=nfc_words(flight["nfc"]), before=nfc_words(left["nfc"])) if "nfc" in flight else None,
                camera=dict(flight=flight["camera"], given=left.get("camera")) if flight.get("camera") else None,
                bluetooth=dict(flight=flight["bluetooth"], given=left.get("bluetooth")) if flight.get("bluetooth") else None,
                libraries=left.get("libraries"), given=dict(of=len(given_steps), done=gave),
                sent=next((each for each in said if "sent" in each), None), shifted=next((each["shifted"] for each in said if "shifted" in each), 0),
                services=next((each["services"] for each in said if "services" in each), None),
                # The touch screen the player sent from, and whether the device had it: one that DeviceHub left when it
                # quit has none until it boots again (flightplay.m, TouchScreen).
                touchScreen=next((dict(sender=each["touchScreen"], there=each.get("touchScreenThere")) for each in said if "touchScreen" in each), None),
                realTime=next((each["realTime"] for each in said if "realTime" in each), None), lateMedian=late[len(late) // 2] if late else 0,
                sentLog=str(folder(udid) / f"{play_id}.sent.ndjson"),
                lateMost=max(late or [0]), screen=dict(flight=flight.get("screen"), replay=screen, same=flight.get("screen") == screen),
                openings=dict(flight=flight.get("openings"), replay=replay_opened, timedAfresh=cuts, endsAlike=alike, endsApart=apart,
                              **({"notOpenedAgain": unopened} if unopened is not None else {})),
                questions=dict(flight=flight.get("questions"), replay=replay_asked, timedAfresh=[each["at"] for each in asked],
                               **({"notShown": unshown} if unshown else {})),
                compared=compared, ended=ended, archive=replayed, touchesAgain=replay_steps,
                macSlept=dict(flight=flight.get("macSlept"), replay=slept_since(slept)),
                left=dict(left, undo=f"attrapp flight {device} end {bundle}"))


def end(device, bundle):
    """`attrapp flight DEVICE end BUNDLE`: what `play` left for the app taken away, and the phone's state, the device's
    memory of a hardware keyboard, its answers to "Open in …?", the app's to notifications' question and its motion given
    back."""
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
        if "permissions" in mine:
            set_permissions(udid, bundle, mine["permissions"])
            done["permissions"] = mine["permissions"]
        if "notifications" in mine:
            set_notifications(udid, bundle, mine["notifications"])
            done["notifications"] = mine["notifications"]["answer"]
        if "place" in mine:                          # a route of the device's as far along as it would be by now
            placing = route_from(mine["place"], time.time() - mine["placed"]) if mine.get("placed") else mine["place"]
            set_place(udid, placing)
            done["place"] = placing
        if mine.get("appearance"):
            set_appearance(udid, mine["appearance"])
            done["appearance"] = mine["appearance"]
        if mine.get("look"):
            set_look(udid, mine["look"])
            done["look"] = mine["look"]
        if "motion" in mine:
            set_motion(udid, mine["motion"], None, 0)
            done["motion"] = motion.describe(mine["motion"], time.time())
        if mine.get("camera"):                       # the camera's host as it was, or none where `play` started it
            done["camera"] = camera_back(mine["camera"])
        if mine.get("bluetooth"):                    # the flight's Bluetooth host ended, and what the replay's app asked it
            done["bluetooth"] = bluetooth_played(mine["bluetooth"])
        if mine.get("learnt"):                       # what the keyboard had learnt, which `play` kept aside
            done["learnt"] = set_learnt(udid, folder(udid) / f"left-{bundle}" / "keyboard", None)
            shutil.rmtree(folder(udid) / f"left-{bundle}" / "keyboard", ignore_errors=True)
        if "audio" in mine:                          # with its own sound file, which `play` kept aside
            set_audio(udid, mine["audio"], folder(udid) / f"left-{bundle}" / "audio", None)
            shutil.rmtree(folder(udid) / f"left-{bundle}", ignore_errors=True)
            done["audio"] = mine["audio"]
        if mine.get("audioState"):                   # the device's headphones, interruption, volume and switch
            set_audio_state(udid, mine["audioState"])
            done["audioState"] = mine["audioState"]
        if "nfc" in mine:
            set_nfc(udid, mine["nfc"])
            done["nfc"] = nfc_words(mine["nfc"])
        if mine.get("libraries"):                    # those `play` put where the device's home screen had none
            for name in mine["libraries"]:
                (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / name).unlink(missing_ok=True)
            done["libraries"] = mine["libraries"]
        if mine.get("setAside"):                     # and those it set aside, put back
            put_back(udid, mine["setAside"], folder(udid) / f"aside-{bundle}")
            done["putBack"] = mine["setAside"]
        shutil.rmtree(folder(udid) / f"aside-{bundle}", ignore_errors=True)
        path.write_text(json.dumps(left) + "\n")
    flight = held(udid)
    if flight and flight.get("app") == bundle:
        hold(udid, None)
        if flight.get("bluetooth"):                  # with the proxy it put between the app and its Bluetooth host
            bluetooth_ended(flight["bluetooth"].get("proxy"))
        done["flight"] = f"{flight['id']} was being {doing(flight)}; it ended there, and nothing of it is kept"
    return done


def as_found(udid, bundle, result):
    """What a journey changed in the lab's booted device put back before it is shut down, whether the journey ended or
    stopped half way: what a replay left, unless the journey ran `end`, the app's own clock, which a flight moves, the
    app's answers, the device's memory of a hardware keyboard, and, as RESULT found them, its appearance, text size
    and contrast. Two runs that stopped half way left the next their text size, their dark and the app's clock a day
    ahead, so that CFNetwork recorded none of its flight (flight-run-45, -46, -60, -61). What could not be put back,
    by name."""
    undo = dict(end=lambda: "ended" in result or end(udid, bundle),
                clock=lambda: clock.held(udid, bundle)["perApp"] and clock.change(udid, ["reset"], app=bundle, place=False),
                approvals=lambda: set_approvals(udid, bundle, {}),
                permissions=lambda: set_permissions(udid, bundle, {}),
                notifications=lambda: set_notifications(udid, bundle, NO_ANSWER),
                keyboard=lambda: set_keyboard_mode(udid, {}),
                appearance=lambda: result.get("appearanceBefore") and set_appearance(udid, result["appearanceBefore"]),
                look=lambda: result.get("lookBefore") and set_look(udid, result["lookBefore"]))
    failed = {}
    for name, step in undo.items():
        try:
            step()
        except (subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
            failed[name] = f"{type(error).__name__}: {error}"
    return failed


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
    from one from the server, and what `besides` holds for N."""
    asked = []
    besides = {}

    def do_GET(self):
        number = self.path.rsplit("/", 1)[-1]
        body = json.dumps(dict(name=f"item {number} from the server at {time.strftime('%H:%M:%S')}", **Items.besides.get(number, {}))).encode()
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


def shown(udid, bundle, pid=None):
    """What the fixture wrote last: Documents/flight.json in its container; with PID, what that process of it wrote
    last."""
    container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
    try:
        return json.loads((pathlib.Path(container) / f"Documents/flight{f'-{pid}' if pid else ''}.json").read_text()) if container else None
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


def pinching(frame):
    """Two fingers on the pinch area's middle line, a third and two thirds across, spread to a tenth from either side in
    half a second and lifted, as flightplay sends them: each finger by its own number, in one hand."""
    x, y, width = frame[0], round(frame[1] + frame[3] / 2, 5), frame[2]
    steps, moves = [], 25
    for index in range(moves + 1):
        at = round(index * 0.02, 3)
        apart = (1 / 3 - 0.1) * index / moves        # how far each finger has gone from where it began, in the area's widths
        for finger, across in ((1, 1 / 3 - apart), (2, 2 / 3 + apart)):
            steps.append(dict(at=at, phase="began" if index == 0 else "moved", finger=finger, x=round(x + width * across, 5), y=y))
    return steps + [dict(each, at=round(moves * 0.02 + 0.08, 3), phase="ended") for each in steps[-2:]]


# Where the letters are on the screen's keyboard of an iPhone in portrait, iOS 27.2, as fractions of the keyboard's frame:
# rows ten keys wide, the second indented by half a key and the third by a key and a half, at these heights
# (flightwatch-probe-2 found the rows by tapping the keyboard's middle at seven heights: t, y, g, g, v, v, space).
ROWS = (("qwertyuiop", 0.0, 0.16), ("asdfghjkl", 0.05, 0.32), ("zxcvbnm", 0.15, 0.48))
WORD = "flight"
# What a device remembers once a hardware keyboard's key has come (flightwatch-probe-6).
HARDWARE = {"AutomaticMinimizationEnabled": True, "HardwareKeyboardLastSeen": True}
# The hardware keyboard's HID service in an iPhone 18 Pro on iOS 27.2 (flightwatch-probe-2), and what the run journey
# types on it after the word, as Simulator.app's keyboard types.
KEYBOARD_SERVICE, TYPED = "ACEFADE00000002", " key"


def key_at(letter, keyboard):
    """Where LETTER's key is, from 0 to 1 of the screen, given the keyboard's frame there: [x, y, width, height]."""
    for row, indent, height in ROWS:
        if letter in row:
            return keyboard[0] + keyboard[2] * (indent + (row.index(letter) + 0.5) / 10), keyboard[1] + keyboard[3] * height
    raise ValueError(f"no key for {letter!r} on the keyboard")


URL = "attrappflight://flight/hello"
# The app's answers before the run journey's flight, as a person gives them: contacts, location while the app is in use,
# Motion & Fitness and the microphone allowed, and calendars refused, which `simctl privacy` gives; and the camera
# allowed, speech recognition refused and the photo library limited to the photos a person chose, which it does not,
# given through TCC's own calls (`access`). And as the fixture is told them when it opens:
# CNAuthorizationStatus.authorized, EKAuthorizationStatus.denied, CLAuthorizationStatus.authorizedWhenInUse,
# CMAuthorizationStatus.authorized, PHAuthorizationStatus.limited, AVAuthorizationStatus.authorized and
# SFSpeechRecognizerAuthorizationStatus.denied. Which photos were chosen is the photo library's, not TCC's, and goes with
# neither. Bluetooth's would not do: CoreBluetooth in the Simulator says allowed always, whatever TCC holds
# (access-probe-1).
PERMISSIONS = {"contacts": "grant", "location": "grant", "calendar": "revoke", "motion": "grant", "microphone": "grant",
               "other": {"kTCCServiceCamera": 2, "kTCCServicePhotos": 3, "kTCCServiceSpeechRecognition": 0}}
# What the device's microphone hears when the run journey's flight begins, `attrapp audio`'s tone: its peak 20 dB
# below full scale, so its RMS 23 dB below.
TONE, TONE_PEAK = 440, -20
# What the tag near the device holds then, experiments/nfc/tags/poster.json: its URL and its line of text; and what the
# sticker put near during the flight holds.
POSTER = ["https://example.com/poster", "Spring concert, 20:00"]
STICKER = "A sticker put near during the flight"
# Where the device is when the run journey's flight begins, where it is moved during it, and where between flight and
# replay: Stockholm, Gothenburg and Malmö.
PLACES = dict(before="59.32938,18.06871", during="57.70887,11.97456", since="55.60498,13.00382")
# The route the device is on when the flight begins: 2 km north from the place before, at 10 m/s.
ROUTE = ["start", "--speed=10", PLACES["before"], "59.34738,18.06871"]
TOLD_PERMISSIONS = {"contacts": 3, "calendar": 2, "location": 4, "photos": 4, "motion": 3, "camera": 3, "speech": 1}
# UIUserInterfaceStyle's light and dark, as the fixture writes down each appearance it is told.
LIGHT, DARK = 1, 2
# The device's text size and contrast before the flight, as changed at its end, and between flight and replay; and the
# first two sizes by the names the fixture is told. The fixture's buttons take their size as it opens. The flight begins
# in the default size, where ALLOW is: the system's question grows with the text (flight-run-60).
LOOK = dict(before=dict(content_size="large", increase_contrast="enabled"),
            during=dict(content_size="extra-large", increase_contrast="disabled"),
            since=dict(content_size="small", increase_contrast="disabled"))
TOLD_SIZES = ["UICTContentSizeCategoryL", "UICTContentSizeCategoryXL"]
# UNAuthorizationStatus's provisional: what the fixture is told of notifications when it opens, once it has asked to
# send them quietly.
QUIETLY = 3
# The middle of Allow on the system's question whether the app may send notifications, which the fixture's Ask brings,
# over the fixture on an iPhone 18 Pro in portrait (flight-allow-2's question.png), and the notification sent after.
ALLOW = (0.684, 0.593)
NOTIFICATION = "A flight's notification"
# The middle of Open on LaunchServices' question, as the home-screen process shows it over the fixture on an iPhone 18
# Pro in portrait, from 0 to 1 of the screen (flightwatch-probe-8's alert.png).
OPEN = (0.684, 0.542)
# The lab's home screen with the apps on it (homescreen.m, TODO T56), which a tap on an app's icon needs: the switch of
# the home-screen job's.
PAGE = {"HOMESCREEN_PAGE": "attrapp"}


def icon_point(udid, bundle, screen):
    """Where the middle of the app's icon is on the lab's home screen with its page of apps, from 0 to 1 of SCREEN
    (its width and height in points), as homescreen.m lays the icons out (viewDidLayoutSubviews): in the order it last
    said, four to a row with gaps as wide as the margins, the first row 16 points below the safe area's top, which is
    62 points on an iPhone with the Dynamic Island, each row the picture's height and 32 points below the one before
    (home-icons-2's apps.png). None while it has not shown the app."""
    said = home_said(udid) or []
    apps = next((each["detail"] for each in reversed(said) if each.get("step") == "home screen apps" and isinstance(each.get("detail"), list)), [])
    view = next((each["detail"] for each in reversed(said) if each.get("step") == "home screen icon view" and isinstance(each.get("detail"), dict)), {})
    if bundle not in apps:
        return None
    size = float((re.findall(r"[\d.]+", view.get("picture") or "") or ["0", "0", "64"])[2])
    index, gap = apps.index(bundle), (screen[0] - 4 * size) / 5
    x, y = gap + index % 4 * (size + gap) + size / 2, 62 + 16 + index // 4 * (size + 32) + size / 2
    return round(x / screen[0], 4), round(y / screen[1], 4)


def asked_to(out, source, header="", button=0):
    """How often the home-screen process showed a question of SOURCE's whose header has HEADER in it in a journey, and
    how often the button in BUTTON's place answered it (0 the default, 1 the alternate, 2 the other)."""
    shown, answered = set(), 0
    for line in (out / "home.ndjson").read_text().splitlines():
        try:
            each = json.loads(line)
        except ValueError:
            continue
        said = each.get("detail") or {}
        if each.get("step") == "alert shown" and said.get("source") == source and header in said.get("header", ""):
            shown.add(said.get("token"))
        elif each.get("step") == "alert answered" and said.get("token") in shown and said.get("button") == button:
            answered += 1
    return len(shown), answered


def asked_to_open(out):
    """How often the home-screen process showed LaunchServices' "Open in …?" in a journey, and how often Open answered it."""
    return asked_to(out, "lsd")


def asked_to_notify(out):
    """How often it showed the question whether the app may send notifications, and how often Allow, the other button,
    answered it."""
    return asked_to(out, "SpringBoard", "Notifications", button=2)


def answered_at(questions):
    """When the first question a finger answered was answered, in seconds after the app became active; None for none."""
    first = next(iter(tapped(questions)), None)
    return first.get("answered") if first else None


def answer_gap(questions):
    """How long after the first question a finger answered came on the screen it was answered, in seconds; None for none."""
    first = next(iter(tapped(questions)), None)
    return round(first["answered"] - first["at"], 3) if first and "answered" in first else None


def told_url(said):
    """The first URL the fixture was asked to open, and when, in seconds after it became active; (None, None) if none."""
    active, first = said.get("active", -1), next(iter(said.get("urls", [])), None)
    return (first["url"], round(first["at"] - active, 3)) if first and active >= 0 else (None, None)


def told_sizes(said):
    """Each text size the fixture was told, in turn, as (seconds after it became active, UIContentSizeCategory's name)."""
    active = said.get("active", -1)
    return [(round(at - active, 3), size) for at, size in said.get("sizes", [])] if active >= 0 else []


def told_contrasts(said):
    """Each contrast the fixture was told, in turn, as (seconds after it became active, 0 normal or 1 high)."""
    active = said.get("active", -1)
    return [(round(at - active, 3), int(contrast)) for at, contrast in said.get("contrasts", [])] if active >= 0 else []


def told_appearances(said):
    """Each appearance the fixture was told, in turn, as (seconds after it became active, 1 for light or 2 for dark)."""
    active = said.get("active", -1)
    return [(round(at - active, 3), int(style)) for at, style in said.get("appearances", [])] if active >= 0 else []


def told_notification(said):
    """The title of the first notification the fixture was told of in front, and when, in seconds after it became
    active; (None, None) if none."""
    active, first = said.get("active", -1), next(iter(said.get("notifications", [])), None)
    return (first.get("title"), round(first["at"] - active, 3)) if first and active >= 0 else (None, None)


def told_shake(said):
    """When the fixture was first shaken, in seconds after it became active; None if never."""
    active, first = said.get("active", -1), next(iter(said.get("shakes", [])), None)
    return round(first - active, 3) if first is not None and active >= 0 else None


def told_time(said):
    """When the fixture was first told that the time changed, in seconds after it became active, and how far its wall
    clock was then from where it would be unmoved, by the clock it opened with; (None, None) if never told."""
    active, first = said.get("active", -1), next(iter(said.get("clocks", [])), None)
    if first is None or active < 0 or not said.get("opened"):
        return None, None
    opened = datetime.datetime.fromisoformat(said["opened"].removeprefix("opened ")).timestamp()
    return round(first[0] - active, 3), round(first[1] - opened - (first[0] - active), 1)


def told_places(said):
    """Each new place the fixture was told, as [seconds after it became active, latitude, longitude]."""
    active = said.get("active", -1)
    return [[round(each[0] - active, 3), *each[1:]] for each in said.get("places") or []] if active >= 0 else []


def as_place(words):
    """"LAT,LON" as the fixture writes a place."""
    return [round(float(each), 5) for each in words.split(",")]


def along(said):
    """How far along ROUTE the fixture was when it was first told a place, in metres; None if it was told none."""
    places = told_places(said)
    return round(metres_between(as_place(ROUTE[2]), places[0][1:]), 1) if places else None


def on_route(said):
    """Whether the fixture was told places onward along ROUTE, more than one, before the last place it was told."""
    places = [each[1:] for each in told_places(said)][:-1]
    start, finish = as_place(ROUTE[2]), as_place(ROUTE[3])
    return len(places) > 1 and places == sorted(places) and all(each[1] == start[1] and start[0] <= each[0] <= finish[0] for each in places)


def told_low_power(said):
    """When the fixture was first told that Low Power Mode is on, in seconds after it became active; None if never."""
    active = said.get("active", -1)
    at = next((each[0] for each in said.get("powers", []) if each[1] == 1), None)
    return round(at - active, 3) if at is not None and active >= 0 else None


def told_pinch(said):
    """When the fixture's pinch began, in seconds after it became active, the scale it ended at and how many changes it
    was told between; (None, None, 0) if no pinch ended. The states are UIGestureRecognizer's: 1 began, 2 changed, 3
    ended."""
    active, pinches = said.get("active", -1), said.get("pinches", [])
    began = next((each[0] for each in pinches if each[2] == 1), None)
    ended = next((each[1] for each in pinches if each[2] == 3), None)
    if began is None or ended is None or active < 0:
        return None, None, 0
    return round(began - active, 3), ended, sum(1 for each in pinches if each[2] == 2)


def told_activities(said):
    """Each activity the fixture was told, in turn, as (seconds after it became active, its name)."""
    active = said.get("active", -1)
    return [(round(at - active, 3), name) for at, name in said.get("activities", [])] if active >= 0 else []


def told_tapped(said, key):
    """What the fixture's Listen heard ("hearings": the level and the pitch) or its Read read ("reads": the records),
    each as (seconds after the app became active, what)."""
    active = said.get("active", -1)
    return [(round(each[0] - active, 3), each[1:] if key == "hearings" else each[1]) for each in said.get(key, [])] if active >= 0 else []


def told_walk(said):
    """What the fixture was told of the motion once it was active, as its notes say: the activity, how long it had gone
    on by the app's clock, and the pedometer's steps of the half minute before; None for what it was not told."""
    walk = said.get("walk") or {}
    return walk.get("activity"), walk.get("for"), walk.get("steps")


def slider_alike(recorded, replayed, compared):
    """Whether the slider ended where it ended, to 0.001; None when the app was told fewer moves in the flight than in
    the replay. iOS 27's slider carries on with the finger's last speed, which UIKit takes from the last moves, and
    UIKit hands an app one touch a frame: moves that reach a busy app close together reach it as one. The replay sends
    every move the device was given on time, so a flight whose app lost some cannot be played to the same end
    (flight-uitest-7 and -8: 0.7274 in the flight, 0.7192 in the replay, where it ends when nothing is lost)."""
    if compared["touches"]["stepsAgain"] > compared["touches"]["steps"]:
        return None
    if recorded.get("level") is None or replayed.get("level") is None:
        return False
    return abs(recorded["level"] - replayed["level"]) <= 0.001


def typing(keyboard, word):
    """The finger that types WORD on the screen's keyboard, a key a quarter of a second."""
    steps = []
    for index, letter in enumerate(word):
        x, y = (round(each, 5) for each in key_at(letter, keyboard))
        at = 0.5 + index * 0.25
        steps += [dict(at=at, phase="began", finger=1, x=x, y=y), dict(at=round(at + 0.06, 3), phase="ended", finger=1, x=x, y=y)]
    return steps


def keys_of(text, sender=KEYBOARD_SERVICE):
    """TEXT typed on a hardware keyboard, a key a fifth of a second, as flightplay sends a key: each letter, a to z, or
    the space bar pressed and let go, by its usage of the keyboard's page (4 for a, 44 for the space bar), from
    SENDER."""
    steps = []
    for index, letter in enumerate(text):
        usage = 44 if letter == " " else 4 + "abcdefghijklmnopqrstuvwxyz".index(letter)
        at = round(0.5 + index * 0.2, 3)
        steps += [dict(at=at, key=usage, page=7, down=True, sender=sender), dict(at=round(at + 0.05, 3), key=usage, page=7, down=False, sender=sender)]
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
    began, slept = time.time(), asleep()
    sources = pathlib.Path(tempfile.mkdtemp(prefix="flight-sources-"))   # files that commands read during the flight
    try:
        # The system's questions shown as SpringBoard shows them, each waiting for a tap (homescreen.m), and the servers
        # of notifications on, with their question waiting for one too.
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask", notifications="ask")
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        # The word is typed on the screen's keyboard, which a hardware key sent to the lab's device before keeps down,
        # and the URL is to bring LaunchServices' question, which an earlier answer would keep away.
        result["hardwareKeyboardBefore"] = set_keyboard_mode(udid, {})
        result["approvalsBefore"] = set_approvals(udid, bundle, {})
        # The app's answers to the system's questions of permission, given before the flight as a person gives them.
        result["permissionsBefore"] = set_permissions(udid, bundle, PERMISSIONS)
        # And the device on a route, as anybody sets it going: `xcrun simctl location start` through the stand-in.
        result["placeBefore"] = set_place(udid, ROUTE)
        result["appearanceBefore"] = set_appearance(udid, "light")
        result["lookBefore"] = set_look(udid, LOOK["before"])
        # And walking from now on, as anybody sets it: `attrapp motion`. The flight's app is opened into the walk, and the
        # device stands still between flight and replay.
        result["motionBefore"] = motion.held(motion.folder(udid))
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "motion", udid, "walk"], capture_output=True, text=True, timeout=300)
        result["walkCommand"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        # And a tone for the microphone, with `attrapp audio`, which puts the audio's library into the apps opened from
        # then on: the fixture listens only with it in, and the device is silent between flight and replay.
        import audio_device as audio
        result["hearBefore"] = audio.held(audio.folder(udid))
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "audio", udid, "hear", "tone", str(TONE), str(TONE_PEAK)],
                              capture_output=True, text=True, timeout=300)
        result["toneCommand"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        # And the poster near, with `attrapp nfc`, which puts NFC's library into the apps opened from then on, for the
        # fixture to read once active. Between flight and replay no tag is near, and neither library is in the apps.
        import nfc_device as nfc
        result["nfcBefore"] = nfc_held(udid)
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "nfc", udid, "present", "poster"], capture_output=True, text=True, timeout=300)
        result["posterCommand"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        # The new installation opened once before the flight, which leaves files of its own for the flight to keep: how
        # often it was opened, in its defaults, and when first, in a file. It asks then to send notifications quietly,
        # which the system allows with no question: an answer given before the flight, which a new installation lacks.
        launch(udid, bundle, ["-base", base, "-quietly", "YES"])
        assert until(lambda: {key: (shown(udid, bundle) or {}).get(key) for key in ("openings", "notifying")} == dict(openings=1, notifying=QUIETLY), 60), \
            "the app opened before the flight wrote nothing, or was not allowed to send notifications quietly"
        result["before"] = {key: shown(udid, bundle).get(key) for key in ("openings", "first", "notifying")}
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
        # Two fingers that pinch, on a view of the fixture's that has nothing but a pinch: one hand that holds both.
        fingers("pinch", pinching(shown(udid, bundle)["frames"]["pinch"]))
        until(lambda: told_pinch(shown(udid, bundle) or {})[1] is not None, 20)
        time.sleep(1)
        # The note tapped, and once the keyboard is up a word typed on it, a key at a time.
        x, y = centre(shown(udid, bundle)["frames"]["note"])
        fingers("note", [dict(at=0, phase="began", finger=1, x=x, y=y), dict(at=0.08, phase="ended", finger=1, x=x, y=y)])
        assert until(lambda: (shown(udid, bundle) or {}).get("frames", {}).get("keyboard"), 30), "the keyboard did not come up"
        # A second more for its keys: in flight-run-47 the first two came a second after UIKit said it was shown and
        # landed on a view of its own, not on a key.
        time.sleep(1)
        fingers("typing", typing(shown(udid, bundle)["frames"]["keyboard"], WORD))
        until(lambda: (shown(udid, bundle) or {}).get("note") == WORD, 10)
        # Then more on a hardware keyboard, as Simulator.app's keyboard types: its first key leaves the device's mark,
        # and the screen's keyboard goes down; `play` gives the replay's device the flight's memory of none.
        fingers("keys", keys_of(TYPED))
        until(lambda: (shown(udid, bundle) or {}).get("note") == WORD + TYPED, 10)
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
        # A shake, and the app's clock moved a day, with attrapp's own commands: each reaches the app because `record`
        # opened it with both stand-ins' libraries.
        for name, words, seen in (("shake", ["motion", udid, "shake"], "shakes"), ("clock", ["clock", udid, "--app", bundle, "shift", "+1d"], "clocks")):
            done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), *words], capture_output=True, text=True, timeout=300)
            result[f"{name}Command"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
            until(lambda: (shown(udid, bundle) or {}).get(seen), 30)
            time.sleep(1)
        # The device moved, with simctl through the stand-in like the URL.
        result["placeCommand"] = set_place(udid, ["set", PLACES["during"]])
        until(lambda: as_place(PLACES["during"]) in [each[1:] for each in (shown(udid, bundle) or {}).get("places", [])], 30)
        time.sleep(1)
        # And turned dark, as anybody turns it so: `xcrun simctl ui DEVICE appearance dark` through the stand-in. It stays
        # dark after the flight, and `play` gives the replay's device the light it began in.
        done = subprocess.run(["xcrun", "simctl", "ui", udid, "appearance", "dark"], capture_output=True, text=True, timeout=120)
        result["appearanceCommand"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        until(lambda: [style for _, style in told_appearances(shown(udid, bundle) or {})][-1:] == [DARK], 30)
        time.sleep(1)
        # The other stand-ins changed with attrapp's own commands: the walk turned to a run, a sound file of the tone an
        # octave up, which Listen hears when tapped, and no tag near, so that the session Read begins waits until a
        # sticker, a tag's file, is put near. The flight keeps a copy of each file, and the files are gone before the
        # replay. Before the notification, whose banner would lie over the two buttons.
        octave = audio.tone_file(sources / "octave.wav", 2 * TONE, seconds=10.0, channels=1, peak=10 ** (TONE_PEAK / 20))
        sticker = sources / "sticker.json"
        sticker.write_text(json.dumps(dict(name="sticker", type="mifare-ultralight", identifier="04C1D2E3F4A5B6", capacity=137,
                                           records=[dict(text=STICKER, language="en")]), indent=1) + "\n")
        for name, words in (("run", ["motion", udid, "run"]), ("octave", ["audio", udid, "hear", "file", str(octave)]),
                            ("remove", ["nfc", udid, "remove"])):
            done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), *words], capture_output=True, text=True, timeout=300)
            result[f"{name}Command"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        until(lambda: [kind for _, kind in told_activities(shown(udid, bundle) or {})][-1:] == ["running"], 30)
        time.sleep(1)
        for name in ("listen", "read"):
            x, y = centre(shown(udid, bundle)["frames"][name])
            fingers(name, [dict(at=0, phase="began", finger=1, x=x, y=y), dict(at=0.08, phase="ended", finger=1, x=x, y=y)])
            until(lambda: name != "listen" or (shown(udid, bundle) or {}).get("hearings"), 30)
            time.sleep(1)
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "nfc", udid, "present", str(sticker)], capture_output=True, text=True,
                              timeout=300)
        result["stickerCommand"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        until(lambda: (shown(udid, bundle) or {}).get("reads"), 30)
        time.sleep(1)
        # The app asks for notifications when Ask is tapped, and the finger allows them on the system's question; then a
        # notification for it, as anybody sends one: `xcrun simctl push` through the stand-in, with a payload file that
        # the flight keeps. The replay's new installation is asked again, as an app's answer goes with it.
        x, y = centre(shown(udid, bundle)["frames"]["ask"])
        fingers("ask", [dict(at=0, phase="began", finger=1, x=x, y=y), dict(at=0.08, phase="ended", finger=1, x=x, y=y)])
        assert until(lambda: asked_to_notify(out)[0] >= 1, 30), "the system did not ask whether the app may send notifications"
        time.sleep(1)
        fingers("allow", [dict(at=0, phase="began", finger=1, x=ALLOW[0], y=ALLOW[1]), dict(at=0.08, phase="ended", finger=1, x=ALLOW[0], y=ALLOW[1])])
        assert until(lambda: (shown(udid, bundle) or {}).get("allowed") is True, 30), "the app was not allowed to send notifications"
        time.sleep(1)
        payload = out / "notification.json"
        payload.write_text(json.dumps({"aps": {"alert": {"title": NOTIFICATION, "body": "sent during the flight"}}}) + "\n")
        done = subprocess.run(["xcrun", "simctl", "push", udid, bundle, str(payload)], capture_output=True, text=True, timeout=120)
        result["pushCommand"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        until(lambda: (shown(udid, bundle) or {}).get("notifications"), 30)
        time.sleep(1)
        # Last, its text size and contrast changed the same way, which the app is told while its buttons keep the size
        # they began with. After the last touch, since the system's question grows with the text and Allow is tapped
        # where it is at the size the flight began in (ALLOW).
        for name, value in LOOK["during"].items():
            done = subprocess.run(["xcrun", "simctl", "ui", udid, name, value], capture_output=True, text=True, timeout=120)
            result[f"{name}Command"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        until(lambda: len(told_sizes(shown(udid, bundle) or {})) > 1 and len(told_contrasts(shown(udid, bundle) or {})) > 1, 30)
        time.sleep(1)
        result["recorded"] = shown(udid, bundle)
        say("recorded: the app shows", json.dumps({key: result["recorded"].get(key) for key in ("asked", "items", "kept", "level", "note", "lowPower", "opened")}),
            f"low power {told_low_power(result['recorded'])} s, the URL {told_url(result['recorded'])[1]} s, the shake "
            f"{told_shake(result['recorded'])} s and the time {told_time(result['recorded'])} s after it became active")
        result["stopped"] = stop(udid, out / "flight")
        result["serverAsked"] = list(Items.asked)
        server.shutdown()
        server.server_close()
        say(f"the flight has {result['stopped']['touches']} touches of the app's, {result['stopped']['hands']} hands of the device's and "
            f"{result['stopped']['requests']} requests; the server is gone")
        # The files the commands read are gone, and the flight's copies are what the replay is given.
        shutil.rmtree(sources)
        result["keptFiles"] = [word[len(KEPT):] for each in json.loads((out / "flight" / "given.json").read_text())
                               for word in each.get("what", []) if word.startswith(KEPT)]
        # As if a hardware keyboard had been used since: `play` gives the device the flight's memory of none, and `end`
        # gives this back. And as if the app's answers had been taken away, as another device has none of them: TCC's
        # others go with simctl's (access-probe-1), and `play` gives them back through TCC's own calls.
        set_keyboard_mode(udid, HARDWARE)
        xctest.simctl("privacy", udid, "reset", "all", bundle, limit=300)
        set_place(udid, ["set", PLACES["since"]])    # and moved since
        set_look(udid, LOOK["since"])                # and with small text, in which the buttons would be smaller
        motion.change(udid, ["still"])               # and standing still, in silence, with no tag near
        audio.change(udid, ["hear", "silence"])
        nfc.command(udid, "remove")
        for name in {nfc.LIBRARY, audio.LIBRARY} - linked_before:
            (insert / name).unlink(missing_ok=True)  # and neither library in the apps opened from now on
        # And the state's library there, which the flight's app was not opened with: `play` sets it aside for the replay.
        result["gained"] = state_device.LIBRARY not in result["stopped"].get("libraries", {}) and xctest.insert(
            udid, sorted((ROOT / "build").glob(f"*/{state_device.LIBRARY}"), key=lambda path: path.stat().st_mtime)[-1])
        result["played"] = play(udid, out / "flight", fresh=True)
        shutil.copyfile(result["played"]["sentLog"], out / "sent.ndjson")
        result["replayed"] = shown(udid, bundle)
        say("replayed: the app shows", json.dumps({key: (result["replayed"] or {}).get(key) for key in ("asked", "items", "kept", "level", "note", "lowPower", "opened")}),
            f"low power {told_low_power(result['replayed'] or {})} s, the URL {told_url(result['replayed'] or {})[1]} s, the shake "
            f"{told_shake(result['replayed'] or {})} s and the time {told_time(result['replayed'] or {})} s after it became active")
        recorded, replayed = result["recorded"], result["replayed"] or {}
        opened = [datetime.datetime.fromisoformat(each["opened"].removeprefix("opened ")) for each in (recorded, replayed) if each.get("opened")]
        say("the app's files: before the flight", json.dumps(result["before"]), "kept", json.dumps(result["stopped"].get("files")),
            "put", json.dumps(result["played"].get("files")), "; opened", json.dumps({name: {key: said.get(key) for key in ("openings", "first")}
                                                                                for name, said in (("flight", recorded), ("replay", replayed))}))
        say("the pinch: began, ended at and changed", json.dumps({name: told_pinch(said) for name, said in (("flight", recorded), ("replay", replayed))}))
        say("the motion: the activity, how long it had gone on and the steps of the half minute before",
            json.dumps({name: told_walk(said) for name, said in (("flight", recorded), ("replay", replayed))}),
            "; heard: dB and Hz", json.dumps({name: said.get("heard") for name, said in (("flight", recorded), ("replay", replayed))}))
        say("NFC: whether the app could read, and what the tag near held", json.dumps({name: said.get("read") for name, said in (("flight", recorded), ("replay", replayed))}),
            "; libraries put back for the replay", json.dumps(result["played"].get("libraries")),
            "; set aside", json.dumps(result["played"]["left"].get("setAside")),
            "; the app's", json.dumps({name: said.get("libraries") for name, said in (("flight", recorded), ("replay", replayed))}))
        # What the other stand-ins' commands during the flight brought: when the app was told of the run, and what Listen
        # heard and Read read, each with when.
        later = {name: dict(ran=next((at for at, kind in told_activities(said) if kind == "running"), None), heard=next(iter(told_tapped(said, "hearings")), None),
                            read=next(iter(told_tapped(said, "reads")), None)) for name, said in (("flight", recorded), ("replay", replayed))}
        say("changed during the flight: the run told, Listen's level and pitch, Read's records, each s after the app became active", json.dumps(later))
        say("notifications: the answer kept", json.dumps((result["stopped"].get("notifications") or {}).get("answer")), "; told when opened",
            json.dumps({name: said.get("notifying") for name, said in (("flight", recorded), ("replay", replayed))}),
            "; allowed", json.dumps({name: said.get("allowed") for name, said in (("flight", recorded), ("replay", replayed))}),
            "; told", json.dumps({name: told_notification(said) for name, said in (("flight", recorded), ("replay", replayed))}))
        say("the device's appearance: kept", json.dumps(result["stopped"].get("appearance")), "; told", json.dumps({name: told_appearances(said)
                                                                                  for name, said in (("flight", recorded), ("replay", replayed))}))
        say("its text size and contrast: kept", json.dumps(result["stopped"].get("look")), "; told", json.dumps({name: [told_sizes(said), told_contrasts(said)]
                                                                                for name, said in (("flight", recorded), ("replay", replayed))}))
        # How far along its route the device was when the flight's app was opened, in metres: where the replay's began.
        given = result["played"]["place"].get("given") or []
        behind = round(metres_between(as_place(ROUTE[2]), as_place(given[2])), 1) if given[:1] == ["start"] else 0
        say("the device's place: kept", json.dumps(result["stopped"].get("place")), "; given", json.dumps(given), f"{behind} m along",
            "; told: how many, m along the route at first, the last", json.dumps({name: [len(told_places(said)), along(said), told_places(said)[-1:]]
                                                                                for name, said in (("flight", recorded), ("replay", replayed))}))
        say("the app's answers: kept", json.dumps(result["stopped"].get("permissions")), "; told", json.dumps({name: said.get("permissions")
                                                                              for name, said in (("flight", recorded), ("replay", replayed))}))
        say("the system's question: on the screen and answered", json.dumps({name: [(each["at"], each.get("answered"), each.get("by")) for each in asked]
                                                                             for name, asked in (("flight", result["stopped"].get("questions") or []),
                                                                                                 ("replay", result["played"]["questions"]["replay"]))}),
            "s after the app became active")
        # Where a moment of the flight's was due in the replay, which times what came after a question from when it came:
        # lsd took 2.7 s longer to ask in flight-run-64.
        due = lambda at: in_replay(result["played"], at)
        result["checks"] = {
            "the flight holds every touch and request": result["stopped"]["touches"] >= 10 and result["stopped"]["requests"] == 3
                                                        and not result["stopped"]["requestsNotKept"] and result["stopped"]["watched"],
            "the device was given each touch the app was told, and Open and Allow on the system's questions":
                result["stopped"]["begun"]["device"] == result["stopped"]["begun"]["app"] + 2,
            "the system asked to open the URL in the replay too, and the replayed finger answered": asked_to_open(out) == (2, 2),
            # The keyboard's keys are views of the app's (UIKeyboardLayoutStar), so the app is told their touches too.
            "the note was typed on the screen's keyboard, then on a hardware keyboard": recorded.get("note") == WORD + TYPED
                and sum(each.startswith("UIKeyboard") for each in result["stopped"]["beganOn"]) == len(WORD)
                and result["stopped"]["keys"] == 2 * len(TYPED),
            "the replay was a new installation, with the server gone": result["played"]["fresh"] and len(Items.asked) == len(result["serverAsked"]),
            "each touch began on the same control as in the flight": result["played"]["compared"]["touches"]["sameOrder"],
            "each request was answered from the flight": result["played"]["compared"]["requests"]["sameOrder"]
                                                         and not result["played"]["compared"]["requests"]["notAnsweredFromIt"],
            "the app shows what it showed": all(recorded.get(key) == replayed.get(key) for key in ("asked", "items", "item", "kept", "note", "lowPower")),
            # Two openings, the one before the flight and the flight's: a new installation given nothing would say one.
            "the replay's new installation had the app's files as they were when the flight began":
                recorded.get("openings") == replayed.get("openings") == 2 and recorded.get("first") == replayed.get("first") == result["before"]["first"],
            # Taken away between flight and replay: an app installed again in the device would keep TCC's, not locationd's.
            "the replay's app had the app's answers to the system's questions as they were when the flight began":
                result["stopped"].get("permissions") == PERMISSIONS and recorded.get("permissions") == replayed.get("permissions") == TOLD_PERMISSIONS,
            # Low Power Mode, the URL, the shake, the clock, the place, the appearance, the text size and the contrast, the
            # run, the octave, the tag taken away and the sticker, and the notification (four of them from flight-run-54
            # on, two from flight-run-60).
            "the flight holds what attrapp and simctl told the app, and gave it again": result["stopped"]["given"] == 13
                and not result["stopped"]["notGiven"] and len(result["played"]["given"]["done"]) == 13
                and not any("error" in each for each in result["played"]["given"]["done"]),
            # Each is given again at the moment it began in the flight, timed from the question before it as in the
            # flight (due); how long it takes to tell the app is its own, a second or two on a busy Mac.
            # Moved since: `play` gives the device the route it was on when the flight began, as far along as when the
            # flight's app was opened, which is as long after the route began as the journey took to open it. Begun again
            # from its start, the replay's app would be told places that much behind. How long an app takes to open
            # after the route is given is its own, a few seconds on a busy Mac.
            "the app was told it was on the route, as far along as in the flight, and where it was moved, when it was moved":
                all(on_route(said) for said in (recorded, replayed)) and behind >= 80
                and abs(along(recorded) - along(replayed)) <= behind / 2
                and told_places(recorded)[-1][1:] == told_places(replayed)[-1][1:] == as_place(PLACES["during"])
                and abs(due(told_places(recorded)[-1][0]) - told_places(replayed)[-1][0]) <= 2.0,
            # Dark since the flight: `play` gives the device the light it had when the flight began.
            "the app began light, as the device was when the flight began, and was told it turned dark when it turned":
                result["stopped"].get("appearance") == "light"
                and [style for _, style in told_appearances(recorded)] == [style for _, style in told_appearances(replayed)] == [LIGHT, DARK]
                and abs(due(told_appearances(recorded)[1][0]) - told_appearances(replayed)[1][0]) <= 2.0,
            # Small text since the flight: `play` gives the device the text size and contrast it had when the flight began,
            # which the buttons the touches land on are sized by.
            "the app began with the flight's text size and contrast, and was told of their change when it came":
                result["stopped"].get("look") == LOOK["before"]
                and [size for _, size in told_sizes(recorded)] == [size for _, size in told_sizes(replayed)] == TOLD_SIZES
                and [contrast for _, contrast in told_contrasts(recorded)] == [contrast for _, contrast in told_contrasts(replayed)] == [1, 0]
                and abs(due(told_sizes(recorded)[1][0]) - told_sizes(replayed)[1][0]) <= 2.0
                and abs(due(told_contrasts(recorded)[1][0]) - told_contrasts(replayed)[1][0]) <= 2.0,
            # Asked again in the replay's new installation, where the replayed finger allowed it once it was asked.
            "the app was allowed to send notifications, in the replay too, and told of the notification when the flight's was":
                recorded.get("allowed") is True and replayed.get("allowed") is True and asked_to_notify(out) == (2, 2)
                and told_notification(recorded)[0] == told_notification(replayed)[0] == NOTIFICATION
                and abs(due(told_notification(recorded)[1]) - told_notification(replayed)[1]) <= 2.0,
            # Asked to send them quietly before the flight: the server held no answer for the replay's new installation
            # but the flight's, which `play` gave it.
            "the app was told it could send notifications quietly when it opened, in the replay's new installation too":
                result["before"]["notifying"] == recorded.get("notifying") == replayed.get("notifying") == QUIETLY
                and (result["stopped"].get("notifications") or {}).get("answer") == "provisional",
            "Low Power Mode came when it came": None not in (told_low_power(recorded), told_low_power(replayed))
                                                and abs(due(told_low_power(recorded)) - told_low_power(replayed)) <= 2.0,
            # The finger's Open is timed from when the question came on the screen, which lsd took 3.6 s longer to ask in
            # the replay of flight-run-40, and the URL comes when it is answered.
            "the replayed finger answered the system's question as long after it came as in the flight":
                [each["at"] for each in tapped(result["stopped"].get("questions"))] == result["played"]["questions"]["timedAfresh"] != []
                and None not in (answer_gap(result["stopped"]["questions"]), answer_gap(result["played"]["questions"]["replay"]))
                and abs(answer_gap(result["stopped"]["questions"]) - answer_gap(result["played"]["questions"]["replay"])) <= 0.3,
            "the URL came as long after the answer as in the flight": told_url(recorded)[0] == told_url(replayed)[0] == URL
                and None not in (answered_at(result["stopped"]["questions"]), answered_at(result["played"]["questions"]["replay"]))
                and abs((told_url(recorded)[1] - answered_at(result["stopped"]["questions"]))
                        - (told_url(replayed)[1] - answered_at(result["played"]["questions"]["replay"]))) <= 2.0,
            "the shake came when it came": None not in (told_shake(recorded), told_shake(replayed))
                                           and abs(due(told_shake(recorded)) - told_shake(replayed)) <= 2.0,
            # A day on, give or take the seconds that the opening's label and the wall clock are rounded to.
            "the app's clock moved a day when it moved": None not in (told_time(recorded)[0], told_time(replayed)[0])
                and abs(due(told_time(recorded)[0]) - told_time(replayed)[0]) <= 2.0
                and all(abs(told_time(each)[1] - 86400) <= 5 for each in (recorded, replayed)),
            # iOS 27's slider carries on with the finger's last speed, which UIKit takes from the events' stamps. Stamped
            # when sent, on a busy Mac, it ended 0.005 to 0.046 apart (flight-run-2 to -10); stamped with their moments
            # in the flight, at 0.7106 in flight and replay alike (flight-run-11 to -13).
            "the slider ended where it ended, where the flight's app was told every move":
                slider_alike(recorded, replayed, result["played"]["compared"]) is not False,
            # UIKit takes a pinch's scale from where both fingers are, from the distance between them when it began.
            "two fingers pinched, and the app was told the same scale when it was told it":
                None not in (told_pinch(recorded)[0], told_pinch(replayed)[0]) and told_pinch(recorded)[1] > 1.5
                and abs(told_pinch(recorded)[1] - told_pinch(replayed)[1]) <= 0.01
                and abs(due(told_pinch(recorded)[0]) - told_pinch(replayed)[0]) <= 0.5,
            "the app's clock began where it began": len(opened) == 2 and abs((opened[0] - opened[1]).total_seconds()) <= 15,
            # Standing still since: `play` gives the device the walk the flight's app was opened into, as far gone on,
            # and the replay's app, whose clock is the flight's, is told it on that clock.
            "the app was opened into the walk, as long gone on and with as many steps behind it":
                None not in told_walk(recorded) + told_walk(replayed) and told_walk(recorded)[0] == told_walk(replayed)[0] == "walking"
                and told_walk(recorded)[2] > 0 and abs(told_walk(recorded)[1] - told_walk(replayed)[1]) <= 1.5
                and abs(told_walk(recorded)[2] - told_walk(replayed)[2]) <= 3,
            # Silent since: `play` gives the device the tone it heard when the flight began.
            "the app heard the tone the flight began with, in the replay too": all(
                len(said.get("heard") or []) == 2 and abs(said["heard"][0] - (TONE_PEAK - 3)) <= 1 and abs(said["heard"][1] - TONE) <= 5
                for said in (recorded, replayed)),
            # No tag near since, and neither NFC's library nor audio's in the apps: `play` gives back all three.
            "the app read the poster the flight began with, in the replay too": all(
                (said.get("read") or {}).get("available") is True and (said.get("read") or {}).get("records") == POSTER
                for said in (recorded, replayed)),
            # Given again at their moments, as `attrapp motion`, `audio` and `nfc` gave them in the flight.
            "the walk turned to a run when it did": None not in (later["flight"]["ran"], later["replay"]["ran"])
                                                    and abs(due(later["flight"]["ran"]) - later["replay"]["ran"]) <= 1.0,
            "Listen heard the tone an octave up, as in the flight": all(
                each["heard"] and abs(each["heard"][1][0] - (TONE_PEAK - 3)) <= 1 and abs(each["heard"][1][1] - 2 * TONE) <= 5 for each in later.values()),
            "Read read the sticker put near while it waited, when it was put near": all(each["read"] and each["read"][1] == [STICKER] for each in later.values())
                and abs(due(later["flight"]["read"][0]) - later["replay"]["read"][0]) <= 1.0,
            # The sound file and the tag's, gone before the replay, and simctl push's payload.
            "the flight kept a copy of each file a command read, and the replay was given the copies":
                sorted(re.sub(r"^(simctl-)?\d+-", "", name) for name in result["keptFiles"]) == ["notification.json", "octave.wav", "sticker.json"]
                and all((out / "flight" / "given" / name).is_file() for name in result["keptFiles"]) and not sources.exists(),
        }
        result["ended"] = end(udid, bundle)
        result["hardwareKeyboardAfterEnd"] = keyboard_mode(udid)
        result["notificationsAfterEnd"] = (notifications(udid, bundle) or {}).get("answer")
        result["lookAfterEnd"] = look_of(udid)
        result["gainedAfterEnd"] = (insert / state_device.LIBRARY).is_symlink()
        result["checks"]["the replay had the flight's keyboard, and the device its own again after end"] = (
            result["played"]["hardwareKeyboard"] == dict(flight={}, before=HARDWARE) and result["hardwareKeyboardAfterEnd"] == HARDWARE)
        result["checks"]["the replay was given the flight's text size and contrast, and the device its own again after end"] = (
            result["played"]["look"] == dict(flight=LOOK["before"], before=LOOK["since"]) and result["lookAfterEnd"] == LOOK["since"])
        # The state's library, gained since the flight: set aside for the replay, and put back by `end`.
        result["checks"]["the replay's app was opened with the flight's app's libraries alone, and the device had its own again after end"] = (
            bool(result["gained"]) and bool(recorded.get("libraries")) and recorded.get("libraries") == replayed.get("libraries")
            and result["played"]["left"].get("setAside") == [state_device.LIBRARY] and result["gainedAfterEnd"])
        # The device's own was the flight's installation's, allowed by the finger during the flight.
        result["checks"]["the replay was given the flight's answer to notifications, and the device's app its own again after end"] = (
            result["played"]["notifications"] == dict(flight="provisional", before="allow") and result["notificationsAfterEnd"] == "allow")
        result["motionAfterEnd"] = motion.describe(motion.held(motion.folder(udid)), time.time())
        result["checks"]["the replay was given the flight's walk, and the device stood still again after end"] = (
            (result["played"]["motion"] or {}).get("flight", {}).get("gait") == "walk"
            and (result["played"]["motion"] or {}).get("before", {}).get("gait") == "still" and result["motionAfterEnd"].get("gait") == "still")
        result["hearAfterEnd"] = audio.held(audio.folder(udid))
        result["checks"]["the replay was given the flight's tone, and the device was silent again after end"] = (
            ((result["played"]["audio"] or {}).get("flight") or {}).get("frequency") == TONE
            and (result["played"]["audio"] or {}).get("before") is None and result["hearAfterEnd"] is None)
        result["nfcAfterEnd"] = nfc_words(nfc_held(udid))
        taken = {nfc.LIBRARY, audio.LIBRARY} - linked_before
        result["checks"]["the replay was given the flight's poster and libraries, and the device had neither again after end"] = (
            ((result["played"]["nfc"] or {}).get("flight") or {}).get("near") == ["poster"]
            and ((result["played"]["nfc"] or {}).get("before") or {}).get("near") == [] and taken <= set(result["played"].get("libraries") or [])
            and result["nfcAfterEnd"]["near"] == [] and not any((insert / name).is_symlink() for name in taken))
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        server.shutdown()
        server.server_close()
        if held(udid):
            hold(udid, None)                         # the watcher ends with it
        if "motionBefore" in result:
            set_motion(udid, result["motionBefore"], None, 0)   # the lab's device left with the motion it had
        if "hearBefore" in result:
            set_audio(udid, result["hearBefore"], None, None)   # and hearing what it heard
        if "nfcBefore" in result:
            set_nfc(udid, result["nfcBefore"])                  # and with the tags it had near
        if xctest.device(DEVICE)[1] == "Booted" and (failed := as_found(udid, bundle, result)):
            result["notPutBack"] = failed                       # and the rest as it found them
        shutil.rmtree(sources, ignore_errors=True)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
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
    began, slept = time.time(), asleep()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask")
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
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
        # XCTest ended the app's first process and Xcode opened it again for the test, with the test's arguments: the
        # replay does both where they came, and times the test's touches from its own opening again.
        flown, again = result["stopped"]["openings"], result["played"]["openings"]["replay"]
        result["checks"]["the replay ended the app where XCTest ended it, within a second"] = len(flown) == len(again) == 2 \
            and XCTEST_ENDED in (flown[0].get("end") or {}).get("how", "") and abs(((again[0].get("end") or {}).get("at") or 99) - flown[0]["end"]["at"]) <= 1.0
        result["checks"]["and opened it again where Xcode's launch did, with the test's arguments, timed afresh from there"] = len(flown) == len(again) == 2 \
            and flown[1].get("by") == XCODE_LAUNCH and flown[1].get("arguments") == again[1].get("arguments") != flown[0].get("arguments") \
            and result["played"]["openings"]["timedAfresh"] == [flown[1]["at"]]
        if slider_alike(recorded, replayed, result["played"]["compared"]) is None:
            say(f"the flight's app was told {result['played']['compared']['touches']['steps']} touch steps and the replay's "
                f"{result['played']['compared']['touches']['stepsAgain']}: the slider is not compared")
        result["ended"] = end(udid, bundle)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        server.shutdown()
        server.server_close()
        if held(udid):
            hold(udid, None)                         # the watcher ends with it
        if xctest.device(DEVICE)[1] == "Booted" and (failed := as_found(udid, bundle, result)):
            result["notPutBack"] = failed            # the lab's device left as the journey found it
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


# The answers that end the fixture at one of its two faults (FlightApp.swift, tagged), as the answer to item FAULTY:
# tags that are an empty list, at Swift's own trap, and parts that are, at an exception nobody catches.
FAULTS = {"trap": dict(tags=[]), "exception": dict(parts=[])}
FAULTY = 3
# How the library writes each down.
ENDED = {"trap": dict(signal=5), "exception": dict(exception="NSRangeException")}


def taps(said, plan):
    """A finger's taps on the fixture's controls, as (seconds, control) in PLAN."""
    steps = []
    for at, control in plan:
        x, y = centre(said["frames"][control])
        steps += [dict(at=at, phase="began", finger=1, x=x, y=y), dict(at=at + 0.08, phase="ended", finger=1, x=x, y=y)]
    return steps


def crashing(said):
    """The fingers of a session that a fault ends: Next, the switch, Next, and Next for the item whose answer ends the
    app, two seconds apart."""
    return taps(said, ((1.0, "next"), (3.0, "keep"), (5.0, "next"), (7.0, "next")))


def crash(label, fixture, fault="trap", port=5900, again=None):
    """A flight that the app ends at a fault, an answer of the server's that it cannot take, played into a new
    installation with the server gone: whether the replay ends the same way, when, and at the same place. AGAIN: the
    flight goes on after it, with the app opened again, by simctl's `launch`, by a `url` of its scheme or by a tap on
    its `icon` on the lab's home screen, and the replay is to go on as it did."""
    if again in ("url", "icon") and port != 5900:
        raise ValueError("an app opened by a URL or by its icon has no -base, and asks the server on port 5900")
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    Items.besides = {str(FAULTY): FAULTS[fault]}
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Items)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, fault=fault, again=again, app=bundle, device=dict(name=DEVICE, udid=udid),
                  build=str(newest().relative_to(ROOT)), checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept = time.time(), asleep()
    try:
        from home_device import ICON_JOBS             # the icons' pictures, for the page of apps
        xctest.boot_empty(udid, list(xctest.TEST_JOBS) + (ICON_JOBS if again == "icon" else []), out, keyboard=True, lazy="services",
                          alerts="ask", environment=PAGE if again == "icon" else None)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        result["hardwareKeyboardBefore"] = set_keyboard_mode(udid, {})
        if again == "url":                           # the URL is to bring LaunchServices' question
            result["approvalsBefore"] = set_approvals(udid, bundle, {})
        result["recording"] = record(udid, bundle, arguments=["-base", f"http://127.0.0.1:{port}"])
        assert result["recording"]["active"], result["recording"]
        assert until(lambda: (shown(udid, bundle) or {}).get("frames", {}).get("next"), 60), "the app wrote no frames"
        result["opened"] = shown(udid, bundle)
        plan = out / "fingers.json"
        plan.write_text(json.dumps(crashing(result["opened"]), indent=1) + "\n")
        start = time.clock_gettime(time.CLOCK_UPTIME_RAW) + 1.0
        sent = xctest.simctl("spawn", udid, str(newest() / PLAYER), str(plan), f"{start:.6f}", limit=300)
        (out / "fingers.ndjson").write_text(sent.stdout + sent.stderr)
        flight_id = result["recording"]["flight"]
        assert until(lambda: any(each.get("event") == "ended" for each in written(udid, flight_id)), 60), "the app did not end at its fault"
        if again:
            # The user opens the app again as anybody opens an app, with `xcrun simctl launch` through the stand-in on
            # PATH, whose journal the flight takes it from, asks for the first item again and turns the switch on. Or
            # by a link of its scheme, with `xcrun simctl openurl`: LaunchServices asks "Open in …?" first, a finger
            # answers, and the app is opened with no arguments of the journey's, its server the one it asks by default.
            time.sleep(2)
            if again == "url":
                opened = subprocess.run(["xcrun", "simctl", "openurl", udid, URL], capture_output=True, text=True, timeout=300)
                result["openurlCommand"] = dict(exit=opened.returncode, said=(opened.stdout + opened.stderr)[-400:])
                assert until(lambda: asked_to_open(out)[0] >= 1, 30), "LaunchServices did not ask to open the URL"
                time.sleep(1)
                plan = out / "fingers-open.json"
                plan.write_text(json.dumps([dict(at=0, phase="began", finger=1, x=OPEN[0], y=OPEN[1]),
                                            dict(at=0.08, phase="ended", finger=1, x=OPEN[0], y=OPEN[1])], indent=1) + "\n")
                start = time.clock_gettime(time.CLOCK_UPTIME_RAW) + 1.0
                sent = xctest.simctl("spawn", udid, str(newest() / PLAYER), str(plan), f"{start:.6f}", limit=300)
                (out / "fingers-open.ndjson").write_text(sent.stdout + sent.stderr)
            elif again == "icon":
                # Or as a person does on a phone: by a tap on the app's icon on the home screen, which the app's end
                # brought to the front. The app is opened with no arguments of the journey's.
                screen = next(each.get("screen") for each in written(udid, flight_id) if each.get("event") == "active")
                assert until(lambda: icon_point(udid, bundle, screen), 30), "the home screen did not show the app's icon"
                result["icon"] = point = icon_point(udid, bundle, screen)
                plan = out / "fingers-icon.json"
                plan.write_text(json.dumps([dict(at=0, phase="began", finger=1, x=point[0], y=point[1]),
                                            dict(at=0.08, phase="ended", finger=1, x=point[0], y=point[1])], indent=1) + "\n")
                start = time.clock_gettime(time.CLOCK_UPTIME_RAW) + 1.0
                sent = xctest.simctl("spawn", udid, str(newest() / PLAYER), str(plan), f"{start:.6f}", limit=300)
                (out / "fingers-icon.ndjson").write_text(sent.stdout + sent.stderr)
            else:
                opened = subprocess.run(["xcrun", "simctl", "launch", udid, bundle, "-base", f"http://127.0.0.1:{port}"], capture_output=True,
                                        text=True, timeout=300)
                result["launchCommand"] = dict(exit=opened.returncode, said=(opened.stdout + opened.stderr)[-400:])
            assert until(lambda: len(openings(written(udid, flight_id))) >= 2, 90), "the app's library did not say it was opened again"
            second = openings(written(udid, flight_id))[1][1]
            assert until(lambda: (shown(udid, bundle, second) or {}).get("frames", {}).get("next"), 60), "the app opened again wrote no frames"
            time.sleep(1)
            plan = out / "fingers-again.json"
            plan.write_text(json.dumps(taps(shown(udid, bundle, second), ((0.5, "next"), (2.5, "keep"))), indent=1) + "\n")
            start = time.clock_gettime(time.CLOCK_UPTIME_RAW) + 1.0
            sent = xctest.simctl("spawn", udid, str(newest() / PLAYER), str(plan), f"{start:.6f}", limit=300)
            (out / "fingers-again.ndjson").write_text(sent.stdout + sent.stderr)
            assert until(lambda: (shown(udid, bundle, second) or {}).get("items") and (shown(udid, bundle, second) or {}).get("kept"), 30), \
                "the app opened again did not show its item"
            time.sleep(1)
            # And ends it as a person who swipes it away, with `xcrun simctl terminate` through the stand-in: nothing in
            # the app hears of it, but the device's launchd writes how its process ended (process_ends).
            ended_by = subprocess.run(["xcrun", "simctl", "terminate", udid, bundle], capture_output=True, text=True, timeout=300)
            result["terminateCommand"] = dict(exit=ended_by.returncode, said=(ended_by.stdout + ended_by.stderr)[-400:])
            assert until(lambda: second in process_ends(udid, bundle, began, 0), 30), "the device's launchd did not say the app opened again ended"
            time.sleep(1)
        first = openings(written(udid, flight_id))[0][1]
        result["recorded"] = dict(before=shown(udid, bundle, first), after=shown(udid, bundle) if again else None)
        result["stopped"] = stop(udid, out / "flight")
        result["serverAsked"] = list(Items.asked)
        server.shutdown()
        server.server_close()
        say(f"the flight's app ended {json.dumps(result['stopped']['ended'])}; the Mac's report says "
            f"{json.dumps(result['stopped']['crash'] or result['stopped'].get('crashNotKept'))}; the server is gone")
        result["played"] = play(udid, out / "flight", fresh=True)
        shutil.copyfile(result["played"]["sentLog"], out / "sent.ndjson")
        if result["played"]["ended"]["report"]:
            shutil.copyfile(result["played"]["ended"]["report"], out / "replay-crash.ips")
        opened = result["played"]["openings"]["replay"]
        result["replayed"] = dict(before=shown(udid, bundle, opened[0]["pid"]) if opened else None, after=shown(udid, bundle) if again else None)
        recorded, replayed, ended = result["recorded"]["before"] or {}, result["replayed"]["before"] or {}, result["played"]["ended"]
        for name, said in (("recorded", result["recorded"]), ("replayed", result["replayed"])):
            say(f"{name}: the app showed", json.dumps({when: {key: (shown_then or {}).get(key) for key in ("asked", "item", "kept")}
                                                       for when, shown_then in said.items() if shown_then}))
        say(f"the replay's app ended {json.dumps(ended['replay'])}, {ended['apart']} s from when the flight's did; the Mac's report says "
            f"{json.dumps(ended['replayCrash'] or ended.get('replayCrashNotKept'))}")
        if again:
            say(f"opened in the flight at {json.dumps(result['played']['openings']['flight'])} and in the replay at {json.dumps(opened)}")
        result["checks"] = {
            "the flight's app ended at its fault, which its library wrote down": bool(result["stopped"]["ended"])
                and all(result["stopped"]["ended"].get(key) == value for key, value in ENDED[fault].items()),
            "the flight keeps the Mac's crash report of it": bool(result["stopped"]["crash"]) and (out / "flight" / "crash.ips").exists(),
            "the replay was a new installation, with the server gone": result["played"]["fresh"] and len(Items.asked) == len(result["serverAsked"]),
            "each touch began on the same control as in the flight": result["played"]["compared"]["touches"]["sameOrder"]
                                                                     and result["played"]["compared"]["touches"]["replay"] == 4 + 2 * bool(again),
            "each request was answered from the flight, the one that ended the app among them": result["played"]["compared"]["requests"]["sameOrder"]
                and result["played"]["compared"]["requests"]["replay"] == FAULTY + bool(again)
                and not result["played"]["compared"]["requests"]["notAnsweredFromIt"],
            "the app showed what it showed before it ended": recorded.get("asked") == FAULTY
                                                             and all(recorded.get(key) == replayed.get(key) for key in ("asked", "items", "item", "kept")),
            "the replay's app ended the same way": ended["same"] and bool(ended["replay"]),
            "when the flight's did": ended["apart"] is not None and ended["apart"] <= 2.0,
            "the Mac's crash report of the replay names the same place": ended["samePlace"] is True,
        }
        if again:
            after, after_again = result["recorded"]["after"] or {}, result["replayed"]["after"] or {}
            by = {"url": "a URL of its scheme", "icon": ICON_TAP}.get(again, "simctl's launch")
            # A tap on the icon is no command: what the flight gives again is the terminate alone, and the tap is sent
            # with the other hands.
            commands = 1 if again == "icon" else 2
            result["checks"].update({
                f"the flight holds the app's opening again, by {by}, and its end by simctl's terminate": len(result["stopped"]["openings"]) == 2
                    and result["stopped"]["given"] == commands and not result["stopped"]["notGiven"]
                    and (result["stopped"]["openings"][1].get("by") == ICON_TAP) == (again == "icon"),
                "the replay opened it again, and timed what came after from that": len(opened) == 2
                    and result["played"]["openings"]["timedAfresh"] == [result["stopped"]["openings"][1]["at"]]
                    and (opened[1].get("by") == ICON_TAP) == (again == "icon")
                    and len(result["played"]["given"]["done"]) == commands and not any("error" in each for each in result["played"]["given"]["done"]),
                # Its first item is the server's second answer to item 1, which a replay that began the archive again
                # in the new process would not give.
                "the app opened again showed what it showed, the archive's next answer to the same request among it":
                    after.get("asked") == 1 and after.get("items", [None])[:1] != recorded.get("items", [None])[:1]
                    and all(after.get(key) == after_again.get(key) for key in ("asked", "items", "item", "kept")),
                # As the device's launchd says: no word of it reaches the app.
                "simctl's terminate ended the app opened again in the replay too, as long after it opened as in the flight":
                    all(TERMINATED in ((each[1:2] or [{}])[0].get("end") or {}).get("how", "") for each in (result["stopped"]["openings"], opened))
                    and result["played"]["openings"]["endsAlike"] and max(result["played"]["openings"]["endsApart"] or [99]) <= 1.0,
            })
            if again == "url":
                # The question comes before the opening, and the replay waits for each: the finger's Open for the
                # question, what came after the opening for the app.
                result["checks"]["the app opened again by the URL was told it, once a finger answered the system's question, in the replay too"] = (
                    [each.get("url") for each in after.get("urls", [])] == [each.get("url") for each in after_again.get("urls", [])] == [URL]
                    and asked_to_open(out) == (2, 2) and len(tapped(result["stopped"].get("questions"))) == 1
                    and result["played"]["questions"]["timedAfresh"] == [each["at"] for each in tapped(result["stopped"]["questions"])]
                    and not result["played"]["questions"].get("notShown"))
        result["ended"] = end(udid, bundle)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        Items.besides = {}
        server.shutdown()
        server.server_close()
        if held(udid):
            hold(udid, None)                         # the watcher ends with it
        if xctest.device(DEVICE)[1] == "Booted" and (failed := as_found(udid, bundle, result)):
            result["notPutBack"] = failed            # the lab's device left as the journey found it
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


def again(label, kept):
    """A flight kept from before played again with this code: whether a flight that an older attrapp wrote still plays.
    KEPT is a flight's folder, or a journey's evidence folder with the flight in it, whose result.json then says what
    the fixture showed after the flight ("recorded"), which the replay's app is to show too. The flight is played into
    a fresh installation of its own copy of the app, then `end`."""
    kept = pathlib.Path(kept).resolve()
    flown_in = kept / "flight" if (kept / "flight" / "flight.json").is_file() else kept
    flown = json.loads((flown_in / "flight.json").read_text())
    journey = kept / "result.json" if flown_in != kept else None
    recorded = (json.loads(journey.read_text()).get("recorded") or {}) if journey and journey.is_file() else {}
    if set(recorded) <= {"before", "after"}:         # the crash journey's: what the app showed before its fault, and after
        recorded = recorded.get("after") or recorded.get("before") or {}     # it was opened again, which the replay's shows
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    bundle = flown["app"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, kept=str(flown_in), flight=flown["id"], app=bundle, device=dict(name=DEVICE, udid=udid),
                  build=str(newest().relative_to(ROOT)), checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept = time.time(), asleep()
    # A flight whose app was opened again by a tap on its icon is played on a home screen with the apps on it.
    icons = any(each.get("by") == ICON_TAP for each in flown.get("openings") or [])
    try:
        from home_device import ICON_JOBS
        xctest.boot_empty(udid, list(xctest.TEST_JOBS) + (ICON_JOBS if icons else []), out, keyboard=True, lazy="services", alerts="ask",
                          notifications="ask", environment=PAGE if icons else None)
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        result["hardwareKeyboardBefore"] = set_keyboard_mode(udid, {})
        result["played"] = played = play(udid, flown_in, fresh=True)
        shutil.copyfile(played["sentLog"], out / "sent.ndjson")
        # What the replay's last process showed, as `recorded` is what the flight's last showed: until one opened again
        # writes, the file of the app's is the process's before it (the fixture keeps each process's own too).
        last = (played["openings"]["replay"] or [{}])[-1].get("pid")

        def showing():
            return (shown(udid, bundle, last) if last else None) or shown(udid, bundle)
        if recorded.get("codes"):                    # the camera's codes, the last of which may come after the last touch
            until(lambda: len(codes_told(showing())) >= len(recorded["codes"]), 60)
        if recorded.get("bluetooth"):                # and the strap's rates
            until(lambda: len(rates_of(strap_told(showing()))) >= len(rates_of(strap_told(recorded))), 60)
        replayed = result["replayed"] = showing() or {}
        xctest.simctl("io", udid, "screenshot", str(out / "replayed.png"), limit=120)
        compared = played["compared"]
        due = lambda at: in_replay(played, at)       # where a moment of the flight's was due in the replay
        result["checks"] = {
            "each touch began on the same thing as in the flight": compared["touches"]["sameOrder"] and not compared["touches"]["different"],
            "every hand of the flight was sent": played["sent"]["sent"] == played["sent"]["of"] if played["sent"] else not flown.get("hands"),
            "each request was answered from the flight": compared["requests"]["sameOrder"] and not compared["requests"]["notAnsweredFromIt"]
                                                         and not compared["requests"]["notInTheFlight"],
            "what attrapp and simctl told the app was given again": len(played["given"]["done"]) == played["given"]["of"]
                                                                    and not any("error" in each for each in played["given"]["done"]),
            "the app ended as it ended, or not at all": played["ended"]["same"],
            "the screen was the flight's": played["screen"]["same"],
        }
        if recorded:                                 # the fixture's own notes, where the flight's app made them
            shows = [key for key in ("asked", "items", "item", "kept", "note", "lowPower", "allowed") if key in recorded]
            if shows:
                result["checks"][f"the app shows what it showed ({', '.join(shows)})"] = all(recorded[key] == replayed.get(key) for key in shows)
            for name, told in (("Low Power Mode", told_low_power), ("the shake", told_shake), ("the day's move of the clock", lambda said: told_time(said)[0])):
                if told(recorded) is not None:
                    result["checks"][f"{name} came when it came"] = told(replayed) is not None and abs(due(told(recorded)) - told(replayed)) <= 2.0
            if told_url(recorded)[0]:
                result["checks"]["the app was opened by the same URL"] = told_url(recorded)[0] == told_url(replayed)[0]
            if recorded.get("codes"):                # attrapp's camera: the first code as the camera starts, the others when shown
                flown_codes, replay_codes = codes_told(recorded), codes_told(replayed)
                result["checks"]["the camera's codes were read in turn, those after the first within a second of the flight's moments"] = \
                    [code for _, code in flown_codes] == [code for _, code in replay_codes] \
                    and all(abs(due(flown_at) - replay_at) <= 1.0 for (flown_at, _), (replay_at, _) in zip(flown_codes[1:], replay_codes[1:]))
            if recorded.get("bluetooth"):            # attrapp's Bluetooth, answered by the flight's own host
                flown_strap, replay_strap = strap_told(recorded), strap_told(replayed)
                result["checks"]["the app was told of its strap what the flight's was, in turn, each rate within a second of the flight's moment"] = \
                    [each[1:] for each in replay_strap][:len(flown_strap)] == [each[1:] for each in flown_strap] \
                    and all(abs(due(flown_at) - replay_at) <= 1.0 for (flown_at, _), (replay_at, _) in zip(rates_of(flown_strap), rates_of(replay_strap)))
            if recorded.get("levels"):               # the slider was moved in the flight
                result["checks"]["the slider ended where it ended, where the flight's app was told every move"] = \
                    slider_alike(recorded, replayed, compared) is not False
            # The motion, the sound and the tag the flight's app was opened into, which `play` gives the device whatever
            # it has: the run journey's flights from flight-run-51, -52 and -53 on.
            if None not in told_walk(recorded):
                result["checks"]["the app was opened into the flight's motion, as long gone on and with as many steps"] = (
                    None not in told_walk(replayed) and told_walk(recorded)[0] == told_walk(replayed)[0]
                    and abs(told_walk(recorded)[1] - told_walk(replayed)[1]) <= 1.5 and abs(told_walk(recorded)[2] - told_walk(replayed)[2]) <= 3)
            if len(recorded.get("heard") or []) == 2:
                result["checks"]["the app heard what the flight's heard"] = len(replayed.get("heard") or []) == 2 and \
                    abs(recorded["heard"][0] - replayed["heard"][0]) <= 1 and abs(recorded["heard"][1] - replayed["heard"][1]) <= 5
            if (recorded.get("read") or {}).get("records"):
                result["checks"]["the app read the tag the flight's read"] = (replayed.get("read") or {}).get("records") == recorded["read"]["records"]
            # And notifications' answer as it opened, given before the flight: the run journey's from flight-run-56 on.
            if recorded.get("notifying") is not None and flown.get("notifications"):
                result["checks"]["the app was told of notifications what the flight's was told when it opened"] = \
                    replayed.get("notifying") == recorded["notifying"]
            # And the text size and contrast as it opened: the run journey's from flight-run-60 on.
            def first(told, said):
                return (told(said) or [(None, None)])[0][1]
            if told_sizes(recorded) and flown.get("look"):
                result["checks"]["the app opened with the text size and contrast the flight's opened with"] = \
                    all(first(told, replayed) == first(told, recorded) for told in (told_sizes, told_contrasts))
            result["told"] = {name: dict(lowPower=told_low_power(said), url=told_url(said), shake=told_shake(said), time=told_time(said),
                                         level=said.get("level"), walk=told_walk(said), heard=said.get("heard"), read=(said.get("read") or {}).get("records"),
                                         notifying=said.get("notifying"), size=first(told_sizes, said), contrast=first(told_contrasts, said))
                              for name, said in (("flight", recorded), ("replay", replayed))}
        result["ended"] = end(udid, bundle)
        if (result["ended"].get("bluetooth") or {}).get("compared"):   # what the app asked the flight's own Bluetooth host
            result["checks"]["the app asked the flight's Bluetooth host what the flight's app asked, in the same order"] = \
                result["ended"]["bluetooth"]["compared"]["sameOrder"]
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if held(udid):
            hold(udid, None)                         # the watcher ends with it
        if xctest.device(DEVICE)[1] == "Booted" and (failed := as_found(udid, bundle, result)):
            result["notPutBack"] = failed            # the lab's device left as the journey found it
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


# A real app's flight that `real` makes again: ThreadingMobile's lab build in its demo conversation, which the lab runs
# (compatibility.md), and what a person does in it, as `flight-real-1` was made by hand, from 0 to 1 of an iPhone 18
# Pro's screen in portrait: a tap on a tool's row, a scroll up the conversation, a tap in the feedback field and
# "flightflight" typed on the screen's keyboard, f, l, i, g, h and t twice, a word that the keyboard offers to split,
# which a replay in the same boot offered only where the keyboard had not learnt the flight's typing (LEARNT;
# flight-real-5 and -6), while a slip such as "flihgt" was offered its correction either way (flight-real-3 and -4).
REAL_APP = ROOT / "build/visual-threading-build-1/derived-iphonesimulator/Build/Products/Debug-iphonesimulator/ThreadingMobile.app"
REAL_ENVIRONMENT = {"THREADING_MOBILE_DEMO": "conversation"}
REAL_ROW, REAL_FIELD = (0.483, 0.439), (0.45, 0.924)
REAL_KEYS = ((0.4006, 0.769), (0.8916, 0.769), (0.7454, 0.7067), (0.4988, 0.769), (0.597, 0.769), (0.4508, 0.7067)) * 2
# How much of a screenshot below the status bar may differ at the end of a real app's replay from the flight's: the
# text cursor's blink and a row or two of the keyboard's suggestions (flight-real-1).
REAL_DIFFERING = 4000


def tap(at, point, hold=0.08):
    """A finger's tap at POINT, from 0 to 1 of the screen, AT seconds after it is sent."""
    return [dict(at=round(at, 2), phase="began", finger=1, x=point[0], y=point[1]),
            dict(at=round(at + hold, 2), phase="ended", finger=1, x=point[0], y=point[1])]


def real_scroll(at):
    """A finger drawn up the middle of the screen from 0.78 to 0.38 of its height in 0.6 s, as flight-real-1's."""
    moves = [dict(at=round(at + 0.02 * step, 2), phase="moved", finger=1, x=0.5, y=round(0.78 - 0.4 * step / 30, 5)) for step in range(1, 31)]
    return [dict(at=at, phase="began", finger=1, x=0.5, y=0.78), *moves, dict(at=round(at + 0.65, 2), phase="ended", finger=1, x=0.5, y=0.38)]


def changed(first, second, top, bottom):
    """The share of the pixels from TOP to BOTTOM of two screenshots of the same size (0 to 1 of the height) that
    differ."""
    from PIL import Image, ImageChops
    with Image.open(first) as one, Image.open(second) as other:
        box = (0, int(one.height * top), one.width, int(one.height * bottom))
        mask = ImageChops.difference(one.convert("RGB").crop(box), other.convert("RGB").crop(box)).convert("L").point(lambda value: 255 if value else 0)
        return mask.histogram()[255] / (box[2] * (box[3] - box[1]))


def fingers(udid, out, name, steps, lead=1.0):
    """STEPS sent by the player from LEAD seconds on, its plan and what it said kept in OUT as NAME."""
    (out / f"fingers-{name}.json").write_text(json.dumps(steps, indent=1) + "\n")
    start = time.clock_gettime(time.CLOCK_UPTIME_RAW) + lead
    sent = xctest.simctl("spawn", udid, str(newest() / PLAYER), str(out / f"fingers-{name}.json"), f"{start:.6f}", limit=300)
    (out / f"fingers-{name}.ndjson").write_text(sent.stdout + sent.stderr)
    return sent.returncode


def real(label):
    """A real app's flight made and played again: ThreadingMobile's lab build in its demo, installed anew, where a
    finger opens a tool's row, scrolls, taps the feedback field and types a word on the screen's keyboard that it
    offers to split, played into a new installation. Whether each touch began on the same thing, and the screen ended as
    the flight's did, the keyboard's offer among it."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    if not (REAL_APP / "Info.plist").is_file():
        raise ValueError(f"{REAL_APP.relative_to(ROOT)} is not there: the lab's own build of ThreadingMobile")
    bundle = plistlib.loads((REAL_APP / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, app=bundle, build=str(newest().relative_to(ROOT)), device=dict(name=DEVICE, udid=udid), checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept, there = time.time(), asleep(), None

    def picture(name):
        xctest.simctl("io", udid, "screenshot", str(out / f"{name}.png"), limit=120)
        return out / f"{name}.png"
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask", notifications="ask")
        there = bool(installed(udid, bundle))        # an app the device had is left installed
        # A new installation, whose feedback field is empty: an earlier one keeps what was typed into it.
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(REAL_APP), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        result["hardwareKeyboardBefore"] = set_keyboard_mode(udid, {})
        result["recording"] = record(udid, bundle, environment=REAL_ENVIRONMENT)
        assert result["recording"]["active"], result["recording"]
        time.sleep(4)                                # the demo's conversation drawn
        picture("1-opened")
        assert not fingers(udid, out, "row-and-scroll", tap(0, REAL_ROW) + real_scroll(3.0)), "the player did not send the row's tap and the scroll"
        time.sleep(3)
        scrolled = picture("2-scrolled")
        assert not fingers(udid, out, "field", tap(0, REAL_FIELD)), "the player did not send the tap in the field"
        # The keyboard comes up over the lower part of the screen, the first time in a boot as late as a busy Mac makes it.
        result["keyboardCame"] = until(lambda: (shot := picture("3-keyboard")).exists() and changed(scrolled, shot, 0.75, 0.95) > 0.5, 60,
                                       step=1.0)
        assert result["keyboardCame"], "the screen's keyboard did not come up"
        time.sleep(1)
        typing = sum((tap(0.25 * index, key, hold=0.06) for index, key in enumerate(REAL_KEYS)), [])
        assert not fingers(udid, out, "typing", typing, lead=0.5), "the player did not send the keys"
        time.sleep(3)
        flown = picture("4-typed")
        result["stopped"] = stop(udid, out / "flight")
        say(f"the flight has {result['stopped']['touches']} touches of the app's and {result['stopped']['hands']} hands of the device's, and "
            f"{result['stopped']['requests']} requests")
        result["played"] = played = play(udid, out / "flight", fresh=True)
        shutil.copyfile(played["sentLog"], out / "sent.ndjson")
        replayed = picture("5-replayed")
        found = xctest.tool.bands(flown, replayed) if flown.exists() and replayed.exists() else None
        below = [each for each in found or [] if each[1] >= xctest.tool.BAR_ROWS]   # the status bar's clock turns
        result["screens"] = dict(compared=found is not None, bands=below, differing=sum(each[4] for each in below))
        say(f"the replay's screen differs from the flight's in {result['screens']['differing']} pixels below the status bar, "
            f"in {len(result['screens']['bands'])} bands")
        compared = played["compared"]
        result["checks"] = {
            "the demo opened, with the flight's library in it": bool(result["recording"]["active"]),
            "the device was given each touch the app was told, the keys among them": result["stopped"]["watched"]
                and result["stopped"]["begun"]["app"] == result["stopped"]["begun"]["device"] == 3 + len(REAL_KEYS),
            "the replay was a new installation": played["fresh"],
            "each touch began on the same thing as in the flight": compared["touches"]["sameOrder"] and not compared["touches"]["different"]
                                                                   and compared["touches"]["replay"] == 3 + len(REAL_KEYS),
            "every hand of the flight was sent": played["sent"]["sent"] == played["sent"]["of"],
            "the demo's requests were played as the flight had them": compared["requests"]["sameOrder"]
                and not compared["requests"]["notInTheFlight"] and not compared["requests"]["notAnsweredFromIt"],
            "the app ended as it ended, or not at all": played["ended"]["same"],
            f"the screen below the status bar ended as the flight's did, but for {REAL_DIFFERING} pixels at most":
                found is not None and result["screens"]["differing"] <= REAL_DIFFERING,
        }
        result["ended"] = end(udid, bundle)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if held(udid):
            hold(udid, None)                         # the watcher ends with it
        if xctest.device(DEVICE)[1] == "Booted":
            if failed := as_found(udid, bundle, result):
                result["notPutBack"] = failed        # the lab's device left as the journey found it
            if there is False:                       # and without the app, as it was
                xctest.simctl("uninstall", udid, bundle, limit=300)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


# The camera's journey: what attrapp's camera shows the fixture, on a port of the journey's own, as the flight begins and
# after `attrapp camera show` during it, each a picture file of a QR code that the host drew itself, gone before the
# replays; and what the host shows between flight and replay.
CAMERA_PORT = 5826
CODES, BETWEEN = ("attrapp flight one", "attrapp flight two"), "text:between flight and replay"


def codes_told(said):
    """Each code the fixture's camera read, in turn, as (seconds after the app became active, its text)."""
    active = (said or {}).get("active", -1)
    return [(round(at - active, 3), code) for at, code in (said or {}).get("codes", [])] if active >= 0 else []


def camera_journey(label, fixture, port=CAMERA_PORT, film=False):
    """A flight of the fixture reading QR codes with attrapp's camera: its host shows a picture of one as the flight
    begins and a picture of another after `attrapp camera show` during it, with FILM a film of that picture, and both
    files are gone before the replays.
    The flight is played twice into new installations: with no host on the port, which `play` starts and `end` stops,
    and into a host that shows something else, which `end` gives back what it showed. Whether each replay's app read
    the codes in turn, the second at the flight's moment."""
    import camera_device as camera
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    libraries = sorted((ROOT / "build").glob(f"camera-*/{CAMERA_LIBRARY}"), key=lambda each: each.stat().st_mtime)
    if not libraries:
        raise ValueError("no camera library is built; run `python3 experiments/camera_device.py build LABEL` first")
    if camera.sources(port) is not None:
        raise ValueError(f"a camera host answers on port {port} already; give the journey another --port")
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)),
                  camera=str(libraries[-1].parent.relative_to(ROOT)), port=port, film=film, checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept, host = time.time(), asleep(), None
    pictures = pathlib.Path(tempfile.mkdtemp(prefix="flight-camera-"))   # the codes as files, gone before the replays

    def replayed(name):
        """A replay into a new installation, and what its app read once it read the second code, or in a minute."""
        result[name] = played = play(udid, out / "flight", fresh=True)
        until(lambda: CODES[1] in [code for _, code in codes_told(shown(udid, bundle))], 60)
        return played, shown(udid, bundle)
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask", notifications="ask")
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        host = camera.start_newest(port, f"qr:{CODES[0]}", log=out / "host.log")
        assert host, f"the journey's camera host did not come up on port {port}: host.log says why"
        # Each code as a picture file, as the host draws it: the picture shown as the flight begins, and the one shown
        # during it.
        one, two = pictures / "one.jpg", pictures / "two.jpg"
        one.write_bytes(camera.look(port)[1])
        camera.show(f"qr:{CODES[1]}", "both", port)
        two.write_bytes(camera.look(port)[1])
        camera.show(f"image:{one}", "both", port)
        shows = f"image:{two}"
        if film:                                     # the second picture as a film, which the host plays over and over
            made = subprocess.run(["ffmpeg", "-loglevel", "error", "-loop", "1", "-i", str(two), "-t", "2", "-r", "10", "-crf", "18",
                                   "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", str(pictures / "two.mp4")],
                                  capture_output=True, text=True, timeout=300)
            assert made.returncode == 0, f"ffmpeg exited {made.returncode}: {made.stderr.strip()[:300]}"
            shows = f"video:{pictures / 'two.mp4'}"
        assert xctest.insert(udid, libraries[-1]), "the device has no folder of libraries for its apps"
        # The camera allowed before the flight, as a person who had answered the device's question: the question is
        # the device's tccd's, which with `alerts="ask"` waits for a tap. The flight keeps the answer, and `play` gives
        # it back.
        access(udid, bundle, "kTCCServiceCamera", "allow")
        result["recording"] = record(udid, bundle, arguments=["-camera", "YES"], environment={"ATTRAPP_CAMERA": f"127.0.0.1:{port}"})
        assert result["recording"]["active"], result["recording"]
        assert until(lambda: [code for _, code in codes_told(shown(udid, bundle))] == [CODES[0]], 60), "the fixture did not read the first code"
        time.sleep(2)
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "camera", "show", shows, f"--port={port}"],
                              capture_output=True, text=True, timeout=300)
        result["showCommand"] = dict(exit=done.returncode, said=(done.stdout + done.stderr)[-400:])
        assert until(lambda: CODES[1] in [code for _, code in codes_told(shown(udid, bundle))], 60), "the fixture did not read the second code"
        time.sleep(1)
        flown = result["recorded"] = shown(udid, bundle)   # what `again` compares a replay of the kept flight with
        result["stopped"] = stop(udid, out / "flight")
        kept = json.loads((out / "flight" / "flight.json").read_text()).get("camera")
        given_lines = [each for each in json.loads((out / "flight" / "given.json").read_text()) if each.get("operation") == "camera"]
        # Between flight and replay the pictures go, and the host shows something else, and then goes too.
        shutil.rmtree(pictures, ignore_errors=True)
        camera.show(BETWEEN, "both", port)
        os.kill(host, signal.SIGTERM)
        assert until(lambda: gone(host), 30, step=0.2), "the journey's camera host did not end"
        host = None
        result["hostBeforeFirst"] = camera.sources(port)
        played, first = replayed("played")
        result["endedFirst"] = end(udid, bundle)
        result["hostAfterFirst"] = camera.sources(port)
        # And into a host that shows something else: the journey's own again.
        host = camera.start_newest(port, BETWEEN, log=out / "host-2.log")
        assert host, "the journey's second camera host did not come up"
        again_played, second = replayed("playedAgain")
        result["ended"] = end(udid, bundle)
        result["hostAfterSecond"] = camera.sources(port)
        told = {name: codes_told(said) for name, said in (("flight", flown), ("replay", first), ("again", second))}
        result["codes"] = told

        def at_second(name):
            return next((at for at, code in told[name] if code == CODES[1]), None)
        result["secondCodeApart"] = {name: round(abs(at_second(name) - at_second("flight")), 3) if at_second(name) is not None
                                     and at_second("flight") is not None else None for name in ("replay", "again")}
        camera_given = [each for each in played["given"]["done"] + again_played["given"]["done"] if each.get("operation") == "camera"]
        result["checks"] = {
            "the fixture opened with attrapp's camera and the flight's library in it": bool(result["recording"]["active"])
                and CAMERA_LIBRARY in (flown or {}).get("libraries", []),
            "the flight kept what the camera showed as it began, at the app's address, with its picture": kept == dict(
                address=f"127.0.0.1:{port}", sources=dict(back=f"image:{one}", front=f"image:{one}"), files={f"image:{one}": "1-one.jpg"})
                and (out / "flight" / "camera" / "1-one.jpg").is_file(),
            "the flight wrote down `attrapp camera show` with its picture": result["showCommand"]["exit"] == 0
                and [each.get("what") for each in given_lines] == [[f"{shows.partition(':')[0]}:{KEPT}1-{pathlib.Path(shows).name}"]]
                and (out / "flight" / "given" / f"1-{pathlib.Path(shows).name}").is_file(),
            "the flight's app read the first code, then the second": [code for _, code in told["flight"]] == list(CODES),
            "with no host on the port, `play` started one": result["hostBeforeFirst"] is None and bool(((played.get("camera") or {}).get("given") or {}).get("started")),
            "the first replay's app read the same codes in turn": [code for _, code in told["replay"]] == list(CODES),
            "`end` stopped the host that `play` started": bool((result["endedFirst"].get("camera") or {}).get("stopped"))
                and result["hostAfterFirst"] is None,
            "into a host showing something else, the second replay's app read the same codes in turn":
                [code for _, code in told["again"]] == list(CODES),
            "`end` gave that host back what it showed": result["hostAfterSecond"] == dict(back=BETWEEN, front=BETWEEN),
            "the camera's command was given again in both replays, without a fault": len(camera_given) == 2
                and not any(each.get("error") for each in camera_given),
            "the second code reached each replay's app within a second of the flight's moment":
                all(apart is not None and apart <= 1.0 for apart in result["secondCodeApart"].values()),
        }
        say(f"the second code came {result['secondCodeApart']} s from the flight's moment")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if held(udid):
            hold(udid, None)                         # the watcher ends with it
        if xctest.device(DEVICE)[1] == "Booted":
            if failed := as_found(udid, bundle, result):
                result["notPutBack"] = failed        # the lab's device left as the journey found it
        shutil.rmtree(pictures, ignore_errors=True)
        if host:                                     # the journey's own camera host
            with contextlib.suppress(OSError):
                os.kill(host, signal.SIGTERM)
            until(lambda: gone(host), 30, step=0.2)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["hostAtTheEnd"] = camera.sources(port)
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


# The Bluetooth journey: a heart-rate strap that bluetooth/peripherals.py plays on a port of the journey's own, which
# the fixture finds, connects to and follows; the strap's host is gone before the replays, and one that plays another
# strap takes the port for the second.
BLUETOOTH_PORT, RATES = 5827, 5
OTHER_STRAP = {"peripherals": [{
    "identifier": "5B0E6C1D-2A3F-4E5D-8C7B-9A0B1C2D3E4F", "name": "Other Strap", "rssi": -40,
    "services": [{"uuid": "180D", "characteristics": [
        {"uuid": "2A37", "properties": ["notify"], "play": "heartRate", "from": 150, "to": 160, "every": 0.5},
        {"uuid": "2A38", "properties": ["read"], "value": "02"},
        {"uuid": "2A39", "properties": ["write"]}]}]}]}


def strap_told(said):
    """What the fixture's central was told of its strap, in turn, as (seconds after the app became active, what, value)."""
    active = (said or {}).get("active", -1)
    return [(round(at - active, 3), what, value) for at, what, value in (said or {}).get("bluetooth", [])] if active >= 0 else []


def rates_of(told):
    return [(at, value) for at, what, value in told if what == "rate"]


def answering(port):
    """Whether something takes a connection on 127.0.0.1:PORT."""
    try:
        socket.create_connection(("127.0.0.1", port), timeout=2).close()
    except OSError:
        return False
    return True


def strap_host(peripherals, port, log):
    """bluetooth/peripherals.py playing the peripherals of the file PERIPHERALS on PORT, its output in the file LOG: its
    process once it says that it serves, or None."""
    with open(log, "ab") as output:
        started = subprocess.Popen([sys.executable, str(ROOT / "bluetooth" / "peripherals.py"), str(peripherals), f"--port={port}"],
                                   stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
    if until(lambda: '"serving"' in pathlib.Path(log).read_text() or started.poll() is not None, 30, step=0.2) and started.poll() is None:
        return started.pid
    with contextlib.suppress(OSError):
        started.kill()
    return None


def bluetooth_journey(label, fixture, port=BLUETOOTH_PORT):
    """A flight of the fixture following a heart-rate strap through attrapp's Bluetooth, the strap played by the lab's
    peripherals.py on PORT, and opened again half way with simctl's launch, which says nothing of Bluetooth. The flight
    is played twice into new installations: with no host on the port, and with one there that plays another strap,
    which the replay's app is not to reach. Whether each process of each replay's app was told what the flight's was,
    in turn, each rate within a second of the flight's moment, and asked what the flight's asked."""
    import flight_bluetooth as bt
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    libraries = sorted((ROOT / "build").glob(f"bluetooth-*/{BLUETOOTH_LIBRARY}"), key=lambda each: each.stat().st_mtime)
    if not libraries:
        raise ValueError("no Bluetooth library is built; run `python3 experiments/bluetooth_device.py build LABEL` first")
    if answering(port):
        raise ValueError(f"something answers on port {port} already; give the journey another --port")
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)),
                  bluetooth=str(libraries[-1].parent.relative_to(ROOT)), port=port, checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept, host, told_flight = time.time(), asleep(), None, []
    (out / "other-strap.json").write_text(json.dumps(OTHER_STRAP, indent=1) + "\n")

    def replayed(name, ended):
        """A replay into a new installation, what each process of its app was told once the last had as many rates as
        the flight's last, or in a minute, and `end` after it."""
        result[name] = played = play(udid, out / "flight", fresh=True)
        pids = [each["pid"] for each in played["openings"]["replay"]]
        until(lambda: len(rates_of(strap_told(shown(udid, bundle, pids[-1])))) >= len(rates_of(told_flight)), 60)
        said = [shown(udid, bundle, pid) for pid in pids]
        result[ended] = end(udid, bundle)
        return played, said
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask", notifications="ask")
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        host = strap_host(ROOT / "bluetooth" / "heart-rate-strap.json", port, out / "host.log")
        assert host, f"the journey's strap did not come up on port {port}: host.log says why"
        assert xctest.insert(udid, libraries[-1]), "the device has no folder of libraries for its apps"
        result["recording"] = record(udid, bundle, arguments=["-bluetooth", "YES"], environment={"ATTRAPP_BLUETOOTH": f"127.0.0.1:{port}"})
        assert result["recording"]["active"], result["recording"]
        assert until(lambda: len(rates_of(strap_told(shown(udid, bundle)))) >= RATES, 60), "the fixture was not told the strap's rates"
        # Opened again with simctl's launch through the stand-in, which a replay gives again, and nothing said of
        # Bluetooth: the flight's library gives the new process the proxy's address, which the home screen would not.
        flight_id = result["recording"]["flight"]
        reopened = subprocess.run(["xcrun", "simctl", "launch", "--terminate-running-process", udid, bundle, "-bluetooth", "YES"],
                                  capture_output=True, text=True, timeout=300)
        result["launchCommand"] = dict(exit=reopened.returncode, said=(reopened.stdout + reopened.stderr)[-400:])
        assert until(lambda: len(openings(written(udid, flight_id))) >= 2, 90), "the app's library did not say it was opened again"
        pids = [pid for _, pid in openings(written(udid, flight_id))[:2]]
        assert until(lambda: len(rates_of(strap_told(shown(udid, bundle, pids[1])))) >= RATES, 60), "the app opened again was not told the strap's rates"
        flown = result["recorded"] = shown(udid, bundle, pids[1])   # what `again` compares a replay of the kept flight with: the last process's
        told_flight = strap_told(flown)
        told_first = strap_told(shown(udid, bundle, pids[0]))
        result["stopped"] = stop(udid, out / "flight")
        kept = json.loads((out / "flight" / "flight.json").read_text()).get("bluetooth")
        asked = [message.get("op") for session in bt.sessions(out / "flight" / "bluetooth" / SAID) for _, side, message in session or []
                 if side == "app"]
        # The strap's host goes before the replays.
        os.kill(host, signal.SIGTERM)
        assert until(lambda: gone(host), 30, step=0.2), "the journey's strap host did not end"
        host = None
        result["answeringBeforeFirst"] = answering(port)
        played, first = replayed("played", "endedFirst")
        # And with a host of another strap on the port, which the replay's app is not to reach.
        host = strap_host(out / "other-strap.json", port, out / "host-2.log")
        assert host, "the journey's second host did not come up"
        again_played, second = replayed("playedAgain", "ended")
        other = [json.loads(line) for line in (out / "host-2.log").read_text().splitlines() if line.startswith("{")]
        result["otherHostCentrals"] = sum(1 for each in other if each.get("state") == "connected")
        # What each process was told, in turn: the flight's, the first replay's and the second's.
        told = result["told"] = dict(flight=[told_first, told_flight], replay=[strap_told(each) for each in first],
                                     again=[strap_told(each) for each in second])
        flight_said = [[(what, value) for _, what, value in each] for each in told["flight"]]

        def same_told(name):
            """Whether each process of a replay was told what the flight's same process was, in turn: up to the end of the
            shorter where the flight ended the first process, and all the flight's app had shown when read for the last."""
            said = [[(what, value) for _, what, value in each] for each in told[name]]
            if len(said) != len(flight_said):
                return False
            ended = min(len(said[0]), len(flight_said[0]))
            return said[0][:ended] == flight_said[0][:ended] and len(rates_of(told[name][0])) >= RATES \
                and said[-1][:len(flight_said[-1])] == flight_said[-1]

        def apart(name):
            """How far apart, at most, each rate of each process came from the flight's, from that process's opening."""
            pairs = [pair for flown_told, again_told in zip(told["flight"], told[name]) for pair in zip(rates_of(flown_told), rates_of(again_told))]
            enough = len(told[name]) == len(told["flight"]) and len(rates_of(told[name][-1])) >= len(rates_of(told["flight"][-1]))
            return round(max(abs(one[0] - other[0]) for one, other in pairs), 3) if pairs and enough else None
        result["ratesApart"] = {name: apart(name) for name in ("replay", "again")}
        compared = {name: (result[ended].get("bluetooth") or {}).get("compared") or {} for name, ended in (("replay", "endedFirst"), ("again", "ended"))}
        players = [((each.get("bluetooth") or {}).get("given") or {}).get("player") for each in (played, again_played)]
        result["checks"] = {
            "the fixture opened with attrapp's Bluetooth and the flight's library in it": bool(result["recording"]["active"])
                and BLUETOOTH_LIBRARY in (flown or {}).get("libraries", []),
            "the flight's app found the strap, was told where it sits and its battery, wrote to it and followed its rate, "
            "and so did the app opened again, which nothing told of Bluetooth": all(
                ("found", "Pulse Strap") in each and ("where", 1) in each and ("battery", 90) in each and ("written", 0) in each
                for each in flight_said) and all(len(rates_of(each)) >= RATES for each in told["flight"]),
            "the flight kept what each process of the app and the strap's host said, through a proxy, from the app's address": bool(kept)
                and kept.get("address") == f"127.0.0.1:{port}" and kept.get("connections") == 2 and not kept.get("refused")
                and {"hello", "scan", "connect", "discover", "notify", "read", "write"} <= set(asked),
            "each replay opened the app again where the flight's was, with simctl's launch": all(
                len(each["openings"]["replay"]) == 2 and each["openings"]["timedAfresh"] == [result["stopped"]["openings"][1]["at"]]
                for each in (played, again_played)),
            "with no host on the port, `play` gave the first replay's app a host of the flight's own":
                result["answeringBeforeFirst"] is False and bool(players[0]),
            "each process of the first replay's app was told what the flight's was, in turn": same_told("replay"),
            "and asked what the flight's asked, in the same order": compared["replay"].get("sameOrder") is True
                and compared["replay"].get("replay", 0) >= compared["replay"].get("flight", 1),
            "with another strap's host on the port, the second replay's processes were told the flight's and never reached it":
                same_told("again") and result["otherHostCentrals"] == 0 and compared["again"].get("sameOrder") is True,
            "each rate reached each replay's processes within a second of the flight's moment":
                all(each is not None and each <= 1.0 for each in result["ratesApart"].values()),
            "`end` stopped the flight's host each time, and nothing of the flight's Bluetooth was left running":
                all((result[ended].get("bluetooth") or {}).get("stopped") for ended in ("endedFirst", "ended"))
                and not any(running(pid) for pid in players + [result["recording"]["bluetooth"]["proxy"]] if pid),
        }
        say(f"the rates came {result['ratesApart']} s from the flight's moments at most")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if held(udid):                               # the watcher ends with it, and the proxy of a flight being recorded
            bluetooth_ended((held(udid).get("bluetooth") or {}).get("proxy"))
            hold(udid, None)
        if xctest.device(DEVICE)[1] == "Booted":
            if failed := as_found(udid, bundle, result):
                result["notPutBack"] = failed        # the lab's device left as the journey found it
        if host:                                     # the journey's own strap host
            with contextlib.suppress(OSError):
                os.kill(host, signal.SIGTERM)
            until(lambda: gone(host), 30, step=0.2)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["answeringAtTheEnd"] = answering(port)
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


# The audio journey's device as its flight begins: wired headphones in and the volume at half, which the fixture's music
# starts on; and as it is made between flight and replay, which `play` is to change: no headphones, louder, interrupted.
AUDIO_BEFORE = dict(headphones=dict(kind="wired"), interrupted=False, volume=50)
AUDIO_BETWEEN = dict(headphones=None, interrupted=True, volume=80)
# What is given during that flight with `attrapp audio`, each with the line of what the music is told that it waits for.
AUDIO_GIVEN = [(["interrupt"], "began, reason 0"), (["interrupt", "end", "--resume"], "played again true"),
               (["volume", "25"], "volume read 0.25"), (["headphones", "off"], "paused: the headphones went")]
# Its second round (--ambient): the music in the category Ambient, as a game's, begun on the speaker at half the volume
# with the switch off; between flight and replay Bluetooth headphones, louder and the switch on. During it the switch
# is put on and off again, which tells an app nothing (no line: it is waited for in what the audio's library kept), and
# Bluetooth headphones are connected and taken away.
AMBIENT_BEFORE = dict(headphones=None, interrupted=False, volume=50, silent=False)
AMBIENT_BETWEEN = dict(headphones=dict(kind="bluetooth", name="AirPods"), interrupted=False, volume=80, silent=True)
AMBIENT_GIVEN = [(["silent", "on"], None), (["silent", "off"], None),
                 (["headphones", "bluetooth"], "route changed, reason 1, out BluetoothA2DPOutput, was Speaker"),
                 (["headphones", "off"], "paused: the headphones went")]


def born(path):
    """When a file was made, on the Mac's clock."""
    return path.stat().st_birthtime


def kept_files(udid, program, since, before=None):
    """The files in which the audio's library kept what the processes of PROGRAM played (audio_device.py: played-PROGRAM-
    DATE-TIME-PID-N.wav), made from SINCE and before BEFORE on the Mac's clock: {pid: [path, …]} in the order each
    process made them."""
    import audio_device as audio
    found = {}
    for path in audio.recordings(audio.folder(udid)):
        parts = path.stem.split("-")
        if len(parts) < 6 or "-".join(parts[1:-4]) != program or not (parts[-2].isdigit() and parts[-1].isdigit()):
            continue
        if since <= born(path) and (before is None or born(path) < before):
            found.setdefault(int(parts[-2]), []).append(path)
    return {pid: sorted(paths, key=lambda path: int(path.stem.rsplit("-", 1)[1])) for pid, paths in found.items()}


def newest_process(files):
    """Of kept_files()'s FILES, the files of the process that made the newest, or []."""
    return max(files.values(), key=lambda paths: born(paths[-1])) if files else []


def kept_stretches(paths, active):
    """When each file of PATHS sounded, in seconds after ACTIVE on the Mac's clock, from its first 10 ms louder than
    silence to its last: [(from, to)]. A file begins with the first buffer that has sound, and the library writes on
    until a second of silence has passed (attrapp-audio.m); one that never sounded is left out."""
    import audio_device as audio
    stretches = []
    for path in paths:
        rate, samples = audio.samples_of(path)
        block = max(rate // 100, 1)
        loud = [index for index in range(0, len(samples), block)
                if audio.decibels(math.sqrt(sum(v * v for v in samples[index:index + block]) / len(samples[index:index + block]))) > audio.QUIET]
        if loud:
            start = born(path) - active
            stretches.append((round(start + loud[0] / rate, 2), round(start + min(loud[-1] + block, len(samples)) / rate, 2)))
    return stretches


def closed(path, after=1.0):
    """Whether the library has stopped writing PATH: it writes each buffer while a file is open."""
    return time.time() - path.stat().st_mtime >= after


def told_lines(said):
    """What the audio fixture's music was told (audio_device.py), as [(uptime, line)]. Whether the player still played
    as an interruption began is left out of its line: AVAudioPlayer pauses itself on the same notification, before or
    after the app's observer is told (audio-6, audio-8)."""
    music = (said or {}).get("music") or {}
    return [(at, re.sub(r", playing (true|false)$", "", line)) for at, line in zip(music.get("toldAt") or [], music.get("told") or [])]


def by_the_bridge(told, wrote):
    """TOLD, [(seconds after the app became active, line)], with the lines of the volume told after CoreSimulatorBridge
    wrote it timed from that write, WROTE seconds after the app became active (None: as they are). The bridge writes late
    on a busy Mac, in one run and not the other (audio.md, "Traps"), and the app hears of the volume only then."""
    if wrote is None:
        return told
    return [(round(at - wrote, 3), line) if line.startswith("volume ") and at >= wrote else (at, line) for at, line in told]


def told_apart(flown, again):
    """Each line of FLOWN, [(seconds after the app became active, line)], with the same occurrence of that line in AGAIN:
    [(line, its moment in FLOWN, in AGAIN or None)]."""
    seen, pairs = {}, []
    for at, line in flown:
        index = seen[line] = seen.get(line, -1) + 1
        found = [moment for moment, each in again if each == line]
        pairs.append((line, at, found[index] if index < len(found) else None))
    return pairs


def ambient_checks(result, kept, flown, again, sounded, flight_lines, replay_lines, given, library):
    """The audio journey's second round's checks (AMBIENT_GIVEN), by what its fixture was told and what the audio's
    library kept of its music: SOUNDED, [(from, to)] for the flight's process and the replay's (kept_stretches)."""
    at = [each["at"] for each in given]              # the flight's moments of its commands, as the replay gave them
    music = [(said or {}).get("music") or {} for said in (flown, again)]
    lines = {line for _, line in AMBIENT_GIVEN if line}
    flight_kept, replay_kept = sounded["flight"], sounded["replay"]
    apart = [abs(one - other) for flight_stretch, replay_stretch in zip(flight_kept, replay_kept)
             for one, other in zip(flight_stretch, replay_stretch)]
    result["keptApart"] = round(max(apart), 2) if apart and len(flight_kept) == len(replay_kept) else None
    told_ambient = "AVAudioSessionCategoryAmbient"
    return {
        "the flight began with the fixture's music in Ambient on the speaker, at half the volume, with the switch off": {
            key: result["before"].get(key) for key in AMBIENT_BEFORE} == AMBIENT_BEFORE and kept.get("audioState") == result["before"]
            and music[0].get("startedOut") == "Speaker" and music[0].get("category") == told_ambient
            and flight_lines[:2] == ["started true", "volume read 0.50"],
        "the switch silenced the flight's music within a second and let it play again within a second": len(at) == len(AMBIENT_GIVEN)
            and len(flight_kept) == 2 and -0.2 <= flight_kept[0][1] - at[0] <= 1.0 and -0.2 <= flight_kept[1][0] - at[1] <= 1.0,
        "the flight's app was told of the Bluetooth headphones coming and going, and paused": lines <= set(flight_lines)
            and "route changed, reason 2, out Speaker, was BluetoothA2DPOutput" in flight_lines,
        "the flight holds the four commands, and the replay gave each again": result["stopped"]["given"] == len(AMBIENT_GIVEN)
            and not result["stopped"]["notGiven"] and len(given) == len(AMBIENT_GIVEN)
            and all(each.get("operation") == "audio" and "error" not in each for each in given),
        "`play` gave the device the flight's speaker, volume and switch, over its own, and the audio's library":
            {key: result["between"].get(key) for key in AMBIENT_BETWEEN} == AMBIENT_BETWEEN
            and (result["played"].get("audioState") or {}).get("before") == result["between"]
            and library in (result["played"].get("libraries") or []),
        "the replay's app began in Ambient on the speaker at half the volume, as the flight's": music[1].get("startedOut") == "Speaker"
            and music[1].get("category") == told_ambient and replay_lines[:2] == ["started true", "volume read 0.50"],
        "the replay's app was told what the flight's was": sorted(replay_lines) == sorted(flight_lines),
        "each line came within a second of the flight's moment": result["toldApart"] is not None and result["toldApart"] <= 1.0,
        "the replay's music was silenced and played again as the flight's, each within a second": len(replay_kept) == 2
            and result["keptApart"] is not None and result["keptApart"] <= 1.0,
        "`end` gave the device its own audio back": result["afterEnd"] == result["between"],
    }


def audio_journey(label, fixture, ambient=False):
    """A flight of the audio fixture playing music from its start, begun with wired headphones in and the volume at
    half, during which its audio is interrupted and resumed, the volume turned down and the headphones taken out, each
    with `attrapp audio`, as a person gives them. Between flight and replay the device is given no headphones, a louder
    volume, an interruption and no audio library, and the flight is played into a new installation. Whether the
    replay's app began with the flight's headphones and volume and was told what the flight's was, each line within a
    second of the flight's moment, and whether `end` gave the device its own back. AMBIENT is the second round
    (AMBIENT_GIVEN): the silent switch and Bluetooth headphones, and the music silenced and playing again as the
    flight's, by what the audio's library kept."""
    import audio_device as audio
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = audio.fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, program = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    before, between, given_words = (AMBIENT_BEFORE, AMBIENT_BETWEEN, AMBIENT_GIVEN) if ambient else (AUDIO_BEFORE, AUDIO_BETWEEN, AUDIO_GIVEN)
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)),
                  audio=str(audio.newest().relative_to(ROOT)), round="ambient" if ambient else "wired", checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept, found, volumes = time.time(), asleep(), None, None

    def attrapp_audio(*words):
        """`attrapp audio DEVICE WORDS …` as a person gives it, which goes into the flight being recorded, if one is."""
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "audio", udid, *words], capture_output=True, text=True,
                              timeout=300)
        assert done.returncode == 0, f"attrapp audio {' '.join(words)} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}"

    def told_now():
        return [line for _, line in told_lines(audio.said(udid, bundle))]

    def settled(wanted):
        """The device's audio as WANTED, once CoreSimulatorBridge has written the volume and the switch, which it does
        late on a busy Mac (`flight-audio-10` read the volume before it was written)."""
        assert until(lambda: {key: audio_state(udid).get(key) for key in wanted} == wanted, 60), \
            f"the device's audio did not become {wanted}: {audio_state(udid)}"
        return audio_state(udid)
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask", notifications="ask")
        found = dict(audio_state(udid), hearing=audio.held(audio.folder(udid)))
        result["audioFound"] = found
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        result["permissionsBefore"] = set_permissions(udid, bundle, {"microphone": "grant"})
        # The device as the flight begins, which also puts the audio's library where its home screen gives it the apps.
        attrapp_audio("hear", "silence")
        attrapp_audio("interrupt", "end")
        attrapp_audio("headphones", "off" if ambient else "wired")
        if ambient:
            attrapp_audio("silent", "off")
        attrapp_audio("volume", str(before["volume"]))
        result["before"] = settled(before)
        volumes = None if ambient else Volumes(udid)  # what the bridge wrote of the volume, through flight and replay
        flight_since = time.time()
        result["recording"] = record(udid, bundle, arguments=["-music", "YES"] + (["-ambient", "YES"] if ambient else []))
        assert result["recording"]["active"], result["recording"]
        assert until(lambda: "started true" in told_now(), 60), "the fixture's music did not start"
        time.sleep(2.0)                              # a moment of music first, not a wait for a condition
        for words, line in given_words:
            attrapp_audio(*words)
            if line:
                assert until(lambda: line in told_now(), 30), f"the fixture was not told of `attrapp audio {' '.join(words)}`"
            elif words == ["silent", "on"]:          # the music kept no more: its file closed after a second of silence
                assert until(lambda: (lambda paths: len(paths) == 1 and closed(paths[-1]))(
                    newest_process(kept_files(udid, program, flight_since))), 30), "the switch did not silence the fixture's music"
            else:                                    # and kept again in a file of its own
                assert until(lambda: len(newest_process(kept_files(udid, program, flight_since))) == 2, 30), \
                    "the fixture's music did not play again when the switch went off"
            time.sleep(1.0)                          # and a moment after each
        flown = result["recorded"] = audio.said(udid, bundle)
        result["stopped"] = stop(udid, out / "flight")
        kept = json.loads((out / "flight" / "flight.json").read_text())
        # The device made otherwise for the replay, and the audio's library taken away, which `play` is to put back.
        if ambient:
            attrapp_audio("headphones", "bluetooth")
            attrapp_audio("silent", "on")
        attrapp_audio("volume", str(between["volume"]))
        if not ambient:
            attrapp_audio("interrupt")
        audio.unlink_library(udid)
        result["between"] = settled(between)
        replay_since = time.time()
        result["played"] = played = play(udid, out / "flight", fresh=True)
        assert until(lambda: given_words[-1][1] in told_now(), 60), "the replay's app was not told that the headphones went"
        time.sleep(1.0)                              # anything told after the last
        again = result["replayed"] = audio.said(udid, bundle)
        replay_active = next((each["uptime"] for each in written(udid, played["played"]) if each.get("event") == "active"), None)
        if ambient:                                  # what was kept of the replay's music, once its last file is closed
            until(lambda: (lambda paths: bool(paths) and closed(paths[-1]))(newest_process(kept_files(udid, program, replay_since))), 30)
            offset = time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW)
            sounded = result["keptSound"] = dict(
                flight=kept_stretches(newest_process(kept_files(udid, program, flight_since, replay_since)), kept["activeUptime"] + offset),
                replay=kept_stretches(newest_process(kept_files(udid, program, replay_since)), replay_active + offset))
        result["ended"] = end(udid, bundle)
        result["afterEnd"] = audio_state(udid)
        told = result["told"] = dict(flight=[(round(at - kept["activeUptime"], 3), line) for at, line in told_lines(flown)],
                                     replay=[(round(at - replay_active, 3), line) for at, line in told_lines(again)])
        if volumes:                                  # the volume's lines timed from when the bridge wrote it, in each
            writes, volumes = volumes.stop(), None
            lowered = int(next(words for words, _ in given_words if words[0] == "volume")[1])
            wrote = result["bridgeWrote"] = {name: next((round(at - active, 3) for at, volume in writes if volume == lowered and at > active), None)
                                             for name, active in (("flight", kept["activeUptime"]), ("replay", replay_active))}
            told = dict(flight=by_the_bridge(told["flight"], wrote["flight"]), replay=by_the_bridge(told["replay"], wrote["replay"]))
        pairs = told_apart(told["flight"], told["replay"])
        result["toldApart"] = round(max(abs(one - other) for _, one, other in pairs), 3) if pairs and all(
            other is not None for _, _, other in pairs) else None
        flight_lines, replay_lines = ([line for _, line in told[name]] for name in ("flight", "replay"))
        given = played["given"]["done"]
        if ambient:
            result["checks"] = ambient_checks(result, kept, flown, again, sounded, flight_lines, replay_lines, given, audio.LIBRARY)
        else:
            result["checks"] = {
                "the flight began with the fixture's music on wired headphones, at half the volume": {
                    key: result["before"].get(key) for key in AUDIO_BEFORE} == AUDIO_BEFORE and kept.get("audioState") == result["before"]
                    and (flown.get("music") or {}).get("startedOut") == "Headphones" and flight_lines[:2] == ["started true", "volume read 0.50"],
                "the flight's app was told of each command: interrupted, resumed, turned down, the headphones gone, and paused":
                    all(line in flight_lines for _, line in AUDIO_GIVEN)
                    and "route changed, reason 2, out Speaker, was Headphones" in flight_lines,
                "the flight holds the four commands, and the replay gave each again": result["stopped"]["given"] == len(AUDIO_GIVEN)
                    and not result["stopped"]["notGiven"] and len(given) == len(AUDIO_GIVEN) and all(each.get("operation") == "audio"
                                                                                                   and "error" not in each for each in given),
                "`play` gave the device the flight's headphones, volume and no interruption, over its own, and the audio's library":
                    {key: result["between"].get(key) for key in AUDIO_BETWEEN} == AUDIO_BETWEEN
                    and (played.get("audioState") or {}).get("before") == result["between"]
                    and audio.LIBRARY in ((played.get("libraries") or [])),
                "the replay's app began on wired headphones at half the volume, as the flight's": (again.get("music") or {}).get("startedOut")
                    == "Headphones" and replay_lines[:2] == ["started true", "volume read 0.50"],
                "the replay's app was told what the flight's was": sorted(replay_lines) == sorted(flight_lines),
                "each line came within a second of the flight's moment, the volume's of the bridge's write":
                    result["toldApart"] is not None and result["toldApart"] <= 1.0 and None not in result["bridgeWrote"].values(),
                "`end` gave the device its own audio back": result["afterEnd"] == result["between"],
            }
        result["sameOrder"] = replay_lines == flight_lines
        say(f"told the replay's app {len(replay_lines)} lines, the flight's {len(flight_lines)}, {result['toldApart']} s apart at most; "
            f"in the same order: {result['sameOrder']}")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if volumes:
            volumes.stop()
        if held(udid):
            hold(udid, None)
        if xctest.device(DEVICE)[1] == "Booted":
            if failed := as_found(udid, bundle, result):
                result["notPutBack"] = failed        # the lab's device left as the journey found it
            if found is not None:                    # and its audio as it was
                try:
                    set_audio_state(udid, found)
                    audio.keep(audio.folder(udid), found["hearing"])
                except (subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
                    result.setdefault("notPutBack", {})["audio"] = f"{type(error).__name__}: {error}"
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


class Snapshots:
    """What an app writes again and again into one file of its own, each time anew, read from a thread until stopped;
    the file is looked for again every two seconds, as a new installation has another container. Each is told apart from
    the last by STAMP, by default its "uptime"."""

    def __init__(self, udid, bundle, name, stamp=lambda said: said.get("uptime")):
        self.udid, self.bundle, self.name, self.stamp = udid, bundle, name, stamp
        self.found, self.done, self.path, self.looked = [], threading.Event(), None, 0.0
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def read(self):
        if time.time() - self.looked > 2.0:
            self.looked = time.time()
            found = xctest.simctl("get_app_container", self.udid, self.bundle, "data", limit=60)
            self.path = pathlib.Path(found.stdout.strip()) / "Documents" / self.name if found.returncode == 0 else None
        try:
            return json.loads(self.path.read_text()) if self.path else None
        except (OSError, ValueError):
            return None

    def run(self):
        last = None
        while not self.done.is_set():
            now = self.read()
            if isinstance(now, dict) and self.stamp(now) != last:
                last = self.stamp(now)
                self.found.append(now)
            self.done.wait(0.1)

    def stop(self):
        self.done.set()
        self.thread.join(30)
        return self.found


class Volumes(Snapshots):
    """Each volume CoreSimulatorBridge writes into the device's audio settings, as (seconds of uptime, percent), read
    from a thread until stopped: an app hears of the volume only once the bridge has written it."""

    def __init__(self, udid):
        import audio_device as audio
        self.settings = lambda: audio.settings(udid)
        super().__init__(udid, None, None)

    def run(self):
        last = None
        while not self.done.is_set():
            volume = (self.settings() or {}).get("sim_volume")
            if volume is not None and volume != last:
                last = volume
                self.found.append((round(time.clock_gettime(time.CLOCK_UPTIME_RAW), 3), volume))
            self.done.wait(0.1)


def moments(snapshots, steps, active):
    """For each step in turn, the seconds after ACTIVE of the first snapshot written after ACTIVE and after the last
    step's in which its test holds; None where none does, and the steps after it are looked for after the last found."""
    found, after = [], active
    for _, _, test in steps:
        moment = next((each["uptime"] for each in snapshots if each.get("uptime", 0) > after and test(each)), None)
        found.append(None if moment is None else round(moment - active, 2))
        after = moment if moment is not None else after
    return found


# What the motion journey gives during the flight: the words of the motion's own tour (motion_device.tour) that no
# flight had tried, after the flat it begins with; walking, running and a shake are the first journey's.
MOTION_TRIED = (["flat"], ["shake"], ["walk"], ["run"], ["none"])


def motion_journey(label, fixture):
    """A flight of the motion's fixture Moves begun lying flat, given each of motion's words that no flight had tried
    with `attrapp motion` as a person gives them, and Moves's reading of each waited for. Between flight and replay the
    device is given no motion and no motion library, and the flight is played into a new installation. Whether the
    replay's app began lying flat and read each in turn within a second and a half of the flight's moment, Moves
    writing what it reads twice a second, and whether `end` gave the device its own motion back."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = motion.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    tour = motion.tour(out)                          # writes the recording that `play` is given, into the evidence
    flat = tour[0]
    steps = [step for step in tour if step[0] not in MOTION_TRIED]
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)),
                  motion=str(motion.newest().relative_to(ROOT)), given=[" ".join(words) for words, _, _ in steps], checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept, found, collecting = time.time(), asleep(), None, None

    def attrapp_motion(*words):
        """`attrapp motion DEVICE WORDS …` as a person gives it, which goes into the flight being recorded, if one is."""
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "motion", udid, *words], capture_output=True, text=True,
                              timeout=300)
        assert done.returncode == 0, f"attrapp motion {' '.join(words)} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}"

    def reads(test):
        return test(motion.said(udid, bundle) or {})
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask", notifications="ask")
        found = motion.held(motion.folder(udid))
        result["motionFound"] = found
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        result["permissionsBefore"] = set_permissions(udid, bundle, {"motion": "grant"})
        # The device as the flight begins, which also puts the motion's library where its home screen gives it the apps.
        attrapp_motion("flat")
        collecting = Snapshots(udid, bundle, "moves.json")
        result["recording"] = record(udid, bundle)
        assert result["recording"]["active"], result["recording"]
        assert until(lambda: reads(flat[2]), 60), "the fixture did not read the phone lying flat"
        time.sleep(1.0)                              # a moment lying flat first, not a wait for a condition
        for words, meaning, test in steps:
            attrapp_motion(*words)
            assert until(lambda: reads(test), 60), f"the fixture did not read `attrapp motion {' '.join(words)}`: {meaning}"
            time.sleep(1.0)                          # and a moment after each
        flown = collecting.stop()
        result["stopped"] = stop(udid, out / "flight")
        kept = json.loads((out / "flight" / "flight.json").read_text())
        # The device given no motion for the replay, and the motion's library taken away, which `play` is to put back.
        attrapp_motion("none")
        motion.unlink_library(udid)
        result["between"] = motion.held(motion.folder(udid))
        collecting = Snapshots(udid, bundle, "moves.json")
        result["played"] = played = play(udid, out / "flight", fresh=True)
        until(lambda: reads(steps[-1][2]), 60)
        time.sleep(1.0)                              # anything written after the last
        again = collecting.stop()
        collecting = None
        replay_active = next((each["uptime"] for each in written(udid, played["played"]) if each.get("event") == "active"), None)
        result["ended"] = end(udid, bundle)
        result["afterEnd"] = motion.held(motion.folder(udid))
        result["snapshots"] = dict(flight=len(flown), replay=len(again))
        result["moments"] = dict(flight=moments(flown, steps, kept["activeUptime"]), replay=moments(again, steps, replay_active))
        first_replayed = next((each for each in again if each.get("uptime", 0) > (replay_active or 0) and each.get("gravity")), {})
        result["replayBeganWith"] = {key: first_replayed.get(key) for key in ("gravity", "attitude", "available")}
        pairs = list(zip(result["moments"]["flight"], result["moments"]["replay"]))
        result["apart"] = round(max(abs(one - other) for one, other in pairs), 2) if pairs and all(
            one is not None and other is not None for one, other in pairs) else None
        given = played["given"]["done"]
        result["checks"] = {
            "the flight's app read each command in turn": all(each is not None for each in result["moments"]["flight"]),
            "the flight holds the commands, and the replay gave each again": result["stopped"]["given"] == len(steps)
                and not result["stopped"]["notGiven"] and len(given) == len(steps)
                and all(each.get("operation") == "motion" and "error" not in each for each in given),
            "`play` gave the device the flight's motion and the motion's library, though it had neither":
                result["between"] is None and motion.LIBRARY in (played.get("libraries") or []),
            "the replay's app began lying flat, as the flight's": bool(first_replayed) and flat[2](first_replayed),
            "the replay's app read each in turn": all(each is not None for each in result["moments"]["replay"]),
            "each within a second and a half of the flight's moment": result["apart"] is not None and result["apart"] <= 1.5,
            "`end` gave the device its own motion back": result["afterEnd"] == result["between"],
        }
        say(f"read {sum(each is not None for each in result['moments']['replay'])} of {len(steps)} in the replay, "
            f"{result['apart']} s from the flight's moments at most")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if collecting:
            collecting.stop()
        if held(udid):
            hold(udid, None)
        if xctest.device(DEVICE)[1] == "Booted":
            if failed := as_found(udid, bundle, result):
                result["notPutBack"] = failed        # the lab's device left as the journey found it
            if found is not None:                    # and its motion as it was
                motion.keep(motion.folder(udid), found)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


def clock_steps(mac_zone):
    """The clock journey's steps: the clock's own tour (clock_device.tour) given to the whole device, without its
    fetches, and the Mac's clock and zone given back with `reset` at the end, after which the app is to show the real
    time the flight's app saw at that moment ("real")."""
    return [each for each in clock.tour(mac_zone) if not each.get("fetch")] + [dict(words=["reset"], expect=dict(zone=mac_zone), real=True)]


def clock_seen(said, active):
    """Seconds after ACTIVE at which the clock's fixture wrote SAID, by the uptime among the clocks it reads."""
    return said["readers"]["systemUptime"] - active


def clock_moments(snapshots, steps, active, frame):
    """For each of STEPS in turn, seconds after ACTIVE of the first snapshot after the last step's in which the app
    showed what the step expects (clock_device.checked), its counts grown since that snapshot's; for a step that is
    "real", with the Mac's time of the flight: FRAME, when the flight's app became active on the Mac's clock, on by as
    long as the app has been active, within three seconds. None where none did, and the next looked for after the last
    found."""
    found, after = [], 0.0
    # The process that became active at ACTIVE alone, by when it says it was launched: a replay's snapshots begin with
    # what the flight's app, which runs until `play` ends it, wrote meanwhile (`flight-clock-1`).
    first = next((said for said in snapshots if clock_seen(said, active) > 0), None)
    snapshots = [said for said in snapshots if first is not None and said.get("launched") == first.get("launched")]
    before = (snapshots[0].get("counts") if snapshots else None) or {}
    for planned in steps:
        def shows(said):
            seen = clock_seen(said, active)
            return seen > after and clock.checked(said, planned["expect"], before) and (
                not planned.get("real") or abs(said["readers"]["Date()"] - (frame + seen)) < 3)
        hit = next((said for said in snapshots if shows(said)), None)
        found.append(None if hit is None else round(clock_seen(hit, active), 2))
        if hit:
            after, before = clock_seen(hit, active), hit.get("counts") or {}
    return found


def clock_journey(label, fixture):
    """A flight of the clock's fixture Clock given the clock's own tour for the whole device, as `attrapp clock DEVICE`
    is typed, and the Mac's clock again with `reset`; each step waited for in what the app shows. Between flight and
    replay the device is given Sydney's zone and three days on, and the flight is played into a new installation.
    Whether the replay's app began on the flight's clock and showed each step in turn within a second and a half of the
    flight's moment, the Mac's time of the flight after `reset`, and whether `end` gave the device its own clock back."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = clock.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)),
                  clock=str(clock.newest().relative_to(ROOT)), checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept, found, collecting = time.time(), asleep(), None, None
    stamp = lambda said: (said.get("readers") or {}).get("systemUptime")

    def attrapp_clock(*words):
        """`attrapp clock DEVICE WORDS …` as a person gives it, which goes into the flight being recorded, if one is."""
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "clock", udid, *words], capture_output=True, text=True,
                              timeout=300)
        assert done.returncode == 0, f"attrapp clock {' '.join(words)} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}"
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask", notifications="ask")
        found = clock.held(udid)
        result["clockFound"] = found
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        # The Mac's clock as the flight begins, which also puts the clock's library where its home screen gives it the apps.
        attrapp_clock("reset")
        collecting = Snapshots(udid, bundle, "clock.json", stamp=stamp)
        result["recording"] = record(udid, bundle)
        assert result["recording"]["active"], result["recording"]
        assert until(lambda: clock.said(udid, bundle), 60), "the fixture wrote nothing of its clock"
        mac_zone = clock.said(udid, bundle)["timeZone"]["identifier"]
        steps = result["steps"] = clock_steps(mac_zone)
        time.sleep(1.0)                              # a moment first, not a wait for a condition
        for planned in steps:
            before = (clock.said(udid, bundle) or {}).get("counts", {})
            if planned.get("words"):
                attrapp_clock(*planned["words"])
            assert until(lambda: clock.checked(clock.said(udid, bundle), planned["expect"], before), 40), \
                f"the fixture did not show {' '.join(planned.get('words', [])) or 'what was to come by itself'}: {planned['expect']}"
            time.sleep(planned.get("then") or 1.0)   # the clock left to run, or a moment after each
        flown = collecting.stop()
        result["stopped"] = stop(udid, out / "flight")
        kept = json.loads((out / "flight" / "flight.json").read_text())
        frame = kept["activeUptime"] + time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW)
        flight_moments = clock_moments(flown, steps, kept["activeUptime"], frame)
        last = max([each for each in flight_moments if each is not None] or [30.0])
        # The device's clock made otherwise for the replay: what `play` gives the replay's app is to be the flight's.
        attrapp_clock("zone", "Australia/Sydney", "shift", "+3d")
        result["between"] = clock.held(udid)
        collecting = Snapshots(udid, bundle, "clock.json", stamp=stamp)
        result["played"] = played = play(udid, out / "flight", fresh=True)
        replay_active = next((each["uptime"] for each in written(udid, played["played"]) if each.get("event") == "active"), None)
        # Until the replay's app has written what it shows three seconds after the flight's last step.
        until(lambda: (lambda said: bool(said) and clock_seen(said, replay_active) > last + 3)(clock.said(udid, bundle)), 60)
        again = collecting.stop()
        collecting = None
        result["ended"] = end(udid, bundle)
        result["afterEnd"] = clock.held(udid)
        result["snapshots"] = dict(flight=len(flown), replay=len(again))
        (out / "snapshots.json").write_text(json.dumps(dict(flight=flown, replay=again)) + "\n")
        moments = result["moments"] = dict(flight=flight_moments, replay=clock_moments(again, steps, replay_active, frame))
        firsts = [next((said for said in snapshots if clock_seen(said, active) > 0), None)
                  for snapshots, active in ((flown, kept["activeUptime"]), (again, replay_active))]
        result["began"] = [None if said is None else dict(zone=said["timeZone"]["identifier"], seen=round(clock_seen(said, active), 2),
                                                          late=round(said["readers"]["Date()"] - frame - clock_seen(said, active), 2))
                           for said, active in zip(firsts, (kept["activeUptime"], replay_active))]
        pairs = list(zip(moments["flight"], moments["replay"]))
        result["apart"] = round(max(abs(one - other) for one, other in pairs), 2) if pairs and all(
            one is not None and other is not None for one, other in pairs) else None
        given = played["given"]["done"]
        result["checks"] = {
            "the flight's app showed each step in turn": all(each is not None for each in moments["flight"]),
            "the flight holds the commands, and the replay gave each again": result["stopped"]["given"] == sum(1 for each in steps if each.get("words"))
                and not result["stopped"]["notGiven"] and len(given) == result["stopped"]["given"]
                and all(each.get("operation") == "clock" and "error" not in each for each in given),
            "the replay's app began on the flight's clock, in the flight's zone": None not in result["began"]
                and result["began"][1]["zone"] == result["began"][0]["zone"] and abs(result["began"][1]["late"] - result["began"][0]["late"]) < 3,
            "the replay's app showed each step in turn": all(each is not None for each in moments["replay"]),
            "each within a second and a half of the flight's moment": result["apart"] is not None and result["apart"] <= 1.5,
            "`end` gave the device its own clock back": result["afterEnd"] == result["between"],
        }
        say(f"showed {sum(each is not None for each in moments['replay'])} of {len(steps)} steps in the replay, "
            f"{result['apart']} s from the flight's moments at most")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if collecting:
            collecting.stop()
        if held(udid):
            hold(udid, None)
        if xctest.device(DEVICE)[1] == "Booted":
            if failed := as_found(udid, bundle, result):
                result["notPutBack"] = failed        # the lab's device left as the journey found it
            try:                                     # and its clock the Mac's, as the lab's devices have it
                clock.change(udid, ["reset"], place=False)
            except (subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
                result.setdefault("notPutBack", {})["clock"] = f"{type(error).__name__}: {error}"
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


# The NFC journey's commands during its flight, after the poster was read: the field cleared, sessions made to end after
# NFC_SECONDS, Read tapped, Read tapped again, and that session cancelled. Between flight and replay sessions last
# NFC_BETWEEN seconds. CoreNFC's codes: 204, the first tag read; 201, the session's time up; 200, cancelled by the person.
NFC_SECONDS, NFC_BETWEEN = 5, 30
NFC_ENDS = [204, 201, 200]


def session_ends(said, active):
    """How each of the fixture's NFC sessions ended, in turn: [(seconds after ACTIVE, NFCError's code)]."""
    return [(round(at - active, 3), code) for at, code in (said or {}).get("sessionEnds") or []]


def nfc_journey(label, fixture):
    """A flight of the fixture opened with the poster near, which the session it begins once active reads, during which
    `attrapp nfc clear` takes the tag away, `seconds 5` makes the sessions begun after it end after five seconds, and
    Read is tapped twice: the first session ends after its time with no tag near, the second at `attrapp nfc cancel`.
    Between flight and replay the device is given no tag, sessions of 30 seconds and no NFC library, and the flight is
    played into a new installation. Whether the replay's app read the poster and its sessions ended as the flight's,
    with the same codes, each within a second of the flight's moment, and whether `end` gave the device its own NFC
    back."""
    import nfc_device as nfc
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)), checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept, found = time.time(), asleep(), None

    def attrapp_nfc(*words):
        """`attrapp nfc DEVICE WORDS …` as a person gives it, which goes into the flight being recorded, if one is."""
        done = subprocess.run([sys.executable, str(ROOT / "bin" / "attrapp"), "nfc", udid, *words], capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, f"attrapp nfc {' '.join(words)} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}"

    def ended(count, limit):
        return until(lambda: len((shown(udid, bundle) or {}).get("sessionEnds") or []) >= count, limit)

    def read_tapped(name):
        x, y = centre(shown(udid, bundle)["frames"]["read"])
        fingers(udid, out, name, tap(0, (x, y)))
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="services", alerts="ask", notifications="ask")
        found = nfc_held(udid)
        result["nfcFound"] = nfc_words(found)
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        # The device as the flight begins, which also puts NFC's library where its home screen gives it the apps.
        attrapp_nfc("clear")
        attrapp_nfc("seconds", "60")
        attrapp_nfc("present", "poster")
        result["before"] = nfc_words(nfc_held(udid))
        result["recording"] = record(udid, bundle)
        assert result["recording"]["active"], result["recording"]
        assert ended(1, 60), "the fixture's first session did not end"
        time.sleep(1.0)                              # a moment first, not a wait for a condition
        attrapp_nfc("clear")
        time.sleep(1.0)                              # nothing tells the app: a moment after each
        attrapp_nfc("seconds", str(NFC_SECONDS))
        time.sleep(1.0)
        read_tapped("read-1")
        assert ended(2, NFC_SECONDS + 30), "the session Read began did not end"
        time.sleep(1.0)
        read_tapped("read-2")
        time.sleep(1.0)                              # the session waits for a tag, which never comes
        attrapp_nfc("cancel")
        assert ended(3, 30), "the session Read began again was not cancelled"
        time.sleep(1.0)
        flown = result["recorded"] = shown(udid, bundle)
        result["stopped"] = stop(udid, out / "flight")
        kept = json.loads((out / "flight" / "flight.json").read_text())
        taps = [step["at"] for step in json.loads((out / "flight" / "touches.json").read_text()) if step["phase"] == "ended"]
        # The device made otherwise for the replay, and NFC's library taken away, which `play` is to put back.
        attrapp_nfc("seconds", str(NFC_BETWEEN))
        nfc.unlink_library(udid)
        result["between"] = nfc_words(nfc_held(udid))
        result["played"] = played = play(udid, out / "flight", fresh=True)
        ended(3, 60)
        time.sleep(1.0)                              # anything written after the last
        again = result["replayed"] = shown(udid, bundle)
        replay_active = next((each["uptime"] for each in written(udid, played["played"]) if each.get("event") == "active"), None)
        result["ended"] = end(udid, bundle)
        result["afterEnd"] = nfc_words(nfc_held(udid))
        ends = result["sessionEnds"] = dict(flight=session_ends(flown, kept["activeUptime"]), replay=session_ends(again, replay_active))
        given = played["given"]["done"]
        # The flight's own record of each command, which has its action: what the replay gave says its words alone.
        commands = [" ".join([each.get("action", ""), *each["what"]]) for each in json.loads((out / "flight" / "given.json").read_text())]
        at = {command: each["at"] for command, each in zip(commands, given)}
        apart = [abs(one[0] - other[0]) for one, other in zip(ends["flight"], ends["replay"])]
        result["apart"] = round(max(apart), 3) if apart and len(ends["flight"]) == len(ends["replay"]) else None
        result["taps"] = taps
        flight_codes, replay_codes = ([code for _, code in ends[name]] for name in ("flight", "replay"))
        result["checks"] = {
            "the flight's app read the poster as it opened": (flown.get("read") or {}).get("records") == POSTER and flight_codes[:1] == [204],
            "the flight's sessions ended as the commands said: with no tag after five seconds, then at the cancel":
                flight_codes == NFC_ENDS and len(taps) == 2 and NFC_SECONDS - 0.5 <= ends["flight"][1][0] - taps[0] <= NFC_SECONDS + 1.5
                and "cancel" in at and -0.2 <= ends["flight"][2][0] - at["cancel"] <= 1.0,
            "the flight holds the three commands, and the replay gave each again": result["stopped"]["given"] == 3
                and not result["stopped"]["notGiven"] and commands == ["clear", f"seconds {NFC_SECONDS}", "cancel"] and len(given) == 3
                and all(each.get("operation") == "nfc" and "error" not in each for each in given),
            "`play` gave the device the flight's poster and sessions of a minute, over its own, and NFC's library":
                result["between"] == dict(near=[], written=[], sessionSeconds=NFC_BETWEEN)
                and (played.get("nfc") or {}).get("flight") == result["before"] and (played.get("nfc") or {}).get("before") == result["between"]
                and nfc.LIBRARY in (played.get("libraries") or []),
            "the replay's app read the poster as it opened, as the flight's": (again.get("read") or {}).get("records") == POSTER,
            "the replay's sessions ended as the flight's, with the same codes": replay_codes == flight_codes,
            "each within a second of the flight's moment": result["apart"] is not None and result["apart"] <= 1.0,
            "`end` gave the device its own NFC back": result["afterEnd"] == result["between"],
        }
        say(f"sessions ended {flight_codes} in the flight and {replay_codes} in the replay, {result['apart']} s apart at most")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if held(udid):
            hold(udid, None)
        if xctest.device(DEVICE)[1] == "Booted":
            if failed := as_found(udid, bundle, result):
                result["notPutBack"] = failed        # the lab's device left as the journey found it
            if found is not None:                    # and its NFC as it was
                try:
                    set_nfc(udid, found)
                except (OSError, ValueError) as error:
                    result.setdefault("notPutBack", {})["nfc"] = f"{type(error).__name__}: {error}"
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
    return result


# The photos journey's commands come with `xcrun simctl`, as anybody gives them: the photo library allowed, which ends
# the app (simctl-photos-1), the app opened again, a picture added and then two more. PhotoKit told the fixture of a
# picture 0.05 to 4 s after the device's library had it on a quiet Mac (simctl-photos-2 to -4), and 29 s and not
# within 30 s in flight-photos-1, so each picture comes PHOTOS_AFTER seconds after the app was told of the one before,
# the journey waits up to PHOTOS_TOLD for PhotoKit, and the replay is timed by the library's own record of each
# picture. A replay's pictures come at the flight's moments, and PhotoKit may tell of two at once there.
PHOTOS_AFTER = 5.0
PHOTOS_TOLD = 90
# The device's photo library, which assetsd keeps: ZASSET's ZADDEDDATE is when it added each picture, in seconds since
# 2001 as Core Data keeps a date.
PHOTO_LIBRARY = "data/Media/PhotoData/Photos.sqlite"


def png(path, seed):
    """A picture of 64 by 64 pixels whose colours SEED makes, written to PATH as a PNG."""
    raw = b"".join(b"\x00" + b"".join(bytes(((x * 7 + y * 13 + seed * 31) % 256, (x * seed + y) % 256, (y * 3 + seed * 17) % 256))
                                     for x in range(64)) for y in range(64))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw))
                     + chunk(b"IEND", b""))
    return path


def photo_lines(udid, bundle):
    """What each process of the fixture opened with -photos YES wrote of the photo library, each in its own file
    (Documents/flight-PID.json): [(seconds of uptime, pid, PHAuthorizationStatus, how many pictures it may see or -1)],
    in turn."""
    container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
    found = []
    for path in sorted((pathlib.Path(container) / "Documents").glob("flight-*.json")) if container else []:
        try:
            said = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        found += [(line[0], said.get("pid"), line[1], line[2]) for line in said.get("photos") or [] if isinstance(line, list) and len(line) == 3]
    return sorted(found)


def pictures_told(lines, active):
    """Each time a process of the app saw more pictures than it had, in LINES (photo_lines): [(seconds after ACTIVE, how
    many more)]."""
    told, last = [], {}
    for uptime, pid, _, count in lines:
        if count >= 0 and last.get(pid, -1) >= 0 and count > last[pid]:
            told.append((round(uptime - active, 3), count - last[pid]))
        last[pid] = count
    return told


def library_added(udid, since, active):
    """The pictures the device's photo library added from SINCE (the Unix clock's) on, as its own database says:
    [(seconds after ACTIVE, the uptime clock's, the name it gave the file)], in turn; none where it has no library."""
    path = xctest.SIMULATORS / udid / PHOTO_LIBRARY
    if not path.exists():
        return []
    try:
        with contextlib.closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute("select ZADDEDDATE, ZFILENAME from ZASSET where ZADDEDDATE >= ? order by ZADDEDDATE", (since - REFERENCE_DATE,)).fetchall()
    except sqlite3.Error:
        return []
    offset = time.time() - time.clock_gettime(time.CLOCK_UPTIME_RAW)
    return [(round(added + REFERENCE_DATE - offset - active, 3), name) for added, name in rows]


def photos_seen(lines, ends, added, active):
    """What a run of the photos journey saw, in seconds after ACTIVE, from its processes' LINES (photo_lines), their
    ENDS (process_ends) and the pictures the library ADDED (library_added): how the first process began and ended, when
    the second began and how, when the app was told of more pictures and how many, each how long after the library had
    the last of them, and when the library added each."""
    pids = list(dict.fromkeys(pid for _, pid, _, _ in lines))
    first, second = ([line for line in lines if line[1] == pid] for pid in (pids + [None, None])[:2])
    ended = ends.get(pids[0]) if pids else None
    told = pictures_told(lines, active)
    moments = [at for at, _ in added]
    return dict(processes=len(pids), began=list(first[0][2:]) if first else None, endedAt=ended["at"] if ended else None,
                how=ended["how"] if ended else None, reopenedAt=round(second[0][0] - active, 3) if second else None,
                reopened=list(second[0][2:]) if second else None, told=told,
                heardAfter=[round(at - max(moment for moment in moments if moment <= at), 3) if any(moment <= at for moment in moments) else None
                            for at, _ in told],
                added=moments)


def photos_journey(label, fixture):
    """A flight of the fixture opened with -photos YES and no answer for the photo library, during which `xcrun simctl
    privacy` allows the library, which ends the app, `simctl launch` opens it again, and `simctl addmedia` adds a
    picture and then two, as anybody gives them; the flight takes them from the simctl stand-in's journal. Between
    flight and replay the device is given a yes for the library, which keeps the flight's pictures, and the flight is
    played into a new installation. Whether the replay's app began with no answer, was ended by the grant and opened
    again allowed, and was told of the three pictures, as the flight's was; whether the grant's end, the opening and
    each picture in the library came within a second of the flight's moment; and whether `end` gave the device its own
    answer back. The device boots with the copies of the frameworks' daemons a light device has, assetsd among
    them (empty_device.lazy_copies), without which `simctl addmedia` fails (simctl-photos-1)."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    insert = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {each.name for each in insert.iterdir()} if insert.is_dir() else set()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), build=str(newest().relative_to(ROOT)), checks={})
    if held(udid):                                   # a run that stopped half way leaves its flight in the lab's device
        result["leftByAnEarlierRun"] = held(udid)["id"]
        hold(udid, None)
    began, slept, found = time.time(), asleep(), None
    (out / "pictures").mkdir()
    pictures = [png(out / "pictures" / f"{name}.png", seed) for seed, name in enumerate(("one", "two", "three"), 1)]

    def as_anybody(*words):
        """`xcrun simctl WORDS …` through the simctl stand-in on PATH, whose journal the flight takes it from."""
        done = subprocess.run(["xcrun", "simctl", *words], capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, f"simctl {words[0]} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}"

    def told(count):
        result.setdefault("loads", []).append(round(os.getloadavg()[0]))
        return until(lambda: sum(more for _, more in pictures_told(photo_lines(udid, bundle), 0)) >= count, PHOTOS_TOLD)
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=True, lazy="copies", alerts="ask", notifications="ask")
        xctest.simctl("uninstall", udid, bundle, limit=300)
        done = xctest.simctl("install", udid, str(app), limit=300)
        assert done.returncode == 0, f"install exited {done.returncode}: {done.stderr.strip()[:300]}"
        net.clear(net.folder(udid))
        net.command(udid, "off")                     # as a journey that stopped half way may have left it on
        found = permissions(udid, bundle)
        xctest.simctl("privacy", udid, "reset", "photos", bundle, limit=300)
        result["before"] = permissions(udid, bundle)
        result["recording"] = record(udid, bundle, arguments=["-photos", "YES"])
        assert result["recording"]["active"], result["recording"]
        assert until(lambda: photo_lines(udid, bundle), 60), "the app wrote nothing of the photo library"
        first = photo_lines(udid, bundle)[0][1]
        time.sleep(1.0)                              # a moment first, not a wait for a condition
        as_anybody("privacy", udid, "grant", "photos", bundle)
        assert until(lambda: first in process_ends(udid, bundle, began, 0), 30), "the grant did not end the app"
        time.sleep(1.0)
        as_anybody("launch", udid, bundle, "-photos", "YES")
        assert until(lambda: any(status == 3 for _, _, status, _ in photo_lines(udid, bundle)), 60), "the app opened again was not allowed"
        time.sleep(2.0)
        as_anybody("addmedia", udid, str(pictures[0]))
        assert told(1), "the app was not told of the picture"
        time.sleep(PHOTOS_AFTER)
        as_anybody("addmedia", udid, *map(str, pictures[1:]))
        assert told(3), "the app was not told of the two pictures"
        time.sleep(1.0)                              # anything written after the last
        flown = result["recorded"] = photo_lines(udid, bundle)
        result["stopped"] = stop(udid, out / "flight")
        kept = json.loads((out / "flight" / "flight.json").read_text())
        flight_seen = photos_seen(flown, process_ends(udid, bundle, began, kept["activeUptime"]), library_added(udid, began, kept["activeUptime"]),
                                  kept["activeUptime"])
        # The device given a yes for the library, which `play` is to take away, as the flight began with none.
        xctest.simctl("privacy", udid, "grant", "photos", bundle, limit=300)
        result["between"] = permissions(udid, bundle)
        replay_since = time.time()
        result["played"] = played = play(udid, out / "flight", fresh=True)
        told(3)
        time.sleep(1.0)                              # anything written after the last
        again = result["replayed"] = photo_lines(udid, bundle)
        replay_active = next((each["uptime"] for each in written(udid, played["played"]) if each.get("event") == "active"), None)
        replay_pids = {pid for _, pid, _, _ in again}
        replay_ends = {pid: each for pid, each in process_ends(udid, bundle, replay_since, replay_active).items() if pid in replay_pids}
        replay_seen = photos_seen(again, replay_ends, library_added(udid, replay_since, replay_active), replay_active)
        result["seen"] = dict(flight=flight_seen, replay=replay_seen)
        result["ended"] = end(udid, bundle)
        result["afterEnd"] = permissions(udid, bundle)
        moments = [[seen["endedAt"], seen["reopenedAt"], *seen["added"]] for seen in (flight_seen, replay_seen)]
        apart = [abs(one - other) for one, other in zip(*moments) if one is not None and other is not None]
        result["apart"] = round(max(apart), 3) if len(apart) == 5 and len(moments[0]) == len(moments[1]) else None
        given = played["given"]["done"]
        commands = [each.get("command") for each in json.loads((out / "flight" / "given.json").read_text())]
        kept_pictures = sorted(path.name for path in (out / "flight" / "given").iterdir()) if (out / "flight" / "given").is_dir() else []
        increments = [[more for _, more in seen["told"]] for seen in (flight_seen, replay_seen)]
        tcc = "OS_REASON_TCC | Access to service kTCCServicePhotos changed"
        result["checks"] = {
            "the flight's app began with no answer for the photo library, and the grant ended it":
                flight_seen["began"] == [0, -1] and tcc in (flight_seen["how"] or ""),
            "opened again with `simctl launch`, it was allowed and told of one picture and then two":
                flight_seen["processes"] == 2 and (flight_seen["reopened"] or [None])[0] == 3 and increments[0] == [1, 2],
            "the flight holds its four commands and three pictures, and the replay gave each again": result["stopped"]["given"] == 4
                and not result["stopped"]["notGiven"] and commands == ["privacy", "launch", "addmedia", "addmedia"] and len(kept_pictures) == 3
                and len(given) == 4 and all(each.get("operation") == "simctl" and "error" not in each for each in given),
            "`play` took the device's yes for the library away, as the flight began with none":
                result["between"].get("photos") == "grant" and replay_seen["began"] == [0, -1],
            "the replay's app was ended by the grant and opened again allowed, as the flight's":
                replay_seen["processes"] == 2 and replay_seen["how"] == flight_seen["how"] and (replay_seen["reopened"] or [None])[0] == 3,
            "the replay's app was told of the three pictures, as the flight's": sum(increments[1]) == sum(increments[0]) == 3,
            "the grant's end, the opening and each picture in the library came within a second of the flight's moment":
                result["apart"] is not None and result["apart"] <= 1.0,
            "`end` gave the device its own answer back": result["afterEnd"] == result["between"],
        }
        say(f"told of {increments[0]} pictures in the flight and {increments[1]} in the replay, {result['apart']} s apart at most; "
            f"PhotoKit told the app {flight_seen['heardAfter']} and {replay_seen['heardAfter']} s after the library had them, at a "
            f"load of {result['loads']}")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
        result["stoppedBy"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stoppedBy"])
    finally:
        if held(udid):
            hold(udid, None)
        if xctest.device(DEVICE)[1] == "Booted":
            if failed := as_found(udid, bundle, result):
                result["notPutBack"] = failed        # the lab's device left as the journey found it
            if found is not None:                    # and the app's answers as they were
                try:
                    set_permissions(udid, bundle, found)
                except (subprocess.SubprocessError, OSError, RuntimeError) as error:
                    result.setdefault("notPutBack", {})["permissions"] = f"{type(error).__name__}: {error}"
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        for name in ({each.name for each in insert.iterdir()} if insert.is_dir() else set()) - linked_before:
            (insert / name).unlink(missing_ok=True)  # the libraries this journey put there, not the device's
        result["secondsUp"] = round(time.time() - began, 1)
        result["macSlept"] = slept_since(slept)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result["passed"] = bool(result["checks"]) and all(result["checks"].values()) and "stoppedBy" not in result
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        for name, ok in result["checks"].items():
            say("ok  " if ok else "FAIL", name)
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json{slept_words(result['macSlept'])}")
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
        if arguments[:1] == ["crash"] and len(arguments) in (3, 4, 5):
            fault = next((each.split("=", 1)[1] for each in arguments[3:] if each.startswith("--fault=")), "trap")
            if fault not in FAULTS:
                raise ValueError(f"--fault is one of {', '.join(FAULTS)}")
            reopened = next(((each.split("=", 1) + ["launch"])[1] for each in arguments[3:] if each.split("=", 1)[0] == "--again"), None)
            if reopened not in (None, "launch", "url", "icon"):
                raise ValueError("--again opens the app again with simctl's launch, --again=url with a URL of its scheme and --again=icon with "
                                 "a tap on its icon")
            raise SystemExit(0 if crash(arguments[1], arguments[2], fault, again=reopened)["passed"] else 1)
        if arguments[:1] == ["again"] and len(arguments) == 3:
            raise SystemExit(0 if again(arguments[1], arguments[2])["passed"] else 1)
        if arguments[:1] == ["real"] and len(arguments) == 2:
            raise SystemExit(0 if real(arguments[1])["passed"] else 1)
        if arguments[:1] == ["camera"] and len(arguments) in (3, 4, 5) and set(arguments[3:]) <= {"--film"} | {
                each for each in arguments[3:] if each.startswith("--port=")}:
            port = next((int(each.split("=", 1)[1]) for each in arguments[3:] if each.startswith("--port=")), CAMERA_PORT)
            raise SystemExit(0 if camera_journey(arguments[1], arguments[2], port, film="--film" in arguments[3:])["passed"] else 1)
        if arguments[:1] == ["bluetooth"] and len(arguments) in (3, 4):
            port = next((int(each.split("=", 1)[1]) for each in arguments[3:] if each.startswith("--port=")), BLUETOOTH_PORT)
            raise SystemExit(0 if bluetooth_journey(arguments[1], arguments[2], port)["passed"] else 1)
        if arguments[:1] == ["audio"] and len(arguments) in (3, 4) and set(arguments[3:]) <= {"--ambient"}:
            raise SystemExit(0 if audio_journey(arguments[1], arguments[2], ambient="--ambient" in arguments[3:])["passed"] else 1)
        if arguments[:1] == ["motion"] and len(arguments) == 3:
            raise SystemExit(0 if motion_journey(arguments[1], arguments[2])["passed"] else 1)
        if arguments[:1] == ["nfc"] and len(arguments) == 3:
            raise SystemExit(0 if nfc_journey(arguments[1], arguments[2])["passed"] else 1)
        if arguments[:1] == ["clock"] and len(arguments) == 3:
            raise SystemExit(0 if clock_journey(arguments[1], arguments[2])["passed"] else 1)
        if arguments[:1] == ["photos"] and len(arguments) == 3:
            raise SystemExit(0 if photos_journey(arguments[1], arguments[2])["passed"] else 1)
        if arguments[:1] in (["record"], ["stop"], ["play"], ["end"]) and len(arguments) >= 3:
            print(json.dumps(command(arguments[1], arguments[0], arguments[2:]), indent=1, default=str))
            return
    except ValueError as error:
        raise SystemExit(f"flight: {error}") from error
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
