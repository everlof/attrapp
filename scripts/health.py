"""How attrapp gets on, on this Mac: for the agent that set it up, and for the project when the Mac's owner says so.

    attrapp health [--hours 168]            what the stand-in's journal and CoreSimulator's own log say of the last
                                            hours, as findings: what was seen, what it means and what to do about
                                            it. It names devices, agents and folders, and stays on this Mac
    attrapp health --report [--hours 168]   what may leave the Mac, which `attrapp stats --send` sends to the project's
                                            collector: counts, versions and words from the lists in this file.
                                            Nothing is sent from here
    attrapp health --bundle [FOLDER]        everything behind the findings in one zip, for a person the Mac's owner
                                            hands it to: the journal's calls, CoreSimulator's log, the devices and
                                            this copy's version among them. Not for an issue; nothing is sent from here

Whoever sets attrapp up on a Mac is the one who knows it is there: an agent that only makes a device with
`xcrun simctl create` is told nothing, by design. So the agent that installed it looks here after the installation
and at the start of a sitting, tells its user what it found, and puts what it cannot put right to the project.

A report is built by counting, not by cleaning: every word in it is one of this file's lists, or a number, a
version or the installation's own random number, and whatever else the journal or the Mac says becomes "other". A
command line, a path, the name of a device, an app, a project or a person, and an identifier of a session or a
device have no way into it; `fit` says so of every report before it is handed out, and raises where one has.
"""
import ctypes
import json
import os
import pathlib
import platform
import plistlib
import re
import secrets
import shlex
import statistics
import subprocess
import time
import zipfile

import journal
import settings
import update

FORMAT = 1
# The words a report may hold. simctl's own subcommands:
COMMANDS = ("addmedia", "appinfo", "boot", "bootstatus", "clone", "create", "delete", "diagnose", "erase", "get_app_container", "getenv", "help",
            "icloud_sync", "install", "install_app_data", "io", "keychain", "launch", "list", "listapps", "location", "logverbose", "openurl", "pair",
            "pair_activate", "pbcopy", "pbpaste", "pbsync", "personalization", "privacy", "push", "reboot", "rename", "runtime", "shutdown", "spawn",
            "status_bar", "terminate", "ui", "uninstall", "unpair", "upgrade", "(none)")
# What became of a call (simctl.py), where a device was served from and why, and what a new device was made.
ANSWERS = ("light", "preview", "shared", "listed", "simulator", "promoted", "tool", "unsupported", "failed", "crashed", "interrupted", "no answer")
# Why the stand-in said no to a call it answered itself, by the first words of what it said. The first five are a
# caller asking for what cannot be had, answered as simctl answers or with attrapp's own sentence; the rest are
# things that went wrong.
FAILURES = (("as simctl does", r"An error was encountered processing the command"), ("nothing to terminate", r"attrapp: found nothing to terminate"),
            ("no screen", r"attrapp: no app is running .* no screen to capture"), ("no URL scheme", r"attrapp: no app .* declares the URL scheme"),
            ("not installed", r"attrapp: \S+ is not installed on"), ("shared device did not come up", r"attrapp: the shared device did not come up"),
            ("app did not start", r"attrapp: \S+ did not start in"), ("sandbox", r"(attrapp: )?this shell may not write"),
            ("error", r"[A-Z][A-Za-z]+(Error|Exception): "))
EXPECTED = ("as simctl does", "nothing to terminate", "no screen", "no URL scheme", "not installed")
# The tools of the Simulator's own that `simctl spawn` is asked to run; any other program's name is not repeated.
TOOLS = ("launchctl", "notifyutil", "defaults", "log", "plutil", "sqlite3", "xctest", "open", "killall", "ps", "ls", "cat", "true", "false", "sh", "bash", "zsh")
WAYS = ("light", "preview", "shared", "simulator", "unknown")
WHYS = ("model", "runtime", "sandbox")
LEVELS = ("empty", "slim", "whole", "off")
# The programs CoreSimulator's log names as its clients, and who it says booted a device.
PROGRAMS = ("simctl", "xcodebuild", "Xcode", "Simulator", "ibtoold", "simctl through the stand-in", "simctl around it")
# Coding agents, by what a call's session or the processes it came through are called.
AGENTS = (("claude-code", r"claude"), ("codex", r"codex"), ("cursor", r"cursor"), ("gemini", r"gemini"), ("copilot", r"copilot"), ("aider", r"aider"),
          ("opencode", r"opencode"), ("amp", r"\bamp\b"), ("xcode", r"^(xcodebuild|Xcode)$"))
OTHER = "other"
# attrapp's own commands, which a report counts by name (stats.py); the preview's are the lab's.
ATTRAPP = ("setup", "settings", "light", "simctl", "monitor", "processes", "camera", "health", "update", "stats", "recorder", "studio", "state", "clock", "motion", "nfc",
           "audio", "network", "flight", "inspect", "prepare", "convert", "run", "command", "status", "stop", "presentation", "rotate", "capture",
           "input", "keyboard", "notify", "phone")
# A value of a setting that is a word; any other text a setting holds is not repeated.
SETTINGS = ("off", "slim", "empty", "preview", "shared", "ask", "allow", "deny")
# What else a report's text may be: a version, an Apple model, a runtime, a commit, its date or the installation's
# number, a device's model, and the class of an error of Python's or the stand-in's.
ERROR = r"[A-Z][A-Za-z]{2,40}(Error|Exception|Exit|Interrupt|Warning)"
SHAPES = (r"\d+(\.\d+){0,3}", r"[A-Za-z]+\d+,\d+", r"(iOS|watchOS|tvOS|visionOS|xrOS) \d+(\.\d+){0,2}", r"[0-9a-f]{7,40}", r"\d{4}-\d\d-\d\d",
          r"(iPhone|iPad|Apple Watch|Apple TV|Apple Vision)[ A-Za-z0-9()-]{0,40}", ERROR)
WORDS = {*COMMANDS, *ANSWERS, *WAYS, *WHYS, *LEVELS, *PROGRAMS, *SETTINGS, *TOOLS, *ATTRAPP, OTHER, "a shell", *(name for name, _ in AGENTS),
         *(name for name, _ in FAILURES)}
RUNTIMES = ("/Library/Developer/CoreSimulator/Volumes/*/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime",
            "/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime")
# The Developer folder xcode-select chose, and where Xcode keeps the licenses agreed to on this Mac, as its own
# DVTLicenseAgreement names it (systemWideAcceptedLicensePlistPath).
SELECTED = pathlib.Path("/var/db/xcode_select_link")
AGREED = pathlib.Path("/Library/Preferences/com.apple.dt.Xcode.plist")


def word(value, allowed):
    return value if value in allowed else OTHER


def tally(values):
    counts = {}
    for value in values:
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def agent(call):
    """The coding agent behind a call and its version, by its product's name; a shell, or another program."""
    session = call.get("session") or {}
    said = str(session.get("AI_AGENT") or "")
    names = [said, *(str(caller.get("name", "")) for caller in call.get("by") or [])]
    for product, pattern in AGENTS:
        if any(re.search(pattern, name, re.I) for name in names if name):
            version = re.search(r"(\d+)[._-](\d+)", said) if product != "xcode" else None
            return product, f"{version.group(1)}.{version.group(2)}" if version else None
    callers = [name for name in names[1:] if name.lstrip("-") not in journal.SHELLS]
    return ("a shell" if not said and not callers else OTHER), None


def error(said):
    """An error's class, at the head of what the stand-in said of a call it crashed on or failed: `KeyError` of
    "KeyError('device')" and of "KeyError: 'device'"."""
    found = re.match(r"([A-Za-z_][A-Za-z0-9_.]*)[(:]", str(said or ""))
    name = found.group(1).rsplit(".", 1)[-1] if found else ""
    return name if re.fullmatch(ERROR, name) else OTHER


def failure(call):
    """Why the stand-in said no to a call, as one of FAILURES' names."""
    said = str(call.get("said") or "")
    return next((name for name, pattern in FAILURES if re.match(pattern, said)), OTHER)


def spawned(call):
    """The tool a `simctl spawn` was to run in the device, where it is one of the Simulator's own."""
    given = [argument for argument in journal.words(call)[1:] if not argument.startswith("-")]
    return word(pathlib.PurePath(given[1]).name, TOOLS) if len(given) > 1 else OTHER


def own_fault(call):
    """A call that went wrong in the stand-in: it crashed or was interrupted, failed for a reason that is not the
    caller's asking for what cannot be had, or never answered. A call it refused as simctl would, one a served
    device cannot carry out, and one that Apple's simctl ended with an error are counted apart."""
    answer = call.get("answer")
    if answer in ("crashed", "interrupted") or (answer == "failed" and failure(call) not in EXPECTED):
        return True
    return "answer" not in call and time.time() - call["at"] > 300


def refused(call):
    """Apple's simctl, handed a call, ended with an error or by a signal."""
    return call.get("answer") in ("simulator", "promoted", "tool") and (call.get("code") not in (None, 0) or "signal" in call)


def model():
    """hw.model, as "Mac16,5"."""
    try:
        libc, size = ctypes.CDLL("/usr/lib/libSystem.dylib"), ctypes.c_size_t(64)
        text = ctypes.create_string_buffer(64)
        return text.value.decode() if libc.sysctlbyname(b"hw.model", text, ctypes.byref(size), None, 0) == 0 else None
    except (OSError, AttributeError):
        return None


def runtime_name(identifier):
    """A Simulator runtime as people write it: "iOS 27.2" for com.apple.CoreSimulator.SimRuntime.iOS-27-2, else None."""
    named = re.search(r"SimRuntime\.(\w+)-(\d+)-(\d+)", str(identifier or ""))
    return f"{named.group(1)} {named.group(2)}.{named.group(3)}" if named else None


def shown(path):
    """A path as a line in a shell's file would write it: from $HOME where it is in the home folder."""
    try:
        return f"$HOME/{pathlib.Path(path).relative_to(pathlib.Path.home())}"
    except ValueError:
        return str(path)


def git(*arguments):
    """What git says of this copy of attrapp; "" where it says nothing, as of a copy that is no clone."""
    try:
        return subprocess.run(["git", "-C", str(settings.ROOT), *arguments], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def developer_folder():
    """The Developer folder xcrun runs Apple's tools from, and what chose it: DEVELOPER_DIR, else xcode-select. None
    where neither has, as on a Mac where xcode-select was never run: xcrun's own choice there is not guessed at."""
    if os.environ.get("DEVELOPER_DIR"):
        chosen = pathlib.Path(os.environ["DEVELOPER_DIR"])
        return (chosen / "Contents/Developer" if chosen.suffix == ".app" else chosen).resolve(), "DEVELOPER_DIR"
    return (SELECTED.resolve(), "xcode-select") if SELECTED.is_symlink() else (None, None)


def numeric(version):
    """A version as NSString's numeric comparison orders it, which is how Xcode tells a license agreed to with a newer
    Xcode: runs of digits by their value, any other character by its code, and the longer after the shorter."""
    return [(0x30, int(run)) if run[0] in "0123456789" else (ord(run), 0) for run in re.findall(r"[0-9]+|[^0-9]", version)]


def license_agreed(contents, agreed=None):
    """Whether the license of the Xcode whose Contents folder this is was agreed to on this Mac, decided as Xcode's own
    DVTLicenseAgreement decides it: the last GM or the last Beta license agreed to is its own, or an agreement was made
    with a newer Xcode, which for a GM Xcode is told by the PTR version where there is one and else the GM's, and for a
    Beta by the Beta's alone. Found by asking DVTLicenseAgreement of Xcode 27.2 what it passes to its decision, and
    held to its answers in 3,000 random cases (9 December 2026). None where it cannot be told, as of the Command Line
    Tools, which have no license of Xcode's."""
    try:
        bundled = plistlib.loads((contents / "Resources/LicenseInfo.plist").read_bytes())
        version = plistlib.loads((contents / "version.plist").read_bytes()).get("CFBundleShortVersionString")
    except (OSError, ValueError):
        return None
    own, kind = bundled.get("licenseID"), bundled.get("licenseType")
    if not isinstance(own, str) or kind not in ("GM", "Beta") or not isinstance(version, str):
        return None
    try:
        accepted = plistlib.loads((agreed or AGREED).read_bytes())
    except FileNotFoundError:
        accepted = {}                                 # nobody has agreed to any license on this Mac
    except (OSError, ValueError):
        return None
    since = accepted.get("IDEXcodeVersionForAgreedToBetaLicense")
    if kind == "GM":
        since = accepted.get("IDEXcodeVersionForAgreedToPTRLicense")
        since = accepted.get("IDEXcodeVersionForAgreedToGMLicense") if since is None else since
    return own in (accepted.get("IDELastGMLicenseAgreedTo"), accepted.get("IDELastBetaLicenseAgreedTo")) or (
        isinstance(since, str) and numeric(since) > numeric(version))


def xcode_state():
    """What stands between this Mac and Apple's simulator tools, from Xcode's own files: the Developer folder xcrun
    runs them from, whether simctl is in it, which it is not in the Command Line Tools', and whether the license of
    its Xcode was agreed to. None where no folder was chosen."""
    developer, chosen_by = developer_folder()
    if developer is None:
        return None
    return dict(developer=str(developer), chosenBy=chosen_by, simctl=(developer / "usr/bin/simctl").exists(), app=str(developer.parent.parent),
                licenseAgreed=license_agreed(developer.parent))


def machine():
    """The Mac and what is installed on it, from its own files; git is the one program that is run."""
    try:
        developer = developer_folder()[0]
        xcode = plistlib.loads((developer.parent / "version.plist").read_bytes()).get("CFBundleShortVersionString")
    except (OSError, ValueError, AttributeError):
        xcode = None
    import glob
    runtimes = {pathlib.Path(path).stem for pattern in (*RUNTIMES, str(pathlib.Path.home() / RUNTIMES[1].lstrip("/"))) for path in glob.glob(pattern)}
    for path in glob.glob(str(journal.SIMULATORS / "*/device.plist")):          # and the ones the Mac's devices are on
        try:
            named = runtime_name(plistlib.loads(pathlib.Path(path).read_bytes()).get("runtime"))
        except (OSError, ValueError):
            continue
        if named:
            runtimes.add(named)
    runtimes = sorted(runtimes)
    try:
        memory = round(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 2 ** 30)
    except (OSError, ValueError):
        memory = None
    return dict(attrapp=dict(commit=git("rev-parse", "--short", "HEAD") or None, date=git("log", "-1", "--format=%cs") or None,
                             changed=bool(git("status", "--porcelain", "--untracked-files=no"))),
                mac=dict(macOS=platform.mac_ver()[0] or None, model=model(), memoryGB=memory, cores=os.cpu_count(), xcode=xcode, runtimes=runtimes))


def stand_in(directory=None):
    """Whether the stand-in is where PATH finds xcrun, and since when; with what `attrapp simctl status` says."""
    import simctl
    status = simctl.manage("status", directory)
    since = simctl.on_path_since(directory)
    ours, found = status.get("standIn"), status.get("xcrunOnPath")
    first = bool(ours and found and pathlib.Path(found).resolve() == pathlib.Path(ours).resolve())
    try:
        # The stand-in names the attrapp it runs. One that was written by another copy, or by this one before it was
        # moved, runs that one or, where it is gone, the real xcrun.
        here = bool(ours) and f"attrapp={shlex.quote(str(settings.ROOT / 'bin/attrapp'))}\n" in pathlib.Path(ours).read_text(errors="replace")
    except OSError:
        here = False
    return dict(installed=bool(ours), firstOnPath=first, thisCopy=here, journal=bool(status.get("journal", {}).get("on")),
                days=round((time.time() - since) / 86400, 1) if since else None, since=since, status=status)


def booted():
    """Every Simulator device that runs now, weighed as `attrapp monitor` weighs it."""
    try:
        import monitor
        import shared_device
        devices, _ = monitor.weigh(shared_device.lab())   # and the Mac's helpers that are no running device's
        return devices
    except Exception:                                 # a process that left while it was looked at, or a Mac without the lab's tools
        return []


def installation(make=True):
    """A random number for this installation, kept beside the journal: so that two reports from one Mac can be told
    to be from one Mac, and nothing else about it. None where it cannot be kept."""
    path = journal.PLACES[0] / "installation"
    try:
        text = path.read_text().strip()
        if re.fullmatch(r"[0-9a-f]{16}", text):
            return text
    except OSError:
        pass
    if not make:
        return None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(8) + "\n")
        return path.read_text().strip()
    except OSError:
        return None


def gathered(hours, directory=None):
    """Everything both the findings and the report are made of."""
    import simctl
    found = journal.calls(hours)
    standing = stand_in(directory)
    return dict(hours=hours, calls=found, standIn=standing, around=journal.around(hours, standing["since"]),
                choices=journal.choices(found, served=list(simctl.shared_device.HOSTS)), machine=machine(), xcode=xcode_state(), booted=booted(),
                recorded=recorded(hours), **kept(hours))


def recorded_lines(hours):
    try:
        import recorder
        return recorder.records(hours)
    except Exception:
        return []


def recorded(hours):
    """What the recorder says of the hours (recorder.summary), or None where it cannot be read."""
    try:
        import recorder
        return recorder.summary(hours)
    except Exception:                                 # a look that went wrong says nothing; health itself must not fail on it
        return None


def kept(hours):
    """How new this copy is and whether it is kept so, whether reports go, and how often attrapp's own commands ran: from
    the files beside the journal, and from the repository at most once a day (update.quick). Nothing of it can fail."""
    import daily
    import stats
    import update
    found = dict(update=None, updates=[], commands={}, daily={}, stats={}, switches=dict(auto=False, send=False), olderHome=[])
    for name, read in (("update", update.quick), ("updates", lambda: update.remembered().get("updates") or []), ("commands", lambda: stats.commands(hours)),
                       ("daily", daily.status), ("stats", stats.remembered), ("olderHome", older_home),
                       ("switches", lambda: dict(auto=settings.value("update.auto") is True, send=settings.value("stats.send") is True))):
        try:
            found[name] = read()
        except Exception:                             # a look that went wrong says nothing; health itself must not fail on it
            pass
    return found


def older_home():
    """The empty devices whose job names another home-screen process than the one the last update gave the others: booted
    while it ran, or not made light again then (light_device.renew). [] where no update has given one."""
    import light_device
    import shared_device
    home = update.remembered().get("home")
    if not home:
        return []
    tool = shared_device.lab()
    return [dict(udid=udid, name=name) for udid, name, record in light_device.listed()
            if record.get("level") == "empty" and light_device.made_with(udid, tool) != home]


def devices(found):
    """Each device the calls were for: which way it went and why, and what it was made, from what the stand-in noted."""
    seen = {}
    for call in found:
        if not call.get("device"):
            continue
        entry = seen.setdefault(call["device"], dict(way=None, why=None, level=None))
        if call.get("chose"):
            entry.update(way=call["chose"], why=call.get("why"))
        elif not entry["way"] and call.get("route"):
            entry["way"] = call["route"]
        if call.get("light"):
            entry["level"] = call["light"]
    for entry in seen.values():
        entry["way"] = entry["way"] or ("light" if entry["level"] in ("empty", "slim") else "unknown")
    return list(seen.values())


def numbers(found):
    """The counts of the calls: what both the findings and the report say of them."""
    handed = sorted(call["seconds"] for call in found if call.get("answer") in ("simulator", "promoted", "tool") and isinstance(call.get("seconds"), (int, float)))
    commands = {}
    for call in found:
        commands.setdefault(word(journal.command(call), COMMANDS), []).append(call)
    return dict(
        total=len(found), answers=tally(word(call.get("answer", "no answer"), ANSWERS) for call in found),
        commands={name: dict(calls=len(group), answers=tally(word(call.get("answer", "no answer"), ANSWERS) for call in group),
                             ownFaults=sum(map(own_fault, group)), refusedBySimctl=sum(map(refused, group)))
                  for name, group in sorted(commands.items(), key=lambda item: (-len(item[1]), item[0]))},
        ownFaults=tally(word(call.get("answer", "no answer"), ANSWERS) for call in found if own_fault(call)),
        crashes=tally(error(call.get("said")) for call in found if call.get("answer") == "crashed"),
        failed=tally(failure(call) for call in found if call.get("answer") == "failed"),
        failedErrors=tally(error(call.get("said")) for call in found if call.get("answer") == "failed" and failure(call) == "error"),
        # What a served device was asked for that it cannot do, by command, and for spawn by the tool.
        unsupported=tally(word(journal.command(call), COMMANDS) for call in found if call.get("answer") == "unsupported"),
        unsupportedSpawn=tally(spawned(call) for call in found if call.get("answer") == "unsupported" and journal.command(call) == "spawn"),
        refusedBySimctl=sum(map(refused, found)),
        # What the stand-in takes before it hands a call on: what it adds to a call it does nothing else with.
        handedOnSeconds=dict(typical=round(statistics.median(handed), 3), slowestTenth=round(handed[int(len(handed) * 0.9)], 3)) if handed else None,
        madeLight=tally(word(str(call["light"]), LEVELS) for call in found if call.get("light")),
        lightErrors=sum(1 for call in found if call.get("lightError")))


def report(hours=168.0, directory=None, data=None):
    """What may leave the Mac. See the top of the file for what that is, and `fit` for how it is held to it."""
    data = data or gathered(hours, directory)
    found, around, choices = data["calls"], data["around"], data["choices"]
    callers = {}
    for call in found:
        product, version = agent(call)
        entry = callers.setdefault(product, dict(calls=0, versions=set()))
        entry["calls"] += 1
        if version:
            entry["versions"].add(version)
    promoted = [each.get("by") for device in choices["devices"] for each in device["promoted"]]
    each_device = devices(found)
    switches = {}
    try:
        for name, value in settings.value("simctl").items():
            if name in FIELDS:                       # a setting this file does not know yet is left out, not guessed at
                switches[name] = value if isinstance(value, (bool, int)) or value is None else word(value, SETTINGS)
    except ValueError:
        switches = None                              # settings that cannot be read
    machine_now = data["machine"]
    made = dict(
        report=FORMAT, installation=installation(), hours=hours,
        attrapp=machine_now["attrapp"], mac=machine_now["mac"],
        standIn=dict(installed=data["standIn"]["installed"], firstOnPath=data["standIn"]["firstOnPath"], thisCopy=data["standIn"]["thisCopy"],
                     journalOn=data["standIn"]["journal"], days=data["standIn"]["days"]),
        settings=switches, calls=numbers(found),
        callers={product: dict(calls=entry["calls"], versions=sorted(entry["versions"])) for product, entry in sorted(callers.items())},
        devices=dict(seen=len(each_device), ways=tally(word(device["way"], WAYS) for device in each_device),
                     whys=tally(word(device["why"], WHYS) for device in each_device if device["why"]),
                     madeTheSimulatorsOwnBy=tally(word(command, COMMANDS) for command in promoted),
                     sharedDeviceCameUp=sum(len(device["sharedUpSeconds"]) for device in choices["devices"])),
        coreSimulator=around and dict(simctlConnected=around["simctl"]["connected"], throughTheStandIn=around["simctl"]["throughTheStandIn"],
                                      around=around["simctl"]["around"], programs=by_program(around["programs"]),
                                      boots=by_program(around["boots"]), shutdowns=by_program(around["shutdowns"])),
        runningNow=[dict(level=word(str(device.get("level")), LEVELS), megabytes=round(device.get("megabytes") or 0), processes=device.get("processes"),
                         model=device.get("model"), runtime=device.get("runtime")) for device in data["booted"]],
        update=dict(auto=switches_of(data)["auto"], behind=(data.get("update") or {}).get("behind"),
                    updated=sum(1 for each in data.get("updates") or () if time.time() - each.get("at", 0) < hours * 3600)),
        stats=dict(send=switches_of(data)["send"]),
        attrappCommands=by_word(data.get("commands") or {}, ATTRAPP))
    return fit(made)


def switches_of(data):
    """update.auto and stats.send as gathered, both off where they were not."""
    return {**dict(auto=False, send=False), **(data.get("switches") or {})}


def by_word(counts, allowed):
    """Counts by a name, the ones that are not on the list added up as "other"."""
    found = {}
    for name, count in counts.items():
        found[word(name, allowed)] = found.get(word(name, allowed), 0) + count
    return dict(sorted(found.items(), key=lambda item: (-item[1], item[0])))


def by_program(counts):
    """Counts by the program CoreSimulator's log names, the ones that are not on the list added up as "other"."""
    found = {}
    for name, count in counts.items():
        found[word(name, PROGRAMS)] = found.get(word(name, PROGRAMS), 0) + count
    return dict(sorted(found.items(), key=lambda item: (-item[1], item[0])))


def fit(made):
    """The report as it is, once every text in it is one of the lists' words or of one of their shapes. A key is held
    to the same, apart from the report's own field names; a text that is neither becomes "other" where it is a value
    and is an error where it is a key, since a key that is not a word was taken from the Mac."""
    def known(text):
        return text in WORDS or any(re.fullmatch(shape, text) for shape in SHAPES)

    def held(value, path):
        if isinstance(value, dict):
            for key in value:
                if key not in FIELDS and not known(key):
                    raise ValueError(f"a report may not hold the key {key!r} at {path}")
            return {key: held(inner, f"{path}.{key}") for key, inner in value.items()}
        if isinstance(value, list):
            return [held(inner, path) for inner in value]
        if isinstance(value, str):
            return value if known(value) else OTHER
        return value

    return held(made, "report")


# The names of a report's own fields, which are this file's and nobody's data.
FIELDS = {"report", "installation", "hours", "attrapp", "commit", "date", "changed", "mac", "macOS", "model", "memoryGB", "cores", "xcode", "runtimes", "standIn",
          "installed", "firstOnPath", "thisCopy", "journalOn", "days", "settings", "calls", "total", "answers", "commands", "ownFaults", "refusedBySimctl", "crashes",
          "handedOnSeconds", "typical", "slowestTenth", "madeLight", "lightErrors", "failed", "failedErrors", "unsupported", "unsupportedSpawn", "callers", "versions", "devices", "seen", "ways", "whys",
          "madeTheSimulatorsOwnBy", "sharedDeviceCameUp", "coreSimulator", "simctlConnected", "throughTheStandIn", "around", "programs", "boots",
          "shutdowns", "runningNow", "level", "megabytes", "processes", "runtime",
          # how new this copy is and whether it is kept so, whether reports go, and attrapp's own commands
          "update", "auto", "behind", "updated", "stats", "send", "attrappCommands",
          # the settings under "simctl", whose names are settings.json's
          "override", "seconds", "journal", "recorder", "route", "sharedStatusBar", "sharedLog", "sharedHeavy", "light", "lightAround", "lightNote", "sharedNote", "lightKeyboard",
          "lightNotifications", "lightNotificationAnswer", "lightLazy", "lightIdleExit", "lightWatch", "lightPermissionAnswer"}


def vocabulary():
    """What a report may hold, so that the project's collector holds each report to the same lists."""
    return dict(format=FORMAT, fields=sorted(FIELDS), words=sorted(WORDS), shapes=list(SHAPES))


def words_module():
    """collector/words.js, which is made from this file and from nothing else; test_stats.py sees that it is."""
    return ("// What an attrapp report may hold: the field names, the words and the shapes of scripts/health.py, from which this file is\n"
            "// made (collector/README.md). Do not change it here.\n"
            f"export default {json.dumps(vocabulary(), indent=1)};\n")


def findings(hours=168.0, directory=None, data=None):
    """What whoever set attrapp up should know, most pressing first: each with what was seen, what it means and what
    to do about it. `verdict` is "broken" when Apple's tools cannot run or no call reaches attrapp, "look" when something
    needs a look, else "well"."""
    data = data or gathered(hours, directory)
    found, around, standing, counted = data["calls"], data["around"], data["standIn"], numbers(data["calls"])
    seen, pressing = [], set()

    def say(weight, what, means, do, **more):
        pressing.add(weight)
        seen.append(dict(weight=weight, seen=what, means=means, do=do, **more))

    xcode = data.get("xcode") or {}
    if xcode and not xcode.get("simctl"):
        say("broken", f"{xcode['chosenBy']} has Apple's tools run from {xcode['developer']}, where there is no simctl"
            + (": the Command Line Tools' folder, not an Xcode's." if "CommandLineTools" in xcode["developer"] else "."),
            "Every `xcrun simctl` fails, through attrapp or not (\"unable to find utility\"): no device can be made or booted.",
            ("The Mac's owner chooses the Xcode that has the iOS Simulator runtime, as an administrator: `sudo xcode-select --switch "
             "/Applications/Xcode.app`, with that Xcode's name. DEVELOPER_DIR=/Applications/Xcode.app chooses it for one shell."
             if xcode["chosenBy"] == "xcode-select" else "Unset DEVELOPER_DIR, or set it to the Xcode that has the iOS Simulator runtime."))
    elif xcode.get("licenseAgreed") is False:
        say("broken", f"The license of the Xcode at {xcode['app']} has not been agreed to on this Mac.",
            "Every `xcrun simctl` and `xcodebuild` fails until it is, through attrapp or not: Apple's tools say \"You have not agreed to the "
            "Xcode license agreements\".",
            "The Mac's owner reads it and agrees, as an administrator: `sudo xcodebuild -license` in Terminal, or by opening that Xcode once. "
            "A license is theirs to agree to, not an agent's.")
    status = standing["status"]
    if not standing["installed"]:
        say("broken", "There is no stand-in for xcrun on PATH.", "No simctl call reaches attrapp: every device is a whole Simulator.",
            "`attrapp simctl install`, and see that its folder comes before /usr/bin on PATH.")
    elif not standing["firstOnPath"]:
        line = f'export PATH="{shown(pathlib.Path(status.get("standIn")).parent)}:$PATH"'
        # A login shell, as Terminal's are, runs macOS's path_helper (/etc/zprofile, /etc/profile), which puts the
        # system's folders back in front of what ~/.zshenv set. ~/.zprofile and ~/.bash_profile are read after it.
        where = ("~/.bash_profile" if pathlib.Path(os.environ.get("SHELL", "")).name == "bash" else
                 "~/.zshenv, for the shells agents start, and of ~/.zprofile, for Terminal's, where macOS's path_helper puts /usr/bin back in "
                 "front of what ~/.zshenv set")
        say("broken", f"The stand-in is at {status.get('standIn')}, but PATH finds {status.get('xcrunOnPath')} first.",
            "A shell like this one runs the real xcrun: no call from it reaches attrapp.",
            f"Add `{line}` as the last line of {where}. Then open a new Terminal window and start the app your agents run in again; "
            "`attrapp simctl status` says how it stands.")
    if standing["installed"] and not standing["thisCopy"]:
        say("broken", f"The stand-in at {status.get('standIn')} runs another copy of attrapp than this one, or this one before it was moved.",
            "Calls go to that copy and its journal, or to the real xcrun if it is gone; what is said here is of this copy's journal.",
            "`attrapp simctl uninstall`, then `attrapp simctl install` from the copy that is to be used.")
    if standing["installed"] and not standing["journal"]:
        say("look", "The journal is off (simctl.journal).", "Calls are served as before, and nothing is written down: there is nothing here to go by.",
            "`attrapp settings simctl.journal true`, unless the Mac's owner turned it off.")
    # Light devices and the shared device have run on one runtime only, and the stand-in leaves a device on any other
    # as Apple makes it. Where no runtime could be found at all, nothing is said.
    import light_device
    mac, wanted = (data.get("machine") or {}).get("mac") or {}, runtime_name(light_device.RUNTIME)
    if standing["installed"] and mac.get("runtimes") and wanted not in mac["runtimes"]:
        say("look", f"This Mac's Simulator runtimes are {', '.join(mac['runtimes'])}" + (f", with Xcode {mac['xcode']}" if mac.get("xcode") else "")
            + f"; none is {wanted}.",
            f"Light devices and the shared device have run on {wanted} only, so every new device here stays a whole Simulator and attrapp "
            "only writes the calls down.",
            f"Install Xcode with the {wanted} Simulator runtime and make the devices on it; until then attrapp saves no memory on this Mac.")
    if standing["installed"] and standing["journal"] and not found and around and around["simctl"]["connected"]:
        say("look", f"CoreSimulator saw {around['simctl']['connected']} simctl clients in these hours and the journal has no call.",
            "simctl is used on this Mac and none of it comes through the stand-in: the agents' shells have another PATH.",
            "Find how the agents' shells get their PATH (a login shell, a wrapper, a config of the agent's) and put the stand-in's folder first there.")
    crashed = [call for call in found if call.get("answer") == "crashed"]
    if crashed:
        say("look", f"The stand-in crashed on {len(crashed)} of {len(found)} calls: " + ", ".join(f"{name} ×{count}" for name, count in counted["crashes"].items()) + ".",
            "A fault of attrapp's own. The caller got a Python error where it expected simctl's answer.",
            "Read the lines below; if a call can be made again, try it with ATTRAPP_SIMCTL=0 to see it work without attrapp. This is what the project wants to hear of.",
            calls=[journal.line(call) for call in crashed[-5:]])
    failed = [call for call in found if call.get("answer") == "failed" and failure(call) not in EXPECTED]
    if failed:
        say("look", f"The stand-in failed {len(failed)} calls for reasons of its own: "
            + ", ".join(f"{name} ×{count}" for name, count in tally(failure(call) for call in failed).items()) + ".",
            "It could not do what was asked and said why to the caller: a shell that may not write where attrapp keeps its devices, a device it could not "
            "make, a file that was gone.", "Read the lines below. A sandbox is the caller's own; anything else is what the project wants to hear of.",
            calls=[journal.line(call) for call in failed[-5:]])
    expected = [call for call in found if call.get("answer") == "failed" and failure(call) in EXPECTED]
    if expected or counted["unsupported"]:
        say("note", f"{len(expected)} calls were refused as simctl refuses them or for want of something to do them with ("
            + (", ".join(f"{name} ×{count}" for name, count in tally(failure(call) for call in expected).items()) or "none")
            + "), and " + (", ".join(f"{name} ×{count}" for name, count in counted["unsupported"].items()) or "none")
            + " asked a device that is served for something only a Simulator of its own can do.",
            "An app that was not running, a URL nobody opens, a tool run inside the device. The caller was told so each time.",
            "Nothing, unless an agent is stuck on one of them: then say which command it was.")
    if counted["lightErrors"]:
        say("look", f"{counted['lightErrors']} new devices were to be light and are whole Simulators.", "Making them light failed, and the device was left as Apple "
            "makes it rather than half made. Each weighs 5 GB and more when booted.", "`attrapp simctl calls` has the reason in the call's line (lightError); "
            "the runtime may be one no light device has run on.")
    unanswered = [call for call in found if "answer" not in call and time.time() - call["at"] > 300]
    if unanswered:
        say("look", f"{len(unanswered)} calls have no answer in the journal.", "The stand-in was ended before it answered, or could not write its second line.",
            "If it goes on, look at the calls' lines for what they have in common.", calls=[journal.line(call) for call in unanswered[-5:]])
    if around and around["simctl"]["connected"]:
        past, connected = around["simctl"]["around"], around["simctl"]["connected"]
        # One that named no device asked for a list or the like; one that named a device did something to it. The lab's
        # own devices are named SIMULACRUM, and its journeys go around on purpose (recorder.py), which is nothing to look at.
        lab = sum(count for name, count in around["simctl"]["aroundFor"].items() if name.startswith("SIMULACRUM"))
        for_devices = sum(count for name, count in around["simctl"]["aroundFor"].items() if name != "no device") - lab
        went = f"{past} of {connected} simctl clients since {around['since']} went around the stand-in, " + (
            f"{lab} of them for the lab's own devices, whose journeys run /usr/bin/xcrun by its path on purpose, and {for_devices} for another device."
            if lab else f"{for_devices} of them for a device.")
        if for_devices * 2 > connected - lab and for_devices >= 5:
            say("look", went,
                "Most of what is done to devices on this Mac does not pass attrapp: a program that runs /usr/bin/xcrun by its path, or a shell whose "
                "PATH has /usr/bin first. Devices made that way are whole Simulators.",
                "The devices they were for are below. If they are your agents', put the stand-in first on their PATH.",
                aroundFor=around["simctl"]["aroundFor"])
        elif past:
            say("note", went,
                "Some program runs the real xcrun by its path. One that names no device asks for a list; Xcode and xcodebuild do their own work that way.",
                "Nothing, unless a device you expected to be light is not.", aroundFor=around["simctl"]["aroundFor"])
    for hint in data["choices"]["hints"]:
        say("note", hint["seen"], hint["means"], hint["do"])
    kept_by = data.get("recorded") or {}
    if kept_by.get("wanted") and not kept_by.get("running"):
        say("look", "simctl.recorder is on, and the recorder is not running.",
            "What goes around attrapp is not written down, and a device made around it stays whole.",
            "`attrapp settings simctl.recorder true` from Terminal puts its launch agent back; System Settings, General, Login Items may have turned "
            "it off. `attrapp recorder` says how it stands.")
    if kept_by.get("madeAround"):
        made, light, left = sum(kept_by["madeAround"].values()), kept_by.get("madeLight", 0), kept_by.get("leftWhole") or {}
        say("look" if kept_by.get("raced") else "note",
            f"{made} devices were made around the stand-in: " + ", ".join(f"{name} ×{count}" for name, count in kept_by["madeAround"].items())
            + f". {light} of them were made light as they were made"
            + (", and " + ", ".join(f"{count} left whole because {why}" for why, count in left.items()) if left else "") + "."
            + (f" A boot began while {kept_by['raced']} of them were being made light." if kept_by.get("raced") else ""),
            "The recorder wrote down who made each and why it went around attrapp: an app that runs /usr/bin/xcrun by its path, xcodebuild, a PATH "
            "without the stand-in first.",
            "`attrapp recorder` lists them with the processes and the folder each came from. A device left whole that should not be is made light, "
            "while it is shut down, with `attrapp light DEVICE empty`.")
    if kept_by.get("wholeBootsAround"):
        say("note", "Whole devices were booted around attrapp: " + ", ".join(f"{name} ×{count}" for name, count in kept_by["wholeBootsAround"].items()) + ".",
            "Each weighs 5 GB and more while it runs.", "`attrapp recorder` says who booted each, from where.")
    older = data.get("olderHome") or []
    if older:
        say("look", f"{len(older)} light devices run an older home-screen process than this copy's: " + ", ".join(device["name"] for device in older) + ".",
            "Each was booted, or could not be made light again, when attrapp was last updated: what was fixed in the home screen since does not "
            "reach it, at any boot.",
            "Once the device is shut down, `attrapp light DEVICE empty` gives it this copy's.", devices=older)
    heavy = [device for device in data["booted"] if device.get("level") == "whole" and (device.get("megabytes") or 0) > 2000]
    if heavy:
        say("note", "Whole Simulators are running: " + ", ".join(f"{device['name']} {round(device['megabytes'] / 1000, 1)} GB" for device in heavy) + ".",
            "A device made before attrapp was set up, made by a program that went around it, or made whole on purpose.",
            "A shut-down device is made light with `attrapp light DEVICE empty`; `attrapp monitor` shows what each one weighs.")
    if counted["handedOnSeconds"] and counted["handedOnSeconds"]["typical"] > 0.5:
        say("note", f"A call that attrapp only hands on waits {counted['handedOnSeconds']['typical']} s for it, typically.",
            "On a Mac that is busy the stand-in's Python takes that long to start.", "Nothing; it is here so that a slow simctl is not a mystery.")
    switches, job, looked, sent = switches_of(data), data.get("daily") or {}, data.get("update") or {}, data.get("stats") or {}
    tried = (job.get("did") or {}).get("update") or {}
    if looked.get("newer") and not looked.get("ahead"):
        newer = (f"A newer attrapp is out: {update.commits(looked['behind'])} since this copy's" if looked.get("behind") else "A newer attrapp is out than this copy") \
            + f" (looked {time.strftime('%Y-%m-%d', time.localtime(looked.get('at') or time.time()))})."
        if not switches["auto"]:
            say("note", newer, "This copy has none of what was fixed or added since.",
                "`attrapp update` takes it once its unit tests pass on this Mac; `attrapp settings update.auto true` has that done once a day.")
        elif tried.get("done") == "refused":
            say("look", newer + f" The daily job did not take it: {tried.get('why')}", "This copy stays where it is until that changes.",
                "`attrapp update --check` says what stands in the way. Unit tests that fail here are what the project wants to hear of.")
    if switches["auto"] or switches["send"]:
        ran = job.get("ran")
        if job and not job.get("plist"):
            say("look", "update.auto or stats.send is on, and the daily job is not in place.", "Nothing is updated or sent by itself.",
                "Set the same setting again from Terminal, `attrapp settings update.auto true` or `stats.send true`: it puts the job in place, "
                "which a sandboxed shell may not.")
        elif job.get("plist") and time.time() - (ran or job.get("plistSince") or time.time()) > 2 * 86400:
            say("look", (f"The daily job has not run since {time.strftime('%Y-%m-%d', time.localtime(ran))}." if ran else "The daily job has never run."),
                "macOS may have turned it off: System Settings, General, Login Items. Nothing is updated or sent by itself until it runs.",
                "Turn it on there. To take it away, turn update.auto and stats.send off.")
    if switches["send"] and sent.get("error"):
        say("note", f"The last report did not go: {sent['error']}", "The daily job tries again at its next start.",
            "`attrapp stats --send` tries now and says what went wrong.")
    order = {"broken": 0, "look": 1, "note": 2}
    seen.sort(key=lambda each: order[each["weight"]])
    machine_now = data.get("machine") or {}
    return dict(verdict="broken" if "broken" in pressing else "look" if "look" in pressing else "well", hours=hours,
                attrapp=machine_now.get("attrapp"), mac=machine_now.get("mac"),
                standIn=dict(installed=standing["installed"], firstOnPath=standing["firstOnPath"], thisCopy=standing["thisCopy"], days=standing["days"],
                             override=status.get("override"),
                             route=status.get("route"), light=status.get("light")),
                calls=dict(total=counted["total"], answers=counted["answers"], ownFaults=counted["ownFaults"], refusedBySimctl=counted["refusedBySimctl"],
                           handedOnSeconds=counted["handedOnSeconds"], madeLight=counted["madeLight"]),
                runningNow=[dict(name=device["name"], level=device.get("level"), megabytes=device.get("megabytes"), processes=device.get("processes"))
                            for device in data["booted"]],
                update=dict(auto=switches["auto"], newer=looked.get("newer"), behind=looked.get("behind"),
                            last=tried.get("done") and dict(done=tried.get("done"), why=tried.get("why"), commit=tried.get("commit"))),
                stats=dict(send=switches["send"], lastSent=sent.get("sent") and time.strftime("%Y-%m-%d %H:%M", time.localtime(sent["sent"]))),
                findings=seen,
                next="`attrapp health --report` prints what may be put to the project, and what `attrapp settings stats.send true` sends once a week: "
                     "show it to the Mac's owner first, and send it only on a yes. `attrapp health --bundle` puts everything behind these findings into "
                     "one file, for a person the owner hands it to.")


# A bundle's files, in the order its summary lists them.
FILES = (("summary.txt", "this"),
         ("findings.json", "`attrapp health`: every finding, with the calls behind it"),
         ("report.json", "`attrapp health --report`: what `attrapp stats --send` sends to the project"),
         ("attrapp.json", "this copy of attrapp, its settings and where its stand-in is"),
         ("calls.jsonl", "every call the stand-in got in these hours, one a line"),
         ("recorded.jsonl", "every device made, booted, shut down or deleted in these hours, whoever asked, from the recorder"),
         ("coresimulator.log", "CoreSimulator's own log of these hours"),
         ("devices.json", "the Mac's Simulator devices, and what attrapp made of each"),
         ("running.json", "what runs now, process by process"),
         ("monitor.html", "the same as `attrapp monitor` shows it, where a device runs"))


def version():
    """This copy of attrapp as somebody who follows the project wants it: the commit and its subject, where it was
    cloned from, when it was brought up to date, and the files changed since. A report has the commit, its date and
    whether anything was changed, and no more."""
    return dict(commit=git("rev-parse", "--short", "HEAD") or None, date=git("log", "-1", "--format=%cs") or None,
                subject=git("log", "-1", "--format=%s") or None,
                origin=re.sub(r"//[^/@]+@", "//", git("remote", "get-url", "origin")) or None,      # a token in the address stays out
                updated=git("reflog", "-10", "--date=iso", "--format=%gd %gs").splitlines(),
                changed=git("status", "--porcelain", "--untracked-files=no").splitlines())


def simulators():
    """Every Simulator device on the Mac as CoreSimulator keeps it, with what attrapp wrote when it made one light."""
    import light_device
    found = []
    for path in sorted(journal.SIMULATORS.glob("*/device.plist")):
        try:
            device = plistlib.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        found.append(dict(udid=path.parent.name, name=device.get("name"), model=str(device.get("deviceType", "")).rsplit(".", 1)[-1],
                          runtime=runtime_name(device.get("runtime")) or device.get("runtime"),
                          state={1: "shut down", 3: "booted"}.get(device.get("state"), device.get("state")), attrapp=light_device.state(path.parent.name)))
    return found


def simulator_log(began, most=32 * 2 ** 20):
    """CoreSimulator's own log from `began` on, its latest `most` characters where there are more; "" where it
    cannot be read or has nothing of those hours."""
    try:
        text = journal.CORE_SIMULATOR.read_text(errors="replace")
    except OSError:
        return ""
    year, moments = time.localtime().tm_year, {}
    for line in re.finditer(r"^(\w{3} [ \d]\d \d\d:\d\d:\d\d) ", text, re.M):
        stamp = line.group(1)
        if stamp not in moments:
            try:
                # The log has no year; a line of late December may be read in January.
                moment = time.mktime(time.strptime(f"{year} {stamp}", "%Y %b %d %H:%M:%S"))
                moments[stamp] = moment if moment < time.time() + 86400 else time.mktime(time.strptime(f"{year - 1} {stamp}", "%Y %b %d %H:%M:%S"))
            except (ValueError, OverflowError):
                moments[stamp] = None
        if moments[stamp] is not None and moments[stamp] >= began:
            return text[line.start():][-most:]
    return ""


def monitor_page():
    """`attrapp monitor`'s page of what runs now, as a file of its own; None where it cannot be made."""
    try:
        import monitor
        return monitor.page(monitor.Monitor().take())
    except Exception:                                 # a process that left while it was looked at, or a Mac without the lab's tools
        return None


def summary(found, made, data, now):
    """A bundle's first file, in words: the verdict, this copy of attrapp, the Mac, and each finding with what to do."""
    mac, standing, counted = (data.get("machine") or {}).get("mac") or {}, found["standIn"], found["calls"]
    if not standing["installed"]:
        stand_in = "not installed"
    elif not standing["firstOnPath"]:
        stand_in = "installed, but PATH finds another xcrun first"
    else:
        stand_in = f"first on PATH for {standing['days']} days" + ("" if standing["thisCopy"] else ", and it runs another copy of attrapp")
    lines = [
        f"attrapp health, {time.strftime('%Y-%m-%d %H:%M')}, of the last {found['hours']:g} hours: {found['verdict']}", "",
        "attrapp       " + ", ".join(part for part in ((now["commit"] or "not a clone") + (f" of {now['date']}" if now["date"] else ""),
                                                       now["changed"] and f"{len(now['changed'])} files changed since",
                                                       now["origin"] and f"from {now['origin']}") if part),
        "Mac           " + " · ".join(str(part) for part in (mac.get("model"), mac.get("memoryGB") and f"{mac['memoryGB']} GB",
                                                            mac.get("macOS") and f"macOS {mac['macOS']}", mac.get("xcode") and f"Xcode {mac['xcode']}",
                                                            ", ".join(mac.get("runtimes") or ())) if part),
        f"Stand-in      {stand_in} · light {standing['light']} · route {standing['route']}" + (" · override on" if standing["override"] else ""),
        "Kept up       " + " · ".join(part for part in (
            "updates by itself" if found["update"]["auto"] else "updated by hand",
            found["update"]["newer"] and (f"{update.commits(found['update']['behind'])} behind" if found["update"]["behind"] else "a newer one is out"),
            "reports weekly" + (f", the last {found['stats']['lastSent']}" if found["stats"]["lastSent"] else "") if found["stats"]["send"] else "no reports")
            if part),
        f"Calls         {counted['total']}" + (": " + ", ".join(f"{name} {count}" for name, count in counted["answers"].items()) if counted["total"] else "")
        + ("; its own faults: " + ", ".join(f"{name} {count}" for name, count in counted["ownFaults"].items()) if counted["ownFaults"] else ""),
        "Running       " + ("; ".join(f"{device['name']}, {device['level']}, {round(device['megabytes'] or 0)} MB, {device['processes']} processes"
                                      for device in found["runningNow"]) or "no device"),
        f"Installation  {made.get('installation')}, as its reports have it", "",
        "Findings" if found["findings"] else "No findings."]
    for each in found["findings"]:
        lines += [f"{each['weight']:<6}{each['seen']}", f"      {each['do']}"]
    lines += ["", "In this file"] + [f"{name:<19}{what}" for name, what in FILES]
    return "\n".join(lines) + "\n"


def bundle(hours=168.0, directory=None, folder=None):
    """Everything behind the findings in one zip file, for a person the Mac's owner hands it to, such as the colleague
    who asked them to try attrapp. Unlike a report it holds what the journal and the Mac say in their own words, the
    calls' command lines, folders and the names of devices and apps among them, so it is no issue's. It goes into
    `folder`, else onto the Desktop, else into the folder this runs in."""
    data = gathered(hours, directory)
    found, made, now = findings(hours, directory, data), report(hours, directory, data), version()
    try:
        switches = settings.value("simctl")          # attrapp's own settings, and of them only these
    except ValueError:
        switches = None
    files = {"summary.txt": summary(found, made, data, now), "findings.json": dumped(found), "report.json": dumped(made),
             "attrapp.json": dumped(dict(version=now, settings=switches, standIn=data["standIn"]["status"],
                                         update=dict(looked=data.get("update"), updates=data.get("updates")), dailyJob=data.get("daily"),
                                         stats=data.get("stats"))),
             "calls.jsonl": "".join(json.dumps(call, ensure_ascii=False, default=str) + "\n" for call in data["calls"]),
             "recorded.jsonl": "".join(json.dumps(record, ensure_ascii=False, default=str) + "\n" for record in recorded_lines(hours)),
             "coresimulator.log": simulator_log(time.time() - hours * 3600), "devices.json": dumped(simulators()), "running.json": dumped(data["booted"])}
    page = monitor_page() if data["booted"] else None
    if page:
        files["monitor.html"] = page
    name = "attrapp-health-" + time.strftime("%Y-%m-%d-%H%M")
    places = [pathlib.Path(folder).expanduser()] if folder else [pathlib.Path.home() / "Desktop", pathlib.Path.cwd()]
    for place in places:
        try:
            path, number = place / f"{name}.zip", 1
            while path.exists():
                number += 1
                path = place / f"{name}-{number}.zip"
            with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as archive:
                for member, text in files.items():
                    archive.writestr(f"{path.stem}/{member}", text)
            break
        except OSError:
            if place == places[-1]:
                raise                                # a Desktop the shell may not write goes on to the next place
    return dict(file=str(path), megabytes=round(path.stat().st_size / 2 ** 20, 1), verdict=found["verdict"],
                attrapp=dict(commit=now["commit"], date=now["date"], changed=bool(now["changed"])),
                findings=[f"{each['weight']}: {each['seen']}" for each in found["findings"]],
                next="Send the file to whoever asked for it, in a chat or a mail. It holds the calls' command lines, folders and the names of "
                     "devices and apps, so it goes to that person only, never into a GitHub issue.")


def dumped(value):
    return json.dumps(value, indent=2, ensure_ascii=False, default=str) + "\n"
