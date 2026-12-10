"""The lab's one booted device, which the simctl stand-in serves other devices from.

A device that an agent boots stays shut down in CoreSimulator. Its apps run in a device of the lab's own,
"SIMULACRUM SHARED": booted with Apple's compositor, a few small daemons and the lab's home-screen process
(device/homescreen.m), and nothing else of iOS. That device is what costs, about 0.3 GB before
any app runs, and every device served from it shares it: each app is started from a folder of its own with
a home of its own, so two devices can hold the same app, and a picture of an app is taken whether it is
in front on the one real screen or not. TODO.md T31 and T32 have how that was found.

This file is the host only: bringing it up and down, starting and ending a program in it, and asking its
home-screen process. Which simctl command does what with it is in simctl.py. How such a device is booted
is device/empty_device.py's knowledge, and that file is loaded from here when the host has to come up.
"""
from contextlib import contextmanager
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

import settings

ROOT = settings.ROOT
HOST = "SIMULACRUM SHARED"
# What the host is, and so what a device has to be to be served from it: its screen and its iOS are the host's.
MODEL, RUNTIME = "iPhone 18 Pro", "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
# A host for each model that is served, each with almost nothing in it: agents chose the 18 Pro and the 17 Pro about
# as often (7 December). The 18 Pro's keeps its first name and folder.
HOSTS = {MODEL: HOST, "iPhone 17 Pro": "SIMULACRUM SHARED 17 PRO"}
XCRUN = "/usr/bin/xcrun"
STATE = ROOT / "devices" / "shared"
SIMULATORS = Path.home() / "Library/Developer/CoreSimulator/Devices"
# Where CoreSimulator keeps a booted device's own files: its launchd's switches, and by the lab's choice the socket.
BOOTED = Path("/private/var/tmp")
# What a program in the device is started with besides what its caller gave it.
BASICS = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "__CF_USER_TEXT_ENCODING", "DEVELOPER_DIR")
# An app past this many megabytes is ended by the home-screen process, unless `up` is told another limit: one
# that asks a service nobody answers goes round in circles and grew by a gigabyte a minute (techniques.md, "Traps").
HEAVY = 2048
# The keychain's daemon: without it every keychain call of an app in the shared device answered -25291, no keychain
# (keychain-shared-1, TODO T44).
KEYCHAIN_JOBS = ("com.apple.securityd",)


class Down(Exception):
    """The host could not be brought up; the message says how far it came."""


def lab():
    """device/empty_device.py: the jobs such a device is booted with and how its home-screen process is built."""
    folder = str(ROOT / "device")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import empty_device
    return empty_device


def folder(model=MODEL):
    """Where a host's record, lock and home-screen process's log are kept: devices/shared for the 18 Pro's."""
    return STATE if model == MODEL else STATE.with_name("shared-" + model.lower().replace(" ", "-"))


def record(model=MODEL):
    """What was written down when the host last came up: its UDID, since when, the socket for requests."""
    try:
        return json.loads((folder(model) / "host.json").read_text())
    except (OSError, ValueError):
        return None


def booted(udid):
    """Whether CoreSimulator has that device booted, by its own record of it."""
    try:
        return plistlib.loads((SIMULATORS / udid / "device.plist").read_bytes()).get("state") == 3
    except (OSError, ValueError):
        return False


def standing(model=MODEL):
    """The host's record while CoreSimulator has the host booted, else None. Two small files are read, and
    nothing is asked of the host: on a busy Mac an answer can be slow, and a slow one must not count as none."""
    host = record(model)
    return host if host and booted(host["udid"]) else None


def standing_all():
    """The hosts that are up, by model."""
    return {model: host for model in HOSTS if (host := standing(model))}


@contextmanager
def locked(model=MODEL):
    """One process at a time brings the host up or down, or decides whether it is still needed."""
    folder(model).mkdir(parents=True, exist_ok=True)
    with (folder(model) / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def ask(request, host=None, limit=20):
    """One request to the home-screen process on its socket, and its answer (homescreen.m, "Requests from the Mac")."""
    host = host or record()
    if not host:
        raise OSError("the shared device is not up")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(limit)
        connection.connect(host["socket"])
        connection.sendall(json.dumps(request).encode() + b"\n")
        answer = b""
        while not answer.endswith(b"\n"):
            piece = connection.recv(65536)
            if not piece:
                break
            answer += piece
    return json.loads(answer)


def tell(host, **request):
    """A request that has to be done: raises with what the home-screen process said when it was not."""
    answer = ask(request, host)
    if "error" in answer:
        raise RuntimeError(answer["error"])
    return answer


def answers(host, limit=5):
    """Whether the host's home-screen process takes a request now."""
    try:
        return "apps" in ask({"ask": "apps"}, host, limit=limit)
    except (OSError, ValueError):
        return False


def simctl(*arguments, limit=300, check=False):
    return subprocess.run([XCRUN, "simctl", *arguments], capture_output=True, text=True, timeout=limit, check=check)


def find(model=MODEL):
    """The host as CoreSimulator lists it: (UDID, state), or (None, None) when it has not been made."""
    listing = json.loads(simctl("list", "devices", "-j", limit=180, check=True).stdout)
    found = [device for group in listing["devices"].values() for device in group if device["name"] == HOSTS[model]]
    found.sort(key=lambda device: device["state"] != "Booted")
    return (found[0]["udid"], found[0]["state"]) if found else (None, None)


def home_screen(tool):
    """The home-screen process, built once for each state of its source: a build is never written over."""
    shapes = json.dumps(tool.display_shapes(), sort_keys=True).encode()
    mark = hashlib.sha256((ROOT / "device/homescreen.m").read_bytes() + Path(tool.__file__).read_bytes() + shapes).hexdigest()[:12]
    folder = ROOT / "build" / f"homescreen-shared-{mark}"
    if not (folder / "SpringBoard").exists():
        # Built beside its place and moved there whole, so that a build that was cut short is never taken for one.
        mine = folder.with_name(f"{folder.name}.{os.getpid()}")
        tool.build_shell(mine, {**{name: True for name in tool.SHELL_ENTITLEMENTS}, **tool.SHELL_ENTITLEMENT_VALUES})
        try:
            mine.rename(folder)
        except OSError:
            if not (folder / "SpringBoard").exists():
                raise
            shutil.rmtree(mine, ignore_errors=True)    # another call built it meanwhile: ours, which nothing has run, goes
    return folder / "SpringBoard"


def may_bring_up():
    """Raise PermissionError if this shell may not write where `up` writes beside CoreSimulator: a sandboxed shell, which
    can still reach the Simulator. Asked at a served boot, which leaves the host down until a command needs it."""
    try:
        with tempfile.TemporaryFile(dir=BOOTED):
            pass
    except PermissionError as error:
        raise PermissionError(error.errno, error.strerror, str(BOOTED)) from error


def up(status_bar=True, log=True, heavy=HEAVY, model=MODEL):
    """The host's record, with the host booted and its home-screen process answering.

    Call it inside `locked()`. A host that is up is left as it is. One that is not is made if it is
    missing, which is the case an hour after it was last shut down on a Mac with a cleanup job, and
    booted with every launch job of the runtime switched off but the handful it needs. With status_bar
    the three jobs that take `simctl status_bar` are among them (94 MB), with log the three that keep the
    device's log (20 MB). `heavy` is how many megabytes an app may weigh before the home-screen process
    ends it.
    """
    host, patience = standing(model), time.monotonic() + 30
    while host and time.monotonic() < patience:
        if answers(host):
            return host
        time.sleep(1)
    # Not up; or up with no home-screen process that answers, and then nothing in it can be shown: boot it anew.
    tool, started = lab(), time.monotonic()     # a clock that the Mac's sleep and NTP do not move
    folder(model).mkdir(parents=True, exist_ok=True)
    (folder(model) / "host.json").unlink(missing_ok=True)
    udid, state = find(model)
    made = not udid
    if made:
        udid, state = simctl("create", HOSTS[model], model, RUNTIME, check=True).stdout.strip(), "Shutdown"
    if state != "Shutdown":
        simctl("shutdown", udid)
    program = home_screen(tool)
    # Beside the files CoreSimulator keeps for a booted device; a socket's path may be 103 characters, and this is 100.
    requests = BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "attrapp.sock"
    said, errors = folder(model) / "home.ndjson", folder(model) / "home-stderr.txt"
    for path in (said, errors):
        path.write_text("")
    # The device loads the jobs in its own Library/LaunchDaemons beside the runtime's.
    job = SIMULATORS / udid / "data/Library/LaunchDaemons" / f"{tool.HOME_IDENTIFIER}.plist"
    job.parent.mkdir(parents=True, exist_ok=True)
    job.write_bytes(plistlib.dumps({
        "Label": tool.HOME_IDENTIFIER, "Program": str(program), "RootedSimulatorPath": True, "ProgramArguments": ["SpringBoard"],
        "MachServices": {name: True for name in tool.SHELL_SERVICES}, "RunAtLoad": True, "POSIXSpawnType": "App",
        "EnvironmentVariables": {"HOMESCREEN_CONTROL": str(requests), "HOMESCREEN_HEAVY": str(heavy)},
        "StandardOutPath": str(said), "StandardErrorPath": str(errors)}, fmt=plistlib.FMT_XML))
    keep = {*tool.APP_JOBS, *(tool.STATUS_JOBS if status_bar else ()), *(tool.LOG_JOBS if log else ()), *KEYCHAIN_JOBS, tool.HOME_IDENTIFIER}
    switches = BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "disabled.plist"
    switches.parent.mkdir(parents=True, exist_ok=True)

    def boot(left_on):
        """Every job the device knows switched off but those, where its launchd keeps the switches; then boot."""
        known = tool.jobs(udid)
        switches.write_bytes(plistlib.dumps({label: label not in left_on for label in known}))
        return known, simctl("boot", udid, limit=600)

    if "com.apple.CoreSimulator.bridge" not in tool.jobs(udid):
        # CoreSimulator writes its own jobs into a device when it first boots: once with everything off.
        boot(set())
        until = time.monotonic() + 120
        while time.monotonic() < until and "com.apple.CoreSimulator.bridge" not in tool.jobs(udid):
            time.sleep(1)
        simctl("shutdown", udid)
    known, run = boot(keep)
    if keep - set(known):
        simctl("shutdown", udid)
        raise Down(f"the runtime has no such jobs: {sorted(keep - set(known))}")
    if run.returncode:
        raise Down(f"simctl boot of {HOSTS[model]} exited {run.returncode}: {run.stderr.strip()[:300]}")
    host = dict(udid=udid, name=HOSTS[model], model=model, since=time.time(), socket=str(requests), program=str(program), job=str(job),
                statusBar=bool(status_bar), log=bool(log), heavy=heavy, made=made)
    until = time.monotonic() + 300                    # a new device migrates its data at its first boot
    while time.monotonic() < until and not (tool.said(said, "root window") and answers(host)):
        if len(tool.said(said, "start")) > 2:    # launchd starts a job again when it has stopped
            lines = [line for line in errors.read_text(errors="replace").splitlines() if not line.startswith("objc[")]
            simctl("shutdown", udid)
            raise Down(f"the home-screen process of {HOSTS[model]} stops and is started again: " + " | ".join(lines[:8])[:600])
        time.sleep(0.5)
    if not answers(host):
        simctl("shutdown", udid)
        raise Down(f"the home-screen process of {HOSTS[model]} did not come up in {time.monotonic() - started:.0f} s; it got as far as: " +
                   ", ".join(step for step, _ in tool.said(said))[-300:])
    # `standing` goes by CoreSimulator's own record of the device, so that has to say booted before anybody asks.
    until = time.monotonic() + 60
    while time.monotonic() < until and not booted(udid):
        time.sleep(0.2)
    if not booted(udid):
        simctl("shutdown", udid)
        raise Down(f"{HOSTS[model]} runs, and CoreSimulator's record of it ({SIMULATORS / udid / 'device.plist'}) does not say booted")
    host["seconds"] = round(time.monotonic() - started, 1)
    temporary = folder(model) / "host.json.tmp"
    temporary.write_text(json.dumps(host, indent=2) + "\n")
    temporary.replace(folder(model) / "host.json")
    return host


def down(model=MODEL):
    """Shut the host down and take its job out again; the device itself stays. Call it inside `locked()`.

    Without a record of it, a booted device of the host's name is looked for and shut down: one that a call
    left behind when it was ended in the middle of bringing it up.
    """
    host = record(model)
    udid = host["udid"] if host else next((udid for udid, state in [find(model)] if state == "Booted"), None)
    if udid:
        simctl("shutdown", udid)
        # A boot of this device with every job on must not find the home-screen process beside SpringBoard.
        (Path(host["job"]) if host else SIMULATORS / udid / "data/Library/LaunchDaemons" / f"{lab().HOME_IDENTIFIER}.plist").unlink(missing_ok=True)
    (folder(model) / "host.json").unlink(missing_ok=True)


libproc = None


def program_of(pid):
    """The program a process runs, or None when there is no such process."""
    global libproc
    if libproc is None:
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
        libproc.proc_pidpath.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
        libproc.proc_listallpids.argtypes = (ctypes.c_void_p, ctypes.c_int)
    buffer = ctypes.create_string_buffer(4096)
    return os.fsdecode(buffer.value) if libproc.proc_pidpath(pid, buffer, 4096) > 0 else None


def running(executable):
    """The process that runs that program, or None. An installation has a folder of its own, so there is at most one."""
    program_of(0)
    count = libproc.proc_listallpids(None, 0)
    numbers = (ctypes.c_int * (count + 256))()
    count = libproc.proc_listallpids(numbers, ctypes.sizeof(numbers))
    wanted = os.path.realpath(executable)
    for pid in numbers[:max(count, 0)]:
        if pid and program_of(pid) == wanted:    # the system names a program by its real path
            return pid
    return None


def runs(pid, executable):
    """Whether that process is still the one that was started from that program."""
    return bool(pid) and program_of(pid) == os.path.realpath(executable)


def environment(home, given=None):
    """What `simctl spawn` is started with so that a program has a home of its own, as an installed app has
    its data container: its files go there, and the device's preferences daemon keeps its preferences there
    (techniques.md, "An app's home decides where its files and preferences go"). A program that is started
    without it has the shared device's own home, and what it writes there every device's apps read.
    `given` is what the caller set for the program, names without the SIMCTL_CHILD_ prefix."""
    for folder in ("Documents", "Library/Caches", "Library/Preferences", "tmp"):
        (home / folder).mkdir(parents=True, exist_ok=True)
    own = {**(given or {}), "HOME": str(home), "CFFIXED_USER_HOME": str(home), "TMPDIR": str(home / "tmp")}
    return dict({key: os.environ[key] for key in BASICS if key in os.environ}, PATH="/usr/bin:/bin:/usr/sbin:/sbin",
                **{"SIMCTL_CHILD_" + name: value for name, value in own.items()})


def start(host, executable, arguments, home, given, stdout, stderr, limit=120):
    """Start an app from its folder in the host and wait for its scene. Returns its process identifier, and
    that of the `simctl spawn` that started it, which stays for as long as the app runs.

    Nothing is installed in the host: the app is a program started with `simctl spawn`, and FrontBoard in the
    home-screen process gives every process that connects a scene as large as the screen.
    """
    with open(stdout, "w") as out, open(stderr, "w") as errors:
        owner = subprocess.Popen([XCRUN, "simctl", "spawn", host["udid"], str(executable), *arguments], stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=errors, start_new_session=True, env=environment(home, given))
    until, pid = time.monotonic() + limit, None
    try:
        while time.monotonic() < until:
            pid = pid or running(executable)
            if pid and pid in ask({"ask": "apps"}, host).get("apps", []):
                return pid, owner.pid
            if owner.poll() is not None and not running(executable):
                tail = " ".join(Path(stderr).read_text(errors="replace").strip().splitlines()[-3:])
                raise RuntimeError(f"it ended as it started (exit {owner.returncode}): {tail[-400:] or 'it said nothing'}")
            time.sleep(0.2)
        raise RuntimeError(f"no scene of it came onto the screen in {limit} s")
    except BaseException:
        # A failed socket request or cancellation must not leave an app whose PID was never given to its caller.
        # Look up the executable again so a stale PID cannot end a different process.
        end(running(executable), owner.pid)
        raise


def end(pid, owner=None, limit=5):
    """End an app in the host; the home-screen process takes its scene away. Then the `simctl spawn` that
    started it, should it stay behind."""
    for number, wait in ((pid, limit), (owner, 2)):
        if not number or not program_of(number):
            continue
        if number == owner:                      # it leaves by itself when its app has gone
            until = time.monotonic() + wait
            while time.monotonic() < until and program_of(number):
                time.sleep(0.05)
            if Path(program_of(number) or "").name not in ("simctl", "xcrun"):
                continue
        for sent in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.kill(number, sent)
            except ProcessLookupError:
                break
            until = time.monotonic() + wait
            while time.monotonic() < until and program_of(number):
                time.sleep(0.05)
            if not program_of(number):
                break


def run(host, home, tool, *arguments, limit=60):
    """Run a tool of the device's in the host, with that home, and wait for it."""
    return subprocess.run([XCRUN, "simctl", "spawn", host["udid"], tool, *arguments], capture_output=True, text=True, timeout=limit,
                          env=environment(home))


def home_picture(host):
    """The home screen with no app on it as PNG bytes, the page and its status bar, whatever is in front on the host
    (homescreen.m, homePictureAt:)."""
    path = folder(host.get("model", MODEL)) / f"home-{os.getpid()}.png"
    try:
        answer = tell(host, ask="home", path=str(path))
        if not answer.get("written"):
            raise RuntimeError(answer.get("error") or "the home-screen process could not write the picture")
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)


def picture(host, pid):
    """An app's screen as PNG bytes: its scene under its own status bar, as a screenshot of a device has it
    while that app is in front. It does not have to be in front on the host's screen (homescreen.m, "An app's
    whole picture without the screen")."""
    path = folder(host.get("model", MODEL)) / f"picture-{os.getpid()}-{pid}.png"
    try:
        answer = tell(host, ask="picture", pid=pid, whole=True, path=str(path))
        if not answer.get("written"):
            raise RuntimeError("the home-screen process could not write the picture")
        return path.read_bytes()
    finally:
        path.unlink(missing_ok=True)
