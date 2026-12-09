"""The simctl stand-in's journal: every call that reached it, who made it and what became of it.

A call leaves one line when it arrives and one when the stand-in has answered it or is about to hand it
on. A call that went on as another program, Apple's simctl or one of the Mac's tools for a preview
device, leaves a third when that program ends: a small process stays behind for it and watches.

Nothing here may change a call. Every failure in this file is swallowed, and a line goes out in one
write. A command line is kept as it was written, so the file can hold whatever a command line held and
stays on this Mac. Of the environment only names are kept, never values, apart from the few variables
that say which agent session called.
"""
import datetime
import fcntl
import json
import os
from pathlib import Path
import secrets
import select
import time

import settings

NAME = "simctl-calls.jsonl"
# A file is put aside at 16 MB and the three before it are kept: 64 MB at most in one folder. A call
# takes about 1 kB, and CoreSimulator's own log had 69 to 426 simctl clients an hour on this Mac.
LIMIT, KEPT = 16 * 1024 * 1024, 3
# How long a call that went on as another program is watched, in seconds, and how long the call waits
# for the process that watches it to be in place before it goes on.
WATCHED, IN_PLACE = 3600, 0.25
# Arguments of one call that are kept, and characters of each.
MOST, LONGEST = 60, 500
# The variables that say which agent session a call came from. Their values are identifiers, not secrets.
SESSION = ("AI_AGENT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CONFIG_DIR", "CODEX_THREAD_ID", "TERM_PROGRAM")
# Processes that only pass a command on; the one behind them is who called.
SHELLS = {"sh", "bash", "zsh", "dash", "fish", "env", "time", "timeout", "gtimeout", "nohup", "nice", "xargs", "script", "login", "sudo"}
NOTE_EXITSTATUS = 0x04000000                         # <sys/event.h>; Python's select does not name it
NOT_WELL = ("unsupported", "failed", "crashed", "interrupted")
# CoreSimulator's own log, which has every program that connected to it whatever started it, and its devices.
CORE_SIMULATOR = Path.home() / "Library/Logs/CoreSimulator/CoreSimulator.log"
SIMULATORS = Path.home() / "Library/Developer/CoreSimulator/Devices"


def places():
    """Where a line may go; the first folder that can be written wins.

    The lab's own first. Then the user's temporary folder and the shell's: a sandboxed shell may write
    those when it may not write here.
    """
    found = [settings.ROOT / "journal"]
    try:
        found.append(Path(os.confstr(65537)) / "attrapp-journal")              # _CS_DARWIN_USER_TEMP_DIR
    except (OSError, ValueError, TypeError):
        pass
    if os.environ.get("TMPDIR"):
        found.append(Path(os.environ["TMPDIR"]) / "attrapp-journal")
    return list(dict.fromkeys(found))


PLACES = places()
# Where the reader looks besides: the temporary folders that sandboxes give their shells.
ELSEWHERE = "/private/tmp/*/attrapp-journal"
PLACE = None                                         # the folder that took this process's first line
CALL = None                                          # the call this process is answering


def on():
    try:
        return bool(settings.value("simctl.journal"))
    except ValueError:
        # Settings that cannot be read send the call to the real simctl, and that is worth a line.
        return True


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="milliseconds")


def turn_over(folder, name=NAME):
    """Put a full file aside as NAME.1 and move the ones before it up; what was the last of them goes."""
    try:
        with open(folder / ".turning", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if (folder / name).stat().st_size < LIMIT:
                return                               # another call was here first
            for number in range(KEPT, 0, -1):
                source = folder / (name if number == 1 else f"{name}.{number - 1}")
                if source.exists():
                    source.replace(folder / f"{name}.{number}")
    except OSError:
        pass                                         # another call is at it, or this shell may not


def write(record, name=NAME):
    """Append one line, to the journal unless another file of its folder is named. False when no place took it."""
    global PLACE
    line = (json.dumps(record) + "\n").encode()
    for folder in [PLACE] if PLACE else PLACES:
        try:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            descriptor = os.open(folder / name, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(descriptor, line)
                full = os.fstat(descriptor).st_size >= LIMIT
            finally:
                os.close(descriptor)
        except OSError:
            continue
        PLACE = folder
        if full:
            turn_over(folder, name)
        return True
    return False


def callers(most=8, start=None, every=False):
    """The processes a call came through, nearest first: the shell, the agent, the program around it.

    Each with its name; the nearest that is not a shell with its program too, which tells one `node` or
    `python3` from another, and with `every` each of them. From this process's parent unless `start`
    names another process to begin with.
    """
    import ctypes
    import struct
    libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
    libproc.proc_pidinfo.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
    libproc.proc_pidpath.argtypes = (ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32)
    found, pid, named = [], start or os.getppid(), False
    while pid > 1 and len(found) < most:
        info = ctypes.create_string_buffer(136)                                # struct proc_bsdinfo
        if libproc.proc_pidinfo(pid, 3, 0, info, 136) != 136:                  # PROC_PIDTBSDINFO
            break
        # pbi_name, or pbi_comm where no name is registered; pbi_ppid is the fifth of the leading numbers.
        name = (info.raw[64:96].split(b"\0")[0] or info.raw[48:64].split(b"\0")[0]).decode(errors="replace")
        found.append(dict(pid=pid, name=name))
        if every or not named and name.lstrip("-") not in SHELLS:
            named = True
            program = ctypes.create_string_buffer(4096)
            if libproc.proc_pidpath(pid, program, 4096) > 0:
                found[-1]["program"] = program.value.decode(errors="replace")
        pid = struct.unpack_from("I", info, 16)[0]
    return found


def asked(arguments):
    """A call has arrived; arguments are xcrun's own."""
    global CALL
    CALL = None
    try:
        if not on():
            return
        CALL = dict(call=secrets.token_hex(6), began=time.monotonic(), notes={})
        kept = [argument if len(argument) <= LONGEST else argument[:LONGEST] + "…" for argument in arguments[:MOST]]
        record = dict(call=CALL["call"], time=now(), asked=kept + ["…"] * (len(arguments) > MOST), pid=os.getpid())
        for key, value in (("folder", os.getcwd), ("by", callers)):
            try:
                record[key] = value()
            except Exception:
                pass                                 # a folder that is gone, or a Mac without libproc
        record["session"] = {name: os.environ[name] for name in SESSION if os.environ.get(name)}
        record["environment"] = sorted(name for name in os.environ if name.startswith("SIMCTL_CHILD_"))
        if not write(record):
            CALL = None
    except Exception:
        CALL = None


def note(**values):
    """Something the answer's line should say too: the preview device a call was for."""
    if CALL:
        CALL["notes"].update(values)


def answered(answer, code=None, said=None):
    """The stand-in has answered the call itself, or is about to hand it on."""
    try:
        if not CALL:
            return
        record = dict(call=CALL["call"], time=now(), answer=answer, seconds=round(time.monotonic() - CALL["began"], 3), **CALL["notes"])
        if code is not None:
            record["code"] = code
        if said:
            record["said"] = str(said)[:1000]
        write(record)
    except Exception:
        pass


def handed_on(answer, said=None):
    """The call is about to go on as another program, in this process."""
    answered(answer, said=said)
    watch()


def watch():
    """Leave a process behind that writes how and when this one ended, once it has become another program.

    It is nobody's child: the process in between leaves at once, so launchd is its parent, and neither
    the caller nor the program this call becomes has a child it does not know of. It holds none of the
    caller's files, sits in a session of its own, so that a signal meant for the call does not end it
    first, and leaves as soon as it has written its line. That a process may learn how another ended is
    measured, not promised: kqueue's manual page gives the exit status to parents only (host-facts.md,
    "The machine").

    The call waits until that process watches, a moment and never longer than IN_PLACE: of 150 calls
    at once that went on as a program that ended at once, one had ended before it was looked at.
    """
    if not CALL:
        return
    try:
        watched, began = os.getpid(), CALL["began"]
        waiting, in_place = os.pipe()
        try:
            child = os.fork()
        except OSError:
            child = -1
        if child:
            os.close(in_place)
            if child > 0:
                os.waitpid(child, 0)                 # the process in between; it has nothing to do but leave
                select.select([waiting], [], [], IN_PLACE)
            os.close(waiting)
            return
    except Exception:
        return
    try:
        if os.fork():
            os._exit(0)
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for descriptor in (0, 1, 2):
            os.dup2(null, descriptor)
        for name in os.listdir("/dev/fd"):
            if name.isdigit() and int(name) > 2 and int(name) != in_place:
                try:
                    os.close(int(name))
                except OSError:
                    pass
        record = dict(call=CALL["call"], ended=True)
        try:
            queue = select.kqueue()
            try:
                queue.control([select.kevent(watched, select.KQ_FILTER_PROC, select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                             select.KQ_NOTE_EXIT | NOTE_EXITSTATUS)], 0)
            finally:
                os.close(in_place)                   # the call goes on
            events = queue.control(None, 1, WATCHED)
            if not events:
                record["ended"] = False              # still going when the watch was given up
            elif events[0].fflags & NOTE_EXITSTATUS:
                status = os.waitstatus_to_exitcode(events[0].data)
                record.update(code=status) if status >= 0 else record.update(signal=-status)
        except OSError:
            record["unseen"] = True                  # it had ended before it could be watched, or watching is not allowed here
        record.update(time=now(), seconds=round(time.monotonic() - began, 3))
        write(record)
    finally:
        os._exit(0)


def folders():
    """Every folder a call may have written to."""
    import glob
    return list(dict.fromkeys([*PLACES, *(Path(path) for path in sorted(glob.glob(ELSEWHERE)) if ours(path))]))


def ours(path):
    """Whether a folder in /private/tmp is this user's: another's could put calls into what health says."""
    try:
        return os.stat(path).st_uid == os.getuid()
    except OSError:
        return False


def calls(hours=None):
    """The calls of the last hours, or all there are, oldest first.

    Each is its first line with what the later ones added: the answer and the seconds the stand-in took,
    and for a call that went on as another program how that ended and how long the whole call `lasted`.
    """
    since = time.time() - hours * 3600 if hours else 0
    found = {}
    for folder in folders():
        for path in [*(folder / f"{NAME}.{number}" for number in range(KEPT, 0, -1)), folder / NAME]:
            try:
                text = path.read_text(errors="replace")
            except OSError:
                continue
            for line in text.splitlines():
                try:
                    row = json.loads(line)
                    call = found.setdefault(row["call"], {})
                except (ValueError, KeyError, TypeError):
                    continue                         # a line that was cut short
                if "ended" in row:
                    call.update({key: value for key, value in row.items() if key in ("ended", "code", "signal", "unseen")}, lasted=row.get("seconds"))
                elif "answer" in row:
                    call.update({key: value for key, value in row.items() if key != "time"})
                else:
                    call.update(row)
    kept = []
    for call in found.values():
        try:
            call["at"] = datetime.datetime.fromisoformat(call["time"]).timestamp()
        except (KeyError, ValueError, TypeError):
            continue                                 # its first line has been turned out, or never was
        if "asked" in call and call["at"] >= since:
            kept.append(call)
    return sorted(kept, key=lambda call: call["at"])


def words(call):
    """What followed `simctl` on the command line."""
    given = call["asked"]
    return given[given.index("simctl") + 1:] if "simctl" in given else given


def command(call):
    """The subcommand: the first word that is neither an option nor the device set an option names."""
    named = False
    for word in words(call):
        if named:
            named = False
        elif word in ("--set", "--profiles"):
            named = True
        elif not word.startswith("-"):
            return word
    return "(none)"


def who(call):
    """The agent or program behind a call, and the folder it called from."""
    session = call.get("session") or {}
    name = session.get("AI_AGENT") or next((caller["name"] for caller in call.get("by") or [] if caller["name"].lstrip("-") not in SHELLS), None)
    identifier = session.get("CLAUDE_CODE_SESSION_ID") or session.get("CODEX_THREAD_ID")
    folder = (call.get("folder") or "?").replace(str(Path.home()), "~", 1)
    return " ".join(filter(None, [name or "a shell", identifier and identifier[:8], "in", folder]))


def went_wrong(call):
    """Whether a call is worth a look: refused, failed, ended by a signal or with an error, or never answered."""
    if call.get("answer") in NOT_WELL or call.get("code") not in (None, 0) or "signal" in call:
        return True
    return "answer" not in call and time.time() - call["at"] > 300


def outcome(call):
    answer = call.get("answer")
    if not answer:
        return "no answer"
    if "signal" in call:
        ending = f"signal {call['signal']}"
    elif "code" in call:
        ending = f"exit {call['code']}"
    elif call.get("ended") is False:
        ending = "still going when the watch ended"
    elif answer in ("simulator", "tool"):
        ending = "end not seen"
    else:
        ending = "no exit code"
    said = (call.get("said") or "").strip().splitlines()
    return f"{answer}, {ending} after {call.get('lasted', call.get('seconds'))} s" + (": " + said[0][:200] if said else "")


def line(call):
    return f"{call['time'][5:19].replace('T', ' ')}  {' '.join(words(call))[:200]}  ->  {outcome(call)}  [{who(call)}]"


def tally(values):
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: -item[1]))


def hint(seen, means, do):
    """One of the choices' hints, with what it means and what to do, as `attrapp health` says each finding."""
    return dict(seen=seen, means=means, do=do)


def choices(found, served=()):
    """Which way each device went and why, and what that took, from what the stand-in noted: so that whoever reads the
    journal sees why an agent's device cost what it did, and what to ask agents to choose instead (TODO T34, 7 December).
    served is the models a shared device serves."""
    devices = {}
    for call in found:
        udid = call.get("device")
        if not udid:
            continue
        device = devices.setdefault(udid, dict(device=udid, name=None, model=None, way=None, why=None, calls=0, promoted=[],
                                               sharedUpSeconds=[], by=who(call)))
        device["calls"] += 1
        device["name"] = call.get("name") or device["name"]
        if call.get("chose"):
            device.update(way=call["chose"], why=call.get("why"), model=call.get("model") or device["model"])
        elif not device["way"] and call.get("route"):
            device["way"] = call["route"]
        if call.get("promoted"):
            device["promoted"].append(dict(by=call["promoted"], seconds=call.get("promotedSeconds")))
        if call.get("sharedUpSeconds") is not None:
            device["sharedUpSeconds"].append(call["sharedUpSeconds"])
    found = list(devices.values())
    hints = []
    other = tally(device["model"] or "an unknown model" for device in found if device["way"] == "simulator" and device["why"] == "model")
    if other and served:
        hints.append(hint("Devices of a model no shared device serves went to the Simulator, a device of its own each: "
                          + ", ".join(f"{model} ×{count}" for model, count in other.items())
                          + ". Agents asked for " + " or ".join(f"an {model}" for model in served) + " on iOS 27.2 are served from a shared device instead.",
                          "Each was booted as a Simulator of its own, a whole one unless it was made light.",
                          "Where any iPhone will do, ask agents for one of the models the sentence names."))
    runtimes = sum(device["way"] == "simulator" and device["why"] == "runtime" for device in found)
    if runtimes:
        hints.append(hint(f"{runtimes} device{'s' * (runtimes != 1)} on another iOS went to the Simulator: shared devices are on iOS 27.2.",
                          "Each was booted as a Simulator of its own, a whole one unless it was made light.",
                          "Where the app runs on iOS 27.2, ask agents for that."))
    promoted = [each for device in found for each in device["promoted"]]
    if promoted:
        seconds = sorted(each["seconds"] for each in promoted if isinstance(each.get("seconds"), (int, float)))
        hints.append(hint("Commands the shared device cannot carry out made devices the Simulator's own: "
                          + ", ".join(f"{command} ×{count}" for command, count in tally(each["by"] for each in promoted).items())
                          + (f", {seconds[0]}–{seconds[-1]} s each" if len(seconds) > 1 else f", {seconds[0]} s" if seconds else "")
                          + ". Each boots the device for real; an agent that does without them stays served.",
                          "The device was booted for real, almost empty, and stays a Simulator of its own until it is shut down.",
                          "Nothing, if the agents needed those commands; if not, ask them to do without the ones named."))
    ups = sorted(value for device in found for value in device["sharedUpSeconds"] if isinstance(value, (int, float)))
    if ups:
        hints.append(hint(f"A shared device came up {len(ups)} time{'s' * (len(ups) != 1)}, at the first command that needed it, in "
                          + (f"{ups[0]}–{ups[-1]} s." if len(ups) > 1 else f"{ups[0]} s."),
                          "The first command for a served device waits while its shared device boots; the commands after it do not.",
                          "Nothing; it is here so that a slow first command is not a mystery."))
    return dict(devices=found, ways=tally(device["way"] or "unknown" for device in found), hints=hints)


def summary(hours=24.0, last=30, served=()):
    """What the journal holds for the last hours: counts, what did not go well, which way devices went and why, and
    the latest calls."""
    import statistics
    found = calls(hours)
    commands = {}
    for call in found:
        commands.setdefault(command(call), []).append(call)
    counted = []
    for name, group in sorted(commands.items(), key=lambda item: -len(item[1])):
        seconds = [call.get("lasted", call.get("seconds")) for call in group]
        seconds = sorted(value for value in seconds if isinstance(value, (int, float)))
        counted.append(dict(command=name, calls=len(group), answers=tally(call.get("answer", "no answer") for call in group),
                            notWell=sum(map(went_wrong, group)), typicalSeconds=round(statistics.median(seconds), 3) if seconds else None,
                            longestSeconds=seconds[-1] if seconds else None))
    files = {}
    for folder in folders():
        for path in sorted(folder.glob(NAME + "*")):
            files[str(path)] = path.stat().st_size
    return dict(journal=dict(on=on(), files=files), hours=hours, calls=len(found),
                answers=tally(call.get("answer", "no answer") for call in found), commands=counted, choices=choices(found, served),
                callers=[dict(who=name, calls=count) for name, count in tally(map(who, found)).items()],
                notWell=[line(call) for call in found if went_wrong(call)][-last:], latest=[line(call) for call in found[-last:]])


def around(hours=24.0, since=None):
    """What CoreSimulator's own log has for the same hours, and how much of it went around the stand-in.

    The journal holds the calls that came through the script on PATH. CoreSimulator's log names every
    program that connected to it and who asked it to boot or shut down a device: xcodebuild, which boots
    a device for its tests itself, and every simctl, also one that was started as `/usr/bin/xcrun` or by a
    program with a PATH of its own. A call that the stand-in handed on is Apple's simctl under the call's
    own process identifier, and a simctl that the stand-in ran for a call it answered itself connected
    while that call lasted; a simctl that neither accounts for went around. Who started that one the log
    does not say, only which device it asked for. `since` is when the stand-in went onto PATH: before
    that everything went around. None where the log cannot be read.
    """
    import bisect
    import plistlib
    import re
    try:
        text = CORE_SIMULATOR.read_text(errors="replace")
    except OSError:
        return None
    began, year, moments = max(time.time() - hours * 3600, since or 0), time.localtime().tm_year, {}

    def at(stamp):
        if stamp not in moments:
            try:
                # The log has no year; a line of late December may be read in January.
                moment = time.mktime(time.strptime(f"{year} {stamp}", "%Y %b %d %H:%M:%S"))
                moments[stamp] = moment if moment < time.time() + 86400 else time.mktime(time.strptime(f"{year - 1} {stamp}", "%Y %b %d %H:%M:%S"))
            except (ValueError, OverflowError):
                moments[stamp] = None                # a date that is no date, or a month in another language
        return moments[stamp]

    found = calls(hours)
    handed = {}
    for call in found:
        handed.setdefault(str(call.get("pid")), []).append(call["at"])
    # A call that was handed on whole ran nothing besides; only one that was answered here may have.
    spans = sorted((call["at"] - 1, call["at"] + (call.get("seconds") or 0) + 2) for call in found if call.get("answer") != "simulator")
    starts, longest = [start for start, _ in spans], max((end - start for start, end in spans), default=0)

    def through(pid, moment):
        # The log counts in whole seconds, so a simctl may seem to have connected before its call arrived.
        if any(-5 <= moment - arrived <= 60 for arrived in handed.get(pid, ())):
            return True
        index = bisect.bisect_right(starts, moment) - 1
        while index >= 0 and moment - starts[index] <= longest:
            if spans[index][1] >= moment:
                return True
            index -= 1
        return False

    def named(device):
        try:
            return plistlib.loads((SIMULATORS / device / "device.plist").read_bytes())["name"]
        except (OSError, ValueError, KeyError):
            return device                            # deleted since

    entry = re.compile(r"^(\w{3} [ \d]\d \d\d:\d\d:\d\d) \S+ CoreSimulatorService\[\d+\] <\w+>: (?:Client connected: (.+)\[(\d+)\]"
                       r"|Received request for device (\S+) from peer (.+)\[(\d+)\]: (\w+))$", re.M)
    first, clients, devices, boots, shutdowns = re.search(r"^\w{3} [ \d]\d \d\d:\d\d:\d\d(?= )", text, re.M), {}, {}, [], []
    for stamp, program, pid, device, peer, peer_pid, request in entry.findall(text):
        moment = at(stamp)
        if moment is None or moment < began:
            continue
        if program:
            clients.setdefault((program, pid), moment)
            continue
        devices.setdefault((peer, peer_pid), device)
        if request in ("device_boot", "device_shutdown"):
            way = peer if peer != "simctl" else "simctl through the stand-in" if through(peer_pid, moment) else "simctl around it"
            (boots if request == "device_boot" else shutdowns).append(way)
    simctls = [(pid, moment) for (program, pid), moment in clients.items() if program == "simctl"]
    past = [pid for pid, moment in simctls if not through(pid, moment)]
    return dict(log=str(CORE_SIMULATOR), since=time.strftime("%m-%d %H:%M", time.localtime(max(began, first and at(first.group()) or 0))),
                programs=tally(program for program, _ in clients),
                simctl=dict(connected=len(simctls), throughTheStandIn=len(simctls) - len(past), around=len(past),
                            aroundFor=tally(named(devices[("simctl", pid)]) if ("simctl", pid) in devices else "no device" for pid in past)),
                boots=tally(boots), shutdowns=tally(shutdowns))
