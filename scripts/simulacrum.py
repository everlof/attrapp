#!/usr/bin/env python3
"""attrapp's commands: settings, light devices, the simctl stand-in, health, the monitor and the rest, and the
preview's, where this copy of attrapp has the preview."""
import argparse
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
    command = commands.add_parser("camera", help="What attrapp's camera shows an app in a Simulator (TODO T42): serve it, or change it "
                                                 "while apps look")
    command.add_argument("action", choices=("serve", "show"),
                         help="serve runs the camera host of the newest build/camera-* until it is stopped; show changes what a "
                              "running host shows")
    command.add_argument("source", nargs="?", default="pattern",
                         help="pattern, qr:TEXT, ean13:DIGITS, code128:TEXT, aztec:TEXT, pdf417:TEXT, text:TEXT, image:PATH, "
                              "video:PATH, screen:UDID (another Simulator's screen) or webcam (the Mac's camera; macOS asks first)")
    command.add_argument("--position", choices=("both", "back", "front"), default="both", help="show: which of the cameras")
    command.add_argument("--port", type=int, default=5820, help="Where the host serves on 127.0.0.1")
    command = commands.add_parser("health", help="How attrapp gets on, on this Mac, for whoever set it up: what the stand-in's journal and "
                                                 "CoreSimulator's log show, as findings with what to do about each")
    command.add_argument("--hours", type=float, default=168.0, help="How far back to look; a week unless given")
    command.add_argument("--report", action="store_true", help="Print what may leave the Mac instead: counts, versions and words from fixed lists, "
                                                               "no path, name or command line. Nothing is sent")
    command.add_argument("--directory", help="Where the stand-in is; ~/.local/bin unless given")
    command = commands.add_parser("studio", help="A notification for an app in a booted device, changed on a page while it is on the "
                                                 "device's screen (TODO T43)")
    command.add_argument("device", help="UDID or name of a booted device")
    command.add_argument("bundle", help="The app's bundle identifier")
    command.add_argument("--port", type=int, default=8767, help="Where the page is served on 127.0.0.1")
    command.add_argument("--window", action="store_true", help="Open the studio's window on the Mac as well, which shows the device's own "
                                                               "surfaces; closing it ends the command")
    command = commands.add_parser("state", help="The phone's state in a booted Simulator device: the battery, Low Power Mode, heat, a "
                                                "memory warning (TODO T47). Without WHAT, what the device holds now")
    command.add_argument("device", help="UDID or name of a booted device")
    command.add_argument("what", nargs="*", help="battery PERCENT [unplugged|charging|full], battery none, lowpower on|off, "
                                                 "thermal nominal|fair|serious|critical, memory-warning. An app sees the battery only "
                                                 "with attrapp's library in it (experiments/state_device.py)")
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
    if args.operation == "settings":
        if args.value is not None:
            settings.store(args.name, args.value)
        result = settings.value(args.name) if args.name else settings.load()
    elif args.operation == "light":
        import simctl
        result = simctl.make_light(args.device, args.level)
    elif args.operation == "monitor":
        import monitor
        if not args.snapshot:
            return monitor.serve(args.port)
        result = dict(page=monitor.snapshot(args.snapshot))
    elif args.operation == "camera":
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "experiments"))
        import camera_device
        if args.action == "serve":
            return camera_device.serve_newest(args.source, args.port)
        result = camera_device.show(args.source, args.position, args.port)
    elif args.operation == "studio":
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "experiments"))
        import studio_device
        return studio_device.serve_newest(args.device, args.bundle, args.port, args.window)
    elif args.operation == "state":
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "experiments"))
        import state_device
        try:
            result = state_device.change(args.device, args.what)
        except (ValueError, RuntimeError) as error:
            raise SystemExit(f"attrapp state: {error}") from error
    elif args.operation == "health":
        import health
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
