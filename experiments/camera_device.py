#!/usr/bin/env python3
"""A camera for an app in the lab's almost-empty device, which has none, as no Simulator has (TODO T42).

    camera_device.py build LABEL            attrapp's camera library (experiments/camera/attrapp-camera.m), built for the
                                            iOS Simulator, and the camera host (camera-host.swift), built for the Mac,
                                            into build/camera-LABEL. Boots nothing
    camera_device.py serve LIBRARY [SOURCE] [--port=5820] [--fps=15] [--front=SOURCE]
                                            the host of build LIBRARY, showing SOURCE (camera-host.swift lists them:
                                            pattern, qr:TEXT, ean13:DIGITS, text:TEXT, image:PATH, video:PATH,
                                            screen:UDID, webcam …) until it is stopped. Boots nothing
    camera_device.py show SOURCE [--position=both|back|front] [--port=5820]
                                            what a running host shows from now on, while apps look. Boots nothing
    camera_device.py probe LABEL LIBRARY [SOURCE] [--port=5821]
                                            the host of build LIBRARY asked as the library asks it, by a client of this
                                            script's: a picture and the codes found in it, for each of several sources
                                            in turn, into evidence/LABEL. Boots nothing
    camera_device.py run LABEL LIBRARY FIXTURE [--port=5822]
                                            boot the lab's almost-empty device, install FIXTURE's app (a build of
                                            experiments/camera/app by `xctest_device.py build`) and open it as it is
                                            and with the library (SIMCTL_CHILD_DYLD_INSERT_LIBRARIES), while the host
                                            shows a pattern, a QR code, an EAN-13, text and a picture in turn. A
                                            picture of the screen for each, the host's record, the app's own log and
                                            the device's weight go to evidence/LABEL; the device is shut down again
    camera_device.py tests LABEL LIBRARY FIXTURE [--port=5823] [--keyboard]
                                            the app's UI tests through `xcodebuild test-without-building`, in the
                                            almost-empty device booted with the camera in every app it opens: the
                                            home-screen process puts the library into each (HOMESCREEN_CAMERA), the
                                            app XCTest opens among them. The host shows the QR code the tests read
"""
import json
import os
import pathlib
import plistlib
import socket
import struct
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
LIBRARY, HOST = "attrapp-camera.dylib", "attrapp-camera-host"
FRAMEWORKS = ["Foundation", "AVFoundation", "CoreGraphics", "CoreMedia", "CoreVideo", "ImageIO", "QuartzCore", "UIKit", "VideoToolbox"]
# What the fixture's UI tests read; the host shows it as a QR code while they run.
TEST_CODE = "attrapp camera test"
# What `run` shows in turn, with how long each is left on the screen before its picture.
TOUR = [("pattern", 6), (f"qr:{TEST_CODE}", 6), ("ean13:4006381333931", 6), ("text:Hello from the Mac", 5), ("picture", 5)]


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def build(label):
    folder = ROOT / "build" / f"camera-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    library = subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator",
                              "-dynamiclib", "-fobjc-arc", "-Wall", "-Werror", *[part for name in FRAMEWORKS for part in ("-framework", name)],
                              str(HERE / "camera" / "attrapp-camera.m"), "-o", str(folder / LIBRARY)],
                             capture_output=True, text=True, timeout=600)
    host = subprocess.run(["/usr/bin/xcrun", "swiftc", "-O", str(HERE / "camera" / "camera-host.swift"), "-o", str(folder / HOST)],
                          capture_output=True, text=True, timeout=900)
    (folder / "build.txt").write_text(library.stdout + library.stderr + host.stdout + host.stderr)
    say(f"clang exited {library.returncode}, swiftc {host.returncode}; build/camera-{label}")
    return library.returncode or host.returncode


def built(build_label, name):
    path = ROOT / "build" / f"camera-{build_label}" / name
    assert path.exists(), f"build/camera-{build_label} has no {name}; run `build` first"
    return path


def serve_newest(source, port):
    """`attrapp camera serve`: the host of the newest build, in this process's place, until it is stopped."""
    hosts = sorted((ROOT / "build").glob(f"camera-*/{HOST}"), key=lambda path: path.stat().st_mtime)
    assert hosts, "no camera host is built; run `python3 experiments/camera_device.py build LABEL` first"
    os.execv(str(hosts[-1]), [HOST, f"--port={port}", source])


def until(test, limit, step=0.5):
    """Waits for a condition with a limit: this Mac is busy, and a launch can take half a minute."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def lines(path):
    """The host's record so far, a line of JSON each."""
    found = []
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            found.append(json.loads(line))
        except ValueError:
            pass
    return found


def serve(build_label, record, port, source="pattern"):
    """The host for a run, its record in `record`; running once it says where it serves."""
    with record.open("w") as log:
        host = subprocess.Popen([str(built(build_label, HOST)), f"--port={port}", source], stdout=log, stderr=subprocess.STDOUT)
    assert until(lambda: any(line.get("event") == "serving" for line in lines(record)), 30), "the camera host did not start"
    return host


def message(kind, body):
    return struct.pack(">I", len(body) + 1) + kind + body


def receive(link):
    """One message of the protocol: its kind and its body."""
    def exactly(count):
        data = b""
        while len(data) < count:
            part = link.recv(count - len(data))
            if not part:
                raise ConnectionError("the host closed the link")
            data += part
        return data
    length, kind = struct.unpack(">IB", exactly(5))
    return bytes([kind]), exactly(length - 1)


def show(source, position="both", port=5820):
    """Changes what a running host shows; its answer."""
    with socket.create_connection(("127.0.0.1", port), timeout=30) as link:
        link.sendall(message(b"J", json.dumps({"control": "show", "source": source, "position": position}).encode()))
        kind, body = receive(link)
    return json.loads(body)


def sources(port=5820):
    """What a running host shows, {"back": SPEC, "front": SPEC}, as its answer to `status` says; None where nothing
    answers on PORT."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=10) as link:
            link.sendall(message(b"J", json.dumps({"control": "status"}).encode()))
            kind, body = receive(link)
        return json.loads(body).get("sources")
    except (OSError, ValueError):
        return None


def start_newest(port, back, front=None, log=None):
    """The host of the newest build started on PORT apart from this process, which it outlives, showing BACK, and
    FRONT on the front camera where that is another; its output goes to the file LOG. Its process once it answers, or
    None where none is built or it did not come up."""
    hosts = sorted((ROOT / "build").glob(f"camera-*/{HOST}"), key=lambda path: path.stat().st_mtime)
    if not hosts:
        return None
    with open(log or os.devnull, "a") as out:
        host = subprocess.Popen([str(hosts[-1]), f"--port={port}", *([f"--front={front}"] if front and front != back else []), back],
                                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
    until(lambda: host.poll() is not None or sources(port) is not None, 30)
    return host.pid if host.poll() is None and sources(port) is not None else None


def look(port, width=1080, height=1920, codes=("org.iso.QRCode", "org.gs1.EAN-13"), pictures=3):
    """Asks the host as the library does; the last picture's header and JPEG."""
    with socket.create_connection(("127.0.0.1", port), timeout=30) as link:
        link.sendall(message(b"J", json.dumps({"hello": "camera_device.py", "version": 1, "app": "probe"}).encode()))
        link.sendall(message(b"J", json.dumps({"start": {"width": width, "height": height, "fps": 15, "position": "back", "codes": list(codes)}}).encode()))
        header, picture, seen = {}, b"", 0
        while seen < pictures:
            kind, body = receive(link)
            if kind == b"F":
                size = struct.unpack(">I", body[:4])[0]
                header, picture = json.loads(body[4:4 + size]), body[4 + size:]
                seen += 1
        link.sendall(message(b"J", json.dumps({"stop": True}).encode()))
    return header, picture


def sample_picture(out):
    """A picture file for the host to show: one of the sample photos that the Simulator runtime puts in a new device."""
    runtimes = pathlib.Path("/Library/Developer/CoreSimulator/Volumes")
    for candidate in sorted(runtimes.glob("*/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime/Contents/Resources/"
                                          "SampleContent/Media/DCIM/100APPLE/IMG_0002.JPG")):
        return candidate
    raise AssertionError("no picture to show: the runtime's sample photos were not found")


def probe(label, build_label, port, sources):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    record = out / "host.log"
    host = serve(build_label, record, port)
    result = dict(label=label, build=build_label, port=port, sources=[])
    try:
        for index, source in enumerate(sources):
            source = f"image:{sample_picture(out)}" if source == "picture" else source
            answer = show(source, port=port)
            header, picture = look(port)
            (out / f"{index}.jpg").write_bytes(picture)
            result["sources"].append(dict(source=source, answer=answer, picture=f"{index}.jpg", bytes=len(picture),
                                          size=[header.get("width"), header.get("height")], codes=header.get("codes")))
            say(f"{source[:50]}: {len(picture)} bytes, codes {[(code['type'], code['string']) for code in header.get('codes', [])]}")
    finally:
        host.terminate()
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    return result


def end(result, out, udid, name, began, host):
    if host:
        host.terminate()
    try:
        xctest.simctl("shutdown", udid, limit=300)
    except subprocess.TimeoutExpired:
        result["shutdown"] = "timed out"
    xctest.leave_empty(udid)
    result["secondsUp"] = round(time.time() - began, 1)
    result["stateAtTheEnd"] = xctest.device(name)[1]
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{out.name}/result.json")


def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/camera/app` first"
    return app


def run(label, build_label, fixture, port):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = built(build_label, LIBRARY)
    app = fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=name, udid=udid), weights={}, tour=[])
    before, began, host = set(xctest.tool.processes()), time.time(), None
    record = out / "host.log"
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        # As it is: AVFoundation in a Simulator, with no camera.
        launched = xctest.simctl("launch", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        time.sleep(8)
        xctest.simctl("io", udid, "screenshot", str(out / "without.png"), limit=60)
        say("as it is: without.png")
        # With the library, and the host showing one thing after another.
        host = serve(build_label, record, port)
        environment = dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(dylib), SIMCTL_CHILD_ATTRAPP_CAMERA=f"127.0.0.1:{port}")
        launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle], env=environment,
                                  capture_output=True, text=True, timeout=120)
        assert launched.returncode == 0, f"launch with the library exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert until(lambda: any(line.get("event") == "pictures" for line in lines(record)), 90), "the app never asked the host for pictures"
        for index, (source, seconds) in enumerate(TOUR):
            source = f"image:{sample_picture(out)}" if source == "picture" else source
            show(source, port=port)
            time.sleep(seconds)
            picture = out / f"with-{index}.png"
            xctest.simctl("io", udid, "screenshot", str(picture), limit=60)
            result["tour"].append(dict(source=source, picture=picture.name))
            say(f"with the library, {source[:40]}: {picture.name}")
        result["weights"]["withTheCamera"] = xctest.weight(udid, before)
        result["codesFound"] = [(line["type"], line["string"]) for line in lines(record) if line.get("event") == "code"]
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - began) / 60) + 2}m", "--style", "compact",
                             "--predicate", f'process == "{executable}"', limit=600)
        (out / "app-log.txt").write_text(said.stdout[-20_000_000:])
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, name, began, host)
    return result


def tests(label, build_label, fixture, port, keyboard=False):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = built(build_label, LIBRARY)
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing; run `xctest_device.py build {fixture} experiments/camera/app` first"
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, device=dict(name=name, udid=udid), tests=[], weights={},
                  shown=f"qr:{TEST_CODE}", keyboard=keyboard)
    before, began, host = set(xctest.tool.processes()), time.time(), None
    record = out / "host.log"
    try:
        host = serve(build_label, record, port, f"qr:{TEST_CODE}")
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=keyboard,
                          environment={"HOMESCREEN_CAMERA": f"127.0.0.1:{port}", "HOMESCREEN_CAMERA_LIBRARY": str(dylib)})
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        say(f"booted with the camera: {result['weights']['afterBoot']['megabytesInTheDevice']} MB in the device")
        for run_name in [each for each in ("unit", "ui") if each in xctest.targets(xctestrun)]:
            watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
            watch.start()
            outcome = xctest.xcodebuild(out, run_name, xctestrun, udid, 420, watch)
            watch.stop()
            outcome["heaviestDuring"] = watch.heaviest
            result["tests"].append(outcome)
            say(f"{run_name}: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
                f"heaviest {watch.heaviest and watch.heaviest['megabytesInTheDevice']} MB")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
        result["codesFound"] = [(line["type"], line["string"]) for line in lines(record) if line.get("event") == "code"]
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, name, began, host)
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    flags = {a[2:] for a in sys.argv[1:] if a.startswith("--") and "=" not in a}
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["serve"] and len(arguments) in (2, 3):
        os.execv(str(built(arguments[1], HOST)), [HOST, *arguments[2:], *[f"--{key}={value}" for key, value in options.items()]])
    if arguments[:1] == ["show"] and len(arguments) == 2:
        print(json.dumps(show(arguments[1], options.get("position", "both"), int(options.get("port", 5820)))))
        return
    if arguments[:1] == ["probe"] and len(arguments) in (3, 4):
        sources = arguments[3:] or ["pattern", f"qr:{TEST_CODE}", "ean13:4006381333931", "code128:ATTRAPP-42", "text:Hello from the Mac", "picture"]
        probe(arguments[1], arguments[2], int(options.get("port", 5821)), sources)
        return
    if arguments[:1] == ["run"] and len(arguments) == 4:
        result = run(arguments[1], arguments[2], arguments[3], int(options.get("port", 5822)))
        raise SystemExit(1 if "stopped" in result else 0)
    if arguments[:1] == ["tests"] and len(arguments) == 4:
        result = tests(arguments[1], arguments[2], arguments[3], int(options.get("port", 5823)), "keyboard" in flags)
        raise SystemExit(1 if "stopped" in result or any(outcome.get("verdict") != "succeeded" for outcome in result["tests"]) else 0)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
