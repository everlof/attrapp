#!/usr/bin/env python3
"""The network's kind for an app in a Simulator: what it was found and measured with (TODO T47, T48). The kind
itself is set with `attrapp network DEVICE kind …` (network_device.py), and its library is part of attrapp's network
library; here the same source is built alone, with a tool that says what every API tells it.

    paths_device.py build N                 the kind's part of the library alone (experiments/network/attrapp-path.m)
                                            and the tool pathsay (network/paths/pathsay.swift), built for the iOS
                                            Simulator, into build/paths-N. Boots nothing
    paths_device.py bare LABEL N [--remote=URL]
                                            pathsay against the runtime, as a plain process with nothing booted: as it
                                            is, and with the library for each kind in turn, each started with its kind
                                            in ATTRAPP_NETWORK_KIND. What it said goes to evidence/LABEL. Boots nothing
    paths_device.py set DEVICE KIND… [--app=BUNDLE]
                                            the kind of a booted device, or of one app in it: any of wifi, cellular,
                                            wired, expensive, constrained, offline, loopback (offline for 127.0.0.1
                                            too); `mac` for the Mac's own network, said outright; `none` to take the
                                            value away. Boots nothing
    paths_device.py device LABEL N [FIXTURE] [--remote=URL]
                                            boot the lab's almost-empty device "SIMULACRUM PATHS", run pathsay in it
                                            as it is and with the library, and change the kind a step at a time while
                                            it runs. With FIXTURE, a build of experiments/network/app by
                                            `xctest_device.py build`, that app is opened with the library too, offline
                                            and then not. What was said after each step and the device's weight go to
                                            evidence/LABEL; the device is shut down again

The kind is a notify state in the device, dev.scratch.attrapp.network.kind, or that name with ".BUNDLE" after it for
one app; attrapp-path.m says how its bits are read. After setting it the device's notify name
com.apple.system.SystemConfiguration.nwi is posted, on which Network.framework in every process of the device asks
again what the network is. A notify state is forgotten when no process in the device is registered for its name
(measured, paths-4 and paths-5), so a kind set before the app is opened would be gone: `set` and `device` leave a
`notifyutil -w NAME` running in the device for each name they set, which ends with the device. --remote is a URL on a server that is not this Mac, http://example.com/ unless given: a
request to 127.0.0.1 leaves by the loopback, which is never cellular, expensive or constrained.

One thing is not as on a phone, and is counted apart ("notStopped"): Network.framework in the Simulator never stops a
connection that forbids expensive networks, whatever makes the network expensive (attrapp-path.m has why).
"""
import http.server
import json
import os
import pathlib
import plistlib
import re
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "audit")]
import ask_uikit                                   # the environment of a process run against the runtime
import network_device                              # the kind's words and bits, as `attrapp network DEVICE kind` takes them
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
DEVICE = "SIMULACRUM PATHS"
LIBRARY, TOOL, BUNDLE = "attrapp-path.dylib", "pathsay", "dev.scratch.attrapp.pathsay"
KEY, CHANGED = "dev.scratch.attrapp.network.kind", "com.apple.system.SystemConfiguration.nwi"
ASK = "dev.scratch.attrapp.pathsay."
SET, OFFLINE, EXPENSIVE, CONSTRAINED, LOOPBACK = 1, 2, 4, 8, 16
TYPES = dict(wifi=1, cellular=2, wired=3)
PORT = 5846
NOT_CONNECTED, TIMED_OUT = -1009, -1001
# The kinds that `bare` starts pathsay with, and that `device` changes to in turn.
KINDS = [["mac"], ["wifi"], ["cellular"], ["wifi", "expensive"], ["wifi", "constrained"], ["cellular", "constrained"], ["wired"],
         ["offline"], ["offline", "loopback"]]


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def until(test, limit, step=0.25):
    """Waits for a condition with a limit: this Mac is busy."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


value = network_device.kind_value                  # KIND… as the notify state's bits


def build(number):
    folder = ROOT / "build" / f"paths-{number}"
    folder.mkdir(parents=True)                       # a label is used once
    target = ["-target", "arm64-apple-ios17.0-simulator"]
    steps = [["clang", *target, "-dynamiclib", "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation",
              str(HERE / "network/attrapp-path.m"), "-o", str(folder / LIBRARY)],
             ["swiftc", *target, "-O", "-warnings-as-errors", str(HERE / "network/paths/pathsay.swift"), "-o", str(folder / TOOL),
              "-Xlinker", "-sectcreate", "-Xlinker", "__TEXT", "-Xlinker", "__info_plist", "-Xlinker", str(HERE / "network/paths/Info.plist")]]
    text, status = "", 0
    for step in steps:
        made = subprocess.run(["/usr/bin/xcrun", "--sdk", "iphonesimulator", *step], capture_output=True, text=True, timeout=900)
        text += " ".join(step) + "\n" + made.stdout + made.stderr
        status = status or made.returncode
    (folder / "build.txt").write_text(text)
    say(f"the compilers exited {status}; build/paths-{number}")
    return status


def built(number):
    folder = ROOT / "build" / f"paths-{number}"
    assert (folder / LIBRARY).exists() and (folder / TOOL).exists(), f"build/paths-{number} is not built; run `build {number}` first"
    return folder / LIBRARY, folder / TOOL


class Hello(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    asked = 0                                        # how many requests reached the server

    def do_GET(self):
        self.answer(dict(message="hello from the Mac"))

    def do_POST(self):
        try:
            count = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0))).get("count", 0)
        except ValueError:
            count = -1
        self.answer(dict(total=count))

    def answer(self, body):
        Hello.asked += 1
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *arguments):
        pass


def serve():
    """A server on the Mac's loopback, which a process in a Simulator reaches as its own."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Hello)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{PORT}/hello.json"


class Said:
    """pathsay running, and every line it has said so far."""

    def __init__(self, command, environment, out, name):
        self.lines, self.name = [], name
        self.errors = open(out / f"{name}-stderr.txt", "w")
        self.record = open(out / f"{name}.ndjson", "w")
        self.process = subprocess.Popen(command, env=environment, stdout=subprocess.PIPE, stderr=self.errors, text=True)
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.process.stdout:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            entry["seen"] = round(time.time(), 2)
            self.record.write(json.dumps(entry) + "\n")
            self.record.flush()
            self.lines.append(entry)

    def since(self, mark, **wanted):
        return [line for line in self.lines[mark:] if all(line.get(key) == value for key, value in wanted.items())]

    def last(self, api, mark=0):
        found = self.since(mark, api=api)
        return found[-1] if found else None

    def end(self, limit=20):
        try:
            self.process.wait(limit)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.errors.close()
        self.record.close()


def path(line):
    """What a monitor said, without what does not concern the kind."""
    return line and {key: line.get(key) for key in ("status", "uses", "expensive", "constrained", "interfaces") if key in line}


def expected_path(words, mac):
    """What a monitor is to say of a kind, given what it says of the Mac's own network."""
    if words is None or "offline" in words or "loopback" in words:
        return dict(mac) if words is None else dict(status="unsatisfied", uses=[], expensive=False, constrained=False)
    kind = next((word for word in words if word in TYPES), None)
    return dict(status=mac["status"], uses=[kind] if kind else mac["uses"],
                expensive="expensive" in words or kind == "cellular" or (not kind and mac["expensive"]),
                constrained="constrained" in words or (not kind and mac["constrained"]))


def outcome(line):
    return [line.get("http") or line.get("error"), line.get("unavailable"), line.get("waited", False)]


def expected_fetches(words, local):
    """What URLSession is to do on a phone with a network of that kind, for each wish. `local` is the server on the
    loopback, which only `loopback` cuts off."""
    words = words or []
    off = "loopback" in words if local else "offline" in words or "loopback" in words
    kind = next((word for word in words if word in TYPES), None)
    stopped = dict()
    if not local:
        if kind == "cellular":
            stopped["allowsCellularAccess false"] = "cellular"
        if kind == "cellular" or "expensive" in words:
            stopped["allowsExpensiveNetworkAccess false"] = "expensive"
        if "constrained" in words:
            stopped["allowsConstrainedNetworkAccess false"] = "constrained"
    ways = ["as it is", "allowsCellularAccess false", "allowsExpensiveNetworkAccess false", "allowsConstrainedNetworkAccess false"]
    wanted = {way: [NOT_CONNECTED, None, False] if off else [NOT_CONNECTED, stopped[way], False] if way in stopped else [200, None, False]
              for way in ways}
    wanted["waitsForConnectivity"] = [TIMED_OUT, None, True] if off else [200, None, False]
    return wanted


def compare(words, said, mark, mac, urls):
    """What pathsay said since `mark` beside what a phone would: the monitors, and each request."""
    told = dict(swift=path(said.last("swift", mark)), c=path(said.last("c", mark)))
    wanted = expected_path(words, mac)
    report = dict(kind=words, value=value(words) if words else None, wanted=wanted, told=told,
                  cellularOnly=path(said.last("swift-cellular-only", mark)), reachability=[line["flags"] for line in said.since(mark, api="reachability")],
                  telephony=[line.get("radio") for line in said.since(mark, api="telephony")], requests=[], wrong=[], notStopped=[])
    for api, got in told.items():
        if got is None or any(got.get(key) != wanted[key] for key in wanted):
            report["wrong"].append(f"{api} said {got}")
    for name, url in urls.items():
        for way, should in expected_fetches(words, name == "local").items():
            lines = [line for line in said.since(mark, api="urlsession", url=url, way=way) if "waiting" not in line]
            did = outcome(lines[-1]) if lines else None
            report["requests"].append(dict(to=name, way=way, did=did, phone=should, took=lines[-1].get("took") if lines else None))
            if did == [200, None, False] and should == [NOT_CONNECTED, "expensive", False]:
                report["notStopped"].append(f"{name}, {way}: did {did}, a phone {should}")
            elif did != should:
                report["wrong"].append(f"{name}, {way}: did {did}, a phone {should}")
    return report


# With nothing booted.

def bare(label, number, remote):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    library, tool = built(number)
    urls = dict(local=serve(), remote=remote)
    result = dict(label=label, build=f"paths-{number}", urls=urls, runs=[])
    mac, asked = None, Hello.asked
    for index, words in enumerate([None] + KINDS):
        environment = ask_uikit.environment(out)
        if words is not None:
            environment.update(DYLD_INSERT_LIBRARIES=str(library), ATTRAPP_NETWORK_KIND=str(value(words)))
        said = Said([str(tool), "--once", "--seconds=90", *(f"--fetch={url}" for url in urls.values())], environment, out, f"bare-{index}")
        said.end(120)
        mac = mac or path(said.last("swift"))
        assert mac, f"pathsay said nothing as it is; see evidence/{label}/bare-0-stderr.txt"
        report = compare(words, said, 0, mac, urls)
        report["library"] = words is not None
        report["requestsThatReachedTheLocalServer"], asked = Hello.asked - asked, Hello.asked
        result["runs"].append(report)
        say("as it is" if words is None else " ".join(words), "->", report["told"]["swift"], "| wrong:", report["wrong"] or "nothing",
            "| not stopped:", len(report["notStopped"]))
    result["passed"] = not any(report["wrong"] for report in result["runs"])
    result["notStopped"] = sum(len(report["notStopped"]) for report in result["runs"])
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    say(f"evidence/{label}/result.json; as on a phone but for expensive networks, which nothing stops: {result['passed']}")
    return result


# In a booted device.

def notify(udid, *arguments):
    done = xctest.simctl("spawn", udid, "notifyutil", *arguments, limit=60)
    if done.returncode:
        raise RuntimeError(f"notifyutil in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
    return done.stdout


def state(udid, name):
    """A notify state as the device holds it now."""
    answer = notify(udid, "-g", name).strip().rpartition(" ")[2]
    return int(answer) if answer.isdigit() else None


def hold(udid, name):
    """A process in the device that stays registered for a name, so that its state is kept: the device's own
    `notifyutil -w`, which waits for posts until the device shuts down. True when this call started it."""
    listening = f"spawn {udid} notifyutil -w {re.escape(name)}$"
    if subprocess.run(["/usr/bin/pgrep", "-f", listening], capture_output=True).returncode == 0:
        return False
    subprocess.Popen(xctest.SIMCTL + ["spawn", udid, "notifyutil", "-w", name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def let_go(udid):
    """End the holders of that device that are still running; the device's shutdown ends them too."""
    subprocess.run(["/usr/bin/pkill", "-f", f"spawn {udid} notifyutil -w {re.escape(KEY)}"], capture_output=True)


def change(udid, words, app=None):
    """The kind set in the device, for every app with the library or for one, and Network.framework told to ask again.
    Set again until the device holds it: a holder that has just started is not registered at once."""
    key, wanted = (f"{KEY}.{app}" if app else KEY), value(words)
    started = hold(udid, key)

    def kept():
        notify(udid, "-s", key, str(wanted), "-p", key, "-p", CHANGED)
        return state(udid, key) == wanted

    if not until(kept, 30, 0.1):
        raise RuntimeError(f"the device does not keep {key}: it holds {state(udid, key)}, not {wanted}")
    return dict(key=key, value=wanted, holderStarted=started)


def held(udid, app=None):
    return state(udid, f"{KEY}.{app}" if app else KEY)


def lifetime(udid):
    """How long the device keeps a notify state: a name of ours with nobody registered, with a holder and after the
    holder has ended, and two of Apple's that attrapp sets (experiments/state_device.py), each put back as it was."""
    name, report = "dev.scratch.attrapp.paths.probe", {}
    notify(udid, "-s", name, "7", "-p", name)
    report["withNobodyRegistered"] = state(udid, name)
    holder = subprocess.Popen(xctest.SIMCTL + ["spawn", udid, "notifyutil", "-w", name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL)

    def kept():
        notify(udid, "-s", name, "7", "-p", name)
        return state(udid, name) == 7

    report["withAHolder"] = 7 if until(kept, 30, 0.1) else state(udid, name)
    # Ending simctl does not end what it spawned in the device (paths-5), so the device's notifyutil is ended by name.
    subprocess.run(["/usr/bin/pkill", "-f", f"notifyutil -w {re.escape(name)}$"], capture_output=True)
    holder.wait(30)
    until(lambda: state(udid, name) == 0, 20)
    report["afterTheHolderEnded"] = state(udid, name)
    for label, apple, probe in (("lowPowerMode", "com.apple.system.lowpowermode", 1), ("battery", "com.apple.system.powersources.percent", 1 << 19 | 42)):
        before = state(udid, apple)
        notify(udid, "-s", apple, str(probe), "-p", apple)
        report[label] = dict(name=apple, before=before, set=probe, held=state(udid, apple))
        notify(udid, "-s", apple, str(before or 0), "-p", apple)
    return report


def booted(device):
    """The UDID of the booted Simulator device of that UDID or name."""
    listing = json.loads(subprocess.check_output(xctest.SIMCTL + ["list", "devices", "-j"], timeout=180))
    running = [each for group in listing["devices"].values() for each in group if device in (each["udid"], each["name"]) and each["state"] == "Booted"]
    if len(running) != 1:
        raise ValueError(f"{len(running)} booted devices are called {device}")
    return running[0]["udid"]


def spawn(udid, tool, library, urls, out, name):
    environment = dict(os.environ)
    if library:
        environment["SIMCTL_CHILD_DYLD_INSERT_LIBRARIES"] = str(library)
    command = xctest.SIMCTL + ["spawn", udid, str(tool), "--seconds=900", "--radio", *(f"--fetch={url}" for url in urls.values()), f"--wait={urls['remote']}"]
    said = Said(command, environment, out, name)
    assert until(lambda: said.last("swift") and said.last("c") and said.since(0, api="urlsession", done=True), 180), f"pathsay said too little; see {name}-stderr.txt"
    return said


def step(udid, said, words, mac, urls, app=None, told=None):
    """One change of the kind: how long until both monitors say it, then a round of requests, and all of it compared."""
    mark, began, asked = len(said.lines), time.time(), Hello.asked
    done = change(udid, words, app)
    wanted = expected_path(told if told is not None else (None if words == ["none"] else words), mac)
    first = lambda api: next((line["seen"] for line in said.since(mark, api=api) if all(path(line).get(key) == wanted[key] for key in wanted)), None)
    heard = until(lambda: first("swift") and first("c"), 30)
    seconds = round(max(first("swift"), first("c")) - began, 2) if heard else None
    fetched = len(said.lines)
    notify(udid, "-p", ASK + "say", "-p", ASK + "fetch")
    until(lambda: said.since(fetched, api="urlsession", done=True), 120)
    report = compare(told if told is not None else (None if words == ["none"] else words), said, mark, mac, urls)
    report.update(set=done, heardBothMonitors=heard, secondsUntilHeard=seconds, requestsThatReachedTheLocalServer=Hello.asked - asked)
    if not heard:
        report["wrong"].insert(0, "the monitors did not say the kind within 30 s")
    say(" ".join(words), f"({app})" if app else "", "->", report["told"]["swift"], f"after {seconds} s | wrong:", report["wrong"] or "nothing",
        "| not stopped:", len(report["notStopped"]))
    return report


def opened(udid, library, fixture):
    """An app as agents open one, `simctl launch` with the library in it: offline by its own name before it starts,
    then with the name taken away while it runs. What the app wrote of its requests after each."""
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/network/app` first"
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    installed = xctest.simctl("install", udid, str(app), limit=300)
    assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
    written = pathlib.Path(xctest.simctl("get_app_container", udid, bundle, "data", limit=60).stdout.strip()) / "Documents/fetch.json"
    written.unlink(missing_ok=True)

    def wrote(round):
        try:
            now = json.loads(written.read_text())
        except (OSError, ValueError):
            return None
        return now if now.get("round") == str(round) else None

    asked = Hello.asked
    report = dict(app=bundle, set=change(udid, ["loopback"], bundle))
    launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle, "-base", f"http://127.0.0.1:{PORT}",
                                               "-tls", f"https://127.0.0.1:{PORT + 1}"],
                              env=dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(library)), capture_output=True, text=True, timeout=120)
    assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
    until(lambda: wrote(1), 90)
    report["offline"] = wrote(1)
    report["requestsThatReachedTheServerOffline"] = Hello.asked - asked
    change(udid, ["none"], bundle)
    notify(udid, "-p", "dev.scratch.simulacrum.fetch.again")
    until(lambda: wrote(2), 90)
    report["afterwards"] = wrote(2)
    report["asExpected"] = bool(report["offline"] and report["afterwards"] and report["offline"]["plain"] == f"plain: failed {NOT_CONNECTED}"
                                and report["offline"]["post"] == f"post: failed {NOT_CONNECTED}"
                                and report["afterwards"]["plain"] == "plain: 200 hello from the Mac" and report["afterwards"]["post"] == "post: 200 total 3")
    xctest.simctl("terminate", udid, bundle, limit=60)
    say("an app opened offline, and afterwards:", report["offline"], report["afterwards"])
    return report


def device(label, number, remote, fixture=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    library, tool = built(number)
    urls = dict(local=serve(), remote=remote)
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    result = dict(label=label, build=f"paths-{number}", device=dict(name=DEVICE, udid=udid), urls=urls, weights={}, steps=[])
    before, began = set(xctest.tool.processes()), time.time()
    running = []
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        result["howLongAStateIsKept"] = lifetime(udid)
        say("a notify state, how long it is kept:", result["howLongAStateIsKept"])
        # As it is: the kind set in the device and the name posted change nothing for a process without the library.
        plain = spawn(udid, tool, None, urls, out, "plain")
        running.append(plain)
        mac = path(plain.last("swift"))
        result["asItIs"] = compare(None, plain, 0, mac, urls)
        mark = len(plain.lines)
        change(udid, ["cellular"])
        time.sleep(5)                                 # nothing is to come: there is no condition to wait for
        again = [line for line in plain.lines[mark:] if line.get("api") in ("swift", "c")]
        result["asItIsAfterCellularWasSet"] = dict(held=held(udid), toldAgain=len(again), saidSince=plain.lines[mark:],
                                                   stillTheMacs=bool(again) and all(path(line) == mac for line in again))
        change(udid, ["none"])
        notify(udid, "-p", ASK + "quit")
        plain.end()
        say("as it is:", mac, "| after cellular was set it was told again", len(again), "times, the Mac's network each time:",
            result["asItIsAfterCellularWasSet"]["stillTheMacs"])
        # With the library.
        said = spawn(udid, tool, library, urls, out, "library")
        running.append(said)
        result["withTheLibraryAtFirst"] = compare(None, said, 0, mac, urls)
        for words in KINDS[1:]:
            result["steps"].append(step(udid, said, words, mac, urls))
        # A request that waits for a network gets one: offline, then Wi-Fi while URLSession waits.
        result["steps"].append(step(udid, said, ["offline"], mac, urls))
        mark = len(said.lines)
        notify(udid, "-p", ASK + "wait")
        waiting = until(lambda: said.since(mark, api="urlsession", waiting=True), 60)
        online = time.time()
        change(udid, ["wifi"])
        until(lambda: [line for line in said.since(mark, api="urlsession", way="waitsForConnectivity for a minute") if "waiting" not in line], 90)
        ended = [line for line in said.since(mark, api="urlsession", way="waitsForConnectivity for a minute") if "waiting" not in line]
        result["waited"] = dict(urlSessionSaidItWaits=waiting, then=outcome(ended[-1]) if ended else None,
                                secondsAfterWiFi=round(ended[-1]["seen"] - online, 2) if ended else None)
        say("a request that waits, offline then Wi-Fi:", result["waited"])
        # One app's own kind wins over the device's, and falls back to it when taken away.
        result["steps"].append(step(udid, said, ["cellular"], mac, urls))
        result["steps"].append(step(udid, said, ["wifi", "constrained"], mac, urls, app=BUNDLE))
        result["steps"].append(step(udid, said, ["mac"], mac, urls, app=BUNDLE))
        result["steps"].append(step(udid, said, ["none"], mac, urls, app=BUNDLE, told=["cellular"]))
        result["steps"].append(step(udid, said, ["none"], mac, urls))
        result["weights"]["withTheTool"] = xctest.weight(udid, before)
        result["heldAtTheEnd"] = dict(device=held(udid), app=held(udid, BUNDLE))
        notify(udid, "-p", ASK + "quit")
        said.end()
        if fixture:
            result["anApp"] = opened(udid, library, fixture)
            result["weights"]["withTheApp"] = xctest.weight(udid, before)
        wrong = [f"{' '.join(report['kind'] or ['none'])}: {each}" for report in result["steps"] for each in report["wrong"]]
        result["wrong"] = wrong
        result["notStopped"] = sum(len(report["notStopped"]) for report in result["steps"])
        result["passed"] = (not wrong and result["asItIsAfterCellularWasSet"]["stillTheMacs"] and bool(waiting) and bool(ended)
                            and outcome(ended[-1])[0] == 200 and (not fixture or result["anApp"]["asExpected"]))
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for each in running:
            if each.process.poll() is None:
                each.process.kill()
        let_go(udid)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def main():
    arguments = [word for word in sys.argv[1:] if not word.startswith("--")]
    options = dict(word[2:].split("=", 1) for word in sys.argv[1:] if word.startswith("--") and "=" in word)
    remote = options.get("remote", "http://example.com/")
    if len(arguments) == 2 and arguments[0] == "build":
        raise SystemExit(build(arguments[1]))
    if len(arguments) == 3 and arguments[0] == "bare":
        raise SystemExit(0 if bare(arguments[1], arguments[2], remote)["passed"] else 1)
    if len(arguments) >= 3 and arguments[0] == "set":
        print(json.dumps(change(booted(arguments[1]), arguments[2:], options.get("app"))))
        return
    if len(arguments) in (3, 4) and arguments[0] == "device":
        raise SystemExit(0 if device(arguments[1], arguments[2], remote, *arguments[3:]).get("passed") else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
