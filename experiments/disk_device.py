#!/usr/bin/env python3
"""A full disk for one app in a Simulator (TODO T47).

    disk_device.py set DEVICE BUNDLE [full | free BYTES | normal]
                                            gives the app BUNDLE in a booted Simulator device, the lab's or anybody's, a
                                            disk of its own that is full, or that has BYTES left (4M, 512K, 1G or a plain
                                            number), or gives it the Mac's disk back, and says what it has now. Without
                                            WHAT it says what the app has. `normal` also works on a device that is shut
                                            down. Boots nothing
    disk_device.py run LABEL FIXTURE [--port=5862]
                                            boot the lab's almost-empty device "SIMULACRUM DISK", install FIXTURE's app (a
                                            build of experiments/disk/app by `xctest_device.py build`), open it, make its
                                            disk full, leave it 4 MB, then 512 KB, then give it back. What the app said
                                            after each step, a picture and the device's weight go to evidence/LABEL; the
                                            device is shut down again and nothing is left mounted
    disk_device.py tests LABEL FIXTURE      the app's UI test through `xcodebuild test-without-building` in the same
                                            device, with the app's disk made full before the test runs

Real first. An app in a Simulator is a Mac process, and every way iOS has of asking how much room there is ends in the
kernel's statfs of the volume that holds the path: `volumeAvailableCapacity` and `volumeTotalCapacity`, the file
manager's `systemFreeSize`, statfs and statvfs themselves. The "important usage" and "opportunistic usage" keys ask the
CacheDelete daemon (deleted) first; the Simulator runtime has no launch job for it, and without it they answer what
statfs says (read in CoreServicesInternal; measured). So the app's data container is put on a small volume of its own:
a disk image (HFS+, made and attached by hdiutil as the Mac's user, no sudo, not shown in the Finder) with the
container's contents copied in, attached over the container's folder, and a filler file at its root that leaves the
bytes asked for, to the volume's block. Then every number the app reads and every write it makes are real, with no
library in the app: write(2) gets ENOSPC, Data.write NSFileWriteOutOfSpaceError (640), SQLite SQLITE_FULL, a download
fails. The amount can be changed while the app runs. The first change and the way back end the app (and open it again
if it was open): files it holds open would otherwise stay on the other disk. The way back copies what is on the volume
into the container's folder, detaches the image and deletes it.

Where the images and their records are: build/disk/UDID/ (`set`), or evidence/LABEL (`run`, `tests`). The record of each
app's disk is build/disk/UDID/BUNDLE.json; `hdiutil info` says where its image is attached now (an install moves a
container's folder, and the mount with it).
"""
import ctypes
import errno
import http.server
import json
import os
import pathlib
import plistlib
import re
import shutil
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
# A lab device of its own, made like xctest_device's almost-empty one, so that a journey here need not wait for others.
DEVICE = "SIMULACRUM DISK"
RECORDS = ROOT / "build" / "disk"
FILLER = ".attrapp-filler"
METADATA = ".com.apple.mobile_container_manager.metadata.plist"
# What the Mac puts at a volume's root, or attrapp does, that is not the app's: never copied back into its container.
VOLUME_OWN = {FILLER, ".fseventsd", ".Trashes", ".Spotlight-V100", ".TemporaryItems", ".DocumentRevisions-V100", ".metadata_never_index"}
# The lab keeps its disk images small: the Mac they run on may itself be short of room.
SMALLEST, LARGEST, SLACK = 8 << 20, 64 << 20, 4 << 20
UNITS = {"": 1, "B": 1, "K": 1 << 10, "KB": 1 << 10, "M": 1 << 20, "MB": 1 << 20, "G": 1 << 30, "GB": 1 << 30}
AGAIN = "dev.scratch.simulacrum.room.again"        # the fixture reads and writes again when this is posted
WRITE, DOWNLOAD = 1 << 20, 2 << 20


class TooSmall(RuntimeError):
    """The volume cannot give that much room: its image has to be made again."""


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


def tool(command, limit=300):
    """One of the Mac's tools (hdiutil, ditto), in one place so that the tests can stand in for them."""
    return subprocess.run(command, capture_output=True, text=True, timeout=limit)


def check(done, what):
    if done.returncode:
        raise RuntimeError(f"{what} exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
    return done


# What is asked.

def amount(text):
    """Bytes from 4M, 512K, 1G, 4MB or a plain number; K, M and G are 1024, 1024² and 1024³."""
    found = re.fullmatch(r"(\d+)([KMG]?B?)", text.strip().upper())
    if not found:
        raise ValueError(f"{text!r} is not an amount: give 4M, 512K, 1G or a number of bytes")
    return int(found.group(1)) * UNITS[found.group(2)]


def parse(words):
    """WHAT as (what, bytes left), or None for no change."""
    words = list(words)
    if not words:
        return None
    if words == ["full"]:
        return ("full", 0)
    if words == ["normal"]:
        return ("normal", None)
    if len(words) == 2 and words[0] == "free":
        return ("free", amount(words[1]))
    raise ValueError(f"{' '.join(words)!r} is none of: full, free BYTES (4M, 512K, 1G or a number), normal")


# The device, the app and the Mac's disk images.

def find(device, running=True):
    """(UDID, state) of the Simulator device of that UDID or name."""
    listing = json.loads(xctest.simctl("list", "devices", "-j", limit=180).stdout)
    found = [each for group in listing["devices"].values() for each in group if device in (each["udid"], each["name"])]
    if not found:
        raise ValueError(f"no Simulator device is called {device}")
    chosen = [each for each in found if each["state"] == "Booted"] or found
    if len(chosen) > 1:
        raise ValueError(f"{len(chosen)} devices are called {device}; give its UDID")
    if running and chosen[0]["state"] != "Booted":
        raise ValueError(f"{device} is not booted. An app's disk is changed while its device runs; a device that attrapp "
                         f"serves has no apps of its own")
    return chosen[0]["udid"], chosen[0]["state"]


def container(udid, bundle):
    """The app's data container on the Mac, or None when it is not installed (or the device is not running)."""
    found = xctest.simctl("get_app_container", udid, bundle, "data", limit=60)
    path = found.stdout.strip()
    return pathlib.Path(path) if found.returncode == 0 and path else None


def room(path):
    """What statvfs says of the volume that holds `path`, as iOS's frameworks read it."""
    stats = os.statvfs(path)
    return dict(free=stats.f_bavail * stats.f_frsize, size=stats.f_blocks * stats.f_frsize, block=stats.f_frsize)


def attached():
    """Every disk image the Mac has attached, and where: {image path: [mount points]}."""
    shown = check(tool(["/usr/bin/hdiutil", "info", "-plist"], 120), "hdiutil info")
    images = plistlib.loads(shown.stdout.encode()).get("images", [])
    return {image["image-path"]: [entity["mount-point"] for entity in image.get("system-entities", []) if entity.get("mount-point")]
            for image in images}


def record_path(udid, bundle):
    return RECORDS / udid / f"{bundle}.json"


def disk(udid, bundle):
    """The record of the app's own disk, with where its image is mounted now, or None when it has the Mac's."""
    path = record_path(udid, bundle)
    if not path.exists():
        return None
    record = json.loads(path.read_text())
    record["mountedOn"] = next(iter(attached().get(record["image"], [])), None)
    return record


def write_record(udid, bundle, record):
    path = record_path(udid, bundle)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({key: value for key, value in record.items() if key != "mountedOn"}, indent=1) + "\n")


def staging(udid, bundle):
    """Where an image is attached while it is filled or read back: in the device's own folder, as the container is."""
    return xctest.SIMULATORS / udid / "data/tmp" / f"attrapp-disk-{bundle}"


def used(folder, leave_out=()):
    """The bytes that a folder's files and folders take on their disk, but those at its top named in `leave_out`."""
    total = 0
    for top, folders, files in os.walk(folder):
        if top == str(folder):
            folders[:] = [name for name in folders if name not in leave_out]
            files = [name for name in files if name not in leave_out]
        for name in folders + files:
            try:
                total += os.lstat(os.path.join(top, name)).st_blocks * 512
            except OSError:
                pass
    return total


def image_size(contents, left):
    """A disk image big enough for the app's files and `left` bytes more, in whole megabytes."""
    wanted = max(SMALLEST, contents + contents // 4 + left + SLACK)
    wanted = -(-wanted // (1 << 20)) << 20
    if wanted > LARGEST:
        raise ValueError(f"the app's files ({contents >> 20} MB) and {left} bytes left would need a disk image of {wanted >> 20} MB; "
                         f"the lab keeps them to {LARGEST >> 20} MB (LARGEST in disk_device.py)")
    return wanted


def copy_attributes(source, target):
    """The extended attributes of a folder itself, which ditto leaves out when it copies into one that exists. A
    container's folder carries containermanagerd's identity (com.apple.containermanager.identity)."""
    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    libc.listxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
    libc.getxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
    libc.setxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_int]
    libc.listxattr.restype = libc.getxattr.restype = ctypes.c_ssize_t
    source, target = os.fsencode(source), os.fsencode(target)
    size = libc.listxattr(source, None, 0, 0)
    if size <= 0:
        return []
    names = ctypes.create_string_buffer(size)
    libc.listxattr(source, names, size, 0)
    copied = []
    for name in names.raw[:size].split(b"\0"):
        length = libc.getxattr(source, name, None, 0, 0, 0) if name else -1
        if length < 0:
            continue
        value = ctypes.create_string_buffer(max(length, 1))
        libc.getxattr(source, name, value, length, 0, 0)
        if libc.setxattr(target, name, value, length, 0, 0) == 0:
            copied.append(name.decode())
    return copied


def grow(filler, count):
    """`count` bytes more of zeros in the filler, written for real, so that the volume's blocks are taken."""
    chunk = bytes(1 << 20)
    descriptor = os.open(filler, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        while count > 0:
            count -= os.write(descriptor, chunk[:min(len(chunk), count)])
        os.fsync(descriptor)
    except OSError as error:
        if error.errno != errno.ENOSPC:
            raise
    finally:
        os.close(descriptor)


def fill(volume, left):
    """The filler at the volume's root grown or cut until the volume has `left` bytes free, to its block (a file that
    grows may take a block of the volume's own for its extents, so it is asked again); what the volume has then."""
    filler = pathlib.Path(volume) / FILLER
    for _ in range(12):
        now = room(volume)
        goal = left - left % now["block"]
        if now["free"] == goal:
            break
        have = filler.stat().st_size if filler.exists() else 0
        if now["free"] > goal:
            grow(filler, now["free"] - goal)
        elif now["free"] + have >= goal:
            os.truncate(filler, have - (goal - now["free"]))
        else:
            raise TooSmall(f"the volume has {now['free']} bytes free and a filler of {have}; {left} cannot be left")
    return room(volume)


def attach(image, at, readonly=False):
    pathlib.Path(at).mkdir(parents=True, exist_ok=True)
    check(tool(["/usr/bin/hdiutil", "attach", "-nobrowse", "-noautoopen", "-noverify", *(["-readonly"] if readonly else []),
                "-mountpoint", str(at), str(image)], 300), "hdiutil attach")


def holders(at):
    """The processes that have a file open on the volume mounted at `at`, as lsof names them."""
    try:
        listed = tool(["/usr/sbin/lsof", "-F", "c", "+f", "--", str(at)], 60).stdout
    except subprocess.TimeoutExpired:
        return ["(lsof took longer than a minute)"]
    return sorted({line[1:] for line in listed.splitlines() if line.startswith("c")})


def disk_of(at):
    """The device node (/dev/diskN) of the disk image whose volume is mounted at `at`, or None."""
    shown = check(tool(["/usr/bin/hdiutil", "info", "-plist"], 120), "hdiutil info")
    for image in plistlib.loads(shown.stdout.encode()).get("images", []):
        entities = image.get("system-entities", [])
        if any(entity.get("mount-point") == str(at) for entity in entities):
            return entities[0].get("dev-entry")
    return None


def detach(at, force=False, limit=30):
    """Detached, or an error. The volume is unmounted with umount, which refuses while a process holds a file on it and
    does not wait otherwise (hdiutil's own detach often waits ten seconds more for a volume just written to, the device
    booted or not; measured, disk-explore-6 and -7), and its disk image is then ejected. A busy volume is asked again for
    `limit` seconds, and only then, if `force`, detached by force. What held it, the first time it was busy, is said."""
    disk = disk_of(at)
    end, tries, held = time.time() + limit, 0, None
    while True:
        tries += 1
        done = tool(["/sbin/umount", str(at)], 120)
        if done.returncode == 0:
            if disk:
                check(tool(["/usr/bin/hdiutil", "detach", disk], 120), "hdiutil detach")
            return "detached" + (f" at try {tries}; it was held by {', '.join(held) or 'nothing lsof saw'}" if held is not None else "")
        if held is None:
            held = holders(at)
        if time.time() > end:
            break
        time.sleep(1)
    if force and tool(["/usr/bin/hdiutil", "detach", "-force", disk or str(at)], 120).returncode == 0:
        return f"detached by force; it was held by {', '.join(held) or 'nothing lsof saw'}"
    raise RuntimeError(f"could not detach {at}, held by {', '.join(held) or 'nothing lsof saw'}: {(done.stderr or done.stdout).strip()[:300]}")


def owner(folder):
    """The bundle identifier that a container's own metadata names, or None."""
    try:
        return plistlib.loads((pathlib.Path(folder) / METADATA).read_bytes()).get("MCMMetadataIdentifier")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None


def make(udid, bundle, home, left, folder=None):
    """The app's data container on a volume of its own with `left` bytes free. The app must not be running: the
    container's contents are copied in, and files it held open would stay on the Mac's disk."""
    began, phases = time.time(), {}

    def lap(name):
        phases[name] = round(time.time() - began - sum(phases.values()), 2)

    folder = pathlib.Path(folder or RECORDS / udid)
    folder.mkdir(parents=True, exist_ok=True)
    image = (folder / f"{bundle}-{time.strftime('%Y%m%d-%H%M%S')}.dmg").resolve()
    size = image_size(used(home), left)
    check(tool(["/usr/bin/hdiutil", "create", "-size", f"{size >> 20}m", "-fs", "HFS+", "-volname", "Data", "-layout", "NONE", str(image)], 300),
          "hdiutil create")
    lap("create")
    record = dict(bundle=bundle, image=str(image), size=size, container=str(home), made=time.strftime("%Y-%m-%dT%H:%M:%S"), left=left, state="made")
    write_record(udid, bundle, record)
    stage = staging(udid, bundle)
    attach(image, stage)
    lap("attachToFill")
    try:
        # No fsevents log and no Spotlight index on the volume: either would take its room while the app runs.
        (stage / ".fseventsd").mkdir(exist_ok=True)
        (stage / ".fseventsd" / "no_log").touch()
        (stage / ".metadata_never_index").touch()
        check(tool(["/usr/bin/ditto", str(home), str(stage)], 600), "ditto")
        lap("copy")
        record["attributes"] = copy_attributes(home, stage)
        fill(stage, left)
        lap("fill")
    finally:
        record["detachFromFill"] = detach(stage, force=True)
        if stage.is_dir() and not any(stage.iterdir()):
            stage.rmdir()
        lap("detachFromFill")
    attach(image, home)
    lap("attachOverTheContainer")
    record["state"] = "attached"
    write_record(udid, bundle, record)
    return dict(record, seconds=round(time.time() - began, 1), phases=phases)


def copy_back(stage, home):
    """What is on the volume, but the volume's own files, in place of what the container's folder held before."""
    fresh = stage.parent / f"{stage.name}.back"
    if fresh.exists():
        shutil.rmtree(fresh)
    fresh.mkdir(parents=True)
    for entry in sorted(stage.iterdir()):
        if entry.name not in VOLUME_OWN:
            check(tool(["/usr/bin/ditto", str(entry), str(fresh / entry.name)], 600), "ditto")
    for entry in list(home.iterdir()):
        shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
    for entry in list(fresh.iterdir()):
        entry.rename(home / entry.name)                # the same disk: each one moves whole
    fresh.rmdir()


def back(udid, bundle, record, force=False):
    """The Mac's disk again: the volume detached, what the app left on it copied back into its container's folder, and
    the image deleted. The app must not be running. An app that was uninstalled meanwhile left an empty volume (its
    container was emptied there, and the folder under it, which was not, is removed as the uninstall would have)."""
    mounted = record.get("mountedOn")
    home = pathlib.Path(mounted or record["container"])
    done = dict(image=record["image"])
    uninstalled = bool(mounted) and owner(mounted) is None
    if mounted:
        record["state"] = "detaching"
        write_record(udid, bundle, record)
        began = time.time()
        done["detach"] = detach(mounted, force)
        done["secondsToDetach"] = round(time.time() - began, 1)
    if uninstalled:
        if owner(home) == bundle:
            shutil.rmtree(home)
        done["uninstalled"] = True
    elif record.get("state") in ("attached", "detaching") and pathlib.Path(record["image"]).exists():
        began, stage = time.time(), staging(udid, bundle)
        attach(record["image"], stage, readonly=True)
        try:
            copy_back(stage, home)
        finally:
            done["detachAfterCopy"] = detach(stage, force=True)
        done["copiedBack"], done["secondsToCopyBack"] = str(home), round(time.time() - began, 1)
    pathlib.Path(record["image"]).unlink(missing_ok=True)
    record_path(udid, bundle).unlink(missing_ok=True)
    for leftover in (staging(udid, bundle),):
        if leftover.is_dir() and not any(leftover.iterdir()):
            leftover.rmdir()
    return done


def terminate(udid, bundle):
    """Whether the app was running; it is not now."""
    return xctest.simctl("terminate", udid, bundle, limit=60).returncode == 0


def apply(udid, bundle, step, folder=None, reopen=True):
    """One change; what was done. With `reopen`, an app that had to be ended is opened again."""
    what, left = step
    record = disk(udid, bundle)
    done = dict(what=what, left=left)
    if what == "normal":
        if not record:
            return dict(done, already=True)
        done["ended"] = terminate(udid, bundle)
        done.update(back(udid, bundle, record))
    else:
        if record and not record.get("mountedOn"):
            done["recovered"] = back(udid, bundle, record)     # an image of an earlier time, not attached
            record = None
        if record:
            try:
                now = fill(record["mountedOn"], left)
                record["left"] = left
                write_record(udid, bundle, record)
                # The app keeps running: it sees the new room the next time it asks.
                return dict(done, ended=False, free=now["free"], size=now["size"], image=record["image"])
            except TooSmall:
                image_size(used(record["mountedOn"], VOLUME_OWN), left)    # refused here, before anything is ended
                done["ended"] = terminate(udid, bundle)
                done["madeAgain"] = back(udid, bundle, record)
        home = container(udid, bundle)
        if not home:
            raise ValueError(f"{bundle} is not installed in {udid}")
        image_size(used(home), left)                   # refused here, before the app is ended
        done["ended"] = terminate(udid, bundle) or done.get("ended", False)
        record = make(udid, bundle, home, left, folder)
        now = fill(home, left)
        done.update(free=now["free"], size=now["size"], image=record["image"], secondsToMake=record["seconds"], phases=record["phases"],
                    detachFromFill=record.get("detachFromFill"))
    if reopen and done.get("ended"):
        opened = xctest.simctl("launch", udid, bundle, limit=120)
        done["reopened"] = opened.returncode == 0
    return done


def current(udid, bundle):
    """What the app has now: the Mac's disk, or a volume of its own and its room."""
    record = disk(udid, bundle)
    if not record:
        home = container(udid, bundle)
        return dict(disk="normal", **({key: value for key, value in room(home).items() if key != "block"} if home else {}))
    where = record.get("mountedOn")
    if not where:
        return dict(disk="not attached", image=record["image"], container=record["container"])
    now = room(where)
    return dict(disk="full" if now["free"] == 0 else "free", free=now["free"], size=now["size"], image=record["image"], mountedOn=where)


def change(device, bundle, words, folder=None, reopen=True):
    """`attrapp state DEVICE disk BUNDLE …` to be: the change, then what the app has."""
    step = parse(words)
    udid, state = find(device, running=bool(step) and step[0] != "normal")
    done = dict(device=udid, app=bundle)
    if step:
        done["changed"] = apply(udid, bundle, step, folder, reopen and state == "Booted")
    done["now"] = current(udid, bundle)
    return done


def everything_back(udid, force=True):
    """Every app of the device on the Mac's disk again, and no image of ours left attached in its folder."""
    done = []
    for path in sorted((RECORDS / udid).glob("*.json")):
        bundle = path.stem
        try:
            record = disk(udid, bundle)
            terminate(udid, bundle)
            done.append(dict(app=bundle, **back(udid, bundle, record, force)))
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            done.append(dict(app=bundle, error=f"{type(error).__name__}: {error}"))
    folder = str(xctest.SIMULATORS / udid) + "/"
    for image, points in attached().items():
        for point in points:
            if point.startswith(folder):
                done.append(dict(image=image, leftAttached=point, detach=detach(point, force=True, limit=5)))
    return done


def left_attached(udid, also=None):
    """Mount points of images in the device's folder, or of images in `also`."""
    folder = str(xctest.SIMULATORS / udid) + "/"
    return [dict(image=image, mountedOn=point) for image, points in attached().items() for point in points
            if point.startswith(folder) or (also and image.startswith(str(also)))]


# The journey.

class Bytes(http.server.BaseHTTPRequestHandler):
    """GET /bytes/N: N bytes, for the app to download."""
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        found = re.fullmatch(r"/bytes/(\d+)", self.path)
        count = int(found.group(1)) if found else 0
        self.send_response(200 if found else 404)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(count))
        self.end_headers()
        chunk = bytes([7]) * (1 << 16)
        try:
            while count > 0:
                self.wfile.write(chunk[:min(len(chunk), count)])
                count -= min(len(chunk), count)
        except (BrokenPipeError, ConnectionResetError):
            pass                                     # an app that had no room for it stopped reading

    def log_message(self, *arguments):
        pass


class Server(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass                                         # an app that ran out of room drops the connection


def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/disk/app` first"
    return app


def report(path):
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return None


def line(said, name):
    return next((text for text in (said or {}).get("lines", []) if text.startswith(name)), "")


def judge(name, said, mac):
    """What the app was to say after the step `name`, given what the Mac reads of the same volume: {check: bool}."""
    statfs, keys = said["statfs"], said["keys"]
    values = {key: keys[key].get("value") for key in ("available", "important", "opportunistic", "total")}
    if name == "as it is":
        return dict(onTheMacsVolume=statfs["size"] == mac["size"] and statfs["size"] > LARGEST,
                    keysFollowStatfs=all(abs((values[key] or 0) - statfs["free"]) < (256 << 20) for key in ("available", "important", "opportunistic")),
                    writesWork=all(line(said, way).endswith(": ok") for way in WAYS),
                    downloadWorks=line(said, "download").startswith(f"download: 200, {DOWNLOAD} bytes"))
    keysEqual = all(values[key] == statfs["free"] for key in ("available", "important", "opportunistic")) and values["total"] == statfs["size"]
    onItsOwn = statfs["size"] == mac["size"] and statfs["size"] <= LARGEST
    if name == "full":
        return dict(onItsOwnVolume=onItsOwn, nothingLeft=statfs["free"] == 0, keysFollowStatfs=keysEqual,
                    writeFails="(28)" in line(said, "write(2)"), dataWriteFails="NSCocoaErrorDomain 640" in line(said, "Data.write"),
                    sqliteFails=line(said, "SQLite").endswith(("(13)", "(14)")), downloadFails=not line(said, "download").startswith("download: 200"))
    if name == "free 4M":
        return dict(onItsOwnVolume=onItsOwn, fourMegabytesLeft=(4 << 20) - (256 << 10) <= statfs["free"] <= 4 << 20, keysFollowStatfs=keysEqual,
                    writesWork=all(line(said, way).endswith(": ok") for way in WAYS),
                    downloadWorks=line(said, "download").startswith(f"download: 200, {DOWNLOAD} bytes"))
    if name == "free 512K":
        written = re.search(r"after (\d+)$", line(said, "write(2)"))
        return dict(onItsOwnVolume=onItsOwn, halfAMegabyteLeft=(256 << 10) <= statfs["free"] <= 512 << 10, keysFollowStatfs=keysEqual,
                    writeStopsWhereTheRoomEnds=bool(written) and int(written.group(1)) <= statfs["free"] and "(28)" in line(said, "write(2)"),
                    dataWriteFails="NSCocoaErrorDomain 640" in line(said, "Data.write"), sqliteFull=line(said, "SQLite").endswith("(13)"),
                    downloadFails=not line(said, "download").startswith("download: 200"))
    return dict(backOnTheMacsVolume=statfs["size"] > LARGEST and statfs["size"] == mac["size"], keysFollowStatfs=values["total"] == statfs["size"],
                writesWork=all(line(said, way).endswith(": ok") for way in WAYS),
                downloadWorks=line(said, "download").startswith(f"download: 200, {DOWNLOAD} bytes"))


WAYS = ("write(2)", "Data.write", "NSData atomic", "SQLite")
TOUR = [("as it is", None), ("full", ["full"]), ("free 4M", ["free", "4M"]), ("free 512K", ["free", "512K"]), ("normal", ["normal"])]
MARK = "Documents/made-while-small.txt"


def run(label, fixture, port):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    server = Server(("127.0.0.1", port), Bytes)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), weights={}, steps=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        # CacheDelete's own account of what it is asked, kept in the device's log at every level for the journey: it
        # writes there when an app asks it for a volume's room.
        xctest.simctl("spawn", udid, "log", "config", "--subsystem", "com.apple.cache_delete", "--mode", "level:debug,persist:debug", limit=60)
        launches, mark = 0, None
        for index, (name, words) in enumerate(TOUR):
            started = time.time()
            entry = dict(step=name, words=words)
            result["steps"].append(entry)
            if words:
                entry["changed"] = apply(udid, bundle, parse(words), folder=out, reopen=False)
            if name == "free 4M":
                # A file made while the app's disk is its own, to be found in its container afterwards; then the room
                # asked for again, since the file took a block of it.
                mark = f"made at {time.strftime('%H:%M:%S')} on the app's own volume"
                (pathlib.Path(disk(udid, bundle)["mountedOn"]) / MARK).write_text(mark)
                fill(disk(udid, bundle)["mountedOn"], amount("4M"))
            told = out / f"app-{launches}.json"
            seen = report(told)
            if not seen or entry.get("changed", {}).get("ended") or name == "normal":
                launches += 1
                told = out / f"app-{launches}.json"
                launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, "-report", str(told), "-write", str(WRITE),
                                         "-download", f"http://127.0.0.1:{port}/bytes/{DOWNLOAD}", limit=120)
                assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
                entry["seen"] = until(lambda: (report(told) or {}).get("writes") is not None, 90)
            else:
                # The app is open: it is told to look again, as a person would tap.
                round_before = seen.get("round", 0)
                xctest.simctl("spawn", udid, "notifyutil", "-p", AGAIN, limit=60)
                entry["seen"] = until(lambda: (report(told) or {}).get("round", 0) > round_before and (report(told) or {}).get("writes"), 90)
            entry["seconds"] = round(time.time() - started, 1)
            said = report(told)
            (out / f"step-{index}.json").write_text(json.dumps(said, indent=1) + "\n")
            entry["app"] = said and said.get("lines")
            entry["cacheDeleteLoaded"] = said and said.get("cacheDeleteLoaded")
            entry["mac"] = current(udid, bundle)
            entry["checks"] = judge(name, said, entry["mac"]) if said else {}
            if name == "normal" and mark:
                home = container(udid, bundle)
                entry["checks"]["filesCameBack"] = bool(home) and (home / MARK).exists() and (home / MARK).read_text() == mark
                entry["checks"]["nothingOfTheVolumeCameBack"] = bool(home) and not any((home / name).exists() for name in VOLUME_OWN)
            xctest.simctl("io", udid, "screenshot", str(out / f"step-{index}.png"), limit=60)
            entry["picture"] = f"step-{index}.png"
            entry["weight"] = xctest.weight(udid, before)
            say(f"{name}: {'seen' if entry['seen'] else 'NOT seen'} in {entry['seconds']} s; {entry['weight']['megabytesInTheDevice']} MB; "
                f"{[key for key, good in entry['checks'].items() if not good] or 'all as expected'}")
            for text in entry["app"] or []:
                say("   ", text)
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        logged = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - began) / 60) + 2}m", "--style", "compact", "--info",
                               "--debug", "--predicate", 'subsystem == "com.apple.cache_delete" OR subsystem == "dev.scratch.simulacrum.room"', limit=600)
        (out / "app-log.txt").write_text(logged.stdout[-20_000_000:])
        result["cacheDeleteLines"] = [text[:300] for text in logged.stdout.splitlines() if "cache_delete" in text][:40]
        result["passed"] = all(entry["seen"] and entry["checks"] and all(entry["checks"].values()) for entry in result["steps"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        server.shutdown()
        end(result, out, udid, began)
    return result


def end(result, out, udid, began):
    """Every image given back, the device shut down and left as it was found, and what is still attached said."""
    result["givenBack"] = everything_back(udid)
    try:
        xctest.simctl("shutdown", udid, limit=300)
    except subprocess.TimeoutExpired:
        result["shutdown"] = "timed out"
    xctest.leave_empty(udid)
    result["leftAttached"] = left_attached(udid, out)
    result["secondsUp"] = round(time.time() - began, 1)
    result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
    if "passed" in result:
        result["passed"] = result["passed"] and not result["leftAttached"] and result["stateAtTheEnd"] == "Shutdown"
    (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
    say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {len(result['leftAttached'])} images left attached; "
        f"evidence/{out.name}/result.json")


def tests(label, fixture):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing; run `xctest_device.py build {fixture} experiments/disk/app` first"
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), tests=[], weights={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        result["set"] = change(udid, bundle, ["full"], folder=out)
        # xcodebuild hands TEST_RUNNER_ variables to the UI test, without the prefix.
        os.environ.update(TEST_RUNNER_ROOM_EXPECT="full", TEST_RUNNER_ROOM_WRITE=str(WRITE))
        watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watch.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watch)
        watch.stop()
        outcome["heaviestDuring"] = watch.heaviest
        result["tests"].append(outcome)
        # xcodebuild installs the app again before it runs the test, which gives its container a new folder: the
        # volume is to have gone with it.
        result["afterTheTest"] = dict(container=str(container(udid, bundle)), disk=current(udid, bundle))
        result["afterTheTest"]["stillItsOwn"] = result["afterTheTest"]["disk"].get("mountedOn") == result["afterTheTest"]["container"]
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
            f"heaviest {watch.heaviest and watch.heaviest['megabytesInTheDevice']} MB; still its own disk: {result['afterTheTest']['stillItsOwn']}")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
        result["back"] = change(udid, bundle, ["normal"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, began)
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if arguments[:1] == ["set"] and len(arguments) >= 3:
        try:
            print(json.dumps(change(arguments[1], arguments[2], arguments[3:]), indent=1))
        except (ValueError, RuntimeError) as error:
            raise SystemExit(f"disk_device.py: {error}")
        return
    if arguments[:1] == ["run"] and len(arguments) == 3:
        result = run(arguments[1], arguments[2], int(options.get("port", 5862)))
        raise SystemExit(0 if result.get("passed") else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 3:
        result = tests(arguments[1], arguments[2])
        raise SystemExit(1 if "stopped" in result or result["leftAttached"] or any(test.get("verdict") != "succeeded" for test in result["tests"]) else 0)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
