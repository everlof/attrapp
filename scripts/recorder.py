"""The recorder: who made, booted, shut down and deleted each Simulator device on this Mac, and why it went around attrapp.

    attrapp recorder            whether it runs, and what it recorded in the hours
    attrapp recorder run        what its launch agent runs: the recorder itself, until it is ended

The stand-in's journal has the calls that came through `xcrun simctl` on PATH and nothing else. A program that runs
/usr/bin/xcrun by its path goes around it, as Threading's simulator tools do, and so do xcodebuild, Xcode and a shell
whose PATH has /usr/bin first. CoreSimulator's own log names the program and the process that asked for each device
that was made, booted or shut down, whoever it was; but the log is turned over within hours, and the process is gone
within seconds. The recorder reads the log as CoreSimulator writes it and asks each such process at once where it came
from: the processes it came through, its folder, the agent session it ran in, and of its PATH only whether the stand-in
comes before /usr/bin. One line for each in recorded.jsonl beside the journal, with whether it came through the stand-in
and, where it did not, why.

With simctl.lightAround, a device that was made around the stand-in is made light as it is made, as the stand-in's own
`create` makes one: at simctl.light's level, or ATTRAPP_LIGHT's where its maker had that. CoreSimulator logs the request
while `create` still runs, and making a device light took 0.15 s at load averages near 100, where a maker that boots its
new device at once first lists the devices and starts another simctl, and a boot reads the list of jobs later still
(recorder-timing-1, LOG.md). A device that is no longer shut down when its turn comes is left whole, and its line says so.
The lab's own devices (named SIMULACRUM, or made from the lab's folder), one in another device set, and one whose maker or
settings say off are left as they were made. Lines read again after the recorder was away are written down and nothing is
done to their devices: their processes may be gone, and their numbers taken by others.

It runs as a launch agent of the user's, ~/Library/LaunchAgents/io.github.everlof.attrapp.recorder.plist, which launchd
keeps running, while simctl.recorder is on; `attrapp settings simctl.recorder true` puts it in place and false takes it
away. It ends itself when a file of attrapp's that it runs has changed, and launchd starts it again with the new one.
"""
import ctypes
import json
import os
import pathlib
import plistlib
import re
import select
import signal
import struct
import sys
import time

import journal
import settings

ROOT = settings.ROOT
LABEL = "io.github.everlof.attrapp.recorder"
AGENTS = pathlib.Path.home() / "Library/LaunchAgents"
NAME = "recorded.jsonl"
STATE = "recorder.json"
LOG = journal.CORE_SIMULATOR
SIMULATORS = journal.SIMULATORS
STAND_IN = pathlib.Path.home() / ".local/bin"
# A line read this long after CoreSimulator wrote it is read again after the recorder was away: its process is not asked.
LATE = 20
# How long a request to make a device waits for CoreSimulator's line with the new device's identifier, and how long the
# recorder waits for the device's own record before it would make the device light.
PENDING, RECORD = 120, 10
# How often the recorder says it is alive, in its state file, and looks whether its own files changed.
BEAT = 60
# How many names of devices it saw made or asked for are kept across a start, for the deletes that come later.
NAMES_KEPT = 200

STAMP = r"^(\w{3} [ \d]\d \d\d:\d\d:\d\d) \S+ "
# The asking process's own line, written by CoreSimulator's framework in that process; the service's two lines name the new device.
SENT = re.compile(STAMP + r"(\S+)\[(\d+)\] <\w+>: Sending request to create device with set \((.*?)\): name=(.*), deviceType=(\S+), runtime=(\S+)$")
ASKED = re.compile(STAMP + r"CoreSimulatorService\[\d+\] <\w+>: Create device request: \((.*), (\S+), (\S+)\)$")
ADDED = re.compile(STAMP + r"CoreSimulatorService\[\d+\] <\w+>: Adding device (.*) \(([0-9A-F]{8}-(?:[0-9A-F]{4}-){3}[0-9A-F]{12}), [^,]*, \w+\) "
                   r"to _devicesByUDID for set (.*)$")
REQUESTED = re.compile(STAMP + r"(\S+)\[(\d+)\] <\w+>: (Boot|Shutdown) requested: (.*) \(([0-9A-F]{8}-(?:[0-9A-F]{4}-){3}[0-9A-F]{12}),")
DELETED = re.compile(STAMP + r"CoreSimulatorService\[\d+\] <\w+>: Delete device request: ([0-9A-F]{8}-(?:[0-9A-F]{4}-){3}[0-9A-F]{12})")
# The service's own line for a boot or shutdown it was asked for, which names the asking process. simctl and xcodebuild
# write a line of their own as well; Xcode 27's CoreDevice service, which asks for DeviceHub, writes none: when DeviceHub
# quits it has every booted Simulator shut down, and only this line says who asked (rocketsim-1, TODO T73).
PEER = re.compile(STAMP + r"CoreSimulatorService\[\d+\] <\w+>: Received request for device ([0-9A-F]{8}-(?:[0-9A-F]{4}-){3}[0-9A-F]{12}) "
                  r"from peer (\S+?)\[(\d+)\]: device_(boot|shutdown)$")
KEYS = (b"Sending request to create device", b"Create device request", b"to _devicesByUDID", b" requested: ", b"Delete device request",
        b": device_boot", b": device_shutdown")
# How long the service's line waits for the asking process's own, which may come just before or after it.
PEER_WAIT = 10
# Why a call went around the stand-in, in words of a fixed list that health and a report may use.
WHY = {
    "lab": "the lab's own tools, which run /usr/bin/xcrun by its path on purpose",
    "switchedOff": "its maker had ATTRAPP_SIMCTL=0",
    "xcodebuild": "xcodebuild asks CoreSimulator itself",
    "app": "an app runs /usr/bin/xcrun by its path",
    "path": "its PATH has /usr/bin before the stand-in",
    "byPath": "/usr/bin/xcrun or simctl was run by its path, with the stand-in first on PATH",
    "coreDevice": "Xcode's CoreDevice service asked, as it does for DeviceHub, which shuts down every booted Simulator when it quits",
    "gone": "its process had ended before it could be asked",
    "unknown": "nothing it came through says",
}
APP = re.compile(r"/([^/]+)\.app/Contents/MacOS/[^/]+$")


def arguments(pid):
    """A process's arguments and environment, from the kernel (KERN_PROCARGS2), which gives them for the user's own
    processes; ([], {}) for one that has ended or that may not be read."""
    libc = ctypes.CDLL("/usr/lib/libc.dylib")
    most, size = ctypes.c_int(0), ctypes.c_size_t(ctypes.sizeof(ctypes.c_int))
    if libc.sysctlbyname(b"kern.argmax", ctypes.byref(most), ctypes.byref(size), None, 0) != 0:
        return [], {}
    name, size, buffer = (ctypes.c_int * 3)(1, 49, pid), ctypes.c_size_t(most.value), ctypes.create_string_buffer(most.value)  # CTL_KERN, KERN_PROCARGS2
    if libc.sysctl(name, 3, buffer, ctypes.byref(size), None, 0) != 0 or size.value < 4:
        return [], {}
    raw = buffer.raw[:size.value]
    count = struct.unpack_from("i", raw)[0]
    _, _, rest = raw[4:].partition(b"\0")           # the program's path, then padding
    parts = rest.lstrip(b"\0").split(b"\0")
    argv = [part.decode(errors="replace") for part in parts[:count]]
    environment = {}
    for part in parts[count:]:
        if not part:
            break
        key, _, value = part.decode(errors="replace").partition("=")
        environment[key] = value
    return argv, environment


def folder(pid):
    """A process's current folder (PROC_PIDVNODEPATHINFO: its pvi_cdir's path follows a vnode_info of 152 bytes); None if gone."""
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
    libproc.proc_pidinfo.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
    info = ctypes.create_string_buffer(2352)
    if libproc.proc_pidinfo(pid, 9, 0, info, 2352) != 2352:
        return None
    return info.raw[152:1176].split(b"\0")[0].decode(errors="replace") or None


def stand_in_first(path):
    """Whether a PATH finds the stand-in's xcrun before /usr/bin's; None where it has neither."""
    entries = [os.path.realpath(os.path.expanduser(entry)) for entry in path.split(":") if entry]
    mine = os.path.realpath(STAND_IN)
    if mine in entries and "/usr/bin" in entries:
        return entries.index(mine) < entries.index("/usr/bin")
    return True if mine in entries else False if "/usr/bin" in entries else None


def asked(pid):
    """Where the process came from, asked while it runs: the processes it came through with their programs,
    its folder, the session it ran in, ATTRAPP_SIMCTL and ATTRAPP_LIGHT, and whether its PATH has the stand-in first. Of
    the environment no other value is kept. None for a process that has ended."""
    chain = journal.callers(start=pid, every=True)
    if not chain:
        return None
    environment = {}
    for index, entry in enumerate(chain):
        argv, values = arguments(entry["pid"])
        # A shell's -c argument may contain exported credentials. Keep only the facts needed for attribution,
        # never arguments, even shortened ones. The selected environment is the process's, or its parent's.
        entry["standIn"] = len(argv) > 2 and argv[1].endswith("bin/attrapp") and argv[2] == "xcrun"
        entry["lab"] = any(argument.startswith(str(ROOT) + "/") for argument in argv[:2])
        if index < 2 and not environment:
            environment = values
    found = dict(chain=chain, folder=folder(pid), session={name: environment[name] for name in journal.SESSION if environment.get(name)},
                 standInFirst=stand_in_first(environment["PATH"]) if "PATH" in environment else None)
    for name, allowed in (("ATTRAPP_SIMCTL", ("0", "1")), ("ATTRAPP_LIGHT", ("off", "slim", "empty"))):
        if environment.get(name) in allowed:
            found[name] = environment[name]
    return found


def through(came, pid, name=None, calls=None):
    """Whether a request came through the stand-in: the simctl it handed on runs as the call's own process, and one it ran
    for a call it answered itself is a child of attrapp's `xcrun`. A name alone is not a request identity."""
    calls = recent_calls() if calls is None else calls
    if pid is not None and any(call.get("pid") == pid for call in calls):
        return True
    return any(entry.get("standIn") for entry in (came or {}).get("chain", ()))


def recent_calls(minutes=15):
    """The journal's calls of the last minutes, from the end of its file: their process and what they asked."""
    path = journal.PLACES[0] / journal.NAME
    try:
        with path.open("rb") as file:
            start = max(0, file.seek(0, 2) - 512 * 1024)
            file.seek(start)
            lines = file.read().splitlines()[1 if start else 0:]      # the first line is half a line only past the start
    except OSError:
        return []
    found, since = [], time.time() - minutes * 60
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if "asked" in record and "pid" in record:
            try:
                if datetime_seconds(record["time"]) >= since:
                    found.append(dict(pid=record["pid"], asked=record["asked"]))
            except (KeyError, ValueError):
                pass
    return found


def datetime_seconds(text):
    import datetime
    return datetime.datetime.fromisoformat(text).timestamp()


def why(came, program, root=ROOT):
    """Why a request went around the stand-in, as one of WHY's words, and the app's name where an app asked."""
    if "xcodebuild" in program:
        return "xcodebuild", None
    if program == "CoreDeviceService":
        return "coreDevice", None
    if not came:
        return "gone", None
    if came.get("folder") and (came["folder"] + "/").startswith(str(root) + "/") \
            or any(entry.get("lab") for entry in came["chain"][1:]):
        return "lab", None
    if came.get("ATTRAPP_SIMCTL") == "0":
        return "switchedOff", None
    for entry in came["chain"][1:]:
        if entry["name"].lstrip("-") in journal.SHELLS:
            continue
        found = APP.search(entry.get("program") or "")
        if found and ".framework/" not in entry["program"]:
            return "app", found.group(1)
        break                                        # the nearest that is no shell is an agent or a tool, not an app
    if came.get("standInFirst") is False:
        return "path", None
    if came.get("standInFirst"):
        return "byPath", None
    return "unknown", None


def level(udid):
    """What the device is now: empty, slim or whole (monitor.level), or None where it is gone."""
    import monitor
    device = SIMULATORS / udid
    return monitor.level(udid, device) if (device / "device.plist").exists() else None


def lighten(udid, name, came, reason, device_set):
    """Make a device that was made around the stand-in light, as the stand-in's `create` does: what came of it, as a record's
    `light`. Never a device that is no longer shut down, the lab's own, or one of another set."""
    import light_device
    if pathlib.Path(device_set).resolve() != light_device.SIMULATORS.resolve():
        return dict(left="it is in another device set")
    if reason == "lab" or name.startswith("SIMULACRUM"):
        return dict(left="it is the lab's own, whose tools say what it is")
    chosen = (came or {}).get("ATTRAPP_LIGHT")
    level_now = chosen if chosen in ("off", *light_device.LEVELS) else settings.value("simctl.light")
    if level_now == "off":
        return dict(left="its maker had ATTRAPP_LIGHT=off" if chosen == "off" else "simctl.light is off")
    if light_device.state(udid):
        return dict(left="it was light already")
    deadline = time.monotonic() + RECORD
    while (device := light_device.simulator(udid)) is None and time.monotonic() < deadline:
        time.sleep(0.02)
    if device is None:
        return dict(left=f"CoreSimulator had no record of it within {RECORD} s")
    if device.get("state") != 1:
        return dict(left="it was booting before it could be made light")
    began = time.monotonic()
    try:
        # Asked again under apply's lock: the stand-in's `create` may be making it light this moment, when the recorder could
        # not tell that the call was the stand-in's (its process had ended before CoreSimulator's line was read).
        made = light_device.apply(udid, level_now, unless_light=True)
    except (OSError, ValueError, RuntimeError, KeyError) as error:   # apply takes back what it wrote: the device stays whole
        return dict(left=str(error)[:300])
    if made is None:
        return dict(left="it was light already")
    result = dict(level=made["level"], seconds=round(time.monotonic() - began, 3))
    after = light_device.simulator(udid)
    if after and after.get("state") != 1:
        result["raced"] = "a boot began while it was made light"
    return result


class Recorder:
    """What the lines of CoreSimulator's log say, one at a time: `line(text, late)` writes down what each request was."""

    def __init__(self, write=None, ask=asked, calls=recent_calls, light=lighten):
        self.write, self.ask, self.calls, self.light = write or (lambda record: journal.write(record, NAME)), ask, calls, light
        self.sent, self.requested = [], []           # keep every request, including overlapping names
        self.names = {}                              # devices seen made or asked for, by UDID: their names, for a later delete
        self.peers, self.own = [], []                # the service's lines of boots and shutdowns, and the askers' own lines

    def line(self, text, late=False):
        now = time.time()
        for table in (self.sent, self.requested):
            table[:] = [entry for entry in table if now - entry["at"] <= PENDING]
        self.settle(now)
        if found := SENT.match(text):
            stamp, program, pid, device_set, name, model, runtime = found.groups()
            pid = int(pid)
            came = None if late else self.ask(pid)
            overlaps = [entry for entry in self.sent if entry["name"] == name and entry["set"] == device_set]
            for entry in overlaps:
                entry["ambiguous"] = True
            self.sent.append(dict(at=now, stamp=stamp, name=name, program=program, pid=pid, set=device_set,
                                  model=model, runtime=runtime, came=came, ambiguous=bool(overlaps)))
        elif found := ASKED.match(text):
            stamp, name, model, runtime = found.groups()
            overlaps = [entry for entry in self.requested if entry["name"] == name]
            for entry in overlaps:
                entry["ambiguous"] = True
            self.requested.append(dict(at=now, stamp=stamp, name=name, model=model, runtime=runtime, ambiguous=bool(overlaps)))
            makers = [entry for entry in self.sent if entry["name"] == name]
            if len(overlaps) + 1 > len(makers):
                for entry in makers:
                    entry["ambiguous"] = True     # an asking process's line is missing among overlapping requests
        elif found := ADDED.match(text):
            stamp, name, udid, device_set = found.groups()
            if any(entry["name"] == name for entry in self.requested) or any(entry["name"] == name and entry["set"] == device_set for entry in self.sent):
                self.made(name, udid, device_set, late)
        elif found := REQUESTED.match(text):
            stamp, program, pid, kind, name, udid = found.groups()
            self.names[udid] = name
            if program != "CoreSimulatorService":
                key = (int(pid), udid, kind.lower())
                self.peers[:] = [entry for entry in self.peers if entry["key"] != key]
                self.own.append(dict(at=now, key=key))
                self.request(kind.lower(), stamp, program, int(pid), name, udid, late)
        elif found := PEER.match(text):
            stamp, udid, program, pid, kind = found.groups()
            key = (int(pid), udid, kind)
            if not any(entry["key"] == key for entry in self.own):
                self.peers.append(dict(at=now, key=key, stamp=stamp, program=program, late=late))
        elif found := DELETED.match(text):
            stamp, udid = found.groups()
            self.write(dict(time=journal.now(), logged=stamp, event="delete", device=udid, name=self.names.pop(udid, None) or named(udid)))

    def pending(self):
        """What it still waits on, as JSON: kept with the log's place, since the lines that began these requests lie before
        it and are not read again. A recorder started again without them had lost a create whose maker's line it had read,
        or made light at simctl.light's level a device whose maker had ATTRAPP_LIGHT=off (review of 10 December)."""
        return dict(sent=self.sent, requested=self.requested, peers=[dict(entry, key=list(entry["key"])) for entry in self.peers],
                    own=[dict(entry, key=list(entry["key"])) for entry in self.own], names=dict(list(self.names.items())[-NAMES_KEPT:]))

    def resume(self, kept):
        """What the recorder before this one still waited on, as `pending` gave it; nothing where it kept none, as one before
        10 December, or where what it kept is not of that form."""
        try:
            sent = [dict(entry) for entry in kept["sent"] if isinstance(entry["at"], (int, float)) and entry["name"] and entry["set"]]
            requested = [dict(entry) for entry in kept["requested"] if isinstance(entry["at"], (int, float)) and entry["name"]]
            peers = [dict(entry, key=(int(entry["key"][0]), str(entry["key"][1]), str(entry["key"][2]))) for entry in kept["peers"]
                     if isinstance(entry["at"], (int, float)) and len(entry["key"]) == 3]
            own = [dict(entry, key=(int(entry["key"][0]), str(entry["key"][1]), str(entry["key"][2]))) for entry in kept["own"]
                   if isinstance(entry["at"], (int, float)) and len(entry["key"]) == 3]
            names = {str(udid): name for udid, name in kept["names"].items()}
        except (TypeError, KeyError, ValueError, AttributeError, IndexError):
            return False
        self.sent[:], self.requested[:], self.peers[:], self.own[:] = sent, requested, peers, own
        self.names.update(names)
        return True

    def settle(self, now=None):
        """Write down each boot or shutdown the service was asked for whose asking process wrote no line of its own."""
        now = time.time() if now is None else now
        self.own[:] = [entry for entry in self.own if now - entry["at"] <= PENDING]
        for entry in [entry for entry in self.peers if now - entry["at"] >= PEER_WAIT]:
            self.peers.remove(entry)
            pid, udid, kind = entry["key"]
            self.request(kind, entry["stamp"], entry["program"], pid, self.names.get(udid) or named(udid), udid, entry["late"])

    def made(self, name, udid, device_set, late):
        sent = next((entry for entry in self.sent if entry["name"] == name and entry["set"] == device_set), None)
        requested = next((entry for entry in self.requested if entry["name"] == name), {})
        if sent:
            self.sent.remove(sent)
        if requested:
            self.requested.remove(requested)
        entry = sent or dict(requested, program=None, pid=None, came=None)
        ambiguous = entry.get("ambiguous", False)
        if ambiguous:
            # ADDED carries no request identifier. Completion order cannot prove which maker's opt-out applies.
            entry = dict(stamp=entry.get("stamp"))
        came, program = entry.get("came"), entry.get("program") or ""
        record = dict(time=journal.now(), logged=entry.get("stamp"), event="create", device=udid, name=name, model=entry.get("model"),
                      runtime=entry.get("runtime"), set=device_set, by=program or None, pid=entry.get("pid"), **(came or {}))
        record["through"] = through(came, entry.get("pid"), name, self.calls())
        if ambiguous:
            record["ambiguous"] = True
        if late:
            record["late"] = True
        if not record["through"]:
            # Without the asking process's own line there is nobody to ask: only CoreSimulator's two lines were there.
            record["why"], app = why(came, program) if entry.get("pid") else ("unknown", None)
            if app:
                record["app"] = app
            if not late and settings.value("simctl.lightAround"):
                record["light"] = (dict(left="overlapping creates have no unique maker") if ambiguous
                                   else self.light(udid, name, came, record["why"], device_set))
        self.names[udid] = name
        self.write(record)

    def request(self, kind, stamp, program, pid, name, udid, late):
        came = None if late else self.ask(pid)
        record = dict(time=journal.now(), logged=stamp, event=kind, device=udid, name=name, by=program, pid=pid, level=level(udid), **(came or {}))
        record["through"] = through(came, pid, calls=self.calls())
        if late:
            record["late"] = True
        if not record["through"]:
            record["why"], app = why(came, program)
            if app:
                record["app"] = app
        self.write(record)


def named(udid):
    try:
        return plistlib.loads((SIMULATORS / udid / "device.plist").read_bytes()).get("name")
    except (OSError, ValueError):
        return None


class Tail:
    """CoreSimulator's log as it grows, across its turning over: CoreSimulator renames it to CoreSimulator.prev.log and
    starts a new one, so the rest of the old one is read through the file that is open, and then the new one from its start."""

    def __init__(self, path=LOG, inode=None, offset=None):
        self.path, self.file, self.rest = path, None, b""
        self.open(inode, offset)

    def open(self, inode=None, offset=None):
        try:
            self.file = self.path.open("rb")
        except OSError:
            self.file = None
            return
        size = os.fstat(self.file.fileno()).st_size
        same = inode == os.fstat(self.file.fileno()).st_ino and offset is not None and offset <= size
        self.file.seek(offset if same else 0 if inode == "start" else size)

    def close(self):
        if self.file:
            self.file.close()

    def position(self):
        return (os.fstat(self.file.fileno()).st_ino, self.file.tell() - len(self.rest)) if self.file else (None, None)

    def lines(self):
        """The whole lines written since the last call."""
        if self.file is None:
            self.open("start")
            if self.file is None:
                return []
        found = self.split(self.file.read())
        try:
            turned = os.stat(self.path).st_ino != os.fstat(self.file.fileno()).st_ino
        except OSError:
            turned = False                           # between the rename and the new file
        if turned:
            found += self.split(self.file.read())
            if self.rest:
                found.append(self.rest)
            self.file.close()
            self.rest = b""
            self.open("start")
            if self.file:
                found += self.split(self.file.read())
        return found

    def split(self, data):
        if not data:
            return []
        lines = (self.rest + data).split(b"\n")
        self.rest = lines.pop()
        return lines

    def wait(self, seconds):
        """Until the log is written to or turned over, or the seconds have gone."""
        if self.file is None:
            time.sleep(seconds)
            return
        queue = select.kqueue()
        try:
            event = select.kevent(self.file.fileno(), select.KQ_FILTER_VNODE, select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                                  select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND | select.KQ_NOTE_RENAME | select.KQ_NOTE_DELETE)
            queue.control([event], 1, seconds)
        finally:
            queue.close()


def moment(stamp):
    """When a line of the log was written, in seconds; the log has no year."""
    try:
        year = time.localtime().tm_year
        found = time.mktime(time.strptime(f"{year} {stamp}", "%Y %b %d %H:%M:%S"))
        return found if found < time.time() + 86400 else time.mktime(time.strptime(f"{year - 1} {stamp}", "%Y %b %d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


def state():
    try:
        found = json.loads((journal.PLACES[0] / STATE).read_text())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def keep(values):
    try:
        text = json.dumps(values, indent=2)
    except (TypeError, ValueError):                  # the place is kept all the same, without what it waits on
        text = json.dumps(dict(values, pending=None), indent=2)
    try:
        journal.PLACES[0].mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary = journal.PLACES[0] / f"{STATE}.{os.getpid()}"
        temporary.write_text(text + "\n")
        temporary.replace(journal.PLACES[0] / STATE)
    except OSError:
        pass


def sources():
    """The files of attrapp's that this process runs, with when each was last changed."""
    found = {}
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if path and str(ROOT) in path:
            try:
                found[path] = os.stat(path).st_mtime
            except OSError:
                pass
    return found


def run(until=None):
    """The recorder, until it is ended, its files change, or `until` (seconds since 1970) has passed."""
    try:
        import light_device
        import monitor  # noqa: F401  what level() reads, loaded before a device is waiting
        import shared_device
        tool = shared_device.lab()                   # what making a device empty reads, loaded before a device is waiting:
        light_device.slim_jobs()                     # the runtime's launch jobs, parsed once (empty_device.launch_job), 0.03 s
        nobody = "00000000-0000-0000-0000-000000000000"  # against 0.17 to 0.30 s when they were read for each device
        tool.jobs(nobody), tool.on_demand(nobody, events=False, asked=False), tool.lazy_copies()
    except Exception:
        pass                                         # making a device light says why it cannot, when it is asked to
    last = state()
    recorder, began, files = Recorder(), time.time(), sources()
    recorder.resume(last.get("pending"))
    beat, count = 0.0, last.get("lines", 0)
    earlier = []
    try:                                             # the log turned over while the recorder was away: the rest of the old one first
        older = LOG.with_name("CoreSimulator.prev.log")
        if last.get("inode") and os.stat(older).st_ino == last["inode"] and os.stat(LOG).st_ino != last["inode"]:
            with older.open("rb") as file:
                file.seek(last.get("offset") or 0)
                earlier = file.read().split(b"\n")
            last = dict(last, inode="start")
    except OSError:
        pass
    tail = Tail(LOG, last.get("inode"), last.get("offset"))
    if until is None:                                # the launch agent's: launchd ends it with SIGTERM, and where it was is kept
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    done = True                                      # every line read has been followed: where the tail is may be kept
    try:
        while until is None or time.time() < until:
            done = False
            for raw in earlier + tail.lines():
                if not any(key in raw for key in KEYS):
                    continue
                text = raw.decode(errors="replace")
                stamp = re.match(STAMP, text)
                written = moment(stamp.group(1)) if stamp else None
                try:
                    recorder.line(text, late=written is not None and time.time() - written > LATE)
                except Exception as error:               # a line it could not follow is written down, and the next one is read
                    journal.write(dict(time=journal.now(), event="error", error=f"{type(error).__name__}: {error}"[:300], line=text[:500]), NAME)
                count += 1
            earlier, done = [], True
            recorder.settle()
            if time.time() - beat >= BEAT:
                beat = time.time()
                inode, offset = tail.position()
                keep(dict(pid=os.getpid(), since=began, alive=beat, inode=inode, offset=offset, lines=count, pending=recorder.pending()))
                if sources() != files:
                    return dict(ended="a file of attrapp's that it runs changed")
            tail.wait(5)
    finally:
        if done:                                     # else the last beat's place: lines read twice rather than lost
            inode, offset = tail.position()
            keep(dict(pid=os.getpid(), since=began, alive=time.time(), inode=inode, offset=offset, lines=count, pending=recorder.pending()))
    return dict(ended="until")


def records(hours=24.0):
    """What the recorder wrote in the hours, oldest first."""
    since, found = time.time() - hours * 3600, []
    folder = journal.PLACES[0]
    for path in sorted(folder.glob(f"{NAME}*"), key=lambda path: -int(path.suffix[1:]) if path.suffix[1:].isdigit() else 0):
        try:
            lines = path.read_text(errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                record = json.loads(line)
                if datetime_seconds(record["time"]) >= since:
                    # Older recorders kept ancestor arguments. Do not copy those into diagnostics or support bundles.
                    for entry in record.get("chain", ()):
                        entry.pop("argv", None)
                    found.append(record)
            except (ValueError, KeyError, TypeError):
                continue
    return found


def alive():
    """Whether the recorder said it was alive within three of its beats."""
    return time.time() - (state().get("alive") or 0) < 3 * BEAT


def summary(hours=24.0):
    """What health says of the recorder: whether it is wanted and runs, and what went around the stand-in in the hours."""
    try:
        wanted = bool(settings.value("simctl.recorder"))
    except ValueError:
        wanted = None
    every = records(hours)
    found = [record for record in every if record.get("event") != "error"]
    around = [record for record in found if record.get("through") is False]
    made = [record for record in around if record.get("event") == "create"]
    left = [record for record in made if "left" in (record.get("light") or {})]
    return dict(wanted=wanted, running=alive(), since=state().get("since"), events=len(found), around=len(around),
                errors=len(every) - len(found),
                madeAround=journal.tally(reason(record) for record in made),
                madeLight=sum(1 for record in made if "level" in (record.get("light") or {})),
                leftWhole=journal.tally((record["light"]["left"] for record in left)),
                raced=sum(1 for record in made if (record.get("light") or {}).get("raced")),
                bootsAround=journal.tally(reason(record) for record in around if record.get("event") == "boot"),
                wholeBootsAround=journal.tally(f"{record.get('name')}: {reason(record)}" for record in around
                                               if record.get("event") == "boot" and record.get("level") == "whole"))


def reason(record):
    return record.get("app") or record.get("why") or "unknown"


def line(record):
    """One record as a line of text."""
    stamp = record.get("time", "")[5:19].replace("T", " ")
    if record.get("event") == "delete":              # CoreSimulator's line for it names nobody
        return f"{stamp}  delete {record.get('name') or record.get('device')}"
    who = record.get("app") or record.get("by") or "?"
    way = "through the stand-in" if record.get("through") else f"around it: {WHY.get(record.get('why'), record.get('why') or '')}"
    light = record.get("light") or {}
    made = f"; made {light['level']} in {light['seconds']} s" if "level" in light else f"; left as made: {light['left']}" if "left" in light else ""
    folder = (record.get("folder") or "").replace(str(pathlib.Path.home()), "~")
    session = record.get("session") or {}
    agent = " ".join(filter(None, (session.get("AI_AGENT"), (session.get("CLAUDE_CODE_SESSION_ID") or session.get("CODEX_THREAD_ID") or "")[:8])))
    return (f"{stamp}  {record.get('event')} {record.get('name') or record.get('device')}  by {who}, {way}{made}"
            + (f"  [{agent}{' in ' + folder if folder else ''}]" if agent or folder else "") + ("  (read late)" if record.get("late") else ""))


def status(hours=24.0, last=30):
    """`attrapp recorder`: whether it is wanted and runs, what it counted, and its latest lines."""
    found = records(hours)
    return dict(summary(hours), hours=hours, job=dict(plist=plist_path().exists(), loaded=loaded()),
                latest=[line(record) for record in found[-last:] if record.get("event") != "error"])


def plist_path():
    return AGENTS / f"{LABEL}.plist"


def job(python=None):
    """The launch agent as this copy writes it: kept running by launchd, at the priority of a program the user runs, so that
    it reads a new device's request before its maker boots it."""
    return dict(Label=LABEL, ProgramArguments=[python or sys.executable, str(ROOT / "bin/attrapp"), "recorder", "run"], RunAtLoad=True, KeepAlive=True,
                ProcessType="Standard", WorkingDirectory=str(ROOT), StandardOutPath="/dev/null", StandardErrorPath=str(journal.PLACES[0] / "recorder.err"))


def loaded():
    import daily
    return daily.launchctl("print", f"{daily.domain()}/{LABEL}").returncode == 0


def sync():
    """The launch agent in place, as this copy writes it, while simctl.recorder is on, and gone while it is off. One that
    another copy of attrapp wrote and that is still there is left as it is."""
    import daily
    path = plist_path()
    try:
        program = plistlib.loads(path.read_bytes())["ProgramArguments"][1]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        program = None
    if program and program != str(ROOT / "bin/attrapp") and pathlib.Path(program).exists():
        return dict(job=False, another=program)
    if not settings.value("simctl.recorder"):
        if path.exists() or loaded():
            daily.launchctl("bootout", f"{daily.domain()}/{LABEL}")
            path.unlink(missing_ok=True)
            return dict(job=False, removed=str(path))
        return dict(job=False)
    made = plistlib.dumps(job())
    same = path.exists() and path.read_bytes() == made
    if same and loaded():
        return dict(job=True, plist=str(path), loaded=True)
    journal.PLACES[0].mkdir(mode=0o700, parents=True, exist_ok=True)           # where launchd puts the job's errors
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}")
    temporary.write_bytes(made)
    temporary.replace(path)
    daily.launchctl("bootout", f"{daily.domain()}/{LABEL}")
    for _ in range(10):
        done = daily.launchctl("bootstrap", daily.domain(), str(path))
        if done.returncode == 0 or loaded():
            return dict(job=True, plist=str(path), loaded=True)
        time.sleep(0.5)
    return dict(job=True, plist=str(path), loaded=False,
                error=(done.stderr or done.stdout).strip()[-300:] + "; a sandboxed shell may not do this: run the same command in Terminal")
