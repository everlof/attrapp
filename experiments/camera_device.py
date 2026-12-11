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
    attrapp camera on|off DEVICE            the camera in every app the light device opens from now on, and the host
                                            started where none runs, or taken out again (`turn`). Boots nothing
    camera_device.py turned LABEL FIXTURE   boot the lab's almost-empty device, turn the camera on as an agent would,
                                            open FIXTURE's app with a plain `simctl launch`, whose camera question the
                                            device asks, and turn the camera off again; into evidence/LABEL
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
    camera_device.py tests LABEL LIBRARY FIXTURE [--port=5823] [--keyboard] [--sound] [--dog=PICTURE]
                                            the app's UI tests through `xcodebuild test-without-building`, in the
                                            almost-empty device booted with the camera in every app it opens: the
                                            home-screen process puts the library into each (HOMESCREEN_CAMERA), the
                                            app XCTest opens among them. The host shows the QR code the tests read
                                            on the back camera and a face on the front; the test of bodies shows a
                                            person and a cat on the back camera itself, and a dog where --dog gives one.
                                            With --sound, attrapp's audio library goes into the apps too, its
                                            microphone hears a tone and the app may use it, so the camera library
                                            gives the app a microphone; the movies the app records are kept, with
                                            what ffmpeg finds in their sound
    camera_device.py picker LABEL LIBRARY FIXTURE [--port=5824] [--video [--sound] | --high | --trim | --front | --edit | --live]
                                            UIKit's camera picker on the library: boot the lab's almost-empty device,
                                            install FIXTURE's app (a build of experiments/views by `xctest_device.py
                                            build LABEL experiments/views --scheme=Views`) and open its camera picker
                                            with the library while the host shows a QR code; take a photo with
                                            CameraUI's shutter and use it from CameraUI's review. With --video, record
                                            a movie with the picker for movies instead and use that, with sound where
                                            --sound has the microphone hear a tone, as for `tests`. --high records
                                            at high quality with a longest duration of 2 s, at which CameraUI stops
                                            with an alert; --trim drags the trimmer's end to the middle, and the app is
                                            to be given the whole movie and the range. With --front the
                                            picker is on the front camera, and with --edit it lets the photo be
                                            cropped, and the app is to be given the crop. Pictures of the
                                            viewfinder, the review and each tap, what the app's delegate was given,
                                            the movie, the app's own log and the device's weight go to evidence/LABEL;
                                            the device is shut down again
    camera_device.py scanner LABEL LIBRARY FIXTURE [--port=5825] [--tap]
                                            VisionKit's DataScannerViewController on the library, in the same fixture:
                                            the host shows a QR code and then text, and VisionKit is to read each from
                                            the frames and give it to the app's delegate. A picture of each, what the
                                            app was given, the app's own log and the device's weight go to
                                            evidence/LABEL; the device is shut down again. With --tap the code is
                                            tapped where VisionKit has it instead of the text being shown, and the app
                                            is to be given the tap, a photo from the scanner and its zoom at 2
    camera_device.py document LABEL LIBRARY FIXTURE [--port=5824]
                                            VisionKit's document camera on the library, in the same fixture: the host
                                            shows a sheet of paper on a desk, the camera is to take the page by itself,
                                            and after Save the app is to be given the page upright, with the sheet's
                                            lines on it as Vision reads them. Pictures of the screen, what the app was
                                            given and the device's weight go to evidence/LABEL (camera-document.md)
"""
import json
import os
import pathlib
import plistlib
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
LIBRARY, HOST = "attrapp-camera.dylib", "attrapp-camera-host"
FRAMEWORKS = ["Foundation", "AudioToolbox", "AVFoundation", "CoreGraphics", "CoreMedia", "CoreVideo", "ImageIO", "QuartzCore", "UIKit", "VideoToolbox"]
# What the fixture's UI tests read; the host shows it as a QR code while they run.
TEST_CODE = "attrapp camera test"
# What `picker` shows while a photo is taken; and where CameraUI's shutter and its review's "Use Photo" are, as parts
# of the screen of the lab's almost-empty device, an iPhone 18 Pro (evidence/camera-views-56). In video mode the shutter
# starts and stops the recording, and "Use Video" is where "Use Photo" is (camera-views-112). `picker --video` records
# for PICKER_SECONDS.
PICKER_CODE = "attrapp camera picker"
SHUTTER, USE = (0.5, 0.823), (0.862, 0.919)
# CameraUI's alert's OK when a movie reaches its longest duration, and its trimmer's end handle and where it is dragged
# to, the middle, on the same phone (camera-views-131, -134).
ALERT_OK, TRIM_END, TRIM_TO = (0.5, 0.568), (0.966, 0.0938), (0.5, 0.0938)
PICKER_SECONDS = 4
# CameraUI's Live Photo button, beside the flash at the top of the picker's viewfinder, which shows it off whatever the
# app asks for (picker-journey-31, -29).
LIVE_BUTTON = (0.554, 0.100)
# VisionKit's document camera's Save, the blue check at its top right, on the same phone (document-journey-15).
SAVE = (0.905, 0.105)
# What `scanner` shows for VisionKit to read: a QR code, then text.
SCANNER_CODE, SCANNER_TEXT = "attrapp camera scanner", "Read by VisionKit"
# What `tests --sound` has the microphone hear; the movies' sound is then to have its pitch.
SOUND_HEARD = dict(kind="tone", frequency=440, level=-12)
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


def newest_library():
    """The library of the newest build, or None where none is built."""
    built = sorted((ROOT / "build").glob(f"camera-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    return built[-1] if built else None


def held_host(udid):
    """Where `attrapp camera on` keeps the host it started for a device's apps."""
    return xctest.SIMULATORS / udid / "data/Library/attrapp/camera/host.json"


def is_host(pid):
    """Whether PID is a camera host still: a process number is given again once its process is gone."""
    try:
        os.kill(pid, 0)
    except (OSError, TypeError):
        return False
    said = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, timeout=60).stdout.strip()
    return said.endswith(HOST)


def turn(udid, on, port=5820):
    """`attrapp camera on|off DEVICE`: attrapp's camera in every app that the device's home-screen process opens from
    now on, by the newest build's library in the device's folder of libraries (xctest.insert), or taken out again. An
    app that is open already gets it, or loses it, once it is opened again. From that folder the library asks the host
    on its own default port, 5820, since nothing tells it another, so `on` starts the newest host there, showing the
    test pattern, where none answers; `off` stops that host once no device has the camera any more. The camera question
    is the device's own, as on a phone: its tccd asks when an app first opens the camera (camera-question.md). What was
    done."""
    if port != 5820:
        raise ValueError("the apps' library asks the host on port 5820; for another port the app needs ATTRAPP_CAMERA")
    note, link = held_host(udid), xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY
    try:
        started = json.loads(note.read_text()).get("pid")
    except (OSError, ValueError, AttributeError):
        started = None
    if not on:
        link.unlink(missing_ok=True)
        others = [each for each in xctest.SIMULATORS.glob(f"*/data/Library/attrapp/insert/{LIBRARY}") if each.is_symlink()]
        stopped = None
        if started and not others and is_host(started):
            os.kill(started, signal.SIGTERM)
            stopped = started
        note.unlink(missing_ok=True)
        return dict(on=False, hostStopped=stopped, hostLeft=None if stopped or not sources(port) else f"other devices' apps may look: {len(others)}")
    library = newest_library()
    if not library:
        raise ValueError("no camera library is built; run `python3 experiments/camera_device.py build LABEL` first")
    if not xctest.insert(udid, library):
        return dict(on=False, inApps="none: the device has no folder of libraries, which only attrapp's light devices have")
    shows = sources(port)
    pid = None
    if shows is None:
        note.parent.mkdir(parents=True, exist_ok=True)
        pid = start_newest(port, "pattern", log=note.parent / "host.log")
        if not pid:
            link.unlink(missing_ok=True)
            raise RuntimeError(f"the camera host did not come up on port {port}; {note.parent / 'host.log'} says why")
        note.write_text(json.dumps(dict(pid=pid, port=port)))
        shows = sources(port)
    return dict(on=True, library=str(library.relative_to(ROOT)), inApps="those opened from now on",
                host=dict(port=port, started=pid, shows=shows),
                question="the device's own: its tccd asks when an app first opens the camera")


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


def runtime_picture(path, what):
    """A picture that the Simulator runtime carries, at PATH within its root, for the host to show; WHAT it is for when
    it is missing."""
    runtimes = pathlib.Path("/Library/Developer/CoreSimulator/Volumes")
    for candidate in sorted(runtimes.glob(f"*/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime/Contents/Resources/RuntimeRoot/{path}")):
        return candidate
    raise AssertionError(f"no {what} to show: {path} was not found in the runtime")


def face_picture():
    """A picture with a face for the host to show: a selfie from the camera's own onboarding for Photographic Styles,
    which the Simulator runtime carries in CameraUI, and in which Vision finds one face."""
    return runtime_picture("System/Library/PrivateFrameworks/CameraUI.framework/PhotographicStylesOnboarding/PhotographicStylesOnboarding_ROW_2.HEIC",
                           "face")


def gallery_picture(name, what):
    """A picture of the Photos watch face's gallery, which the runtime carries as placeholders: `1A` a person, in whom
    Vision finds an upper and a whole body as the host frames the picture, and `2C` a cat."""
    return runtime_picture(f"System/Library/NanoTimeKit/FaceBundles/NTKParmesanFaceBundleCompanion.bundle/gallery-placeholder-{name}-base.heic", what)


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


def app_of(fixture):
    """The app that a fixture's UI tests open, and its bundle identifier."""
    products = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator"
    app = next(path for path in sorted(products.glob("*.app")) if not path.name.endswith("-Runner.app"))
    return app, plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]


def hear_tone(udid):
    """attrapp's audio library put into the device's apps and its microphone hearing SOUND_HEARD, so that the camera
    library gives the app's sessions a microphone. What was done."""
    import audio_device
    library = audio_device.newest()
    inserted = xctest.insert(udid, library)
    audio_device.keep(audio_device.folder(udid), SOUND_HEARD)
    return dict(library=str(library.relative_to(ROOT)), inserted=inserted, heard=SOUND_HEARD)


def unhear(udid):
    """What `hear_tone` did, undone, while the device is up: the library out of its apps, and nothing heard."""
    import audio_device
    audio_device.unlink_library(udid)
    audio_device.keep(audio_device.folder(udid), None)


def movies_of(udid, bundle, out, since):
    """The movies BUNDLE recorded into its tmp folder since SINCE, copied into OUT/movies, each with its streams as
    ffprobe reads them and its sound as audio_device describes it (length, level, main pitch), where ffmpeg is here."""
    import audio_device
    container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
    probe, convert = shutil.which("ffprobe"), shutil.which("ffmpeg")
    found = []
    folder = pathlib.Path(container, "tmp") if container else None
    for movie in sorted([path for path in folder.iterdir() if path.suffix.lower() == ".mov"] if folder and folder.is_dir() else [],
                        key=lambda path: path.stat().st_mtime):
        if movie.stat().st_mtime < since:
            continue
        (out / "movies").mkdir(exist_ok=True)
        kept = out / "movies" / movie.name
        shutil.copyfile(movie, kept)
        said = dict(file=movie.name, bytes=kept.stat().st_size)
        if probe:
            read = subprocess.run([probe, "-v", "error", "-show_entries", "stream=codec_type,codec_name,width,height,sample_rate,channels,duration",
                                   "-of", "json", str(kept)], capture_output=True, text=True, timeout=120)
            said["streams"] = json.loads(read.stdout or "{}").get("streams", [])
        if convert and any(stream.get("codec_type") == "audio" for stream in said.get("streams", [])):
            wav = kept.with_suffix(".wav")
            subprocess.run([convert, "-v", "error", "-y", "-i", str(kept), "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(wav)],
                           capture_output=True, timeout=120)
            said["sound"] = audio_device.describe(wav)
        found.append(said)
    return found


def tests(label, build_label, fixture, port, keyboard=False, sound=False, dog=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = built(build_label, LIBRARY)
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing; run `xctest_device.py build {fixture} experiments/camera/app` first"
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    face, person, cat = face_picture(), gallery_picture("1A", "person"), gallery_picture("2C", "cat")
    assert not dog or pathlib.Path(dog).is_file(), f"no dog at {dog}"
    # testFindsBodies shows these on the back camera itself, through the host's port, as `attrapp camera show` does;
    # xcodebuild hands TEST_RUNNER_ variables to the UI test, without the prefix. Neither the runtime nor the Mac
    # carries a dog, so the dog is checked only where one is given.
    os.environ.update(TEST_RUNNER_ATTRAPP_CAMERA=f"127.0.0.1:{port}", TEST_RUNNER_ATTRAPP_PERSON=str(person), TEST_RUNNER_ATTRAPP_CAT=str(cat))
    os.environ.pop("TEST_RUNNER_ATTRAPP_DOG", None)
    if dog:
        os.environ["TEST_RUNNER_ATTRAPP_DOG"] = str(pathlib.Path(dog).resolve())
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, device=dict(name=name, udid=udid), tests=[], weights={},
                  shown=dict(back=f"qr:{TEST_CODE}", front=f"image:{face.name}", bodies=[person.name, cat.name, *([dog] if dog else [])]),
                  keyboard=keyboard)
    app, bundle = app_of(fixture)
    before, began, host = set(xctest.tool.processes()), time.time(), None
    record = out / "host.log"
    try:
        host = serve(build_label, record, port, f"qr:{TEST_CODE}")
        # The front camera a face, for testFindsAFace; the back keeps the code.
        assert show(f"image:{face}", "front", port).get("ok"), "the host would not show the face"
        # The device's questions shown as SpringBoard shows them, each waiting for a tap, which testAsksForTheCamera
        # gives. The photo library's assetsd starts when asked, as in a light device, for testTakesALivePhoto's save:
        # without it the save is interrupted (camera-tests-27).
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, keyboard=keyboard, alerts="ask", copies=("com.apple.assetsd",),
                          environment={"HOMESCREEN_CAMERA": f"127.0.0.1:{port}", "HOMESCREEN_CAMERA_LIBRARY": str(dylib)})
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        say(f"booted with the camera: {result['weights']['afterBoot']['megabytesInTheDevice']} MB in the device")
        # The app may use the microphone and the camera, so that no test waits for the device's question. Without the
        # audio library its microphone is the Simulator's own, which an app's input asks the Mac's tccd about (a
        # preflight, which shows nothing; camera-tests-7).
        result["microphoneGranted"] = xctest.simctl("privacy", udid, "grant", "microphone", bundle, limit=60).returncode == 0
        result["cameraAllowed"] = bool(allow_camera(udid, bundle).get("done"))
        # The photo library too, which testTakesALivePhoto saves its Live Photo to and reads it back from.
        result["photosGranted"] = xctest.simctl("privacy", udid, "grant", "photos", bundle, limit=60).returncode == 0
        if sound:
            result["sound"] = hear_tone(udid)
            say(f"the microphone hears {SOUND_HEARD}: {result['sound']}")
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
        result["facesFound"] = [line.get("faces") for line in lines(record) if line.get("event") == "faces"]
        result["bodiesFound"] = [line.get("counts") for line in lines(record) if line.get("event") == "bodies"]
        # Each camera a session runs dials the host and says which it is: two at once for testRunsBothCameras.
        result["starts"] = [(line.get("app"), line.get("position")) for line in lines(record) if line.get("event") == "start"]
        result["movies"] = movies_of(udid, bundle, out, began)
        for movie in result["movies"]:
            heard = movie.get("sound") or {}
            say(f"{movie['file']}: {', '.join(stream.get('codec_name', '?') for stream in movie.get('streams', []))}; "
                f"sound {heard.get('seconds')} s at {heard.get('level')} dB, pitch {heard.get('mainPitch')}")
        if sound:
            pitches = [(movie.get("sound") or {}).get("mainPitch") for movie in result["movies"] if movie.get("sound")]
            assert pitches and all(pitch and abs(pitch - SOUND_HEARD["frequency"]) < 5 for pitch in pitches), \
                f"the movies' sound is not the tone heard: pitches {pitches}"
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        keep_library_said(result, out, udid, began, 'eventMessage CONTAINS "attrapp-camera: "')
        if sound:
            unhear(udid)
        xctest.simctl("privacy", udid, "reset", "microphone", bundle, limit=60)
        end(result, out, udid, name, began, host)
    return result


def keep_library_said(result, out, udid, began, predicate):
    """The device's log since BEGAN of what PREDICATE picks into OUT/app-log.txt, and the library's last lines into
    RESULT["librarySaid"]."""
    try:
        log = xctest.simctl("spawn", udid, "log", "show", "--start", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(began - 2)), "--style",
                            "compact", "--predicate", predicate, limit=600)
        (out / "app-log.txt").write_text(log.stdout[-20_000_000:])
        result["librarySaid"] = [line.split("attrapp-camera: ", 1)[1] for line in log.stdout.splitlines() if "attrapp-camera: " in line][-40:]
    except (subprocess.SubprocessError, OSError) as error:
        result["log"] = f"{type(error).__name__}: {error}"


class Opened:
    """A view of the Views fixture opened by `camera_view`, for a journey's steps: its result, the device, the evidence
    folder and the host's port, what the app has written down and a tap."""

    def __init__(self, result, udid, out, port, label):
        self.result, self.udid, self.out, self.port, self.label = result, udid, out, port, label
        self.written = None

    def said(self):
        """What the app has written down about its view; {} before it has written anything."""
        try:
            return json.loads(self.written.read_text())
        except (OSError, ValueError, AttributeError):
            return {}

    def tap(self, step, point):
        folder = self.out / f"tap-{step}"
        folder.mkdir()
        self.result["taps"].append(dict(step=step, **xctest.tool.tap(self.udid, ROOT / "build" / f"hidtap-{self.label}", folder, *point)))

    def drag(self, step, start, end, seconds=0.8, rest=0.15, hold=0.3):
        """A finger put down at START, still for REST, moved to END in SECONDS and held there for HOLD, by the flight
        player (flightplay.m), which sends it into the device's HID system as a finger's touches come."""
        import flight_device as flight
        (x0, y0), (x1, y1) = start, end
        steps = [dict(at=0, phase="began", finger=1, x=x0, y=y0), dict(at=rest, phase="moved", finger=1, x=x0, y=y0)]
        steps += [dict(at=round(rest + seconds * i / 16, 3), phase="moved", finger=1, x=round(x0 + (x1 - x0) * i / 16, 4),
                       y=round(y0 + (y1 - y0) * i / 16, 4)) for i in range(1, 17)]
        steps += [dict(steps[-1], at=round(rest + seconds + hold, 3)), dict(steps[-1], at=round(rest + seconds + hold + 0.02, 3), phase="ended")]
        plan = self.out / f"drag-{step}.json"
        plan.write_text(json.dumps(steps))
        done = xctest.simctl("spawn", self.udid, str(flight.newest() / flight.PLAYER), str(plan), "0", limit=120)
        self.result.setdefault("drags", []).append(dict(step=step, start=start, end=end, exit=done.returncode))

    def screenshot(self, name):
        xctest.simctl("io", self.udid, "screenshot", str(self.out / name), limit=60)


def allow_camera(udid, bundle):
    """BUNDLE's camera allowed in the device's TCC, as a person's answer to the device's question leaves it, so that
    nothing waits for the question: `simctl privacy` has no camera, so the flight recorder's tool in the device gives
    the answer (flight_device.access). What it said."""
    import flight_device as flight                  # here: the flight recorder imports this module too
    return flight.access(udid, bundle, "kTCCServiceCamera", "allow")


def camera_view(label, build_label, fixture, port, view, shown, steps, prepare=None):
    """The Views fixture's VIEW (`-autoShow`) opened with the library in the almost-empty device while the host shows
    SHOWN, and STEPS(opened) run on it; PREPARE(opened, bundle), where given, runs before the app is opened, and what it
    returns, if anything, once the steps are over, before the device is shut down. Evidence in evidence/LABEL. The
    result, with "stopped" where a step failed."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = built(build_label, LIBRARY)
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator/Views.app"
    assert app.exists(), f"build/{fixture} has no Views.app; run `xctest_device.py build {fixture} experiments/views --scheme=Views` first"
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=name, udid=udid),
                  shown=shown, taps=[], weights={})
    before, began, host, undo = set(xctest.tool.processes()), time.time(), None, None
    opened = Opened(result, udid, out, port, label)
    try:
        host = serve(build_label, out / "host.log", port, shown)
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        result["cameraAllowed"] = bool(allow_camera(udid, bundle).get("done"))
        container = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
        opened.written = pathlib.Path(container) / "Documents" / "state.json"
        # An installation over the last keeps its container: what the app wrote then must not be read as now.
        opened.written.unlink(missing_ok=True)
        undo = prepare(opened, bundle) if prepare else None
        environment = dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(dylib), SIMCTL_CHILD_ATTRAPP_CAMERA=f"127.0.0.1:{port}")
        launched = subprocess.run(xctest.SIMCTL + ["launch", udid, bundle, "-autoShow", view], env=environment,
                                  capture_output=True, text=True, timeout=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        # The look, or a later note that keeps it, as the scanner's items do (since views-15).
        assert until(lambda: opened.said().get("state") in ("looked", "not presented") or opened.said().get("looked"), 90), \
            f"the app wrote nothing about its {view}"
        result["opened"] = opened.said()
        steps(opened)
        shutil.copyfile(opened.written, out / "state.json")
        result["weights"]["atTheEnd"] = xctest.weight(udid, before)
    except (AssertionError, subprocess.SubprocessError, OSError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        keep_library_said(result, out, udid, began, f'process == "{executable}"')
        if undo:
            undo()
        end(result, out, udid, name, began, host)
    return result


def picker(label, build_label, fixture, port, video=False, sound=False, front=False, edit=False, high=False, trim=False, live=False):
    """UIKit's camera picker: a photo taken with CameraUI's shutter and used from its review. LIVE asks for an image and a
    Live Photo and taps CameraUI's Live button first; UIKit's own code offers no Live Photo from the camera, so the
    picker keeps the image alone and the app is given a still photo (picker-disassembly-1). With VIDEO, a movie
    recorded with the shutter and used from the review, with sound where SOUND has the microphone hear a tone. FRONT
    has the picker on the front camera, and EDIT lets the photo be cropped (`allowsEditing`). HIGH records a movie of
    high quality with a longest duration of 2 s, which CameraUI stops at by itself with an alert; TRIM lets the movie
    be trimmed, and drags the trimmer's end to the middle."""
    film = video or high or trim

    def prepare(opened, bundle):
        if not film:
            return None
        # CameraUI's video mode asks for the microphone; the app may use it, so that nothing waits for the question.
        opened.result["microphoneGranted"] = xctest.simctl("privacy", opened.udid, "grant", "microphone", bundle, limit=60).returncode == 0
        if sound:
            opened.result["sound"] = hear_tone(opened.udid)
            say(f"the microphone hears {SOUND_HEARD}")

        def undo():
            if sound:
                unhear(opened.udid)
            xctest.simctl("privacy", opened.udid, "reset", "microphone", bundle, limit=60)
        return undo

    def steps(opened):
        assert opened.result["opened"].get("presented") == "UIImagePickerController", f"no camera picker: {json.dumps(opened.result['opened'])[:300]}"
        assert until(lambda: opened.said().get("shutterReady"), 60), "CameraUI's shutter was never enabled"
        opened.screenshot("viewfinder.png")
        say("the camera picker is up: viewfinder.png")
        if live:
            opened.tap("live", LIVE_BUTTON)
            opened.screenshot("live-tapped.png")
            say("CameraUI's Live Photo button tapped: live-tapped.png")
        began = time.time()
        opened.tap("shutter", SHUTTER)
        if high:
            # CameraUI stops at the longest duration by itself, and says so in an alert of its own over the review.
            opened.screenshot("recording.png")
            assert until(lambda: opened.said().get("alert"), 30), "CameraUI showed no alert at the longest duration"
            opened.screenshot("stopped.png")
            opened.result["recorded"] = dict(alert=opened.said()["alert"])
            say(f"CameraUI stopped at the longest duration and said {opened.said()['alert']}: stopped.png")
            opened.tap("ok", ALERT_OK)
        elif film:
            # When each touch went: hidtap's record is written as it has sent the touch, and a tap's pictures before
            # and after take seconds of their own.
            def sent(step):
                return (opened.out / f"tap-{step}" / "tap.ndjson").stat().st_mtime

            opened.screenshot("recording.png")
            time.sleep(max(0, sent("shutter") + PICKER_SECONDS - time.time()))
            opened.tap("stop", SHUTTER)
            opened.result["recorded"] = dict(betweenTaps=round(sent("stop") - sent("shutter"), 1))
            say(f"recorded for {opened.result['recorded']['betweenTaps']} s between the touches: recording.png")
        assert until(lambda: opened.said().get("state") == "reviewing", 30), "CameraUI's review never came"
        opened.screenshot("review.png")
        say("CameraUI's review is up: review.png")
        if trim:
            opened.drag("trim", TRIM_END, TRIM_TO)
            time.sleep(1)
            opened.screenshot("trimmed.png")
            say("the trimmer's end dragged to the middle: trimmed.png")
        opened.tap("use-video" if film else "use-photo", USE)
        assert until(lambda: opened.said().get("state") in ("picked", "cancelled"), 30), "the app's delegate was given nothing"
        given = opened.result["given"] = opened.said()
        opened.screenshot("after.png")
        say(f"the app was given {given.get('picked')}: {', '.join(given.get('pickedKeys', []))}")
        if live:
            # UIKit's +_isMediaTypeAvailable:forSource: answers no for a Live Photo from the camera, so -setMediaTypes:
            # leaves it out, and CameraUI resolves its Live mode to off whatever the button asks for.
            assert given.get("mediaTypesTaken") == ["public.image"], f"the picker took {given.get('mediaTypesTaken')}"
            assert "UIImagePickerControllerLivePhoto" not in given.get("pickedKeys", []), "the app was given a Live Photo"
            opened.result["liveModes"] = given.get("liveModes")
        if not film:
            assert given.get("picked") not in (None, "no image", "cancelled"), "the app was given no photo"
            assert given.get("cameraDevice", "rear") == ("front" if front else "rear"), f"the photo is the {given.get('cameraDevice')} camera's"
            # "Apple, iPhone 18 Pro, 27.2, 2026:12:11 04:20:00, +01:00": the make, the phone, its system, when it was taken.
            made = str(given.get("pickedMetadata", "")).split(", ")
            assert made[:1] == ["Apple"] and made[1:2] and made[1].startswith("iPhone") and "none" not in made, \
                f"the photo's metadata says {given.get('pickedMetadata')}"
            say(f"the photo's metadata: {given.get('pickedMetadata')}")
            if edit:
                assert "UIImagePickerControllerEditedImage" in given.get("pickedKeys", []) and given.get("cropRect"), "the app was given no crop"
            return
        # "movie: NAME, SECONDS s, WIDTH x HEIGHT, TURN°, sound" as the app read the file back.
        picked = str(given.get("picked"))
        assert picked.startswith("movie: ") and "UIImagePickerControllerMediaURL" in given.get("pickedKeys", []), "the app was given no movie"
        parts = picked.split(", ")
        seconds = opened.result["recorded"]["seconds"] = float(parts[1].split()[0])
        if high:
            assert opened.result["recorded"]["alert"][0] == "Video Recording Stopped", f"CameraUI's alert said {opened.result['recorded']['alert']}"
            assert abs(seconds - 2) < 0.3, f"the movie is {seconds} s long, where CameraUI's longest is 2 s"
            assert parts[2] == "1920 x 1080", f"the movie is {parts[2]}, not of high quality"
        else:
            assert abs(seconds - opened.result["recorded"]["betweenTaps"]) < 2, f"the movie is {seconds} s long"
        if trim:
            # CameraUI gives the whole movie, and the range chosen as two private keys (camera-views-141).
            chosen = opened.result["recorded"]["editingRange"] = given.get("editingRange")
            assert chosen and chosen[0] < 0.5 and abs(chosen[1] - seconds / 2) < seconds / 4, f"the range chosen was {chosen} of {seconds} s"
        movies = opened.result["movies"] = movies_of(opened.udid, opened.result["app"], opened.out, began)
        for movie in movies:
            heard = movie.get("sound") or {}
            say(f"{movie['file']}: {', '.join(stream.get('codec_name', '?') for stream in movie.get('streams', []))}; "
                f"sound {heard.get('seconds')} s at {heard.get('level')} dB, pitch {heard.get('mainPitch')}")
        assert any(movie["file"] == parts[0][len("movie: "):] for movie in movies), "the movie given is not in the app's tmp folder"
        if sound:
            assert parts[-1] == "sound", "the movie has no sound"
            pitch = next(((movie.get("sound") or {}).get("mainPitch") for movie in movies if movie.get("sound")), None)
            assert pitch and abs(pitch - SOUND_HEARD["frequency"]) < 5, f"the movie's sound is not the tone heard: pitch {pitch}"
    view = "video" if video else "video-high" if high else "trim" if trim else "front" if front else "edit" if edit else "live" if live else "camera"
    return camera_view(label, build_label, fixture, port, view, f"qr:{PICKER_CODE}", steps, prepare)


def scanner(label, build_label, fixture, port, tap=False):
    """VisionKit's DataScannerViewController: a QR code and then text, each read from the frames and given to the app's
    delegate, which writes each item down as it is added. With TAP, the fixture's "scanner-tap": once the code is read,
    it is tapped where VisionKit has it, and the app is to be given the tap, a photo from the scanner and its zoom at 2,
    read back from the scanner and from the camera. The zoom would cut the text short, so it is not shown then."""
    def steps(opened):
        def read(wanted):
            return any(" ".join(item.split()) == wanted for item in opened.said().get("scanned", []))

        assert opened.result["opened"].get("presented") == "VisionKit.DataScannerViewController", f"no scanner: {json.dumps(opened.result['opened'])[:300]}"
        items = (("code", f"qr:{SCANNER_CODE}", f"barcode: {SCANNER_CODE}"), ("text", f"text:{SCANNER_TEXT}", f"text: {SCANNER_TEXT}"))
        for kind, source, wanted in items[:1] if tap else items:
            if source != opened.result["shown"]:
                show(source, "both", opened.port)
            began = time.time()
            assert until(lambda: read(wanted), 60), f"VisionKit read no {kind}: the app has {opened.said().get('scanned')}"
            opened.result.setdefault("seconds", {})[kind] = round(time.time() - began, 1)
            opened.screenshot(f"{kind}.png")
            say(f"VisionKit read the {kind} in {opened.result['seconds'][kind]} s: {kind}.png")
        if tap:
            assert until(lambda: opened.said().get("codeAt"), 30), f"VisionKit gave the app no place for the code: {opened.said()}"
            opened.tap("code", opened.said()["codeAt"])
            assert until(lambda: "tapped" in opened.said(), 30), f"VisionKit gave the app no tap: {opened.said()}"
            assert until(lambda: "cameraZoom" in opened.said(), 60), f"no photo or zoom from the scanner: {opened.said()}"
            opened.screenshot("zoomed.png")
            said = opened.said()
            opened.result.update({key: said.get(key) for key in ("codeAt", "tapped", "scannerPhoto", "zoomRange", "zoomFactor", "cameraZoom")})
            say(f"tapped {said['tapped']}; photo {said['scannerPhoto']}; zoom {said['zoomFactor']} of {said['zoomRange']}, the camera's "
                f"{said['cameraZoom']}: zoomed.png")
            assert said["tapped"] == f"barcode: {SCANNER_CODE}", f"the tap was on {said['tapped']}"
            assert not str(said["scannerPhoto"]).startswith("failed"), f"the scanner's photo {said['scannerPhoto']}"
            assert said["zoomFactor"] == 2 and said["cameraZoom"] == 2, f"the zoom was {said['zoomFactor']}, the camera's {said['cameraZoom']}"
        opened.result["scanned"] = opened.said().get("scanned")
    return camera_view(label, build_label, fixture, port, "scanner-tap" if tap else "scanner", f"qr:{SCANNER_CODE}", steps)


# What `document` has the sheet of paper say, a line at a time.
DOCUMENT_LINES = ("attrapp", "Receipt 2026-12-11", "Coffee 3.50", "Bread 2.20", "Total 5.70")


def document_picture(folder):
    """A sheet of paper with DOCUMENT_LINES on it, turned a little, on a dark desk: what a document camera is pointed
    at, drawn with PIL into FOLDER/document.png. The sheet takes 42% of the picture's width: a phone's screen shows
    the middle 61% of a 3:4 picture across, and VisionKit's document camera takes a page only once all its corners
    are on the screen (-[ICDocCamViewController validRect:], camera-document.md)."""
    from PIL import Image, ImageDraw, ImageFont
    desk = (52, 46, 40)
    sheet = Image.new("RGB", (600, 848), "white")
    draw, font = ImageDraw.Draw(sheet), ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 44)
    for number, line in enumerate(DOCUMENT_LINES):
        draw.text((60, 90 + number * 80), line, fill="black", font=font)
    turned = sheet.rotate(4, expand=True, fillcolor=desk)
    picture = Image.new("RGB", (1440, 1920), desk)
    picture.paste(turned, ((picture.width - turned.width) // 2, (picture.height - turned.height) // 2))
    path = pathlib.Path(folder) / "document.png"
    picture.save(path)
    return path


def document(label, build_label, fixture, port):
    """VisionKit's document camera (VNDocumentCameraViewController) pointed at a sheet of paper on a desk
    (document_picture): it is to find the sheet and take the page by itself, as its automatic shutter does, and once
    Save is tapped the app is to be given the page upright, with the sheet's lines on it as Vision reads them."""
    folder = pathlib.Path(tempfile.mkdtemp())
    picture = document_picture(folder)

    def pages(opened):
        states = opened.said().get("documentStates") or []
        found = re.search(r"pages (\d+)", states[-1]) if states else None
        return int(found.group(1)) if found else 0

    def steps(opened):
        shutil.copyfile(picture, opened.out / "document.png")
        assert opened.result["opened"].get("presented"), f"no document camera: {json.dumps(opened.result['opened'])[:300]}"
        taken = until(lambda: pages(opened) >= 1, 60)
        opened.screenshot("taken.png")
        assert taken, f"the document camera took no page: {json.dumps((opened.said().get('documentStates') or ['nothing'])[-1])[:600]}"
        opened.tap("save", SAVE)
        given = until(lambda: opened.said().get("state") == "scanned", 60)
        opened.screenshot("saved.png")
        said = opened.result["said"] = opened.said()
        assert given, f"the app was given no scan: {said.get('state')}, {said.get('document')}"
        sizes = [tuple(map(int, size.split(" x "))) for size in re.findall(r"\d+ x \d+", said.get("document", ""))]
        assert sizes and all(width < height for width, height in sizes), f"the pages are not upright: {said.get('document')}"
        read = said.get("documentText") or []
        assert all(line in read for line in DOCUMENT_LINES), f"the first page reads {read}, not {list(DOCUMENT_LINES)}"
    try:
        return camera_view(label, build_label, fixture, port, "document", f"image:{picture}", steps)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# What `turned` has the host that `attrapp camera on` started show the app.
TURNED_CODE = "attrapp camera on"


def asked_and_allowed(home):
    """Whether the home-screen process showed tccd's camera question and gave its answer, allow, itself: home.ndjson's
    records as boot_empty writes them."""
    steps = lines(home)
    shown = [step["detail"]["token"] for step in steps if step.get("step") == "alert shown"
             and step["detail"].get("source") == "tccd" and "access your camera" in step["detail"].get("header", "")]
    return any(step.get("step") == "alert answered" and step["detail"].get("token") in shown
               and step["detail"].get("by", "").endswith("allow") for step in steps)


def turned(label, fixture):
    """`attrapp camera on` and `off` as an agent uses them, in the lab's almost-empty device booted as this Mac boots
    one, its permission questions answered allow by the home-screen process after 10 s. FIXTURE's app (Scanner)
    installed with no answer of the camera's, the camera turned on (`turn`), a QR code shown, and the app opened with
    a plain `simctl launch`: whether its library asked the host that `on` started and was sent the code, and whether
    the device's tccd asked for the camera and the home-screen process allowed it. Then the camera turned off, which
    stops that host, and the app opened again without the library. Pictures of the screen, the host's record, the
    home screen's and the app's logs into evidence/LABEL. The result, with "stopped" where a step failed."""
    import flight_device as flight                  # here: the flight recorder imports this module too
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    assert sources(5820) is None, "a camera host answers on port 5820 already, which `on` would use"
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=name, udid=udid), checks={})
    began, log, checks, turned_on = time.time(), held_host(udid).parent / "host.log", result["checks"], False
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        flight.access(udid, bundle, "kTCCServiceCamera", "reset")    # as somebody who has not been asked yet
        before = len(lines(log))
        result["on"] = turn(udid, True)
        turned_on = True
        say(f"on: {result['on']}")
        checks["`on` put the library into the device's apps and started a host"] = bool(result["on"]["on"] and result["on"]["host"]["started"])
        result["shown"] = show(f"qr:{TURNED_CODE}")
        launched = xctest.simctl("launch", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        sent = lambda: [line for line in lines(log)[before:] if line.get("event") == "code" and line.get("string") == TURNED_CODE]
        checks["the app's library asked that host and was sent the code"] = until(lambda: bool(sent()), 90)
        checks["the device's tccd asked for the camera and the home screen allowed it"] = until(lambda: asked_and_allowed(out / "home.ndjson"), 30)
        xctest.simctl("io", udid, "screenshot", str(out / "on.png"), limit=60)
        result["off"] = turn(udid, False)
        turned_on = False
        say(f"off: {result['off']}")
        checks["`off` stopped the host that `on` started"] = result["off"]["hostStopped"] == result["on"]["host"]["started"] and sources(5820) is None
        relaunched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle], capture_output=True, text=True, timeout=120)
        assert relaunched.returncode == 0, f"launch without the camera exited {relaunched.returncode}: {relaunched.stderr.strip()[:300]}"
        pid = relaunched.stdout.strip().rpartition(" ")[2]          # "BUNDLE: PID"
        until(lambda: False, 5)                      # the app's first moments, in which the library would say it is there
        xctest.simctl("io", udid, "screenshot", str(out / "off.png"), limit=60)
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - began) / 60) + 2}m", "--style", "compact",
                             "--predicate", f'process == "{executable}"', limit=600)
        (out / "app-log.txt").write_text(said.stdout[-20_000_000:])
        # The process opened again, by its own lines: the one before it says the host went away as `off` stops it.
        own = [line for line in said.stdout.splitlines() if f"[{pid}:" in line]
        result["openedAgain"] = dict(pid=pid, lines=len(own))
        checks["the app opened again after `off` had no library"] = bool(own) and not any("attrapp-camera:" in line for line in own)
        checks["the app was told the camera allowed"] = "the device answered the camera question: allowed" in said.stdout
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if turned_on:
            result["offAtTheEnd"] = turn(udid, False)
        if log.exists():
            shutil.copyfile(log, out / "host.log")
        for check, passed in checks.items():
            say("ok  " if passed else "FAIL", check)
        result["passed"] = "stopped" not in result and bool(checks) and all(checks.values())
        end(result, out, udid, name, began, None)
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
    if arguments[:1] == ["picker"] and len(arguments) == 4:
        result = picker(arguments[1], arguments[2], arguments[3], int(options.get("port", 5824)), "video" in flags, "sound" in flags,
                        "front" in flags, "edit" in flags, "high" in flags, "trim" in flags, "live" in flags)
        raise SystemExit(1 if "stopped" in result else 0)
    if arguments[:1] == ["scanner"] and len(arguments) == 4:
        result = scanner(arguments[1], arguments[2], arguments[3], int(options.get("port", 5825)), "tap" in flags)
        raise SystemExit(1 if "stopped" in result else 0)
    if arguments[:1] == ["document"] and len(arguments) == 4:
        raise SystemExit(1 if "stopped" in document(arguments[1], arguments[2], arguments[3], int(options.get("port", 5824))) else 0)
    if arguments[:1] == ["turned"] and len(arguments) == 3:
        raise SystemExit(0 if turned(arguments[1], arguments[2])["passed"] else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 4:
        result = tests(arguments[1], arguments[2], arguments[3], int(options.get("port", 5823)), "keyboard" in flags, "sound" in flags,
                       options.get("dog"))
        raise SystemExit(1 if "stopped" in result or any(outcome.get("verdict") != "succeeded" for outcome in result["tests"]) else 0)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
