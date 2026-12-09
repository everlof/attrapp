#!/usr/bin/env python3
"""An app's network in a Simulator: every http and https request kept as CFNetwork itself keeps it, and answered
by rule: an answer changed, a recording played back, a bad network (TODO T48).

    network_device.py build LABEL           attrapp's network library (experiments/network/attrapp-network.m and
                                            attrapp-answers.m) and the probe tool, built for the iOS Simulator, into
                                            build/network-LABEL. Boots nothing
    network_device.py probe LABEL LIBRARY [--port=5840]
                                            build LIBRARY's probe tool run against the Simulator runtime with the
                                            library in it, as an ordinary process with no device, while the lab's
                                            servers answer: a round of requests with no rules and one for each kind
                                            of rule, checked, into evidence/LABEL. Boots nothing
    network_device.py serve FOLDER [--port=5830]
                                            the lab's test servers on the Mac until stopped: JSON over http on PORT and
                                            over https on PORT+1, with a certificate made for them in FOLDER. Boots
                                            nothing
    network_device.py record DEVICE on|off [--minutes=60]
                                            turns CFNetwork's own HAR recording on or off in a booted device. An app is
                                            recorded only with the library in it. Boots nothing
    network_device.py har DEVICE [--last=10m] [--app=BUNDLE]
                                            what CFNetwork recorded in the device and what the library answered, as an
                                            HTTP archive (HAR 1.2) on stdout. Boots nothing
    network_device.py run LABEL LIBRARY FIXTURE [--port=5830]
                                            boot the lab's almost-empty device "SIMULACRUM NETWORK", install FIXTURE's
                                            app (a build of experiments/network/app by `xctest_device.py build`) and open
                                            it while the servers answer and the device's recording is on: as built, and
                                            with build LIBRARY's library in it. The archive of each, what the app said, a
                                            picture and the device's weight go to evidence/LABEL; the device is shut down
                                            again
    network_device.py answers LABEL LIBRARY FIXTURE [--port=5830]
                                            boot the same device and open FIXTURE's app with the library in it, then
                                            change its network a step at a time while it runs: an answer changed, no
                                            connection, a timeout, a slow network, and what was recorded played back
                                            with the servers gone. What the app said after each step, a picture and the
                                            archive go to evidence/LABEL; the device is shut down again

    network_device.py tests LABEL FIXTURE [--port=5830]
                                            boot the same device, record Fetch's requests once, end the servers, play
                                            the recording back and let `xcodebuild` run the UI test that expects the
                                            recorded answers. The library is in the app only because the device's
                                            home-screen process puts it there; into evidence/LABEL, the device shut down
                                            again

    network_device.py agent LABEL FIXTURE [--port=5830]
                                            the way an agent meets it: a new device made with `xcrun simctl create`
                                            through a temporary stand-in and booted with `simctl boot`, FIXTURE's app
                                            opened with a plain `simctl launch`, and `attrapp network` asked on its
                                            command line to record, change an answer, slow a request, print the
                                            archive and play it back; into evidence/LABEL, the device shut down again
    network_device.py bodies LABEL LIBRARY [--port=5830] [--megabytes=1]
                                            boot the same device and run the probe tool in it with the library, against
                                            the servers and then against its own recording played back: what CFNetwork's
                                            archive holds of a picture, a compressed body, a large body, an upload and a
                                            redirection, and whether each comes back the same; into evidence/LABEL

`attrapp network DEVICE …` is `command` here.

CFNetwork in the runtime keeps an HTTP archive entry for each request of a process, the request and the response with
their bodies (up to `har-body-size-limit`), timings and the server's address, when three things hold (read in its code
and measured on 8 December 2026, network-run-2 to -9):
  1. its preference `har-capture-global` in the domain com.apple.CFNetwork is a date to come. It reads the device's
     preferences, not the app's container, and again on the notify name com.apple.CFNetwork.har-capture-update;
  2. the process is a development environment: it has get-task-allow, which a Debug build on a phone has and an app in
     a Simulator has not. attrapp's library answers that one question for CFNetwork (network/attrapp-network.m); an
     app signed again with the entitlement was still not one, though a tool run in the device was;
  3. the unified log keeps the category: the runtime's logging profile turns com.apple.CFNetwork:HAR off, and `record`
     turns it on with the device's own `log config`, as Instruments' HTTP Traffic instrument does.
Each entry is JSON in the log, read back with `log show`. No proxy is in the way and the app's own certificate checks
run as they always do: the body of an https answer is there because CFNetwork read it after TLS, for the app.

The rules are a file in the device, Library/attrapp/network/rules.json under its data folder, which the library reads
again whenever it has changed (network/attrapp-answers.m has what each kind of rule does). The first rule that is for
a request answers it; a request that no rule is for goes out as it always did.
"""
import base64
import datetime
import gzip
import hashlib
import http.server
import json
import os
import pathlib
import plistlib
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import state_device                                # a notify state set in a device so that it lasts
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
DOMAIN, UPDATE = "com.apple.CFNetwork", "com.apple.CFNetwork.har-capture-update"
PREDICATE = 'subsystem == "com.apple.CFNetwork" AND category == "HAR"'
TALK = 'subsystem == "com.apple.CFNetwork" AND eventMessage CONTAINS[c] "HAR logging"'
BODY_LIMIT = 1 << 20
# A lab device of its own, made like xctest_device's almost-empty one, so that a journey here need not wait for the
# studio's or the tests' journeys, which hold that one for as long as they run.
DEVICE = "SIMULACRUM NETWORK"
SECRET = "only for the pinned app"
# What the servers have that is not text: a picture of one pixel, and two megabytes, twice CFNetwork's limit here.
PIXEL = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
LARGE = bytes(range(256)) * 8192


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


LIBRARY = "attrapp-network.dylib"
SOURCES = ("attrapp-network.m", "attrapp-answers.m", "attrapp-path.m")
CLANG = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
         "-framework", "Foundation", "-framework", "Security"]


def build(label):
    folder = ROOT / "build" / f"network-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(CLANG + ["-dynamiclib", *(str(HERE / "network" / source) for source in SOURCES), "-o", str(folder / LIBRARY)],
                          capture_output=True, text=True, timeout=600)
    tool = subprocess.run(CLANG + [str(HERE / "network" / "probe.m"), "-o", str(folder / "probe")], capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr + tool.stdout + tool.stderr)
    say(f"clang exited {made.returncode} for the library and {tool.returncode} for the probe; build/network-{label}")
    return made.returncode or tool.returncode


def newest():
    """The newest build of the library, built now if there is none or its sources are newer."""
    builds = sorted((ROOT / "build").glob(f"network-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    if builds and builds[-1].stat().st_mtime >= max((HERE / "network" / source).stat().st_mtime for source in SOURCES):
        return builds[-1]
    label = time.strftime("auto-%Y%m%d-%H%M%S")
    if build(label):
        raise RuntimeError(f"the network library did not build; build/network-{label}/build.txt says why")
    return ROOT / "build" / f"network-{label}" / LIBRARY


def in_apps(udid):
    """The library where the device's home-screen process puts it into every app it opens, or what to do where the
    home screen is not attrapp's."""
    return xctest.into_apps(udid, newest())


def flags(pid):
    """The kernel's code-signing flags of a process on the Mac, and whether they let it be debugged (CS_GET_TASK_ALLOW)."""
    import ctypes
    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    value = ctypes.c_uint32(0)
    status = libc.csops(int(pid), 0, ctypes.byref(value), ctypes.sizeof(value))
    return dict(csops=status, csFlags=hex(value.value), csGetTaskAllow=bool(value.value & 0x4))


# The test servers.

class Answers(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    record = None
    connections = set()                              # those that are open: a client keeps one for its next request

    def setup(self):
        super().setup()
        self.connections.add(self.connection)

    def finish(self):
        self.connections.discard(self.connection)
        super().finish()

    def handle(self):
        try:
            super().handle()
        except OSError:
            pass                                     # a connection that stop() shut

    def answer(self, status, body, kind="application/json", encoding=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        if encoding:
            self.send_header("Content-Encoding", encoding)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.write_down(b"")
        if self.path.endswith("/moved"):
            self.send_response(302)
            self.send_header("Location", "/hello.json")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path.endswith("/hello.json"):
            self.answer(200, dict(message="hello from the Mac"))
        elif self.path.endswith("/zipped.json"):
            self.answer(200, gzip.compress(json.dumps(dict(message="it travelled compressed", filler="z" * 3000)).encode()), encoding="gzip")
        elif self.path.endswith("/pixel.png"):
            self.answer(200, PIXEL, kind="image/png")
        elif self.path.endswith("/large.bin"):
            self.answer(200, LARGE, kind="application/octet-stream")
        elif self.path.endswith("/pinned.json"):
            self.answer(200, dict(secret=SECRET))
        else:
            self.answer(404, dict(error="no such thing"))

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.write_down(body)
        try:
            count = json.loads(body).get("count", 0)
        except ValueError:
            count = -1
        self.answer(200, dict(total=count))

    def write_down(self, body):
        if self.record:
            with open(self.record, "a") as out:
                out.write(json.dumps(dict(at=time.time(), method=self.command, path=self.path, tls=isinstance(self.connection, ssl.SSLSocket),
                                          body=body.decode(errors="replace"))) + "\n")

    def log_message(self, *arguments):
        pass


def certificate(folder):
    """A self-signed certificate for 127.0.0.1, and its SHA-256 as the app pins it."""
    key, cert = folder / "server-key.pem", folder / "server-cert.pem"
    if not cert.exists():
        subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(key), "-out", str(cert),
                        "-days", "2", "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1"],
                       check=True, capture_output=True, timeout=60)
    return key, cert, hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()


def serve(folder, port):
    """Both servers in threads of this process; what they were asked goes to FOLDER/server.log."""
    folder.mkdir(parents=True, exist_ok=True)
    key, cert, pin = certificate(folder)
    Answers.record = folder / "server.log"
    plain = http.server.ThreadingHTTPServer(("127.0.0.1", port), Answers)
    secure = http.server.ThreadingHTTPServer(("127.0.0.1", port + 1), Answers)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    secure.socket = context.wrap_socket(secure.socket, server_side=True)
    for server in (plain, secure):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return dict(base=f"http://127.0.0.1:{port}", tls=f"https://127.0.0.1:{port + 1}", pin=pin, servers=(plain, secure))


def stop(servers):
    """The servers gone, with the connections that clients still hold to them."""
    for server in servers["servers"]:
        server.shutdown()
        server.server_close()
    for connection in list(Answers.connections):
        try:
            connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


# CFNetwork's own recording.

def container(udid, bundle):
    found = xctest.simctl("get_app_container", udid, bundle, "data", limit=60)
    if found.returncode:
        raise RuntimeError(f"{bundle} is not installed in {udid}")
    return pathlib.Path(found.stdout.strip())


def record(udid, on, minutes=60, limit=BODY_LIMIT):
    """CFNetwork's recording in the device's preferences, on until a time, or off. An app's own preferences in its
    container are not where CFNetwork looks (network-run-3). A body longer than `limit` bytes is cut there."""
    until_then = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=minutes)
    if on:
        writes = [["har-capture-global", "-date", until_then.strftime("%Y-%m-%d %H:%M:%S +0000")], ["har-body-size-limit", "-int", str(int(limit))]]
        for key, *value in writes:
            done = xctest.simctl("spawn", udid, "defaults", "write", DOMAIN, key, *value, limit=60)
            if done.returncode:
                raise RuntimeError(f"defaults write in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
    else:
        xctest.simctl("spawn", udid, "defaults", "delete", DOMAIN, "har-capture-global", limit=60)
    # The runtime's logging profile turns CFNetwork's HAR category off, so the log drops the entries that CFNetwork
    # writes there unless the category is turned on, as Instruments does.
    level = ["--mode", "level:default,persist:default"] if on else ["--reset"]
    configured = xctest.simctl("spawn", udid, "log", "config", "--subsystem", "com.apple.CFNetwork", "--category", "HAR", *level, limit=60)
    if configured.returncode:
        raise RuntimeError(f"log config in the device exited {configured.returncode}: {(configured.stderr or configured.stdout).strip()[:300]}")
    xctest.simctl("spawn", udid, "notifyutil", "-p", UPDATE, limit=60)
    return dict(on=on, until=until_then.isoformat(), bodiesUpTo=int(limit)) if on else dict(on=False)


def executable(udid, bundle):
    found = xctest.simctl("get_app_container", udid, bundle, "app", limit=60)
    if found.returncode:
        raise RuntimeError(f"{bundle} is not installed in {udid}")
    return plistlib.loads((pathlib.Path(found.stdout.strip()) / "Info.plist").read_bytes())["CFBundleExecutable"]


def window(last):
    """`log show --last`'s 30s, 10m, 2h or 1d, as seconds."""
    found = re.fullmatch(r"(\d+)([smhd]?)", str(last))
    if not found:
        raise ValueError(f"{last!r} is not a time such as 30s, 10m or 2h")
    return int(found.group(1)) * dict(s=1, m=60, h=3600, d=86400)[found.group(2) or "s"]


def started(entry):
    try:
        return datetime.datetime.fromisoformat(entry["startedDateTime"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0.0


def served(entry):
    """Who answered a request: a rule, a server, the cache, or nobody. CFNetwork's entry of a load that reached no
    server (no address, no timings) still shows an answer if the cache holds one, though the app was given an error."""
    if entry.get("_fetchType") == "attrapp":
        return "rule"
    if entry.get("serverIPAddress"):
        return "server"
    return "cache" if entry.get("_fetchType") == "Local Cache" else "nobody"


def answered(home, last="10m", app=None):
    """What the library answered itself, which CFNetwork never saw: one HAR entry a line, beside the rules."""
    since = time.time() - window(last)
    try:
        lines = (home / "answered.ndjson").read_text().splitlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and started(entry) >= since and (not app or entry.get("_bundle") == app):
            entries.append(entry)
    return entries


def archive(udid, last="10m", app=None, since=0.0):
    """What CFNetwork wrote to the device's log and what the library answered, as HAR 1.2. A long entry arrives in
    pieces, each but the last marked. With `app`, the entries of that app's processes, and of loads that others made
    for it (nsurlsessiond's, for one), which carry its bundle identifier; an app's own entries do not. With `since`,
    only what began after that time: the device's log outlives a boot, so a journey would read the one before it."""
    name = executable(udid, app) if app else None
    shown = xctest.simctl("spawn", udid, "log", "show", "--last", last, "--style", "ndjson", "--info", "--debug", "--predicate", PREDICATE, limit=600)
    entries, pieces, lines = [], {}, 0
    for line in shown.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        message, process = event.get("eventMessage", ""), event.get("processID")
        lines += 1
        if message.startswith("<incomplete> "):
            pieces[process] = pieces.get(process, "") + message[len("<incomplete> "):]
            continue
        text = pieces.pop(process, "") + message
        try:
            entry = json.loads(text)
        except ValueError:
            continue
        entry["_process"] = dict(name=event.get("processImagePath", "").rsplit("/", 1)[-1], pid=process)
        if not app or entry["_process"]["name"] == name or entry.get("_sourceApplicationBundleIdentifier") == app:
            entries.append(entry)
    # CFNetwork writes an entry of its own for a task that the library answered: no server, and the cache's copy of an
    # answer if it has one, which the app was never given. The library's entry takes its place. A slowed request went
    # out for real in a task of the library's: CFNetwork's entry of that one is told how it was slowed.
    for own in answered(folder(udid), last, app):
        how = dict(own.get("_attrapp") or {})
        entries = [entry for entry in entries if not own.get("_taskUUID") or entry.get("_taskUUID") != own["_taskUUID"]]
        real = next((entry for entry in entries if how.get("real") and entry.get("_taskUUID") == how["real"]), None)
        if real:
            real["_attrapp"] = dict(how, time=own.get("time"))
        else:
            entries.append(own)
    entries = [entry for entry in entries if started(entry) >= since]
    for entry in entries:
        entry["_served"] = served(entry)
    entries.sort(key=started)
    return dict(log=dict(version="1.2", creator=dict(name="CFNetwork and attrapp's network library, read by attrapp", version="1"), entries=entries)), lines


# The rules.

ERRORS = ("offline", "timeout", "dns", "lost", "refused", "tls")
BAD = ERRORS + ("slow",)


def folder(udid):
    """Where a device's rules are, and what the library answered by them."""
    return xctest.SIMULATORS / udid / "data/Library/attrapp/network"


def rules(home):
    """The rules, first to last, and the number that the next one gets."""
    try:
        held = json.loads((home / "rules.json").read_text())
        return list(held.get("rules", [])), int(held.get("next", 1))
    except (OSError, ValueError, AttributeError, TypeError):
        return [], 1


def keep(home, listed, following):
    """The rules written in one move, so that the library never reads half a file. With none listed the library is out
    of every session's way."""
    home.mkdir(parents=True, exist_ok=True)
    temporary = home / "rules.json.new"
    temporary.write_text(json.dumps(dict(next=following, rules=listed), indent=1) + "\n")
    os.replace(temporary, home / "rules.json")


def place(listed, rule):
    """A new rule goes before the older ones, so the newest wins, and takes the place of one for the same requests. An
    archive goes after every other kind, so that an answer given by hand wins over what was recorded."""
    archive_rule = rule["kind"] == "play"
    same = [each for each in listed if (each.get("kind") == "play") == archive_rule and each.get("app") == rule.get("app")
            and (archive_rule or (each.get("method"), each.get("url")) == (rule.get("method"), rule.get("url")))]
    kept = [each for each in listed if each not in same]
    first_archive = next((index for index, each in enumerate(kept) if each.get("kind") == "play"), len(kept))
    kept.insert(first_archive if archive_rule else 0, rule)
    return kept, same


def forget(home, gone):
    """The copies that rules which are gone had in the device."""
    for each in gone:
        for key in ("archive", "bodyFile"):
            if each.get(key) and pathlib.Path(each[key]).parent == home:
                pathlib.Path(each[key]).unlink(missing_ok=True)


def add(home, rule, copy=None):
    """One more rule. `copy` is a file that the rule is to have a copy of in the device, under a key: the file that was
    given may change or go."""
    listed, following = rules(home)
    rule = dict(id=following, **{key: value for key, value in rule.items() if value is not None})
    if copy:
        key, source = copy
        home.mkdir(parents=True, exist_ok=True)
        rule[key] = str(home / f"{'archive' if key == 'archive' else 'body'}-{following}{pathlib.Path(source).suffix}")
        shutil.copyfile(source, rule[key])
    kept, gone = place(listed, rule)
    keep(home, kept, following + 1)
    forget(home, gone)
    return rule


def answer(home, url, method=None, status=200, headers=(), body=None, body_file=None, after=None, rate=None, app=None):
    """A request answered with what is given here, and no server."""
    fields = {}
    for header in headers:
        name, colon, value = header.partition(":")
        if not colon or not name.strip():
            raise ValueError(f"a header is 'Name: value', not {header!r}")
        fields[name.strip()] = value.strip()
    if body is not None and body_file is not None:
        raise ValueError("a body or a file with the body, not both")
    if body_file is not None and not pathlib.Path(body_file).expanduser().is_file():
        raise ValueError(f"{body_file} is not a file")
    if not 100 <= int(status) <= 599:
        raise ValueError(f"{status} is not an HTTP status")
    if not any(name.lower() == "content-type" for name in fields):
        if body_file is not None:
            import mimetypes
            fields["Content-Type"] = mimetypes.guess_type(str(body_file))[0] or "application/octet-stream"
        elif body is not None:
            try:
                json.loads(body)
                fields["Content-Type"] = "application/json"
            except ValueError:
                fields["Content-Type"] = "text/plain; charset=utf-8"
    rule = dict(kind="answer", url=url, method=method.upper() if method else None, status=int(status), headers=fields or None, body=body,
                after=after, rate=rate, app=app)
    return add(home, rule, ("bodyFile", pathlib.Path(body_file).expanduser()) if body_file is not None else None)


def bad(home, kind, url=None, after=None, rate=None, app=None):
    """A bad network for the requests of a URL, or for all: no connection, a timeout, an unknown host, a connection lost
    or refused, a failed TLS handshake; or slow, which is the real answer begun later and handed over at a rate."""
    if kind == "slow":
        return add(home, dict(kind="slow", url=url or "*", after=2.0 if after is None and rate is None else after, rate=rate, app=app))
    if kind not in ERRORS:
        raise ValueError(f"{kind!r} is none of: {', '.join(BAD)}")
    if rate is not None:
        raise ValueError("a rate is for slow")
    return add(home, dict(kind="fail", error=kind, url=url or "*", after=after, app=app))


def let_pass(home, url, app=None):
    """An exception to a wider rule: these requests go out as with no rule."""
    return add(home, dict(kind="pass", url=url, app=app))


def whole(response):
    """Whether an archive's entry holds the whole body it says the answer had: CFNetwork cuts a body at its limit and
    says so only by the size (network-bodies-1)."""
    content = response.get("content") or {}
    text, size = content.get("text") or "", content.get("size")
    if not isinstance(size, int):
        return True
    kept = len(text) // 4 * 3 - (2 if text.endswith("==") else 1 if text.endswith("=") else 0) if content.get("encoding") == "base64" else len(text.encode())
    return kept >= size


def play(home, archive_file, only=False, app=None):
    """An HTTP archive, as `har` prints it, played back: each request that it holds is answered from it. With `only`
    the archive is the whole network, and any other request fails as with no connection. An answer whose body was cut
    when it was recorded is not played."""
    path = pathlib.Path(archive_file).expanduser()
    try:
        entries = json.loads(path.read_text())["log"]["entries"]
        answered_ones = [entry for entry in entries if isinstance(entry.get("response"), dict) and int(entry["response"].get("status") or 0) >= 100]
        usable = [(entry["request"]["method"].upper(), entry["request"]["url"]) for entry in answered_ones if whole(entry["response"])]
        cut = sorted({f"{entry['request']['method'].upper()} {entry['request']['url']}" for entry in answered_ones if not whole(entry["response"])})
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"{archive_file} is not an HTTP archive ({type(error).__name__})") from error
    if not usable:
        raise ValueError(f"{archive_file} holds no request with a whole answer")
    rule = add(home, dict(kind="play", url="*", others="offline" if only else None, app=app), ("archive", path))
    said = dict(rule, answers=len(usable), requests=len(set(usable)))
    if cut:
        said["notPlayed"] = dict(why="the body was cut at the recording's limit; record again with a higher --megabytes", requests=cut)
    return said


def clear(home, ids=()):
    """Takes rules away, all of them or those numbered, with their copies; the requests go out again."""
    listed, following = rules(home)
    gone = [each for each in listed if not ids or each.get("id") in ids]
    missing = sorted(set(ids) - {each.get("id") for each in listed})
    if missing:
        raise ValueError(f"no rule is numbered {', '.join(map(str, missing))}")
    keep(home, [each for each in listed if each not in gone], following)
    forget(home, gone)
    return gone


# The journey.

def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/network/app` first"
    return app


def said(udid, bundle):
    try:
        return json.loads((container(udid, bundle) / "Documents/fetch.json").read_text())
    except (OSError, ValueError, RuntimeError):
        return None


def summary(har):
    return [dict(method=entry["request"]["method"], url=entry["request"]["url"], status=(entry.get("response") or {}).get("status"),
                 sent=(entry["request"].get("postData") or {}).get("text"), got=((entry.get("response") or {}).get("content") or {}).get("text"),
                 app=entry.get("_sourceApplicationBundleIdentifier"), process=entry["_process"]["name"], served=entry.get("_served"))
            for entry in har["log"]["entries"]]


def run(label, build_label, fixture, port):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"network-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/network-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle = info["CFBundleIdentifier"]
    name = DEVICE
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    servers = serve(out, port)
    arguments = ["-base", servers["base"], "-tls", servers["tls"], "-pin", servers["pin"]]
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=name, udid=udid), servers=dict(base=servers["base"], tls=servers["tls"]),
                  weights={}, ways=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        # The device's recording on, for the app as built and with the library in it.
        for way, build in (("as-built", app), ("library", None)):
            if build:
                installed = xctest.simctl("install", udid, str(build), limit=300)
                assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
            began_way = time.time()
            (container(udid, bundle) / "Documents/fetch.json").unlink(missing_ok=True)
            switched = record(udid, True)
            environment = dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(dylib)) if way == "library" else None
            launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle, *arguments], env=environment,
                                      capture_output=True, text=True, timeout=120)
            assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
            pid = launched.stdout.strip().rsplit(" ", 1)[-1]
            signing = flags(pid) if pid.isdigit() else dict(pid=launched.stdout.strip())
            assert until(lambda: said(udid, bundle) is not None, 60), "the app wrote nothing"
            time.sleep(3)
            xctest.simctl("io", udid, "screenshot", str(out / f"{way}.png"), limit=60)
            har, lines = archive(udid, f"{int(time.time() - began_way) + 30}s", bundle, since=began_way)
            raw = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(time.time() - began_way) + 30}s", "--style", "ndjson", "--info",
                                "--debug", "--predicate", PREDICATE, limit=600)
            (out / f"{way}-har.ndjson").write_text(raw.stdout[-20_000_000:])
            (out / f"{way}.har").write_text(json.dumps(har, indent=1) + "\n")
            talk = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(time.time() - began_way) + 30}s", "--style", "compact",
                                 "--info", "--debug", "--predicate", TALK, limit=600)
            (out / f"{way}-log.txt").write_text(talk.stdout[-5_000_000:])
            record(udid, False)
            entry = dict(way=way, switched=switched, pid=pid, signing=signing, app=said(udid, bundle), logLines=lines,
                         entries=summary(har), picture=f"{way}.png")
            result["ways"].append(entry)
            say(f"{way}: {len(entry['entries'])} entries from {lines} lines; {signing}; the app said {entry['app']}")
            for each in entry["entries"]:
                say(f"  {each['method']} {each['url']} -> {each['status']}; sent {str(each['sent'])[:60]}; got {str(each['got'])[:60]}; {each['process']}")
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        result["serverSaw"] = [json.loads(line) for line in (out / "server.log").read_text().splitlines()] if (out / "server.log").exists() else []
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for server in servers["servers"]:
            server.shutdown()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


# The network's kind.

KIND, ASK_AGAIN = "dev.scratch.attrapp.network.kind", "com.apple.system.SystemConfiguration.nwi"
KIND_BITS = dict(expensive=4, constrained=8, offline=2)
KIND_TYPES = dict(wifi=1, cellular=2, wired=3)
KIND_WORDS = (*KIND_TYPES, *KIND_BITS, "loopback", "mac", "none")


def kind_value(words):
    """KIND… as the bits of the notify state that the library reads (network/attrapp-path.m): 1 the value counts, 2
    offline, 4 expensive, 8 constrained, 16 offline for the loopback too, and the interface's type in bits 8 to 11."""
    if list(words) == ["none"]:
        return 0
    bits = 1
    for word in words:
        if word in KIND_TYPES:
            bits = bits & ~(0xf << 8) | KIND_TYPES[word] << 8
        elif word in KIND_BITS:
            bits |= KIND_BITS[word]
        elif word == "loopback":
            bits |= 2 | 16
        elif word != "mac":
            raise ValueError(f"{word!r} is none of: {', '.join(KIND_WORDS)}")
    return bits


def kind_words(value):
    """The bits as words again, for saying what a device holds."""
    if not value & 1:
        return ["none"]
    words = [name for name, number in KIND_TYPES.items() if (value >> 8) & 0xf == number]
    words += [name for name, bit in KIND_BITS.items() if value & bit]
    return (words + ["loopback"] if value & 16 else words) or ["mac"]


def kind(udid, words=(), app=None):
    """The network's kind for every app in the device that has the library, or for one: set, kept though no app runs
    yet, and Network.framework in every process of the device told to ask again. With no words, what the device holds."""
    name = f"{KIND}.{app}" if app else KIND
    if not words:
        return dict(name=name, kind=kind_words(state_device.read(udid, name)))
    wanted = kind_value(words)
    kept = state_device.hold(udid, name, wanted)
    xctest.simctl("spawn", udid, "notifyutil", "-p", ASK_AGAIN, limit=60)
    return dict(name=name, kind=kind_words(wanted), value=wanted, **kept)


def command(udid, action, what=(), app=None, last="10m", minutes=60, method=None, status=200, headers=(), body=None, body_file=None, after=None,
            rate=None, only=False, megabytes=1.0):
    """`attrapp network DEVICE ACTION …` for a booted device: what it did, for a rule the rules that hold now, and for
    what needs the library in the app, where the library is."""
    home, what = folder(udid), list(what)
    if action == "har" and not what:
        return archive(udid, last, app)[0]
    if action == "off" and not what:
        return record(udid, False)
    if action == "clear" and all(each.isdigit() for each in what):
        return dict(cleared=clear(home, [int(each) for each in what]), rules=rules(home)[0])
    if action == "rules" and not what:
        return dict(rules=rules(home)[0], kind=kind(udid)["kind"])
    if action == "kind" and (not what or what == ["none"]):
        return dict(kind=kind(udid, what, app=app))
    if action == "kind":
        return dict(kind=kind(udid, what, app=app), library=in_apps(udid))
    if action == "on" and not what:
        done = dict(recording=record(udid, True, minutes=minutes, limit=megabytes * (1 << 20)))
    elif action == "answer" and len(what) == 1:
        done = dict(rule=answer(home, what[0], method=method, status=status, headers=headers, body=body, body_file=body_file, after=after, rate=rate,
                                app=app))
    elif action == "bad" and len(what) in (1, 2):
        done = dict(rule=bad(home, what[0], what[1] if len(what) == 2 else None, after=after, rate=rate, app=app))
    elif action == "pass" and len(what) == 1:
        done = dict(rule=let_pass(home, what[0], app=app))
    elif action == "play" and len(what) == 1:
        done = dict(rule=play(home, what[0], only=only, app=app))
    else:
        raise ValueError({"answer": "answer takes one URL", "bad": f"bad takes one of {', '.join(BAD)}, then a URL if not every request",
                          "pass": "pass takes one URL", "play": "play takes one archive", "clear": "clear takes rule numbers, or nothing for all"}
                         .get(action, f"{action} takes nothing more"))
    return dict(done, rules=rules(home)[0], library=in_apps(udid))


# The library with no device.

def probe(label, build_label, port):
    """The probe tool run against the Simulator runtime as an ordinary process, with the library in it: a round of
    requests with no rules, and one for each kind of rule. The rules are a folder that ATTRAPP_NETWORK names."""
    sys.path.insert(0, str(HERE / "audit"))
    import ask_uikit                                 # what a process needs to find the runtime's frameworks
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    built = ROOT / "build" / f"network-{build_label}"
    assert (built / LIBRARY).exists() and (built / "probe").exists(), f"build/network-{build_label} has no library and probe; run `build` first"
    servers, home = serve(out, port), out / "rules"
    base, tls = servers["base"], servers["tls"]
    environment = dict(ask_uikit.environment(out), DYLD_INSERT_LIBRARIES=str(built / LIBRARY), ATTRAPP_NETWORK=str(home))
    result = dict(label=label, library=f"build/network-{build_label}", rounds=[], checks=[])
    with open(out / "probe-stderr.txt", "w") as errors:
        tool = subprocess.Popen([str(built / "probe"), base, tls, servers["pin"]], env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=errors, text=True)

    def round_of(name):
        tool.stdin.write("go\n")
        tool.stdin.flush()
        came = json.loads(tool.stdout.readline())
        result["rounds"].append(dict(name=name, rules=rules(home)[0], came=came))
        return came

    def check(what, passed, saw):
        result["checks"].append(dict(what=what, passed=bool(passed), saw=saw))
        say(("ok   " if passed else "FAIL ") + what + ("" if passed else f": {json.dumps(saw)[:300]}"))

    def came_to(came, name, status=None, body=None, error=None, least=0.0):
        one = came.get(name, {})
        return (one.get("status") == status and one.get("error") == error and (body is None or body in one.get("body", ""))
                and one.get("seconds", 0) >= least)

    try:
        assert "ready" in json.loads(tool.stdout.readline())
        real = dict(plain="hello from the Mac", post='"total": 3', pinned=SECRET, moved="hello from the Mac", download="hello from the Mac",
                    zipped="it travelled compressed", picture=f"{len(PIXEL)} bytes", large=f"{len(LARGE)} bytes", upload='"total": 7')
        came = round_of("no rules")
        check("with no rules every request is answered by the servers", all(came_to(came, name, 200, body) for name, body in real.items()), came)
        first = came
        check("with no rules the server's certificate is refused where it is not pinned", came_to(came, "untrusted", error=-1202), came.get("untrusted"))
        asked = came["pinAsked"]

        answer(home, f"{base}/hello.json", body=json.dumps(dict(message="from a rule")))
        answer(home, "*/basket", method="POST", status=503, body="busy")
        answer(home, f"{tls}/*", body=json.dumps(dict(secret="no TLS")), after=1.0)
        came = round_of("answers")
        check("an answer reaches the shared session, a redirection's target and a download",
              all(came_to(came, name, 200, "from a rule") for name in ("plain", "moved", "download")), came)
        check("an answer has its status and body, for an upload task too", came_to(came, "post", 503, "busy") and came_to(came, "upload", 503, "busy"), came)
        check("an answer has its content type", came.get("plain", {}).get("type") == "application/json", came.get("plain"))
        check("an answer to https comes after its wait, with no TLS and no question to the pin",
              came_to(came, "pinned", 200, "no TLS", least=0.9) and came_to(came, "untrusted", 200, "no TLS") and came["pinAsked"] == asked, came)

        clear(home)
        bad(home, "offline", f"{base}/hello.json")
        bad(home, "timeout", "*/basket", after=1.5)
        bad(home, "dns", f"{tls}/*")
        came = round_of("failures")
        check("offline is URLSession's error for no connection, in CFNetwork's words",
              came_to(came, "plain", error=-1009) and came["plain"].get("words") == "The Internet connection appears to be offline.", came.get("plain"))
        check("a timeout comes after its wait", came_to(came, "post", error=-1001, least=1.4), came.get("post"))
        check("an unknown host", came_to(came, "pinned", error=-1003), came.get("pinned"))

        clear(home)
        bad(home, "slow", after=1.0)
        bad(home, "slow", f"{base}/hello.json", after=1.0, rate=20)
        came = round_of("slow")
        check("a slowed upload task's body reaches the server", came_to(came, "upload", 200, real["upload"], least=1.0), came.get("upload"))
        check("a slowed large body comes whole", came_to(came, "large", 200, real["large"], least=1.0) and came["large"].get("sha256") == first["large"]["sha256"],
              came.get("large"))
        check("a slowed compressed body is the one the app would read", came_to(came, "zipped", 200, real["zipped"], least=1.0), came.get("zipped"))
        check("a slowed request is answered by the server, later and at the rate", came_to(came, "plain", 200, real["plain"], least=2.5), came.get("plain"))
        check("a slowed request's body is sent", came_to(came, "post", 200, real["post"], least=1.0), came.get("post"))
        check("a slowed https request still asks the session's own pin", came_to(came, "pinned", 200, SECRET, least=1.0) and came["pinAsked"] == asked + 1, came)
        check("a slowed https request is still refused where nothing pins", came_to(came, "untrusted", error=-1202), came.get("untrusted"))
        check("a slowed redirection is followed", came_to(came, "moved", 200, real["moved"], least=2.0), came.get("moved"))

        clear(home)
        bad(home, "lost")
        let_pass(home, f"{base}/hello.json")
        came = round_of("an exception")
        check("a request that is let pass goes out, before a wider rule", came_to(came, "plain", 200, real["plain"]) and came_to(came, "post", error=-1005), came)

        clear(home)
        answer(home, f"{base}/moved", status=302, headers=["Location: /hello.json"])
        came = round_of("a redirection from a rule")
        check("a redirection from a rule is followed to the server", came_to(came, "moved", 200, real["moved"]), came.get("moved"))

        clear(home)
        came = round_of("no rules again")
        check("with the rules cleared every request goes out again", all(came_to(came, name, 200, body) for name, body in real.items()), came)
        # An archive of that round, written as CFNetwork writes one, with a second answer to one of its requests.
        entries = []
        for name, method, url, sent in (("plain", "GET", f"{base}/hello.json", None), ("post", "POST", f"{base}/basket", '{"count":3,"item":"apples"}'),
                                        ("pinned", "GET", f"{tls}/pinned.json", None)):
            request = dict(method=method, url=url, headers=[], **(dict(postData=dict(text=sent, mimeType="application/json")) if sent else {}))
            entries.append(dict(request=request, response=dict(status=came[name]["status"], headers=[dict(name="Content-Type", value="application/json"),
                                                                                                    dict(name="Content-Encoding", value="gzip")],
                                                               content=dict(text=came[name]["body"], mimeType="application/json"))))
        entries.append(dict(request=dict(method="GET", url=f"{base}/hello.json", headers=[]),
                            response=dict(status=200, headers=[], content=dict(text=json.dumps(dict(message="the second answer"))))))
        entries.append(dict(request=dict(method="GET", url=f"{base}/pixel.png", headers=[]),
                            response=dict(status=200, headers=[dict(name="Content-Type", value="image/png")],
                                          content=dict(text=base64.b64encode(PIXEL).decode(), encoding="base64", mimeType="image/png"))))
        (out / "recorded.har").write_text(json.dumps(dict(log=dict(version="1.2", entries=entries)), indent=1) + "\n")
        stop(servers)
        play(home, out / "recorded.har", only=True)
        came = round_of("played back, the servers gone")
        check("a played request is answered as recorded, with no server", came_to(came, "post", 200, real["post"]) and came_to(came, "pinned", 200, SECRET), came)
        check("a request that the archive does not hold fails as with no connection", came_to(came, "moved", error=-1009), came.get("moved"))
        check("a played picture is the bytes that were recorded", came_to(came, "picture", 200) and came["picture"].get("sha256") == first["picture"]["sha256"],
              came.get("picture"))
        came = round_of("played back again")
        check("a request recorded twice gets its later answer after the first", came_to(came, "plain", 200, "the second answer"), came.get("plain"))
        # The network's kind, which a process outside a device takes from its environment when it starts.
        rules_before = rules(home)[0]
        clear(home)
        offline = subprocess.run([str(built / "probe"), base, tls, servers["pin"]], input="go\n", capture_output=True, text=True, timeout=120,
                                 env=dict(environment, ATTRAPP_NETWORK_KIND=str(kind_value(["offline", "loopback"]))))
        came = json.loads(offline.stdout.splitlines()[-1]) if offline.stdout.strip() else {}
        result["rounds"].append(dict(name="the kind offline, the loopback too", rules=[], came=came))
        check("with the kind offline every request fails as with no connection, though the address is the Mac's own",
              all(came_to(came, name, error=-1009) for name in ("plain", "post", "pinned", "large", "upload", "download")), came)
        check("and a socket of the tool's own is told there is no way there", came.get("socket") == dict(connected=False, errno=51), came.get("socket"))
        check("with no kind such a socket connects", first.get("socket") == dict(connected=True), first.get("socket"))
        keep(home, rules_before, rules(home)[1])
        own = answered(home)
        kinds = sorted({entry.get("_attrapp", {}).get("kind") for entry in own})
        check("what the library answered is written down", kinds == ["answer", "fail", "play", "slow"] and all(entry.get("request", {}).get("url") for entry in own), kinds)
        posted = sorted(entry["request"].get("postData", {}).get("text", "") for entry in own
                        if entry["request"]["method"] == "POST" and entry["_attrapp"].get("kind") == "answer")
        check("with the body that was sent, an upload task's too", posted == ['{"count":3,"item":"apples"}', '{"count":7,"item":"pears"}'], posted)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        tool.stdin.close()
        try:
            tool.wait(timeout=30)
        except subprocess.TimeoutExpired:
            tool.kill()
        for server in servers["servers"]:
            server.shutdown()
        result["passed"] = "stopped" not in result and all(each["passed"] for each in result["checks"])
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{sum(each['passed'] for each in result['checks'])} of {len(result['checks'])} checks passed; evidence/{label}/result.json")
    return result


# The rules in a device.

AGAIN = "dev.scratch.simulacrum.fetch.again"


def answers(label, build_label, fixture, port):
    """Fetch in the lab's device with the library in it, and its network changed a step at a time while it runs."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"network-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/network-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    name = DEVICE
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    servers, home = serve(out, port), folder(udid)
    base, tls = servers["base"], servers["tls"]
    result = dict(label=label, fixture=fixture, app=bundle, library=f"build/network-{build_label}", device=dict(name=name, udid=udid),
                  servers=dict(base=base, tls=tls), weights={}, steps=[])
    before, began = set(xctest.tool.processes()), time.time()
    real = dict(plain="plain: 200 hello from the Mac", post="post: 200 total 3", pinned=f"pinned: 200 {SECRET}")

    def step(name, change, expected, least=0.0):
        """One change to the rules, another round of the app's requests, and what the app says of it."""
        if change:
            change()
        last = (said(udid, bundle) or {}).get("round")
        asked = time.time()
        if last is not None:
            xctest.simctl("spawn", udid, "notifyutil", "-p", AGAIN, limit=60)
        assert until(lambda: (said(udid, bundle) or {}).get("round") not in (None, last), 120), f"{name}: the app did not fetch"
        seconds, now = round(time.time() - asked, 1), said(udid, bundle)
        time.sleep(1)                                # the labels are drawn after the file is written
        xctest.simctl("io", udid, "screenshot", str(out / f"{name}.png"), limit=60)
        passed = all(now.get(key, "").startswith(value) for key, value in expected.items()) and seconds >= least
        result["steps"].append(dict(step=name, rules=rules(home)[0], app=now, expected=expected, seconds=seconds, atLeast=least, passed=passed,
                                    picture=f"{name}.png"))
        say(f"{'ok   ' if passed else 'FAIL '}{name}: {now.get('plain')}; {now.get('post')}; {now.get('pinned')}; {seconds} s")

    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        (container(udid, bundle) / "Documents/fetch.json").unlink(missing_ok=True)
        clear(home)                                  # the device may hold an earlier run's rules
        (home / "answered.ndjson").unlink(missing_ok=True)
        record(udid, True)
        launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle, "-base", base, "-tls", tls, "-pin", servers["pin"]],
                                  env=dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(dylib)), capture_output=True, text=True, timeout=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        step("as-it-is", None, real)
        # What CFNetwork recorded of that round is the archive that is played back at the end.
        time.sleep(3)
        recorded, _ = archive(udid, f"{int(time.time() - began) + 30}s", bundle, since=began)
        (out / "recorded.har").write_text(json.dumps(recorded, indent=1) + "\n")
        result["recorded"] = summary(recorded)
        step("an-answer-changed", lambda: answer(home, f"{base}/hello.json", body=json.dumps(dict(message="changed while it shows"))),
             dict(real, plain="plain: 200 changed while it shows"))
        step("an-error-status", lambda: answer(home, "*/basket", method="POST", status=503, body="busy"),
             dict(real, plain="plain: 200 changed while it shows", post="post: 503 total -1"))
        step("offline", lambda: (clear(home), bad(home, "offline")),
             dict(plain="plain: failed -1009", post="post: failed -1009", pinned="pinned: failed -1009"))
        step("a-timeout", lambda: (clear(home), bad(home, "timeout", "*/basket", after=2.0)), dict(real, post="post: failed -1001"), least=2.0)
        step("slow", lambda: (clear(home), bad(home, "slow", after=1.5, rate=40)), real, least=1.5)
        step("played-back", lambda: (clear(home), stop(servers), play(home, out / "recorded.har", only=True)), real)
        step("the-servers-gone", lambda: clear(home), dict(plain="plain: failed -1004", post="post: failed -1004", pinned="pinned: failed -1004"))
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        time.sleep(3)
        har, lines = archive(udid, f"{int(time.time() - began) + 30}s", bundle, since=began)
        (out / "all.har").write_text(json.dumps(har, indent=1) + "\n")
        result["archive"] = [dict(each, how=entry.get("_attrapp"), fetchType=entry.get("_fetchType"))
                             for each, entry in zip(summary(har), har["log"]["entries"])]
        kinds = sorted({(entry.get("_attrapp") or {}).get("kind", "none") for entry in har["log"]["entries"]})
        result["archiveKinds"] = kinds
        record(udid, False)
        result["serverSaw"] = [json.loads(line) for line in (out / "server.log").read_text().splitlines()] if (out / "server.log").exists() else []
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for server in servers["servers"]:
            server.shutdown()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        result["passed"] = "stopped" not in result and len(result["steps"]) == 8 and all(each["passed"] for each in result["steps"])
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {sum(each['passed'] for each in result['steps'])} of "
            f"{len(result['steps'])} steps passed; evidence/{label}/result.json")
    return result


def agent(label, fixture, port):
    """The whole of it the way an agent meets it: a device made with `xcrun simctl create` through a temporary
    stand-in, booted with `simctl boot`, and everything else asked of `attrapp network` on its command line. Fetch is
    opened with a plain `simctl launch`."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    attrapp = [sys.executable, str(ROOT / "bin/attrapp")]
    subprocess.run([*attrapp, "simctl", "install", "--directory", str(out / "bin")], check=True, capture_output=True, timeout=120)
    environment = dict(os.environ, PATH=f"{out / 'bin'}:{os.environ['PATH']}", ATTRAPP_LIGHT="empty")
    environment.pop("ATTRAPP_SIMCTL", None)
    name = f"SIMULACRUM {label}"
    made = subprocess.run(["xcrun", "simctl", "create", name, xctest.MODEL, xctest.RUNTIME], env=environment, capture_output=True, text=True, timeout=300)
    udid = made.stdout.strip()
    servers = serve(out, port)
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=name, udid=udid), asked=[], weights={})
    before, began = set(xctest.tool.processes()), time.time()
    say(f"create exited {made.returncode}: {udid}")

    def xcrun(*arguments, limit=300):
        done = subprocess.run(["xcrun", "simctl", *arguments], env=environment, capture_output=True, text=True, timeout=limit)
        assert done.returncode == 0, f"simctl {arguments[0]} exited {done.returncode}: {done.stderr.strip()[:300]}"
        return done

    def ask(*words):
        """`attrapp network DEVICE …` as typed, and what it printed."""
        done = subprocess.run([*attrapp, "network", name, *words], env=environment, capture_output=True, text=True, timeout=600)
        result["asked"].append(dict(words=list(words), exit=done.returncode, said=(done.stderr.strip() or done.stdout.strip())[:600]))
        assert done.returncode == 0, f"attrapp network {' '.join(words)} exited {done.returncode}: {done.stderr.strip()[:300]}"
        return json.loads(done.stdout)

    def round_after(expected, least=0.0):
        last = (said(udid, bundle) or {}).get("round")
        asked = time.time()
        if last is not None:
            xcrun("spawn", udid, "notifyutil", "-p", AGAIN)
        assert until(lambda: (said(udid, bundle) or {}).get("round") not in (None, last), 120), "the app did not fetch"
        now = said(udid, bundle)
        assert all(now.get(key, "").startswith(value) for key, value in expected.items()) and time.time() - asked >= least, f"the app said {now}"
        return now

    try:
        assert made.returncode == 0 and len(udid) == 36, f"create said {made.stdout.strip()!r} {made.stderr.strip()[:200]!r}"
        xcrun("boot", udid)
        assert until(lambda: (xctest.SIMULATORS / udid / "data/Library/attrapp/insert").is_dir(), 180), "the device's home screen made no folder of libraries"
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        on = ask("on")
        assert on["library"]["inApps"].startswith("those opened"), on["library"]
        xcrun("install", udid, str(app))
        xcrun("launch", udid, bundle, "-base", servers["base"], "-tls", servers["tls"], "-pin", servers["pin"], limit=120)
        real = dict(plain="plain: 200 hello from the Mac", post="post: 200 total 3", pinned=f"pinned: 200 {SECRET}")
        result["opened"] = round_after(real)
        ask("answer", f"{servers['base']}/hello.json", "--body", json.dumps(dict(message="changed by an agent")))
        result["changed"] = round_after(dict(real, plain="plain: 200 changed by an agent"))
        ask("bad", "slow", "*/basket", "--after", "1.5")
        result["slowed"] = round_after(dict(real, plain="plain: 200 changed by an agent"), least=1.5)
        result["rules"] = [(rule["id"], rule["kind"], rule["url"]) for rule in ask("rules")["rules"]]
        # The network's kind: offline for the Mac's own address too, where the servers are, and back.
        # The app has fetched four times by now, and its sessions hold connections to the servers: they go with the
        # network.
        result["kind"] = [ask("kind", "offline", "loopback")["kind"]]
        result["offline"] = round_after(dict(plain="plain: 200 changed by an agent", post="post: failed -10", pinned="pinned: failed -1009"))
        result["kind"] += [ask("kind", "cellular", "constrained")["kind"], ask("kind")["kind"]]
        result["cellular"] = round_after(dict(real, plain="plain: 200 changed by an agent"))
        result["kind"].append(ask("kind", "none")["kind"])
        time.sleep(3)
        har = ask("har", "--app", bundle, "--last", f"{int(time.time() - began) + 30}s")
        (out / "all.har").write_text(json.dumps(har, indent=1) + "\n")
        result["archive"] = [dict(each, how=(entry.get("_attrapp") or {}).get("kind")) for each, entry in zip(summary(har), har["log"]["entries"])]
        (out / "recorded.har").write_text(json.dumps(har, indent=1) + "\n")
        ask("clear")
        stop(servers)
        result["play"] = ask("play", str(out / "recorded.har"), "--only")["rule"]
        result["played"] = round_after(dict(post="post: 200 total 3", pinned=f"pinned: 200 {SECRET}"))
        ask("clear")
        ask("off")
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        xcrun("io", udid, "screenshot", str(out / "screen.png"))
        served = [each["served"] for each in result["archive"]]
        result["passed"] = "rule" in served and "server" in served and any(each["how"] == "slow" for each in result["archive"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for server in servers["servers"]:
            server.shutdown()
        if len(udid) == 36:
            try:
                xctest.simctl("shutdown", udid, limit=300)
            except subprocess.TimeoutExpired:
                result["shutdown"] = "timed out"
        result["secondsUp"] = round(time.time() - began, 1)
        result.setdefault("passed", False)
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{'passed' if result['passed'] else 'not passed'} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def bodies(label, build_label, port, megabytes=1.0):
    """What CFNetwork's archive holds of bodies that are not short text, and whether they play back as they came: the
    probe tool run in the lab's device with the library, against the servers and then against its own recording."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    built = ROOT / "build" / f"network-{build_label}"
    assert (built / LIBRARY).exists() and (built / "probe").exists(), f"build/network-{build_label} has no library and probe; run `build` first"
    name = DEVICE
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    servers, home = serve(out, port), folder(udid)
    result = dict(label=label, library=f"build/network-{build_label}", device=dict(name=name, udid=udid), weights={}, requests={})
    before, began = set(xctest.tool.processes()), time.time()

    def round_of():
        """One round of the probe's requests, in a process of the device with the library in it."""
        done = subprocess.run(xctest.SIMCTL + ["spawn", udid, str(built / "probe"), servers["base"], servers["tls"], servers["pin"]], input="go\n",
                              env=dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(built / LIBRARY)), capture_output=True, text=True, timeout=300)
        lines = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        assert len(lines) == 2, f"the probe said {done.stdout[-300:]!r} and {done.stderr[-300:]!r}"
        return lines[1]

    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        clear(home)
        (home / "answered.ndjson").unlink(missing_ok=True)
        result["recording"] = record(udid, True, limit=megabytes * (1 << 20))
        first = round_of()
        time.sleep(3)
        recorded, _ = archive(udid, f"{int(time.time() - began) + 30}s", since=began)
        recorded["log"]["entries"] = [entry for entry in recorded["log"]["entries"] if entry["_process"]["name"] == "probe"]
        (out / "recorded.har").write_text(json.dumps(recorded, indent=1) + "\n")
        result["recorded"] = [dict(method=entry["request"]["method"], url=entry["request"]["url"], status=entry["response"].get("status"),
                                   served=entry.get("_served"), size=(entry["response"].get("content") or {}).get("size"),
                                   kept=len((entry["response"].get("content") or {}).get("text") or ""),
                                   encoding=(entry["response"].get("content") or {}).get("encoding"),
                                   type=(entry["response"].get("content") or {}).get("mimeType"), redirect=entry["response"].get("redirectURL"),
                                   sent=(entry["request"].get("postData") or {}).get("text"),
                                   also=sorted(key for key in (entry["response"].get("content") or {}) if key not in ("size", "text", "encoding", "mimeType")))
                              for entry in recorded["log"]["entries"]]
        stop(servers)
        result["play"] = play(home, out / "recorded.har", only=True)
        second = round_of()
        for request in sorted(set(first) | set(second)):
            if request == "pinAsked":
                continue
            one, other = first.get(request, {}), second.get(request, {})
            same = all(one.get(key) == other.get(key) for key in ("status", "error", "sha256", "bytes"))
            result["requests"][request] = dict(same=same, fromTheServers={key: one.get(key) for key in ("status", "error", "bytes", "sha256", "type")},
                                               playedBack={key: other.get(key) for key in ("status", "error", "bytes", "sha256", "type")})
            say(f"{'same     ' if same else 'DIFFERENT'} {request}: {one.get('status') or one.get('error')}, {one.get('bytes')} bytes; played back "
                f"{other.get('status') or other.get('error')}, {other.get('bytes')} bytes")
        result["pinAsked"] = dict(fromTheServers=first.get("pinAsked"), playedBack=second.get("pinAsked"))
        clear(home)
        record(udid, False)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for server in servers["servers"]:
            server.shutdown()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def tests(label, fixture, port):
    """The network as a fixture for an app's UI test: Fetch's requests are recorded once, the servers end, the
    recording is played back, and xcodebuild runs the UI test that expects the recorded answers. Nothing here hands
    the app the library: the device's home-screen process puts it into the app, for `simctl launch` and for XCTest."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = fixture_app(fixture)
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing"
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    name = DEVICE
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    servers, home = serve(out, port), folder(udid)
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=name, udid=udid), weights={}, tests=[])
    before, began = set(xctest.tool.processes()), time.time()
    real = dict(plain="plain: 200 hello from the Mac", post="post: 200 total 3", pinned=f"pinned: 200 {SECRET}")
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out)
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        (container(udid, bundle) / "Documents/fetch.json").unlink(missing_ok=True)
        clear(home)
        (home / "answered.ndjson").unlink(missing_ok=True)
        result["on"] = command(udid, "on")
        assert result["on"]["library"]["inApps"].startswith("those opened"), f"the home screen takes no libraries: {result['on']['library']}"
        launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, "-base", servers["base"], "-tls", servers["tls"],
                                 "-pin", servers["pin"], limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert until(lambda: said(udid, bundle) is not None, 90), "the app wrote nothing"
        result["opened"] = said(udid, bundle)
        assert all(result["opened"].get(key, "").startswith(value) for key, value in real.items()), f"the app said {result['opened']}"
        time.sleep(3)
        recorded, _ = archive(udid, f"{int(time.time() - began) + 30}s", bundle, since=began)
        (out / "recorded.har").write_text(json.dumps(recorded, indent=1) + "\n")
        result["recorded"] = summary(recorded)
        assert len(recorded["log"]["entries"]) == 3, f"{len(recorded['log']['entries'])} requests were recorded of the app opened with `simctl launch`, not 3"
        xctest.simctl("terminate", udid, bundle, limit=60)
        stop(servers)
        result["play"] = command(udid, "play", [str(out / "recorded.har")], only=True)["rule"]
        watch = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watch.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watch, test="testIsAnsweredFromARecording")
        watch.stop()
        outcome["heaviestDuring"] = watch.heaviest
        result["tests"].append(outcome)
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
            f"heaviest {watch.heaviest and watch.heaviest['megabytesInTheDevice']} MB")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
        har, _ = archive(udid, f"{int(time.time() - began) + 30}s", bundle, since=began)
        (out / "all.har").write_text(json.dumps(har, indent=1) + "\n")
        result["played"] = [each for each, entry in zip(summary(har), har["log"]["entries"]) if (entry.get("_attrapp") or {}).get("kind") == "play"]
        command(udid, "off")
        clear(home)
        result["passed"] = (outcome["verdict"] == "succeeded" and [case["result"] for case in outcome["cases"]] == ["passed"]
                            and len(result["played"]) >= 6)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for server in servers["servers"]:
            server.shutdown()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        result.setdefault("passed", False)
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
            f"evidence/{label}/result.json")
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["probe"] and len(arguments) == 3:
        raise SystemExit(0 if probe(arguments[1], arguments[2], int(options.get("port", 5840)))["passed"] else 1)
    if arguments[:1] == ["serve"] and len(arguments) == 2:
        servers = serve(pathlib.Path(arguments[1]), int(options.get("port", 5830)))
        print(json.dumps({key: value for key, value in servers.items() if key != "servers"}), flush=True)
        threading.Event().wait()
    if arguments[:1] == ["record"] and len(arguments) == 3 and arguments[2] in ("on", "off"):
        print(json.dumps(record(arguments[1], arguments[2] == "on", int(options.get("minutes", 60))), indent=1))
        return
    if arguments[:1] == ["har"] and len(arguments) == 2:
        print(json.dumps(archive(arguments[1], options.get("last", "10m"), options.get("app"))[0], indent=1))
        return
    if arguments[:1] == ["run"] and len(arguments) == 4:
        result = run(arguments[1], arguments[2], arguments[3], int(options.get("port", 5830)))
        raise SystemExit(1 if "stopped" in result else 0)
    if arguments[:1] == ["answers"] and len(arguments) == 4:
        raise SystemExit(0 if answers(arguments[1], arguments[2], arguments[3], int(options.get("port", 5830)))["passed"] else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 3:
        raise SystemExit(0 if tests(arguments[1], arguments[2], int(options.get("port", 5830)))["passed"] else 1)
    if arguments[:1] == ["agent"] and len(arguments) == 3:
        raise SystemExit(0 if agent(arguments[1], arguments[2], int(options.get("port", 5830)))["passed"] else 1)
    if arguments[:1] == ["bodies"] and len(arguments) == 3:
        result = bodies(arguments[1], arguments[2], int(options.get("port", 5830)), float(options.get("megabytes", 1)))
        raise SystemExit(1 if "stopped" in result else 0)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
