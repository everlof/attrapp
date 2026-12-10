#!/usr/bin/env python3
"""A notification that is changed while it is on the screen, seen as the device shows it (TODO T43).

    studio_device.py build LABEL            attrapp's notification tool (experiments/studio/notify-tool.m) for the iOS
                                            Simulator, with the two entitlements it needs, into build/studio-LABEL.
                                            Boots nothing
    studio_device.py describe BUILD         the tool of build BUILD asked, outside any device, whether this iOS has the
                                            classes and methods it uses. Boots nothing
    studio_device.py run LABEL BUILD FIXTURE MODE
                                            boot the lab's device in MODE (slim: with SpringBoard; empty: the almost-empty
                                            device with notifications), install FIXTURE's Signals app (a build of
                                            experiments/signals), allow its notifications as Settings does, open it, and
                                            in turn: a notification; the same identifier with other words while it is on;
                                            the app's banner style set to persistent and a notification that is waited
                                            on; it changed; it withdrawn. A picture after each, the tool's answers, the
                                            device's log and its weight go to evidence/LABEL; the device is shut down
    studio_device.py serve BUILD DEVICE BUNDLE [--port=8767] [--window=LABEL]
                                            the page on http://127.0.0.1:PORT/ for a device that is booted: a
                                            notification for the app BUNDLE edited on the left; on the right the banner
                                            as the device last showed it, and its screen (studio_page.py). With --window
                                            the studio's window of that build is opened as well, and closing it ends
                                            this. Boots nothing
    studio_device.py demo LABEL BUILD FIXTURE [--port=8767] [--leverans=FIXTURE --library=LABEL] [--weigh=SECONDS]
                                              [--window=LABEL [--window-arguments=A,B]]
                                            boot the lab's almost-empty device with notifications, install and open
                                            FIXTURE's Signals app as `run` does, and serve the page for it until this is
                                            stopped; then the device is shut down. Its weight after the boot and at the
                                            end go to evidence/LABEL. With --leverans and --library, liveactivitiesd and
                                            chronod are on, the home-screen process loads that build of the studio's
                                            library, and the Leverans app of that fixture (experiments/studio/leverans)
                                            is installed and opened with a Live Activity started. With --weigh the
                                            device is weighed that often while it is up, every process a line of
                                            evidence/LABEL/weights.ndjson. With --window the studio's window of that
                                            build is opened, and closing it ends the demo; --window-arguments are
                                            the window's own (--behind,--picture=FILE,--after=20 to check it with
                                            nobody at the Mac)
    studio_device.py window LABEL           the studio as a window on the Mac (experiments/studio/window.swift), which
                                            shows the device's own surfaces, into build/window-LABEL/Studio.app.
                                            Boots nothing
    studio_device.py library LABEL          the studio's library for the home-screen process (experiments/studio/
                                            livehost.m), which hosts Live Activities, into build/livehost-LABEL.
                                            Boots nothing

The tool runs in the device by `simctl spawn`. It makes the request a push makes, as CoreSimulatorBridge does for
`simctl push`, but with the identifier it is given, which is what APNs does with apns-collapse-id: a notification
with an identifier the server has replaces that one. The banner style is the app's own setting, as in Settings.
The two lab devices are "SIMULACRUM XCTEST" (slim) and "SIMULACRUM XCTEST EMPTY" (empty); each `run` boots one of
them.
"""
import json
import pathlib
import plistlib
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path[:0] = [str(HERE / "audit"), str(HERE.parent / "device")]       # the device tool, for studio_page
import ask_uikit                                    # the runtime, and how a tool runs against it outside a device
import xctest_device as xctest                      # the lab's devices and how they are booted, weighed and shut down

ROOT = xctest.ROOT
TOOL = "notify-tool"
SIGNALS = "dev.scratch.simulacrum.signals"
LEVERANS = "dev.scratch.simulacrum.leverans"
# Live Activities (TODO T43): liveactivitiesd keeps an app's activities and tells the home screen of them, and chronod
# has the app's widget extension make their views. Both start by themselves on a phone, and are left on as they are.
ACTIVITY_JOBS = ("com.apple.liveactivitiesd", "com.apple.chronod")
SETTLED = 1500                                      # MB: under it the device has let chronod's extensions go
# What the tool needs: the bridge's entitlement for handing the server a push for any app, and Settings' for changing
# an app's notification settings (the bridge and Settings.app have them in their binaries' __entitlements sections).
ENTITLEMENTS = {"com.apple.private.usernotifications.notification-simulator": True,
                "com.apple.private.usernotifications.settings": ["read", "write"]}
PROCESSES = ("Signals", "usernotificationsd", "SpringBoard", "homescreen", "notify-tool")
# Where SpringBoard's "Allow" is in its question about notifications on an iPhone 18 Pro, from the top left of the
# screen (evidence/signals-slim-1/asked.png).
ALLOW = (0.684, 0.593)


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def build(label):
    folder = ROOT / "build" / f"studio-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    (folder / "entitlements.plist").write_bytes(plistlib.dumps(ENTITLEMENTS, fmt=plistlib.FMT_XML))
    made = subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc",
                           "-Wall", "-Werror", "-framework", "Foundation", "-framework", "UserNotifications",
                           f"-Wl,-sectcreate,__TEXT,__entitlements,{folder / 'entitlements.plist'}",
                           str(HERE / "studio" / f"{TOOL}.m"), "-o", str(folder / TOOL)], capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr)
    say(f"clang exited {made.returncode}; build/studio-{label}")
    return made.returncode


def build_library(label):
    folder = ROOT / "build" / f"livehost-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc",
                           "-Wall", "-Werror", "-dynamiclib", "-framework", "UIKit", "-framework", "Foundation", "-framework", "QuartzCore", "-framework", "CoreGraphics",
                           "-framework", "IOSurface", str(HERE / "studio" / "livehost.m"), "-o", str(folder / "livehost.dylib")], capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr)
    say(f"clang exited {made.returncode}; build/livehost-{label}")
    return made.returncode


def build_window(label):
    folder = ROOT / "build" / f"window-{label}"
    contents = folder / "Studio.app" / "Contents"
    (contents / "MacOS").mkdir(parents=True)             # a label is used once
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "Studio", "CFBundleDisplayName": "Studio", "CFBundleIdentifier": "dev.scratch.simulacrum.studio", "CFBundleExecutable": "Studio",
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": label, "CFBundleVersion": "1", "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True, "NSPrincipalClass": "NSApplication"}, fmt=plistlib.FMT_XML))
    made = subprocess.run(["/usr/bin/xcrun", "swiftc", "-O", "-swift-version", "5", "-target", "arm64-apple-macos14.0",
                           str(HERE / "studio" / "window.swift"), "-o", str(contents / "MacOS" / "Studio")], capture_output=True, text=True, timeout=1800)
    (folder / "build.txt").write_text(made.stdout + made.stderr)
    say(f"swiftc exited {made.returncode}; build/window-{label}")
    return made.returncode


def window(label):
    path = ROOT / "build" / f"window-{label}" / "Studio.app/Contents/MacOS/Studio"
    assert path.exists(), f"build/window-{label} has no Studio.app; run `window {label}` first"
    return path


def opener(label, *arguments):
    """What opens the studio's window of that build once the server listens, with those arguments more: closing the
    window then ends the server, as stopping it from outside does, and whoever booted the device for it shuts the
    device down."""
    program = window(label)

    def open_window(address):
        shown = subprocess.Popen([str(program), f"--server={address}", *arguments])
        threading.Thread(target=lambda: (shown.wait(), signal.raise_signal(signal.SIGTERM)), daemon=True).start()
    return open_window


def built(label):
    path = ROOT / "build" / f"studio-{label}" / TOOL
    assert path.exists(), f"build/studio-{label} has no {TOOL}; run `build` first"
    return path


def serve_newest(device, bundle, port=8767, shown=False):
    """`attrapp studio`: the page, with the tool of the newest build, until it is stopped; with `shown`, the newest
    build of the window as well, and until that is closed."""
    tools = sorted((ROOT / "build").glob(f"studio-*/{TOOL}"), key=lambda path: path.stat().st_mtime)
    assert tools, "no notification tool is built; run `python3 experiments/studio_device.py build LABEL` first"
    ready = None
    if shown:
        windows = sorted((ROOT / "build").glob("window-*/Studio.app"), key=lambda path: path.stat().st_mtime)
        assert windows, "no window is built; run `python3 experiments/studio_device.py window LABEL` first"
        ready = opener(windows[-1].parent.name.partition("-")[2])
        signal.signal(signal.SIGTERM, interrupted)
    import studio_page
    return studio_page.serve(tools[-1], device, bundle, port, ready=ready)


def describe(label):
    """The tool outside any device, against the runtime's frameworks, as ask_uikit runs its own."""
    folder = ROOT / "build" / f"studio-{label}"
    asked = subprocess.run([str(built(label)), "describe"], capture_output=True, text=True, timeout=300, env=ask_uikit.environment(folder))
    print(asked.stdout.strip() or asked.stderr.strip()[-2000:])
    return asked.returncode


def tool(udid, tool_path, *arguments, payload=None, limit=60):
    """One request to the tool in the device: its answer, or what went wrong."""
    done = subprocess.run(xctest.SIMCTL + ["spawn", udid, str(tool_path), *arguments], input=payload, capture_output=True, text=True, timeout=limit)
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return dict(error=f"exit {done.returncode}", said=(done.stdout + done.stderr).strip()[-600:])


def until(test, limit, step=1.0):
    """Waits for a condition with a limit: this Mac is busy, and a launch can take half a minute."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def payload(title, body, subtitle=None, **aps):
    alert = dict(title=title, body=body, **({"subtitle": subtitle} if subtitle else {}))
    return json.dumps({"aps": {"alert": alert, "sound": "default", **aps}})


class Journey:
    """The steps of `run`, each with its answer and the pictures taken after it at the offsets given."""

    def __init__(self, udid, tool_path, out):
        self.udid, self.tool_path, self.out, self.steps, self.began = udid, tool_path, out, [], time.monotonic()

    def picture(self, name):
        path = self.out / f"{name}.png"
        done = xctest.simctl("io", self.udid, "screenshot", str(path), limit=60)
        return dict(file=path.name, at=round(time.monotonic() - self.began, 2), exit=done.returncode)

    def step(self, name, arguments, payload_text=None, pictures=()):
        began = time.monotonic()
        answer = tool(self.udid, self.tool_path, *arguments, payload=payload_text)
        record = dict(step=name, at=round(began - self.began, 2), seconds=round(time.monotonic() - began, 2), answer=answer, pictures=[])
        for index, after in enumerate(pictures):
            time.sleep(max(0.0, began + after - time.monotonic()))
            record["pictures"].append(dict(after=after, **self.picture(f"{len(self.steps) + 1:02d}-{name}-{index + 1}")))
        self.steps.append(record)
        say(f"{name}: {json.dumps(answer)[:220]}")
        return answer


def run(label, build_label, fixture, mode):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    tool_path = built(build_label)
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/Signals.app"
    assert app.exists(), f"build/{fixture} has no Signals.app; run `xctest_device.py build {fixture} experiments/signals --scheme=Signals`"
    name = xctest.NAMES[mode]
    udid, state_now = xctest.device(name)
    assert state_now == "Shutdown", f"{name} is {state_now}; shut it down first"
    result = dict(label=label, mode=mode, build=build_label, fixture=fixture, device=dict(name=name, udid=udid), weights={})
    before, began = set(xctest.tool.processes()), time.time()
    journey = Journey(udid, tool_path, out)
    try:
        if mode == "empty":
            xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, notifications="allow")
        else:
            xctest.boot_real(udid, xctest.simslim_off(), out)
            booted = xctest.simctl("boot", udid, limit=600)
            assert booted.returncode == 0, f"simctl boot exited {booted.returncode}: {booted.stderr.strip()[:300]}"
            xctest.simctl("bootstatus", udid, limit=900)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        say(f"{name} booted {mode}: {result['weights']['afterBoot']['megabytesInTheDevice']} MB")
        xctest.simctl("uninstall", udid, SIGNALS, limit=300)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"the app was not installed: {installed.stderr.strip()[:300]}"
        # The app asks for notifications itself, as an app does: the server has no settings for an app that has not
        # asked, and Settings none to change (studio-slim-1). Location is granted first, so that its question does not
        # come as well. SpringBoard's question waits for a tap, sent from inside the device until the app is allowed;
        # on this busy Mac the question came more than six seconds after the launch (studio-slim-2), and a tap where
        # there is no question lands on a row of the app that does nothing. The almost-empty device's home-screen
        # process answers it as `simctl.lightNotificationAnswer` says, allow.
        xctest.simctl("privacy", udid, "grant", "location", SIGNALS, limit=120)
        launched = xctest.simctl("launch", udid, SIGNALS, "-autoAsk", "YES", limit=120)
        result["launch"] = dict(exit=launched.returncode, said=(launched.stdout + launched.stderr).strip()[:300])
        allowed = lambda: tool(udid, tool_path, "settings", SIGNALS).get("authorization") == "authorized"
        result["taps"] = []
        if mode != "empty":
            end = time.time() + 150
            while time.time() < end and not allowed():
                result["taps"].append(xctest.tool.tap(udid, ROOT / "build" / f"hidtap-{label}", out, *ALLOW))
                time.sleep(3)
        result["allowed"] = until(allowed, 30)
        # Persistent first, so that a banner is still there when its picture is taken: a screenshot took 10 s on this
        # Mac at a load average of 100 (studio-slim-2). How long a temporary one stays is read from the log.
        journey.step("persistent", ["settings", SIGNALS, "style=persistent"], pictures=(0,))
        journey.step("first", ["post", SIGNALS, "studio-1", "-"], payload("Första", "Hej från notisstudion"), pictures=(1.5,))
        journey.step("changed", ["post", SIGNALS, "studio-1", "-"], payload("Andra", "Samma notis, ändrad på plats"), pictures=(0.2, 3))
        journey.step("changed-again", ["post", SIGNALS, "studio-1", "-"], payload("Tredje", "Och en gång till, med undertitel", "Undertitel"),
                     pictures=(0.2,))
        journey.step("still-on", ["settings", SIGNALS], pictures=(4,))
        journey.step("withdrawn", ["withdraw", SIGNALS, "studio-1"], pictures=(1.5,))
        journey.step("temporary", ["settings", SIGNALS, "style=temporary"])
        journey.step("left-alone", ["post", SIGNALS, "studio-2", "-"], payload("Tillfällig", "Går av sig själv efter sex sekunder"), pictures=(0.2, 12))
        journey.step("changed-while-on", ["post", SIGNALS, "studio-3", "-"], payload("Tillfällig igen", "Första orden"))
        time.sleep(1)
        journey.step("changed-while-on-2", ["post", SIGNALS, "studio-3", "-"], payload("Tillfällig igen", "Andra orden, en sekund senare"),
                     pictures=(0.5, 3, 14))
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        minutes = int((time.time() - began) / 60) + 2
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{minutes}m", "--style", "compact", "--predicate",
                             " OR ".join(f'process == "{each}"' for each in PROCESSES), limit=600)
        (out / "device-log.txt").write_text(said.stdout[-40_000_000:])
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        result["steps"] = journey.steps
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        launchd = xctest.BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
        if launchd.exists():
            shutil.copyfile(launchd, out / "launchd.log")
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def interrupted(*_):
    raise KeyboardInterrupt


class Weights(threading.Thread):
    """The device weighed every `step` seconds while a demo is up, each weighing a line of weights.ndjson with every
    process in it: what chronod's widget extensions weigh in the minutes after a boot is a matter of time (TODO T43)."""

    def __init__(self, udid, before, path, step, began):
        super().__init__(daemon=True)
        self.udid, self.before, self.path, self.step, self.began, self.done = udid, before, path, step, began, threading.Event()

    def run(self):
        while True:
            try:
                rows = xctest.tool.weigh(self.udid, self.before)["inTheDevice"]
                with self.path.open("a") as file:
                    file.write(json.dumps(dict(at=round(time.time() - self.began, 1), megabytes=xctest.total(rows), processes=len(rows),
                                               inTheDevice=[[row["name"], row["megabytes"], row["pid"]] for row in rows])) + "\n")
            except Exception:
                pass                                 # a process that left while it was being asked
            if self.done.wait(self.step):
                return


def nudge(udid):
    """The activity changed and changed back, before anybody looks. At a new device's first boot its content is ready
    only when chronod has asked every extension, and the view was then left as laid out for the placeholder's height,
    its content 38 points too low, until the first change (TODO T43, 21). What was done, or why nothing was."""
    try:
        import studio_page
        app = studio_page.Leverans(udid, None)
        now = app.state().get("activity") or {}
        state = {key: now[key] for key in ("status", "minutes", "progress", "driver") if key in now}
        if "minutes" not in state:
            return "the app has said nothing of its activity"
        app.wish("activity", dict(state=dict(state, minutes=state["minutes"] + 1)))
        time.sleep(1.5)
        app.wish("activity", dict(state=state))
        time.sleep(1.5)
        return dict(state, changedAndBack=True)
    except Exception as error:                        # the window is opened all the same
        return f"{type(error).__name__}: {error}"


def demo(label, build_label, fixture, port, leverans=None, library=None, weigh=None, shown=None, shown_with=()):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    tool_path = built(build_label)
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/Signals.app"
    assert app.exists(), f"build/{fixture} has no Signals.app"
    ready = opener(shown, *shown_with) if shown else None
    activities = leverans and library
    if activities:
        leverans_app = ROOT / "build" / leverans / "DerivedData/Build/Products/Debug-iphonesimulator/Leverans.app"
        assert leverans_app.exists(), f"build/{leverans} has no Leverans.app"
        library_path = ROOT / "build" / f"livehost-{library}" / "livehost.dylib"
        assert library_path.exists(), f"build/livehost-{library} has no livehost.dylib; run `library {library}` first"
    name = xctest.NAMES["empty"]
    udid, state_now = xctest.device(name)
    assert state_now == "Shutdown", f"{name} is {state_now}; shut it down first"
    result = dict(label=label, build=build_label, fixture=fixture, device=dict(name=name, udid=udid), weights={})
    before, began = set(xctest.tool.processes()), time.time()
    signal.signal(signal.SIGTERM, interrupted)      # stopped from outside, the device is still shut down
    try:
        xctest.boot_empty(udid, [*xctest.TEST_JOBS, *(ACTIVITY_JOBS if activities else ())], out, notifications="allow",
                          environment={"HOMESCREEN_LIBRARY": str(library_path)} if activities else None)
        if weigh:
            Weights(udid, before, out / "weights.ndjson", float(weigh), time.time()).start()
        xctest.simctl("uninstall", udid, SIGNALS, limit=300)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"the app was not installed: {installed.stderr.strip()[:300]}"
        xctest.simctl("privacy", udid, "grant", "location", SIGNALS, limit=120)
        xctest.simctl("launch", udid, SIGNALS, "-autoAsk", "YES", limit=120)
        result["allowed"] = until(lambda: tool(udid, tool_path, "settings", SIGNALS).get("authorization") == "authorized", 60)
        if activities:
            xctest.simctl("uninstall", udid, LEVERANS, limit=300)
            installed = xctest.simctl("install", udid, str(leverans_app), limit=300)
            assert installed.returncode == 0, f"Leverans was not installed: {installed.stderr.strip()[:300]}"
            launched = xctest.simctl("launch", udid, LEVERANS, "-autoStart", "YES", limit=120)
            result["leverans"] = launched.stdout.strip() or launched.stderr.strip()[:300]
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        say(f"{name} is up with Signals open, {result['weights']['afterBoot']['megabytesInTheDevice']} MB in the device")
        if ready and activities:
            # chronod starts the system's 35 widget extensions at a boot, and the library ends them within a minute or
            # so (TODO T43, 17 and 18). Until then the Mac is busy and the device at its heaviest, which is no time to
            # judge how a window feels: it is opened when the device has let them go.
            # They come when chronod is first asked for something, a quarter to half a minute after the boot: a device
            # that is light right after it has not had them yet, and the window was opened into them (studio-window-7).
            heavy = lambda: xctest.weight(udid, before)["megabytesInTheDevice"] > SETTLED
            result["extensionsCame"] = until(heavy, 60, step=4)
            result["settled"] = until(lambda: not heavy(), 150, step=5) if result["extensionsCame"] else None
            result["nudged"] = nudge(udid)
            say(f"{name} has " + ("let the extensions go" if result["settled"] else "not let the extensions go in 150 s" if result["extensionsCame"]
                                  else "started no extensions in a minute") + "; the window is opened")
        import studio_page
        studio_page.serve(tool_path, udid, SIGNALS, port, activities=bool(activities), ready=ready)
    except KeyboardInterrupt:
        pass
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        try:
            result["weights"]["atTheEnd"] = xctest.weight(udid, before)
        except Exception:
            pass
        xctest.simctl("shutdown", udid, limit=300)
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    port = next((int(a.partition("=")[2]) for a in sys.argv[1:] if a.startswith("--port=")), 8767)
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["describe"] and len(arguments) == 2:
        raise SystemExit(describe(arguments[1]))
    if arguments[:1] == ["run"] and len(arguments) == 5 and arguments[4] in ("slim", "empty"):
        raise SystemExit(0 if "stopped" not in run(*arguments[1:]) else 1)
    if arguments[:1] == ["demo"] and len(arguments) == 4:
        given = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
        raise SystemExit(demo(*arguments[1:], port, given.get("leverans"), given.get("library"), given.get("weigh"), given.get("window"),
                              [each for each in given.get("window-arguments", "").split(",") if each]))
    if arguments[:1] == ["library"] and len(arguments) == 2:
        raise SystemExit(build_library(arguments[1]))
    if arguments[:1] == ["window"] and len(arguments) == 2:
        raise SystemExit(build_window(arguments[1]))
    if arguments[:1] == ["serve"] and len(arguments) == 4:
        import studio_page
        given = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
        signal.signal(signal.SIGTERM, interrupted)
        raise SystemExit(studio_page.serve(built(arguments[1]), arguments[2], arguments[3], port, ready=opener(given["window"]) if "window" in given else None))
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
