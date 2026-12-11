#!/usr/bin/env python3
"""Installations of one app that find each other (TODO T53): which of the ways phones find each other nearby work
between two of the lab's almost-empty devices booted at once, and between an app in one and a tool on the Mac.

    peers_device.py build LABEL             the Mac-side peer (experiments/peers/mac with the app's Peers.swift), built
                                            for macOS into build/peers-LABEL/nearby-mac. Boots nothing
    peers_device.py run LABEL FIXTURE [JOB …] [--app=bare] [--limit=SECONDS] [--alerts=observe|allow|deny|none]
                                            boot "SIMULACRUM PEERS A" and "SIMULACRUM PEERS B" almost empty, install
                                            FIXTURE's app (a build of experiments/peers/app by `xctest_device.py build`)
                                            in both, open it as A in one and B in the other, and wait (up to SECONDS,
                                            150 unless said) for every way to find the other, connect and pass a line
                                            each way; then hand each the other's Nearby Interaction discovery token
                                            and wait up to 45 s for a distance. What each app wrote, pictures, what the
                                            Mac's own Bonjour saw, the
                                            launchd and home-screen lines and the devices' weights go to evidence/LABEL;
                                            both devices are shut down again
    peers_device.py mac LABEL FIXTURE TOOL [JOB …] [--app=bare] [--limit=SECONDS] [--alerts=…]
                                            the same with one device, A, and build/peers-TOOL/nearby-mac on the Mac as
                                            the peer "Mac"
    peers_device.py tests LABEL FIXTURE     the fixture's UI test (one installation over a socket to itself) through
                                            `xcodebuild test-without-building` in "SIMULACRUM PEERS A", booted almost
                                            empty, into evidence/LABEL; the device is shut down again
    peers_device.py shared LABEL FIXTURE [--app=bare] [--limit=SECONDS]
                                            three installations of the app in one device: the simctl stand-in's shared
                                            device, which serves "SIMULACRUM PEERS ONE", "TWO" and "THREE" as `xcrun
                                            simctl` names them (TODO T32, T34), through a stand-in of the journey's own
                                            on PATH with ATTRAPP_ROUTE=shared, so that simctl.route is not changed. Each
                                            is installed and opened as A, B or C, and every way is waited for between
                                            every two of them, as `run` waits, but the Bonjour type Nearby's list
                                            leaves out, which is to be refused with NoAuth as on a phone; the three
                                            devices stay shut down in CoreSimulator, and the shared device goes down at
                                            the end

A JOB named is left on in the devices beside the 25 that an install and a launch need (xctest_device.TEST_JOBS).
--app=bare opens NearbyBare, the same code without NSBonjourServices and NSLocalNetworkUsageDescription. --alerts is
what the home-screen process does with the system's questions (xctest_device.boot_empty): `observe` shows them and
answers none, so a local-network question would wait and be written down; `none` leaves SpringBoard's alert service
unserved, as the lab's devices were before TODO T38.

The ways (experiments/peers/app/App/Peers.swift): bonjour (NWListener, NWBrowser, NWConnection over TCP), bonjour-p2p
(the same with includePeerToPeer), bonjour-unlisted (a type the Info.plist does not list), netservice (NetService and
NetServiceBrowser), multipeer (MultipeerConnectivity), socket (BSD sockets on 127.0.0.1 at the ports in PORTS).
"""
import itertools
import json
import os
import pathlib
import plistlib
import re
import shutil
import signal
import socket
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
# Two lab devices of this task's own, made like xctest_device's almost-empty one when they are missing.
DEVICES = {"A": "SIMULACRUM PEERS A", "B": "SIMULACRUM PEERS B"}
MAC = "Mac"
PORTS = {"A": 5871, "B": 5872, "C": 5873, MAC: 5879}
WAYS = ("bonjour", "bonjour-p2p", "bonjour-unlisted", "netservice", "multipeer", "socket")
# The Bonjour types the ways advertise, as the Mac's own dns-sd browses them; MultipeerConnectivity's is its service
# type under an underscore.
TYPES = {"bonjour": "_nearbylab._tcp", "bonjour-p2p": "_nearbyp2p._tcp", "bonjour-unlisted": "_nearbyhidden._tcp",
         "netservice": "_nearbyns._tcp", "multipeer": "_nearby-lab._tcp"}
APPS = {"plain": "Nearby.app", "bare": "NearbyBare.app"}
ALERTS = ("observe", "allow", "deny", "none")
NETWORK_RULES = pathlib.Path("/Library/Preferences/com.apple.networkextension.plist")
TOOL = "nearby-mac"


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def until(test, limit, step=1.0):
    """Waits for a condition with a limit: this Mac is busy, and a launch can take half a minute."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


# What the apps wrote, read as a verdict. Pure functions, for scripts/test_peers.py.

def arguments(name, peers):
    """The launch arguments for one installation: its name, the port it listens on and the ports of the others."""
    return ["-name", name, "-listen", str(PORTS[name]), "-connect", ",".join(str(PORTS[other]) for other in peers if other != name)]


def pair(states, way, one, other):
    """What `one` saw of `other` in a way: found it, connected to it, got its hello, got its answer to one's own hello."""
    record = (((states.get(one) or {}).get("mechanisms") or {}).get(way)) or {}
    marks = lambda field: record.get(field) or {}
    # Sockets find nothing and connect to a port, so their connection is under the other's port.
    connected = f"127.0.0.1:{PORTS.get(other)}" in marks("connected") if way == "socket" else other in marks("connected")
    times = [marks(field)[other].get("t") for field in ("received", "replies") if other in marks(field)]
    return dict(found=None if way == "socket" else other in marks("found"), connected=connected, received=other in marks("received"),
                answered=other in marks("replies"), seconds=max(times) if times else None,
                interfaces=(marks("found").get(other) or {}).get("interfaces"))


def verdicts(states, names, ways=WAYS):
    """For each way: whether a line went each way between every two of `names`, whether each hello was answered, and
    the last things each app said of it."""
    table = {}
    for way in ways:
        pairs = {f"{one} of {other}": pair(states, way, one, other) for one, other in itertools.permutations(names, 2)}
        asked = all(way in ((states.get(name) or {}).get("asked") or ()) for name in names)
        events = {name: [event.get("what") for event in ((((states.get(name) or {}).get("mechanisms") or {}).get(way) or {}).get("events") or [])][-4:]
                  for name in names}
        table[way] = dict(asked=asked, lineEachWay=asked and all(each["received"] for each in pairs.values()),
                          answered=asked and all(each["answered"] for each in pairs.values()), pairs=pairs, lastSaid=events)
    return table


def through(states, names, ways=WAYS):
    """True once every way that all of them were asked to try has passed a line each way and had each hello answered."""
    table = verdicts(states, names, ways)
    return all(entry["lineEachWay"] and entry["answered"] for entry in table.values() if entry["asked"]) and any(e["asked"] for e in table.values())


def expected_ways(which):
    """The ways that are to pass a line each way: every one in NearbyBare, which has no NSBonjourServices for the Mac's
    mDNSResponder to check (peers-4); in Nearby all but the type its list leaves out, which is refused with NoAuth, as
    on a phone (peers-1)."""
    return WAYS if which == "bare" else tuple(way for way in WAYS if way != "bonjour-unlisted")


def refused(states, names, way="bonjour-unlisted"):
    """Whether each of `names` was refused the way with NoAuth (-65555), as a phone refuses a type the app does not list."""
    said = lambda name: ((((states.get(name) or {}).get("mechanisms") or {}).get(way) or {}).get("events")) or []
    return all(any("NoAuth" in (event.get("what") or "") for event in said(name)) for name in names)


def failed_lookups(text):
    """The Mach services each process asked the device's launchd for in vain: {requestor: {service: times}}."""
    counts = {}
    for found in re.finditer(r"failed lookup: name = ([^,\s]+), requestor = ([^\[\s]+)\[", text):
        mine = counts.setdefault(found.group(2), {})
        mine[found.group(1)] = mine.get(found.group(1), 0) + 1
    return counts


def spawned(text):
    """What the device's launchd started and why, once each: ["NAME because REASON"]."""
    return list(dict.fromkeys(f"{name} because {reason}" for name, reason in re.findall(r"Successfully spawned ([^\[\s]+)\[\d+\] because (.+)", text)))


def browsed(text, names=None):
    """What `dns-sd -B` printed: [{instance, interface}] for each instance added."""
    names = names or {}
    seen = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 7 and parts[1] == "Add" and parts[3].isdigit():
            entry = dict(instance=" ".join(parts[6:]), interface=names.get(int(parts[3]), parts[3]))
            if entry not in seen:
                seen.append(entry)
    return seen


def rules(plist_bytes, prefix):
    """The Mac's local-network decisions (NetworkExtension's path rules) for signing identifiers that start with
    prefix: [{identifier, asked, denied}]. `asked` is MulticastPreferenceSet, `denied` DenyMulticast."""
    try:
        archive = plistlib.loads(plist_bytes)
    except Exception:
        return None
    objects = archive.get("$objects") or []
    value = lambda v: objects[v.data] if isinstance(v, plistlib.UID) and v.data < len(objects) else v
    found = []
    for item in objects:
        if isinstance(item, dict) and "MulticastPreferenceSet" in item:
            identifier = value(item.get("SigningIdentifier"))
            if isinstance(identifier, str) and identifier.startswith(prefix):
                found.append(dict(identifier=identifier, asked=bool(item.get("MulticastPreferenceSet")), denied=bool(item.get("DenyMulticast"))))
    return found


# The Mac's side.

def build(label):
    folder = ROOT / "build" / f"peers-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(["/usr/bin/xcrun", "swiftc", "-O", "-target", "arm64-apple-macos15.0", str(HERE / "peers/app/App/Peers.swift"),
                           str(HERE / "peers/mac/main.swift"), "-o", str(folder / TOOL), "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT",
                           "-Xlinker", "__info_plist", "-Xlinker", str(HERE / "peers/mac/Info.plist")],
                          capture_output=True, text=True, timeout=900)
    (folder / "build.txt").write_text(made.stdout + made.stderr)
    say(f"swiftc exited {made.returncode}; build/peers-{label}")
    return made.returncode


def mac_rules():
    """What the Mac has decided about local-network access for anything of Nearby's; read only."""
    try:
        return rules(NETWORK_RULES.read_bytes(), "dev.scratch.simulacrum.nearby")
    except OSError as error:
        return f"not read: {error}"


def mac_browse(out, expected, limit=12):
    """What the Mac's own mDNSResponder lists of each way's type, asked with dns-sd: it browses until it is stopped, so
    it is stopped once every name expected is listed for every type, or after `limit` seconds."""
    names = {index: name for index, name in socket.if_nameindex()}
    paths = {way: out / f"mac-dns-sd-{way}.txt" for way in TYPES}
    running = {way: subprocess.Popen(["/usr/bin/dns-sd", "-B", kind, "local."], stdout=open(paths[way], "w"), stderr=subprocess.STDOUT)
               for way, kind in TYPES.items()}
    listed = lambda: {way: browsed(path.read_text(errors="replace"), names) for way, path in paths.items()}
    until(lambda: all(set(expected) <= {entry["instance"] for entry in seen} for seen in listed().values()), limit, 0.5)
    for process in running.values():
        process.send_signal(signal.SIGINT)
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
    return listed()


def mac_log(seconds, out):
    """The Mac's mDNSResponder's lines of these minutes that name Nearby: which processes registered and browsed."""
    said = subprocess.run(["/usr/bin/log", "show", "--last", f"{int(seconds)}s", "--style", "compact", "--predicate",
                           'process == "mDNSResponder" AND eventMessage CONTAINS[c] "nearby"'], capture_output=True, text=True, timeout=600)
    (out / "mac-mdnsresponder.txt").write_text(said.stdout[-5_000_000:] + said.stderr[-2000:])
    clients = sorted(set(re.findall(r"PID\[(\d+)\]\(([^)]+)\)", said.stdout)))
    return dict(lines=len(said.stdout.splitlines()), clients=[f"{name}[{pid}]" for pid, name in clients])


# The devices' side.

def fixture_app(fixture, which):
    app = ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator" / APPS[which]
    assert app.exists(), f"build/{fixture} has no {APPS[which]}; run `xctest_device.py build {fixture} experiments/peers/app` first"
    return app


def container(udid, bundle):
    found = xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()
    if not found:
        raise RuntimeError(f"the device has no container for {bundle}")
    return pathlib.Path(found)


def read(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def lsof(pid, out, name):
    """The app's sockets as the Mac sees them: an app in a Simulator is a process of the Mac."""
    listed = subprocess.run(["/usr/sbin/lsof", "-nP", "-p", str(pid)], capture_output=True, text=True, timeout=120)
    lines = [line for line in listed.stdout.splitlines()[1:] if re.search(r" (unix|TCP|UDP|IPv4|IPv6) ", line)]
    (out / f"{name}-lsof.txt").write_text("\n".join(lines) + "\n" + listed.stderr)
    return dict(unix=sum(" unix " in line for line in lines), tcp=[line.split()[-2] + " " + line.split()[-1] for line in lines if " TCP " in line][:20],
                udp=[line.split()[-1] for line in lines if " UDP " in line][:20])


def nearby_interaction(files, names, limit=45):
    """A quick try of Nearby Interaction between two installations: each is handed the other's discovery token, which an
    app would send over a connection of its own, and NI is left to report a distance or to give up, within `limit`."""
    tokens = {name: ((((read(files[name]) or {}).get("extras") or {}).get("nearbyInteraction")) or {}).get("token") for name in names}
    if not all(tokens.values()):
        return dict(handed=False, why=f"no discovery token from {[name for name, token in tokens.items() if not token]}")
    for one, other in itertools.permutations(names, 2):
        (files[one].parent / "ni-peer-token.txt").write_text(tokens[other])
    handed = time.time()
    sessions = lambda: {name: ((read(files[name]) or {}).get("mechanisms") or {}).get("nearby-interaction") or {} for name in names}
    ended = lambda record: record.get("updates") or any("invalidated" in (event.get("what") or "") for event in record.get("events") or [])
    reported = until(lambda: all(ended(record) for record in sessions().values()), limit)
    return dict(handed=True, reportedOrGaveUp=reported, seconds=round(time.time() - handed, 1), sessions=sessions())


def journey(label, fixture, names, tool=None, jobs=(), which="plain", limit=150, alerts="observe"):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture, which)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    everyone = [*names, *([MAC] if tool else [])]
    devices = {}
    for name in names:
        udid, state = xctest.device(DEVICES[name])
        assert state == "Shutdown", f"{DEVICES[name]} is {state}; shut it down first"
        devices[name] = udid
    result = dict(label=label, fixture=fixture, app=bundle, which=which, infoPlist={key: info.get(key) for key in ("NSBonjourServices", "NSLocalNetworkUsageDescription")},
                  devices={name: dict(name=DEVICES[name], udid=udid) for name, udid in devices.items()}, peers=everyone, jobsNamed=list(jobs),
                  alerts=alerts, limit=limit, weights={}, macRulesBefore=mac_rules())
    before, began, booted, mac_process = set(xctest.tool.processes()), time.time(), [], None
    files = {}
    try:
        for name, udid in devices.items():
            (out / name).mkdir()
            booted.append(udid)
            xctest.boot_empty(udid, [*xctest.TEST_JOBS, *jobs], out / name, alerts=None if alerts == "none" else alerts)
            say(f"{DEVICES[name]} is up, {time.time() - began:.0f} s after the first boot was asked for")
        result["secondsToBoot"] = round(time.time() - began, 1)
        for name, udid in devices.items():
            result["weights"][f"{name} after boot"] = xctest.weight(udid, before)
            installed = xctest.simctl("install", udid, str(app), limit=300)
            assert installed.returncode == 0, f"install in {name} exited {installed.returncode}: {installed.stderr.strip()[:300]}"
            files[name] = container(udid, bundle) / "Documents/nearby.json"
            files[name].unlink(missing_ok=True)
        if tool:
            files[MAC] = out / f"{MAC}.json"
            program = ROOT / "build" / f"peers-{tool}" / TOOL
            assert program.exists(), f"build/peers-{tool} has no {TOOL}; run `build` first"
            mac_process = subprocess.Popen([str(program), "-name", MAC, "-out", str(files[MAC]), "-seconds", str(limit + 120),
                                            *arguments(MAC, everyone)[2:]], stdout=open(out / "mac-stdout.txt", "w"), stderr=subprocess.STDOUT)
            result["macPid"] = mac_process.pid
        opened, pids = time.time(), {}
        for name, udid in devices.items():
            launched = xctest.simctl("launch", udid, bundle, *arguments(name, everyone), limit=120)
            assert launched.returncode == 0, f"launch in {name} exited {launched.returncode}: {launched.stderr.strip()[:300]}"
            pids[name] = launched.stdout.strip().rsplit(" ", 1)[-1]
        result["pids"] = pids
        states = lambda: {name: read(path) for name, path in files.items()}
        assert until(lambda: all(states().values()), 90), f"not every app wrote its file: {[name for name, state in states().items() if not state]}"
        result["allThrough"] = until(lambda: through(states(), everyone), limit)
        result["secondsAfterOpening"] = round(time.time() - opened, 1)
        # GameKit and Nearby Interaction answer on their own time; a missing answer is an answer too.
        until(lambda: all({"gameKit", "nearbyInteraction"} <= set((state or {}).get("extras") or {}) for name, state in states().items() if name != MAC), 20)
        if len(devices) == 2:
            result["nearbyInteraction"] = nearby_interaction(files, list(devices))
            say("Nearby Interaction:", json.dumps(result["nearbyInteraction"])[:600])
        final = states()
        for name, state in final.items():
            (out / f"{name}.json").write_text(json.dumps(state, indent=1) + "\n")
        result["verdicts"] = verdicts(final, everyone)
        result["extras"] = {name: (state or {}).get("extras") for name, state in final.items() if name != MAC}
        for way, entry in result["verdicts"].items():
            say(f"{way}: {'a line each way' if entry['lineEachWay'] else 'NOT through'}{', answered' if entry['answered'] else ''}; "
                + "; ".join(f"{who}: {saw}" for who, saw in entry["lastSaid"].items() if not entry["lineEachWay"])[:600])
        result["macSees"] = mac_browse(out, everyone)
        say("the Mac's own dns-sd lists:", {way: [entry["instance"] for entry in seen] for way, seen in result["macSees"].items()})
        result["sockets"] = {name: lsof(pid, out, name) for name, pid in pids.items() if pid.isdigit()}
        if mac_process:
            result["sockets"][MAC] = lsof(mac_process.pid, out, MAC)
        for name, udid in devices.items():
            xctest.simctl("io", udid, "screenshot", str(out / f"{name}.png"), limit=60)
            result["weights"][f"{name} with the app"] = xctest.weight(udid, before)
            said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - opened) / 60) + 2}m", "--style", "compact", "--info",
                                 "--predicate", f'process == "{executable}"', limit=600)
            (out / name / "app-log.txt").write_text(said.stdout[-20_000_000:])
            result.setdefault("homeScreenAlerts", {})[name] = [line for line in (out / name / "home.ndjson").read_text(errors="replace").splitlines()
                                                              if '"alert' in line][:20]
        result["appWeights"] = {name: [row for row in result["weights"][f"{name} with the app"]["inTheDevice"] if row.startswith(executable + " ")]
                                for name in devices}
        result["macMDNSResponder"] = mac_log(time.time() - began + 60, out)
        result["passed"] = bool(result["allThrough"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if mac_process:
            mac_process.terminate()
            try:
                mac_process.wait(20)
            except subprocess.TimeoutExpired:
                mac_process.kill()
        for name, udid in devices.items():
            if udid in booted:
                try:
                    xctest.simctl("shutdown", udid, limit=300)
                except subprocess.TimeoutExpired:
                    result.setdefault("shutdown", {})[name] = "timed out"
                xctest.leave_empty(udid)
                launchd = xctest.BOOTED / f"com.apple.CoreSimulator.SimDevice.{udid}" / "launchd.log"
                if launchd.exists():
                    shutil.copyfile(launchd, out / name / "launchd.log")
                    text = launchd.read_text(errors="replace")
                    lookups = failed_lookups(text)
                    result.setdefault("failedLookups", {})[name] = dict(app=lookups.get(executable, {}), others={who: sorted(services) for who, services in lookups.items()
                                                                                                                   if who != executable})
                    result.setdefault("spawned", {})[name] = spawned(text)
            result.setdefault("stateAtTheEnd", {})[name] = xctest.device(DEVICES[name])[1]
        result["macRulesAfter"] = mac_rules()
        result["secondsUp"] = round(time.time() - began, 1)
        result.setdefault("passed", False)
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{', '.join(f'{DEVICES[name]} {state}' for name, state in result['stateAtTheEnd'].items())} after {result['secondsUp']} s; "
            f"{'every way through' if result['passed'] else 'not every way through'}; evidence/{label}/result.json")
    return result


# The devices an agent would name, which the stand-in's shared route serves from its one booted device: shut down in
# CoreSimulator all along, made with the real simctl when they are missing.
SHARED_DEVICES = {"A": "SIMULACRUM PEERS ONE", "B": "SIMULACRUM PEERS TWO", "C": "SIMULACRUM PEERS THREE"}


def shared_journey(label, fixture, which="plain", limit=150):
    sys.path.insert(0, str(ROOT / "scripts"))
    import shared_device
    import simctl
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture, which)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    names = list(SHARED_DEVICES)
    assert not shared_device.standing(), "the shared device is up already: somebody is using it, and this journey shuts it down at its end"
    devices = {}
    for name, device in SHARED_DEVICES.items():
        udid, state = xctest.device(device)
        assert state == "Shutdown", f"{device} is {state}; shut it down first"
        devices[name] = udid
    environment = dict(os.environ, PATH=f"{out / 'bin'}:{os.environ['PATH']}", ATTRAPP_SIMCTL="1", ATTRAPP_ROUTE="shared")
    result = dict(label=label, fixture=fixture, app=bundle, which=which, route="shared", devices={name: dict(name=SHARED_DEVICES[name], udid=udid)
                  for name, udid in devices.items()}, peers=names, limit=limit, steps=[], weights={}, macRulesBefore=mac_rules())

    def served(*words, limit=300):
        """`xcrun simctl WORDS …` through the journey's stand-in, as an agent writes it."""
        started = time.time()
        done = subprocess.run(["xcrun", "simctl", *words], capture_output=True, text=True, env=environment, timeout=limit)
        result["steps"].append(dict(command=" ".join(words)[:200], exit=done.returncode, seconds=round(time.time() - started, 1)))
        assert done.returncode == 0, f"simctl {words[0]} exited {done.returncode}: {(done.stderr or done.stdout).strip()[-300:]}"
        return done
    before, began, files = set(xctest.tool.processes()), time.time(), {}
    try:
        result["standIn"] = simctl.manage("install", out / "bin")["standIn"]
        for udid in devices.values():
            served("boot", udid, limit=900)
        for name, udid in devices.items():
            served("install", udid, str(app))
            files[name] = pathlib.Path(served("get_app_container", udid, bundle, "data").stdout.strip()) / "Documents/nearby.json"
            files[name].unlink(missing_ok=True)
        opened, pids = time.time(), {}
        for name, udid in devices.items():           # the first launch brings the shared device up
            pids[name] = served("launch", udid, bundle, *arguments(name, names), limit=900).stdout.strip().rsplit(" ", 1)[-1]
        result["pids"] = pids
        host = shared_device.standing()
        assert host, "the shared device is not up after the launches"
        result["sharedDevice"] = host["udid"]
        say(f"the shared device {host['udid']} runs the app for {', '.join(SHARED_DEVICES.values())}, {time.time() - began:.0f} s after the first boot")
        states = lambda: {name: read(path) for name, path in files.items()}
        assert until(lambda: all(states().values()), 90), f"not every app wrote its file: {[name for name, state in states().items() if not state]}"
        ways = result["ways"] = expected_ways(which)
        result["allThrough"] = until(lambda: through(states(), names, ways), limit)
        result["secondsAfterOpening"] = round(time.time() - opened, 1)
        until(lambda: all({"gameKit", "nearbyInteraction"} <= set((state or {}).get("extras") or {}) for state in states().values()), 20)
        final = states()
        result["unlistedRefused"] = refused(final, names)
        for name, state in final.items():
            (out / f"{name}.json").write_text(json.dumps(state, indent=1) + "\n")
        result["verdicts"] = verdicts(final, names)
        result["extras"] = {name: (state or {}).get("extras") for name, state in final.items()}
        for way, entry in result["verdicts"].items():
            say(f"{way}: {'a line each way' if entry['lineEachWay'] else 'NOT through'}{', answered' if entry['answered'] else ''}; "
                + "; ".join(f"{who}: {saw}" for who, saw in entry["lastSaid"].items() if not entry["lineEachWay"])[:600])
        result["macSees"] = mac_browse(out, names)
        say("the Mac's own dns-sd lists:", {way: [entry["instance"] for entry in seen] for way, seen in result["macSees"].items()})
        result["sockets"] = {name: lsof(pid, out, name) for name, pid in pids.items() if pid.isdigit()}
        for name, udid in devices.items():
            served("io", udid, "screenshot", str(out / f"{name}.png"), limit=120)
        result["weights"]["the shared device with the three running"] = weighed = xctest.weight(host["udid"], before)
        result["appWeights"] = [row for row in weighed["inTheDevice"] if row.startswith(executable + " ")]
        # Each device an agent named is still shut down in CoreSimulator: the shared device ran them all.
        result["devicesShutDown"] = {name: (simctl.simulator(udid) or {}).get("state") == 1 for name, udid in devices.items()}
        result["macMDNSResponder"] = mac_log(time.time() - began + 60, out)
        result["passed"] = bool(result["allThrough"]) and (which == "bare" or result["unlistedRefused"]) and all(result["devicesShutDown"].values())
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for udid in devices.values():
            subprocess.run(["xcrun", "simctl", "shutdown", udid], capture_output=True, env=environment, timeout=300)
        with shared_device.locked():
            if shared_device.standing():
                shared_device.down()
        simctl.manage("uninstall", out / "bin")
        result["macRulesAfter"] = mac_rules()
        result["sharedDeviceUpAtTheEnd"] = bool(shared_device.standing())
        result["secondsUp"] = round(time.time() - began, 1)
        result.setdefault("passed", False)
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"after {result['secondsUp']} s, the shared device {'still up' if result['sharedDeviceUpAtTheEnd'] else 'down'}; "
            f"{'every way through' if result['passed'] else 'not every way through'}; evidence/{label}/result.json")
    return result


def tests(label, fixture):
    """The fixture's UI test through `xcodebuild test-without-building` in "SIMULACRUM PEERS A", booted almost empty."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing"
    udid, state = xctest.device(DEVICES["A"])
    assert state == "Shutdown", f"{DEVICES['A']} is {state}; shut it down first"
    result = dict(label=label, fixture=fixture, device=dict(name=DEVICES["A"], udid=udid), tests=[], weights={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watch.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watch)
        watch.stop()
        outcome["heaviestDuring"] = watch.heaviest and watch.heaviest["megabytesInTheDevice"]
        result["tests"].append(outcome)
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
            f"heaviest {outcome['heaviestDuring']} MB")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["stateAtTheEnd"] = xctest.device(DEVICES["A"])[1]
        result["passed"] = bool(result["tests"]) and all(outcome["verdict"] == "succeeded" for outcome in result["tests"])
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICES['A']} is {result['stateAtTheEnd']}; {'passed' if result['passed'] else 'not passed'}; evidence/{label}/result.json")
    return result


def main():
    arguments_ = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    which, limit, alerts = options.get("app", "plain"), int(options.get("limit", 150)), options.get("alerts", "observe")
    assert which in APPS and alerts in ALERTS, __doc__
    if arguments_[:1] == ["build"] and len(arguments_) == 2:
        raise SystemExit(build(arguments_[1]))
    if arguments_[:1] == ["run"] and len(arguments_) >= 3:
        result = journey(arguments_[1], arguments_[2], ["A", "B"], None, arguments_[3:], which, limit, alerts)
        raise SystemExit(1 if "stopped" in result else 0)
    if arguments_[:1] == ["mac"] and len(arguments_) >= 4:
        result = journey(arguments_[1], arguments_[2], ["A"], arguments_[3], arguments_[4:], which, limit, alerts)
        raise SystemExit(1 if "stopped" in result else 0)
    if arguments_[:1] == ["tests"] and len(arguments_) == 3:
        raise SystemExit(0 if tests(arguments_[1], arguments_[2])["passed"] else 1)
    if arguments_[:1] == ["shared"] and len(arguments_) == 3:
        raise SystemExit(0 if shared_journey(arguments_[1], arguments_[2], which, limit)["passed"] else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
