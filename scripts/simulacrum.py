#!/usr/bin/env python3
"""attrapp's commands: settings, light devices, the simctl stand-in, health, the monitor and the rest, and the
preview's, where this copy of attrapp has the preview."""
import argparse
import importlib
import json
from pathlib import Path
import subprocess
import sys
import time

try:                                                 # the preview stays in the lab's own repository
    from preview_app import DEFAULT_DRIVER, detect, inspect_app, prepare
    import preview_session as session
except ImportError:
    session = None
import settings


def stand_in(name):
    """A stand-in's module (camera, studio, state, clock, …), which is in experiments/, with the device tool it uses
    in device/ beside it on the path."""
    for folder in ("device", "experiments"):
        place = str(Path(__file__).resolve().parent.parent / folder)
        if place not in sys.path:
            sys.path.insert(0, place)
    return importlib.import_module(name)


def presentation_options(parser, defaults=False):
    parser.add_argument("--device", default=settings.value("device") if defaults else None)
    parser.add_argument("--mode", choices=("phone", "borderless", "desktop"), default=settings.value("mode") if defaults else None)
    parser.add_argument("--orientation", choices=("portrait", "landscape"), default=settings.value("orientation") if defaults else None)
    parser.add_argument("--appearance", choices=("light", "dark"), help="Without it the app follows the Mac's appearance")


def preview_commands(commands):
    """The preview's commands: preparing a build, running it as a Mac process and talking to it."""
    for name in ("inspect", "prepare", "convert", "run"):
        command = commands.add_parser(name, help="Prepare only (alias)" if name == "convert" else None)
        command.add_argument("app", type=Path)
        command.add_argument("--backend", choices=("auto", "native", "catalyst"), default="auto",
                             help="Auto selects by Mach-O platform; explicit choices require a matching build")
        command.add_argument("--main-app-only", action="store_true", help="Explicitly omit extensions, Watch apps, App Clips and test plugins")
        if name == "inspect":
            continue
        command.add_argument("--label", default="app-" + time.strftime("%Y%m%d-%H%M%S"))
        command.add_argument("--profile", type=Path, default=settings.path("profile"),
                             help="Native: wildcard development profile containing this Mac")
        command.add_argument("--identity", default=settings.value("identity"), help="Native: matching developer signing identity SHA-1")
        command.add_argument("--driver", type=Path, default=DEFAULT_DRIVER,
                             help="Driver for new native packages or Catalyst runs; existing native wrappers use their embedded copy")
        if name == "run":
            command.add_argument("--converted", action="store_true", help="Compatibility flag; prepared bundles are now detected automatically")
            command.add_argument("--seconds", type=int, default=settings.value("seconds"))
            command.add_argument("--app-env", action="append", default=[], metavar="KEY=VALUE",
                                 help="Explicit app fixture environment on either backend, or a driver switch "
                                      "(SIMULACRUM_DEVICE_CHROME=0, SIMULACRUM_PHONE_PARITY=0); recorded in launch evidence")
            presentation_options(command, defaults=True)
    for name in ("command", "status", "stop", "presentation", "rotate", "capture"):
        command = commands.add_parser(name)
        command.add_argument("label", help="Run label, independent of backend")
        if name == "command":
            command.add_argument("json", help='Driver JSON, for example: {"operation":"click","x":0.5,"y":0.4}')
        if name in ("presentation", "rotate", "capture"):
            command.add_argument("--id", help="Optional result name, unique within this run")
        if name == "presentation":
            presentation_options(command)
    command = commands.add_parser("input", help="Inspect/focus/edit UIKit fields or dispatch app-local AppKit keys")
    command.add_argument("label")
    command.add_argument("action", choices=("inspect", "focus", "key", "select", "delete", "dismiss", "marked", "unmark"))
    command.add_argument("--id")
    command.add_argument("--index", type=int, default=0)
    command.add_argument("--key", choices=("text", "backspace", "return", "tab", "escape", "left", "right"), default="text")
    command.add_argument("--text")
    command.add_argument("--modifier", choices=("command", "shift", "option", "control"), action="append", default=[])
    command.add_argument("--start", type=int, default=0, help="UTF-16 selection offset")
    command.add_argument("--length", type=int, default=0, help="UTF-16 selection length")
    command = commands.add_parser("keyboard", help="Keyboard frame, UIKit guide and SwiftUI avoidance preview; no iOS software keyboard")
    command.add_argument("label")
    layout = command.add_mutually_exclusive_group(required=True)
    layout.add_argument("--height", type=float, help="Points; 0 hides the preview and disables automatic layout")
    layout.add_argument("--auto", action="store_true", help="Follow text focus: 336 pt portrait, 210 pt landscape; approximate fixtures")
    command.add_argument("--id")
    command = commands.add_parser("notify", help="Inject a local notification delegate scenario; no APNs or OS lifecycle")
    command.add_argument("label")
    command.add_argument("--scenario", choices=("inspect", "foreground", "tap", "action", "reply", "background", "status"), default="inspect")
    command.add_argument("--payload", type=Path, help="JSON object file, up to 4096 UTF-8 bytes")
    command.add_argument("--action", dest="action_identifier")
    command.add_argument("--text", help="Reply text")
    command.add_argument("--event-id", help="Unique event ID, or an existing one for status")
    command.add_argument("--id", help="Unique command result ID")


def arguments(argv=None):
    parser = argparse.ArgumentParser(prog=Path(sys.argv[0]).name, description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    if session:
        preview_commands(commands)
    command = commands.add_parser("setup", help="Put attrapp in place on this Mac, as the README's Quick start does by hand: link the "
                                                "command, put the xcrun stand-in on, have new iPhones boot almost empty, and say what "
                                                "stands in the way. It writes into no shell file")
    command.add_argument("--directory", help="Where the command and the stand-in go; ~/.local/bin unless given")
    command = commands.add_parser("settings", help="Show the settings, or record one for this Mac in settings.local.json")
    command.add_argument("name", nargs="?", help="For example device, or simctl.override")
    command.add_argument("value", nargs="?")
    command = commands.add_parser("light", help="Make a shut-down Simulator device boot light, whoever boots it, or a whole Simulator again")
    command.add_argument("device", help="UDID or name")
    command.add_argument("level", nargs="?", choices=("slim", "empty", "off"),
                         help="slim: a real Simulator with 168 background jobs off; empty: almost nothing of iOS, for an "
                              "iPhone on iOS 27.2; off: as it was. Without it, what the device is now")
    command = commands.add_parser("simctl", help="Let `xcrun simctl` start previews instead of Simulators, and see what was asked of it")
    command.add_argument("action", choices=("status", "install", "on", "off", "uninstall", "calls"),
                         help="install puts an xcrun stand-in on PATH; on and off set simctl.override; "
                              "calls shows what the journal holds of the calls that reached the stand-in, "
                              "and what CoreSimulator's own log says went around it")
    command.add_argument("--directory", type=Path, help="Where the stand-in goes; ~/.local/bin unless given")
    command.add_argument("--hours", type=float, default=24, help="calls: how far back to look")
    command.add_argument("--last", type=int, default=30, help="calls: how many of the latest calls to list")
    command = commands.add_parser("monitor", help="A page of what each Simulator that runs on this Mac weighs, and what runs in it")
    command.add_argument("--port", type=int, default=8766, help="Where the page is served on 127.0.0.1")
    command.add_argument("--snapshot", type=Path, help="Write one weighing to this page instead of serving one that keeps up")
    command = commands.add_parser("processes", help="What each process of a device or of CoreSimulator on the Mac is, and why it runs "
                                                    "(TODO T57): the catalog as JSON, or as a page")
    command.add_argument("--page", type=Path, help="Write the catalog to this page instead of printing it")
    command = commands.add_parser("camera", help="What attrapp's camera shows an app in a Simulator (TODO T42): serve it, or change it "
                                                 "while apps look, and give a light device's apps the camera")
    command.add_argument("action", choices=("serve", "show", "on", "off"),
                         help="serve runs the camera host of the newest build/camera-* until it is stopped; show changes what a "
                              "running host shows; on DEVICE puts the camera into every app that light device opens from now on, and "
                              "starts a host showing the pattern where none runs; off DEVICE takes it out again")
    command.add_argument("source", nargs="?",
                         help="serve and show: pattern (unless given), qr:TEXT, ean13:DIGITS, code128:TEXT, aztec:TEXT, pdf417:TEXT, "
                              "text:TEXT, image:PATH, video:PATH, screen:UDID (another Simulator's screen) or webcam (the Mac's camera; "
                              "macOS asks first). on and off: the UDID or name of a booted device")
    command.add_argument("--position", choices=("both", "back", "front"), default="both", help="show: which of the cameras")
    command.add_argument("--port", type=int, default=5820, help="Where the host serves on 127.0.0.1")
    command = commands.add_parser("health", help="How attrapp gets on, on this Mac, for whoever set it up: what the stand-in's journal and "
                                                 "CoreSimulator's log show, as findings with what to do about each")
    command.add_argument("--hours", type=float, default=168.0, help="How far back to look; a week unless given")
    command.add_argument("--report", action="store_true", help="Print what may leave the Mac instead: counts, versions and words from fixed lists, "
                                                               "no path, name or command line. Nothing is sent")
    command.add_argument("--bundle", nargs="?", const="", metavar="FOLDER",
                         help="Put everything behind the findings into one zip instead, for a person you hand it to: the findings, the report, the "
                              "journal's calls, CoreSimulator's log, the devices and this copy's version. On the Desktop unless a folder is given. "
                              "It holds command lines, folders and names, so it is not for a GitHub issue. Nothing is sent")
    command.add_argument("--send", action="store_true",
                         help="With --bundle: send the bundle to the project's collector, where only the project's maintainer reads it, "
                              "for 30 days, and print the code to name it by in an issue. Whoever types it says yes to this one")
    command.add_argument("--directory", help="Where the stand-in is; ~/.local/bin unless given")
    command = commands.add_parser("update", help="Bring this copy of attrapp up to date with the repository it was cloned from, once the "
                                                 "new commit's unit tests pass on this Mac; `attrapp settings update.auto true` has it done "
                                                 "once a day")
    which = command.add_mutually_exclusive_group()
    which.add_argument("--check", action="store_true", help="Only say whether a newer one is out and what it brings")
    which.add_argument("--back", action="store_true", help="Return to the commit this copy had before its last update")
    which.add_argument("--settle", action="store_true", help=argparse.SUPPRESS)          # run by an update as the new code
    command = commands.add_parser("stats", help="How attrapp did on this Mac in the last seven days, drawn at a terminal, and the weekly "
                                                "report that goes to the project where `attrapp settings stats.send true` was said: "
                                                "whether it goes, where to, and what the last one held")
    command.add_argument("--send", action="store_true", help="Send one now: what `attrapp health --report` prints")
    command.add_argument("--json", action="store_true", help="The setting, the address and the last report as JSON, as an agent or a "
                                                             "pipe gets them anyway")
    commands.add_parser("daily", help="What the daily job runs: an update where update.auto is on, the weekly report where "
                                      "stats.send is on, each only when it is due")
    command = commands.add_parser("recorder", help="Who made, booted, shut down and deleted each Simulator device on this Mac, and why it "
                                                   "went around attrapp, from CoreSimulator's own log as it is written; "
                                                   "`attrapp settings simctl.recorder true` keeps it running")
    command.add_argument("action", nargs="?", choices=("status", "run"), default="status",
                         help="status: whether it runs, and what it recorded in the hours; run: the recorder itself, which its launch agent runs")
    command.add_argument("--hours", type=float, default=24, help="status: how far back to look")
    command.add_argument("--last", type=int, default=30, help="status: how many of the latest records to list")
    command = commands.add_parser("studio", help="A notification for an app in a booted device, changed on a page while it is on the "
                                                 "device's screen (TODO T43)")
    command.add_argument("device", help="UDID or name of a booted device")
    command.add_argument("bundle", help="The app's bundle identifier")
    command.add_argument("--port", type=int, default=8767, help="Where the page is served on 127.0.0.1")
    command.add_argument("--window", action="store_true", help="Open the studio's window on the Mac as well, which shows the device's own "
                                                               "surfaces; closing it ends the command")
    command = commands.add_parser("state", help="The phone's state in a booted Simulator device: the battery, Low Power Mode, heat, a "
                                                "memory warning, and a full disk for one app (TODO T47). Without WHAT, what the "
                                                "device holds now")
    command.add_argument("device", help="UDID or name of a booted device")
    command.add_argument("what", nargs="*", help="battery PERCENT [unplugged|charging|full], battery none, lowpower on|off, "
                                                 "thermal nominal|fair|serious|critical, memory-warning. An app sees the battery only "
                                                 "with attrapp's library in it (experiments/state_device.py). Or, by itself: disk BUNDLE "
                                                 "full, disk BUNDLE free BYTES (4M, 512K), disk BUNDLE normal: that app's data on a small "
                                                 "disk of its own that really is full, or has that much left, and back on the Mac's "
                                                 "(experiments/disk_device.py); give it back with normal when done")
    command = commands.add_parser("clock", help="The clock and the time zone that the apps in a booted Simulator device are told (TODO "
                                                "T51). Without WHAT, what the device holds now")
    command.add_argument("device", help="UDID or name of a booted device")
    command.add_argument("what", nargs="*", help="now 2027-03-28T01:59:50 (the clock shows that), shift +1d or -90m (moved by that much: "
                                                 "s, m, h, d, w), rate 60 (that many times as fast; 0 stops it), zone Europe/Stockholm (zone "
                                                 "mac for the Mac's), reset (the Mac's clock and zone again); any of them, in turn. Timers "
                                                 "and animations keep real time. An app is told the clock only with attrapp's clock library "
                                                 "in it, which this puts into every app that an attrapp device opens from then on "
                                                 "(experiments/clock_device.py)")
    command.add_argument("--app", help="Only the app with this bundle identifier")
    command = commands.add_parser("phone", help="A real phone as the camera, microphone, motion and position of the apps in a Simulator "
                                                "device (TODO T54): a page for the phone's own browser, served over https on this Mac's "
                                                "network until stopped (experiments/phone_device.py)")
    command.add_argument("device", help="UDID or name of a Simulator device; the apps it opens from then on get the phone")
    command.add_argument("--port", type=int, default=5891, help="Where the page is served, on the Mac's network")
    command.add_argument("--address", help="The Mac's address as the phone reaches it; the one its traffic leaves by unless given")
    command = commands.add_parser("motion", help="The phone's motion for the apps in a Simulator device, which has no motion sensors "
                                                 "(TODO T50): tilted, turned, walking, steps, floors, height, a shake. Without WHAT, what "
                                                 "the device holds now")
    command.add_argument("device", help="UDID or name of a Simulator device; a shake needs it booted")
    # REMAINDER, so that walk's --pace and play's --loop reach the motion's own words.
    command.add_argument("what", nargs=argparse.REMAINDER, help="flat, tilt PITCH [ROLL], heading DEGREES, turn DPS, walk [--pace SPM], "
                                                                "run [--pace SPM], cycle, drive, still, steps N, floors UP [DOWN], height "
                                                                "METRES, ground METRES, shake, play FILE [--loop], none; any of them, in "
                                                                "turn. An app is told the motion only with attrapp's motion library in "
                                                                "it, which this puts into every app that an attrapp device opens from then "
                                                                "on; a shake is UIKit's own and needs nothing in the app "
                                                                "(experiments/motion_device.py)")
    command = commands.add_parser("nfc", help="NFC for the apps in a booted Simulator device (TODO T52): tags put near it, which an "
                                              "app's reader sessions read and write as on a phone")
    command.add_argument("device", help="UDID or name of a booted device")
    command.add_argument("action", choices=("present", "remove", "cancel", "seconds", "show", "clear"),
                         help="present TAG …: these tags near and no other, each a file as in experiments/nfc/tags or its name there, "
                              "url:… or text:…. remove: no tag near. cancel: what the sheet's Cancel does to the session that runs. "
                              "seconds N: how long a session lasts before it times out (60 unless set). show: the tags near, what was "
                              "written to them and how each session ended. clear: all of that forgotten. An app has NFC only with "
                              "attrapp's NFC library in it, which present puts into every app that an attrapp device opens from then "
                              "on, and is refused a session that its build's entitlement does not name, as on a phone "
                              "(experiments/nfc_device.py)")
    command.add_argument("what", nargs="*", help="present: the tags. seconds: the number")
    command = commands.add_parser("audio", help="The microphone and the speaker of the apps in a Simulator device (TODO T49): what "
                                                "they hear, set from the Mac, what they played, kept as WAV files, an interruption "
                                                "as a phone call makes one, the device's volume and silent switch, and wired "
                                                "or Bluetooth headphones. Without WHAT, "
                                                "what is set now")
    command.add_argument("device", help="UDID or name of a Simulator device")
    # REMAINDER, so that a level such as -20 and --once, --voice and --last reach the audio's own words.
    command.add_argument("what", nargs=argparse.REMAINDER, help="hear tone HZ [LEVEL], hear noise [LEVEL], hear silence, hear file PATH "
                                                                "[LEVEL] [--once], hear say TEXT [--voice NAME], played [--last], interrupt "
                                                                "[--reason default|mic-muted|route-disconnected|N], interrupt end [--resume], "
                                                                "volume PERCENT, silent on|off (these two in a running device), headphones "
                                                                "wired|bluetooth [--name NAME]|off. An app hears "
                                                                "this only with attrapp's audio library in it, which each of these puts into "
                                                                "every app that an attrapp device opens from then on; without it an app in a "
                                                                "Simulator records the Mac's microphone (experiments/audio_device.py)")
    command = commands.add_parser("network",help="An app's network in a booted Simulator device (TODO T48): every http and https request "
                                                  "as CFNetwork itself records it, and answered by rule: an answer changed while the app "
                                                  "shows the old one, a recording played back, a bad network")
    command.add_argument("device", help="UDID or name of a booted device")
    command.add_argument("action", choices=("on", "off", "har", "answer", "bad", "pass", "play", "rules", "clear", "kind"),
                         help="on and off: CFNetwork's recording in the device. har: what was recorded and what the rules answered, as "
                              "an HTTP archive. answer URL: these requests get the status, headers and body given here, with no server. "
                              "bad offline|timeout|dns|lost|refused|tls|slow [URL]: they fail as URLSession fails with such a network, or "
                              "with slow get the real answer later and at a rate; without URL, every request. pass URL: an exception to "
                              "a wider rule. play FILE: each request in that archive is answered from it. rules: what holds now. "
                              "clear [NUMBER …]: rules taken away, all or those. The newest rule for a request wins, and a rule can be "
                              "changed while the app runs. kind [wifi|cellular|wired] [expensive] [constrained], kind offline "
                              "[loopback], kind mac, kind none: what the network is, as NWPathMonitor and URLSession tell the app; "
                              "offline leaves 127.0.0.1 reachable unless loopback is said; without a word, what the device holds. An "
                              "app is recorded, follows the rules and is told the kind only with attrapp's network library in it "
                              "(experiments/network_device.py). A web view's loads are recorded and follow the rules through WebKit's "
                              "own inspector, by a host on the Mac that on, each rule and the kind start and off ends "
                              "(experiments/webinspector_device.py)")
    command.add_argument("what", nargs="*", help="answer and pass: the URL, where * stands for any run of characters. bad: the kind, then "
                                                 "a URL if not all. play: the archive, as har prints it. clear: rule numbers. kind: its words")
    command.add_argument("--app", help="har: only this bundle identifier's requests. A rule or a kind: only for the app with this bundle "
                                       "identifier")
    command.add_argument("--last", default="10m", help="har: how far back, as `log show --last` takes it")
    command.add_argument("--minutes", type=int, default=60, help="on: how long the recording stays on")
    command.add_argument("--megabytes", type=float, default=1.0, help="on: how much of a body is kept; a longer one is cut there, and is "
                                                                     "not played back")
    command.add_argument("--method", help="answer: only requests with this method")
    command.add_argument("--status", type=int, default=200, help="answer: the status")
    command.add_argument("--header", action="append", default=[], metavar="'NAME: VALUE'", help="answer: a header of the answer; may be repeated")
    command.add_argument("--body", help="answer: the body, as text")
    command.add_argument("--body-file", help="answer: a file with the body")
    command.add_argument("--after", type=float, help="answer, bad: seconds to wait first. A timeout without it takes as long as the request allows")
    command.add_argument("--rate", type=float, help="answer, bad slow: bytes a second for the body")
    command.add_argument("--only", action="store_true", help="play: the archive is the whole network; a request it does not hold fails as "
                                                             "with no connection")
    command.add_argument("--continued", action="store_true", help="play: an app opened again goes on with the answers after those its "
                                                                  "last process was given, as one session; without it each process of the "
                                                                  "app begins at the archive's first")
    command = commands.add_parser("flight", help="A flight recorder for an app in a booted Simulator device (TODO T55): a session of it "
                                                 "written down, its touches, its network and its clock, and played into a new "
                                                 "installation so that what happened happens again")
    command.add_argument("device", help="UDID or name of a booted device")
    command.add_argument("action", choices=("record", "stop", "play", "end"),
                         help="record BUNDLE [ARGUMENT …]: the flight begun, the network's recording on, and the app opened again with "
                              "the arguments; --minutes=N for how long the recording stays on, --env=NAME=VALUE for a variable of the app's "
                              "environment, which play gives it again. stop FOLDER: the flight ended and written "
                              "to that new folder, with a copy of the app, and the Mac's crash report when a fault ended it. "
                              "play FOLDER: the flight played into the app, its network from "
                              "the flight alone, its clock set to when the flight began (not with --real-clock), the device's memory of "
                              "a hardware keyboard made the flight's, its touches and keys sent to the device as a finger and a keyboard "
                              "send them; --fresh installs the flight's copy of the app first. end BUNDLE: what play left for the app "
                              "taken away, its rules and its clock, and the device's memory of a hardware keyboard given back. An app's "
                              "touches are written down only with attrapp's flight library in it, which record puts into every app that "
                              "an attrapp device opens from then on, and every touch and key the device is given by a watcher in it "
                              "(experiments/flight_device.py)")
    # REMAINDER, so that the app's own arguments, which begin with a dash, reach it.
    command.add_argument("what", nargs=argparse.REMAINDER, help="record: the bundle identifier, then the app's arguments. stop and play: "
                                                                "the folder. end: the bundle identifier")
    return parser.parse_args(argv)


def interaction_request(args):
    request = {"operation": "input" if args.operation in ("input", "keyboard") else "notification"}
    if args.id:
        request["id"] = args.id
    if args.operation == "keyboard":
        if args.auto:
            request.update(action="layout-auto")
            return request
        import math
        if not math.isfinite(args.height) or not 0 <= args.height <= 600:
            raise ValueError("Keyboard height must be 0–600 points")
        request.update(action="layout", height=args.height)
    elif args.operation == "input":
        request["action"] = args.action
        if args.action == "focus":
            request["index"] = args.index
        elif args.action == "key":
            if args.key == "text" and not args.text:
                raise ValueError("Text keys require --text")
            request.update(key=args.key, modifiers=args.modifier)
            if args.text is not None:
                request["text"] = args.text
        elif args.action == "select":
            request.update(start=args.start, length=args.length)
        elif args.action == "marked":
            if args.text is None:
                raise ValueError("Marked text requires --text")
            request["text"] = args.text
    else:
        request["scenario"] = args.scenario
        if args.event_id:
            request["eventID"] = args.event_id
        if args.scenario == "status" and not args.event_id:
            raise ValueError("Notification status requires --event-id")
        if args.scenario not in ("inspect", "status"):
            if args.payload is None:
                raise ValueError("Notification scenarios require --payload JSON_FILE")
            data = args.payload.read_bytes()
            if len(data) > 4096:
                raise ValueError("Notification payload exceeds 4096 UTF-8 bytes")
            payload = json.loads(data)
            if not isinstance(payload, dict):
                raise ValueError("Notification payload must be a JSON object")
            request["payload"] = payload
        if args.scenario in ("action", "reply"):
            if not args.action_identifier:
                raise ValueError("Action and reply scenarios require --action IDENTIFIER")
            request["actionIdentifier"] = args.action_identifier
        if args.scenario == "reply":
            if args.text is None:
                raise ValueError("Reply scenarios require --text")
            request["text"] = args.text
    return request


def main():
    args = arguments()
    began = time.clock_gettime(time.CLOCK_UPTIME_RAW)  # when a command began, which a flight being recorded times it by
    if args.operation != "daily" and not getattr(args, "settle", False) and (args.operation, getattr(args, "action", None)) != ("recorder", "run"):
        import stats
        stats.count(args.operation)                   # by name only, for the weekly report where it is sent
    if args.operation == "settings":
        if args.value is not None:
            settings.store(args.name, args.value)
        result = settings.value(args.name) if args.name else settings.load()
        if args.value is not None and args.name in ("update.auto", "stats.send"):
            import daily
            result = {args.name: result, "dailyJob": daily.sync()}       # the job is there while either is on
        elif args.value is not None and args.name == "simctl.recorder":
            import recorder
            result = {args.name: result, "recorderJob": recorder.sync()}
    elif args.operation == "setup":
        import set_up
        result = set_up.setup(args.directory)
    elif args.operation == "update":
        import update
        result = (update.check() if args.check else update.back() if args.back else update.settled() if args.settle else update.update())
    elif args.operation == "stats":
        import stats
        if not (args.send or args.json) and sys.stdout.isatty():
            import board
            print(board.draw())                       # for a person at a terminal; an agent, a pipe and --json get JSON
            return
        result = stats.send() if args.send else stats.status()
    elif args.operation == "daily":
        import daily
        result = daily.run()
    elif args.operation == "recorder":
        import recorder
        result = recorder.run() if args.action == "run" else recorder.status(args.hours, args.last)
    elif args.operation == "light":
        import simctl
        result = simctl.make_light(args.device, args.level)
    elif args.operation == "monitor":
        import monitor
        if not args.snapshot:
            return monitor.serve(args.port)
        result = dict(page=monitor.snapshot(args.snapshot))
    elif args.operation == "processes":
        import processes
        result = dict(page=processes.page(args.page)) if args.page else processes.catalog()
    elif args.operation == "camera":
        camera_device = stand_in("camera_device")
        if args.action == "serve":
            return camera_device.serve_newest(args.source or "pattern", args.port)
        if args.action in ("on", "off"):
            try:
                if not args.source:
                    raise ValueError(f"{args.action} takes the UDID or name of a booted device")
                result = camera_device.turn(stand_in("state_device").booted(args.source), args.action == "on", args.port)
            except (ValueError, RuntimeError, OSError) as error:
                raise SystemExit(f"attrapp camera: {error}") from error
        else:
            result = camera_device.show(args.source or "pattern", args.position, args.port)
    elif args.operation == "studio":
        studio_device = stand_in("studio_device")
        return studio_device.serve_newest(args.device, args.bundle, args.port, args.window)
    elif args.operation == "state":
        state_device = stand_in("state_device")
        try:
            result = state_device.change(args.device, args.what)
        except (ValueError, RuntimeError) as error:
            raise SystemExit(f"attrapp state: {error}") from error
    elif args.operation == "clock":
        clock_device = stand_in("clock_device")
        try:
            result = clock_device.change(args.device, args.what, app=args.app)
        except (ValueError, RuntimeError) as error:
            raise SystemExit(f"attrapp clock: {error}") from error
    elif args.operation == "phone":
        phone_device = stand_in("phone_device")
        try:
            return phone_device.serve(args.device, args.port, address_given=args.address)
        except (ValueError, RuntimeError, OSError, AssertionError) as error:
            raise SystemExit(f"attrapp phone: {error}") from error
    elif args.operation == "motion":
        motion_device = stand_in("motion_device")
        try:
            result = motion_device.change(args.device, args.what)
        except (ValueError, RuntimeError, OSError) as error:
            raise SystemExit(f"attrapp motion: {error}") from error
    elif args.operation == "nfc":
        nfc_device = stand_in("nfc_device")
        try:
            result = nfc_device.command(args.device, args.action, args.what)
        except (ValueError, RuntimeError) as error:
            raise SystemExit(f"attrapp nfc: {error}") from error
    elif args.operation == "audio":
        audio_device = stand_in("audio_device")
        try:
            result = audio_device.change(args.device, args.what)
        except (ValueError, RuntimeError, OSError) as error:
            raise SystemExit(f"attrapp audio: {error}") from error
    elif args.operation == "network":
        network_device, state_device = stand_in("network_device"), stand_in("state_device")
        try:
            udid = state_device.booted(args.device)
            result = network_device.command(udid, args.action, args.what, app=args.app, last=args.last, minutes=args.minutes, method=args.method,
                                            status=args.status, headers=args.header, body=args.body, body_file=args.body_file, after=args.after,
                                            rate=args.rate, only=args.only, megabytes=args.megabytes, continued=args.continued)
        except (ValueError, RuntimeError) as error:
            raise SystemExit(f"attrapp network: {error}") from error
    elif args.operation == "flight":
        flight_device = stand_in("flight_device")
        try:
            result = flight_device.command(args.device, args.action, args.what)
        except (ValueError, RuntimeError, OSError) as error:
            raise SystemExit(f"attrapp flight: {error}") from error
    elif args.operation == "health":
        import health
        if args.bundle is not None:
            result = health.bundle(args.hours, args.directory, args.bundle or None)
            if args.send:
                import stats
                sent = stats.send_bundle(result["file"], (result.get("attrapp") or {}).get("commit"))
                result.update(sent=sent, next=sent.get("next") or f"It was not sent: {sent.get('why')}")
            elif sys.stdout.isatty():
                subprocess.run(["open", "-R", result["file"]], check=False)          # shown in Finder, to be dragged into a chat
        elif args.send:
            raise SystemExit("attrapp health: --send sends a bundle, as `attrapp health --bundle --send`")
        else:
            result = health.report(args.hours, args.directory) if args.report else health.findings(args.hours, args.directory)
    elif args.operation == "simctl":
        import simctl
        if args.action == "calls":
            import journal
            result = journal.summary(args.hours, args.last, served=list(simctl.shared_device.HOSTS))
            # The journal has what came through the stand-in; CoreSimulator's own log has what went around it.
            result["coreSimulator"] = journal.around(args.hours, simctl.on_path_since(args.directory))
        else:
            result = simctl.manage(args.action, args.directory)
    elif args.operation in ("status", "stop"):
        result = getattr(session, args.operation)(args.label)
    elif args.operation in ("command", "presentation", "rotate", "capture", "input", "keyboard", "notify"):
        if args.operation in ("input", "keyboard", "notify"):
            request = interaction_request(args)
        elif args.operation == "command":
            request = json.loads(args.json)
        else:
            request = dict(operation="snapshot" if args.operation == "capture" else args.operation)
            if args.id:
                request["id"] = args.id
            if args.operation == "presentation":
                request.update({key: getattr(args, key) for key in ("device", "mode", "orientation", "appearance") if getattr(args, key)})
        result = session.command(args.label, request)
        print(json.dumps(result, indent=2))
        if "error" in result:
            raise SystemExit(1)
        return
    else:
        app = detect(args.app, args.backend)
        if args.operation == "inspect":
            result = inspect_app(app, args.main_app_only)
        else:
            session.validate_label(args.label)
            if args.operation == "run":
                args.app_env = session.with_settings(args.app_env)
                session.app_environment(args.app_env)
                if not 30 <= args.seconds <= 3600:
                    raise ValueError("Preview duration must be between 30 and 3600 seconds")
                if session.run_directory(args.label).exists():
                    raise ValueError("Choose a fresh run label")
                if args.converted and not app.prepared:
                    raise ValueError("--converted requires an already prepared bundle")
            app = prepare(app, args.label, args.main_app_only, args.profile, args.identity, args.driver.resolve())
            result = dict(app=str(app.app), backend=app.backend, prepared=True)
            if args.operation == "run":
                print(json.dumps(result), flush=True)
                session.run(app, args.label, args.driver.resolve(), args.seconds, args.device, args.mode, args.orientation, args.app_env,
                            appearance=args.appearance)
                return
    if args.operation in ("state", "clock", "motion", "nfc", "audio"):
        # What an app is told, changed while a flight of it is recorded in the device, goes into the flight (TODO T55).
        import flight_device
        try:
            flight_device.given(args.device, args.operation, dict(what=list(args.what), action=getattr(args, "action", None),
                                                                  app=getattr(args, "app", None)), began)
        except (OSError, ValueError) as error:
            print(f"attrapp {args.operation}: done, but the flight being recorded did not get it: {error}", file=sys.stderr)
    if args.operation == "camera" and result.get("ok"):
        # The camera's host is the Mac's: what it shows from now on goes into each flight whose app's camera asks it.
        import flight_device
        try:
            flight_device.given_camera(args.port, dict(what=[args.source or "pattern"], position=args.position), began)
        except (OSError, ValueError) as error:
            print(f"attrapp camera: shown, but a flight being recorded did not get it: {error}", file=sys.stderr)
    print(json.dumps(result, indent=2))


def entry():
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    entry()
