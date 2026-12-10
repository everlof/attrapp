#!/usr/bin/env python3
"""What attrapp's network library reaches of an app's network besides URLSession's data tasks (TODO T48): a WKWebView,
a web socket, a background download, and HTTP/2 and HTTP/3 against public servers.

    web_device.py serve FOLDER [--port=5850]
                                            the servers on the Mac until stopped: the page and its parts over http on
                                            PORT, and a web socket echo server on PORT+2. Boots nothing
    web_device.py run LABEL FIXTURE [--port=5850] [--extensions=DYLIB]
                                            boot the lab's almost-empty device "SIMULACRUM NETWORK" with the services
                                            that start when asked for, turn the recording on, open FIXTURE's app (a build
                                            of experiments/network/web by `xctest_device.py build`) with the library in
                                            it as attrapp puts it there, and run its four parts after each change: none,
                                            answers by rule, `bad offline`, `kind offline loopback`; then once more with
                                            the library in every process the device starts (launchd's environment), to
                                            see whether that closes the gaps. With --extensions, a way between the
                                            two: DYLIB (network/web/attrapp-extensions.m, built) in the device's folder
                                            of libraries, which hands the app's libraries to the WebKit processes it
                                            starts through RunningBoard's launch context. What the app said, the archive, which
                                            processes had the library and which recorded go to evidence/LABEL; the
                                            device is shut down again

    web_device.py background LABEL FIXTURE [--port=5850]
                                            the same device and app: a background download with the recording on, and
                                            again with CFNetwork's preference for one process naming the app's pid,
                                            which nsurlsessiond reads; into evidence/LABEL, the device shut down again

    web_device.py sockets LABEL FIXTURE [--port=5850]
                                            the same device and app: its web socket with the recording on, as attrapp
                                            puts the library in, and again with each kind of rule for it. Whether `har`
                                            has the messages in the upgrade's entry, what each rule did, and which of
                                            URLSession's loaders the app's task was of; into evidence/LABEL, the device
                                            shut down again

A web view loads in WebKit's networking process (an ExtensionKit extension of the runtime), a background session in
nsurlsessiond, and a web socket in the app's own CFNetwork, which asks a URLProtocol for its opening (as `ws://…`, the
app's task being made from a request) and not for its messages. Which of them the library
reaches is read from the processes' own logs: the library says `attrapp-network: in …` where it is loaded, and CFNetwork
says `Starting HAR logging` where it records.
"""
import base64
import hashlib
import http.server
import json
import os
import pathlib
import plistlib
import socket
import socketserver
import subprocess
import sys
import threading
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import network_device as net                        # the recording, the rules, the kind, the device and its boot
xctest = net.xctest

ROOT = net.ROOT
DEVICE = net.DEVICE
PARTS = ("page", "socket", "background", "public")
NOTIFY = "dev.scratch.simulacrum.web."
LOADED = 'eventMessage CONTAINS "attrapp-network: in " OR eventMessage BEGINSWITH "attrapp-extensions: "'
# What nsurlsessiond and the app's CFNetwork said of a background session, kept for each way.
BACKGROUND_TALK = ('process == "nsurlsessiond" OR (process == "Web" AND subsystem == "com.apple.CFNetwork" AND '
                   '(messageType == error OR messageType == fault OR eventMessage CONTAINS[c] "background"))')
# Launch jobs that the background session needs on top of the tests' 25: nsurlsessiond carries it out.
EXTRA_JOBS = ("com.apple.nsurlsessiond",)
PUBLIC = dict(http2="https://www.apple.com/", http3="https://cloudflare-quic.com/")
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"        # RFC 6455's, for the handshake's answer


def say(*words):
    net.say(*words)


# The page and its parts.

def page_html(round_number):
    """The page: a style sheet, a picture and a script, each saying when it loaded or failed, and the script fetches
    data.json. When all four have said, the page tells the app through the message handler `done`."""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<script>
var said = {{round: {round_number}, document: "loaded"}};
function seen(part, what) {{
  said[part] = what;
  if (["css", "image", "script", "fetch"].every(function (each) {{ return each in said; }})) {{
    window.webkit.messageHandlers.done.postMessage(said);
  }}
}}
</script>
<link rel="stylesheet" href="style.css?round={round_number}" onload="seen('css', 'loaded')" onerror="seen('css', 'failed')">
</head><body><h1>Web, round {round_number}</h1>
<img src="pixel.png?round={round_number}" onload="seen('image', 'loaded ' + this.naturalWidth + 'x' + this.naturalHeight)" onerror="seen('image', 'failed')">
<script src="page.js?round={round_number}" onerror="seen('script', 'failed'); seen('fetch', 'not asked')"></script>
</body></html>
"""


SCRIPT = """seen("script", "ran");
fetch("data.json?round=" + said.round)
  .then(function (response) { return response.text().then(function (text) { seen("fetch", response.status + " " + text); }); })
  .catch(function (error) { seen("fetch", "failed " + error.message); });
"""
STYLE = "body { font: 15px -apple-system; background: rgb(250, 250, 240); }\n"
DOWNLOAD = b"downloaded from the Mac\n" + bytes(range(256)) * 64


class Page(net.Answers):
    """The page's parts under /web/, never cached; everything else as network_device's servers answer it."""
    record = None
    connections = set()

    def do_GET(self):
        path, _, query = self.path.partition("?")
        round_number = next((value for key, _, value in (pair.partition("=") for pair in query.split("&")) if key == "round"), "0")
        parts = {"/web/page.html": (page_html(int(round_number) if round_number.isdigit() else 0).encode(), "text/html; charset=utf-8"),
                 "/web/style.css": (STYLE.encode(), "text/css"), "/web/page.js": (SCRIPT.encode(), "text/javascript"),
                 "/web/pixel.png": (net.PIXEL, "image/png"), "/web/data.json": (json.dumps(dict(said="from the Mac")).encode(), "application/json"),
                 "/web/download.bin": (DOWNLOAD, "application/octet-stream")}
        if path not in parts:
            return super().do_GET()
        self.write_down(b"")
        body, kind = parts[path]
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


# The web socket echo server, from Python's standard library.

def accept_key(key):
    """The handshake's Sec-WebSocket-Accept for a client's Sec-WebSocket-Key (RFC 6455, 4.2.2)."""
    return base64.b64encode(hashlib.sha1((key.strip() + GUID).encode()).digest()).decode()


def frame(payload, opcode=1):
    """One unmasked frame from the server, final."""
    head = bytes([0x80 | opcode])
    if len(payload) < 126:
        head += bytes([len(payload)])
    elif len(payload) < 1 << 16:
        head += bytes([126]) + len(payload).to_bytes(2, "big")
    else:
        head += bytes([127]) + len(payload).to_bytes(8, "big")
    return head + payload


def read_frame(read):
    """One frame from a client: (opcode, payload), the payload unmasked. `read(n)` returns n bytes or fewer at the end."""
    first = read(2)
    if len(first) < 2:
        return None, b""
    opcode, masked, length = first[0] & 0x0F, first[1] & 0x80, first[1] & 0x7F
    if length == 126:
        length = int.from_bytes(read(2), "big")
    elif length == 127:
        length = int.from_bytes(read(8), "big")
    mask = read(4) if masked else b"\0\0\0\0"
    data = read(length)
    return opcode, bytes(byte ^ mask[index % 4] for index, byte in enumerate(data))


class Echo(socketserver.BaseRequestHandler):
    """Answers the handshake and echoes each text or binary frame; answers a ping and a close. At /talk it talks by
    itself instead (talk())."""
    record = None

    def handle(self):
        reader = self.request.makefile("rb")
        lines = []
        while True:
            line = reader.readline(65536)
            if not line or line in (b"\r\n", b"\n"):
                break
            lines.append(line.decode(errors="replace").strip())
        headers = {name.strip().lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
        self.write_down(dict(request=lines[:1], upgrade=headers.get("upgrade")))
        if "sec-websocket-key" not in headers:
            self.request.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
            return
        self.request.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                              f"Sec-WebSocket-Accept: {accept_key(headers['sec-websocket-key'])}\r\n\r\n").encode())
        if lines[0].split()[1:2] == ["/talk"]:
            return self.talk(reader)
        try:
            while True:
                opcode, payload = read_frame(reader.read)
                if opcode is None:
                    return
                if opcode in (1, 2):
                    self.write_down(dict(echoed=payload.decode(errors="replace")[:200]))
                    self.request.sendall(frame(payload, opcode))
                elif opcode == 9:
                    self.write_down(dict(pinged=len(payload)))
                    self.request.sendall(frame(payload, 10))
                elif opcode == 8:
                    self.request.sendall(frame(payload[:2], 8))
                    return
        except OSError:
            return

    def talk(self, reader):
        """A server that talks by itself, for a replay's timing and its close: "first" 0.4 s after the opening, then
        after the client's first message "second" 0.5 s later and "third" 0.3 s after that, and 0.3 s after that its
        close, 4001 "talked out"."""
        try:
            time.sleep(0.4)
            self.request.sendall(frame(b"first"))
            opcode, payload = read_frame(reader.read)
            while opcode in (9, 10):
                if opcode == 9:
                    self.request.sendall(frame(payload, 10))
                opcode, payload = read_frame(reader.read)
            if opcode not in (1, 2):
                return
            self.write_down(dict(talked=payload.decode(errors="replace")[:200]))
            for wait, said in ((0.5, b"second"), (0.3, b"third")):
                time.sleep(wait)
                self.request.sendall(frame(said))
            time.sleep(0.3)
            self.request.sendall(frame((4001).to_bytes(2, "big") + b"talked out", 8))
            read_frame(reader.read)                      # the client's close in answer
        except OSError:
            return

    def write_down(self, what):
        if self.record:
            with open(self.record, "a") as out:
                out.write(json.dumps(dict(at=time.time(), socket=what)) + "\n")


def serve(folder, port):
    """The page's server on PORT and the echo server on PORT+2, in threads of this process."""
    folder.mkdir(parents=True, exist_ok=True)
    Page.record = Echo.record = folder / "server.log"
    page = http.server.ThreadingHTTPServer(("127.0.0.1", port), Page)
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    echo = socketserver.ThreadingTCPServer(("127.0.0.1", port + 2), Echo)
    echo.daemon_threads = True
    for server in (page, echo):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    return dict(base=f"http://127.0.0.1:{port}", ws=f"ws://127.0.0.1:{port + 2}", servers=(page, echo))


# What came of each part.

def part_of(url):
    """Which part of the app a request in the archive belongs to, or None."""
    for marker, part in (("/web/page.html", "page"), ("/web/style.css", "page.css"), ("/web/pixel.png", "page.image"), ("/web/page.js", "page.script"),
                         ("/web/data.json", "page.fetch"), ("/echo", "socket"), ("/talk", "talk"), ("/web/download.bin", "background")):
        if marker in url:
            return part
    for part, address in PUBLIC.items():
        if url.split("?")[0] == address:
            return part
    return None


def entries_by_part(har):
    """The archive's entries, by part: who recorded each (the process), with which protocol, served by whom."""
    found = {}
    for entry in har["log"]["entries"]:
        part = part_of(entry["request"]["url"])
        if part:
            response = entry.get("response") or {}
            found.setdefault(part, []).append(dict(process=(entry.get("_process") or {}).get("name") or "attrapp", status=response.get("status"),
                                                   httpVersion=response.get("httpVersion"), forApp=entry.get("_sourceApplicationBundleIdentifier"),
                                                   served=entry.get("_served"), rule=(entry.get("_attrapp") or {}).get("kind")))
    return found


def loaded_in(udid, seconds):
    """The processes that said the library was loaded in them, and the processes where CFNetwork said it records or
    asked whether it may, in the last SECONDS: {"name pid": {"library": [what it said], "cfnetwork": [...]}}."""
    found = {}
    for predicate, key in ((LOADED, "library"), (net.TALK, "cfnetwork")):
        shown = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(seconds)}s", "--style", "ndjson", "--info", "--debug", "--predicate", predicate,
                              limit=600)
        for line in shown.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            name = f"{event.get('processImagePath', '').rsplit('/', 1)[-1]} {event.get('processID')}"
            words = event.get("eventMessage", "")[:160]
            listed = found.setdefault(name, dict(library=[], cfnetwork=[]))[key]
            if words not in listed:
                listed.append(words)
    return found


def verdict(part, step, said, by_part, answered_urls):
    """Whether one change reached one part, as far as what the app said and the archive show: True, False or None for
    not known. `step` is answered, bad-offline or kind-offline; `said` the app's report of that part in that step."""
    said = said or {}
    if step in ("bad-offline", "kind-offline"):
        if part == "page":
            return said.get("document", "").startswith("failed") or said.get("fetch", "").startswith("failed") if said else None
        if part in ("http2", "http3"):
            return str(said.get(part, "")).startswith("failed") if said else None
        if part == "socket":
            return "failed" in str(said.get("socket", "")) if said else None
        if part == "background":
            return str(said.get("background", "")).startswith("failed") if said else False
    if step == "answered":
        if part == "page":
            return "a rule" in str(said.get("fetch", "")) if said else None
        if part == "socket":
            return "failed" in str(said.get("socket", "")) if said else None
        if part == "background":
            return "a rule" in str(said.get("begins", "")) if said else False
        if part in ("http2", "http3"):
            return any(url.split("?")[0] == PUBLIC[part] for url in answered_urls)
    return None


def table(steps):
    """recorded / answered by rules / offline by kind for each part, from the steps of one way (as attrapp puts the
    library in, or with it in every process)."""
    named = {each["step"]: each for each in steps}
    rows = {}
    for part in ("page", "page.fetch", "socket", "background", "http2", "http3"):
        base_part = part.split(".")[0]
        first = named.get("as-it-is") or {}
        recorded = [entry["process"] for entry in (first.get("archive") or {}).get(part, []) if entry.get("served") in ("server", "cache")]
        if base_part == "page" and part == "page":
            recorded = [entry["process"] for each in ("page", "page.css", "page.image", "page.script")
                        for entry in (first.get("archive") or {}).get(each, []) if entry.get("served") in ("server", "cache")]
        report = lambda step: ((named.get(step) or {}).get("app") or {}).get("public" if base_part in ("http2", "http3") else base_part)
        answered_urls = [entry.get("url", "") for entry in (named.get("answered") or {}).get("ruleAnswered", [])]
        rows[part] = dict(recorded=sorted(set(recorded)) or False,
                          answered=verdict(base_part if part != "page.fetch" else "page", "answered", report("answered"), None, answered_urls),
                          badOffline=verdict(base_part if part != "page.fetch" else "page", "bad-offline", report("bad-offline"), None, answered_urls),
                          kindOffline=verdict(base_part if part != "page.fetch" else "page", "kind-offline", report("kind-offline"), None, answered_urls))
    return rows


# The journey.

def said(udid, bundle):
    try:
        return json.loads((net.container(udid, bundle) / "Documents/web.json").read_text())
    except (OSError, ValueError, RuntimeError):
        return None


def run(label, fixture, port, extensions=None):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = net.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    servers, home = serve(out, port), net.folder(udid)
    base, ws = servers["base"], servers["ws"]
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), servers=dict(base=base, ws=ws), weights={}, ways={})
    before, began = set(xctest.tool.processes()), time.time()

    def launch():
        (net.container(udid, bundle) / "Documents/web.json").unlink(missing_ok=True)   # a new process counts its rounds from 1
        launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, "-base", base, "-ws", ws, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert net.until(lambda: "ready" in (said(udid, bundle) or {}), 90), "the app wrote nothing"
        return launched.stdout.strip()

    def step(way, name, change, limit=60):
        """One change, then all four parts at once, and what each came to, what was recorded and who had the library."""
        if change:
            change()
        now = said(udid, bundle) or {}
        last = {part: (now.get(part) or {}).get("round", 0) for part in PARTS}
        asked = time.time()
        for part in PARTS:
            xctest.simctl("spawn", udid, "notifyutil", "-p", NOTIFY + part, limit=60)
        net.until(lambda: all(((said(udid, bundle) or {}).get(part) or {}).get("round", 0) > last[part] for part in PARTS), limit)
        now = said(udid, bundle) or {}
        app_said = {part: now.get(part) for part in PARTS if (now.get(part) or {}).get("round", 0) > last[part]}
        # CFNetwork writes its entries as each load ends; the log may take a moment more.
        net.until(lambda: net.archive(udid, f"{int(time.time() - asked) + 30}s", None, since=asked)[0]["log"]["entries"], 20, step=2)
        har, lines = net.archive(udid, f"{int(time.time() - asked) + 30}s", None, since=asked)
        (out / f"{way}-{name}.har").write_text(json.dumps(har, indent=1) + "\n")
        xctest.simctl("io", udid, "screenshot", str(out / f"{way}-{name}.png"), limit=60)
        entry = dict(step=name, rules=net.rules(home)[0], kind=net.kind(udid)["kind"], seconds=round(time.time() - asked, 1), app=app_said,
                     archive=entries_by_part(har), logLines=lines,
                     ruleAnswered=[dict(url=each["request"]["url"], rule=(each.get("_attrapp") or {}).get("kind"))
                                   for each in net.answered(home, f"{int(time.time() - asked) + 30}s") if net.started(each) >= asked],
                     loadedIn=loaded_in(udid, time.time() - began + 30), picture=f"{way}-{name}.png")
        result["ways"][way]["steps"].append(entry)
        say(f"{way} {name}: {json.dumps(app_said)[:900]}")
        say(f"   recorded: {sorted((part, sorted({each['process'] for each in rows})) for part, rows in entry['archive'].items())}")
        return entry

    def rounds(way):
        """The four changes, each followed by a round of the four parts."""
        result["ways"][way] = dict(steps=[])
        asked = time.time()
        step(way, "as-it-is", None)
        talk = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(time.time() - asked) + 30}s", "--style", "compact", "--info", "--debug",
                             "--predicate", BACKGROUND_TALK, limit=600)
        (out / f"{way}-background-log.txt").write_text(talk.stdout[-3_000_000:])
        step(way, "answered", lambda: (net.clear(home), net.answer(home, "*/web/data.json*", body=json.dumps(dict(said="from a rule"))),
                                       net.answer(home, "*/web/download.bin*", body="answered by a rule"),
                                       net.answer(home, PUBLIC["http2"], body="answered by a rule"),
                                       net.answer(home, PUBLIC["http3"], body="answered by a rule"),
                                       net.bad(home, "offline", "*/echo")))
        step(way, "bad-offline", lambda: (net.clear(home), net.bad(home, "offline")))
        step(way, "kind-offline", lambda: (net.clear(home), net.kind(udid, ["offline", "loopback"])), limit=45)
        net.kind(udid, ["none"])
        result["ways"][way]["table"] = table(result["ways"][way]["steps"])
        say(f"{way}: {json.dumps(result['ways'][way]['table'])}")

    try:
        # The services that start only when they are asked for are on, as in a device that the stand-in makes light:
        # nsurlsessiond for the background session and what WebKit's extensions ask for.
        xctest.boot_empty(udid, [*xctest.TEST_JOBS, *EXTRA_JOBS], out, lazy="services")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        (net.container(udid, bundle) / "Documents/web.json").unlink(missing_ok=True)
        net.clear(home)
        (home / "answered.ndjson").unlink(missing_ok=True)
        net.kind(udid, ["none"])
        result["on"] = net.command(udid, "on")
        result["launched"] = launch()
        rounds("as-attrapp-puts-it")
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        result["processes"] = result["weights"]["withTheApp"]["inTheDevice"]
        gone = lambda: not any(row["name"].startswith("com.apple.WebKit") for row in xctest.tool.weigh(udid)["inTheDevice"])

        if extensions:
            # The targeted way: the app's libraries handed to the WebKit processes it starts, through RunningBoard's
            # launch context (network/web/attrapp-extensions.m), by a second library in the device's folder.
            result["extensions"] = dict(library=str(extensions), inserted=xctest.insert(udid, extensions))
            xctest.simctl("terminate", udid, bundle, limit=60)
            result["webKitGoneBeforeTheHook"] = net.until(gone, 60, step=3)
            result["relaunchedWithTheHook"] = launch()
            rounds("launch-context")
            result["weights"]["withTheHook"] = xctest.weight(udid, before)

        # The cheapest way into the other processes: the library in launchd's environment of the device, so that every
        # process it starts from now on has it, WebKit's extensions and nsurlsessiond among them. Both are started again.
        link = xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / net.LIBRARY
        result["setenv"] = xctest.simctl("spawn", udid, "launchctl", "setenv", "DYLD_INSERT_LIBRARIES", str(link), limit=60).returncode
        xctest.simctl("terminate", udid, bundle, limit=60)
        result["webKitGoneAfterTheApp"] = net.until(gone, 60, step=3)
        kicked = xctest.simctl("spawn", udid, "launchctl", "kickstart", "-k", "system/com.apple.nsurlsessiond", limit=60)
        result["nsurlsessiondKicked"] = dict(exit=kicked.returncode, said=(kicked.stderr or kicked.stdout).strip()[:200])
        result["relaunched"] = launch()
        rounds("in-every-process")
        result["unsetenv"] = xctest.simctl("spawn", udid, "launchctl", "unsetenv", "DYLD_INSERT_LIBRARIES", limit=60).returncode
        result["weights"]["inEveryProcess"] = xctest.weight(udid, before)
        net.clear(home)
        net.record(udid, False)
        result["serverSaw"] = [json.loads(line) for line in (out / "server.log").read_text().splitlines()] if (out / "server.log").exists() else []
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for server in servers["servers"]:
            server.shutdown()
            server.server_close()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        if extensions:                               # the hook is this journey's, not the device's
            (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / pathlib.Path(extensions).name).unlink(missing_ok=True)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def for_pid(udid, pid, minutes=60):
    """CFNetwork's own preference for recording one process's loads in the processes that load for it: a daemon that
    holds com.apple.private.cfnetwork.har-capture-delegation (nsurlsessiond does) reads har-capture-pid-specific and
    har-capture-pid-date, and records the loads it makes for that pid (readHARPreference and HARLoggingEnabled(int),
    read on 9 December 2026)."""
    until_then = time.strftime("%Y-%m-%d %H:%M:%S +0000", time.gmtime(time.time() + minutes * 60))
    for key, *value in (("har-capture-pid-specific", "-int", str(int(pid))), ("har-capture-pid-date", "-date", until_then)):
        done = xctest.simctl("spawn", udid, "defaults", "write", net.DOMAIN, key, *value, limit=60)
        if done.returncode:
            raise RuntimeError(f"defaults write in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
    xctest.simctl("spawn", udid, "notifyutil", "-p", net.UPDATE, limit=60)
    return dict(pid=int(pid), until=until_then)


def background(label, fixture, port):
    """Whether nsurlsessiond records an app's background download once CFNetwork's preference names the app's pid: a
    round of the four parts with the recording on as `on` turns it on, and another with the pid named as well."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = net.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    servers, home = serve(out, port), net.folder(udid)
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), rounds=[])
    before, began = set(xctest.tool.processes()), time.time()

    def one_round(name):
        now = said(udid, bundle) or {}
        last = (now.get("background") or {}).get("round", 0)
        asked = time.time()
        xctest.simctl("spawn", udid, "notifyutil", "-p", NOTIFY + "background", limit=60)
        net.until(lambda: ((said(udid, bundle) or {}).get("background") or {}).get("round", 0) > last, 60)
        net.until(lambda: any(part_of(each["request"]["url"]) == "background"
                              for each in net.archive(udid, f"{int(time.time() - asked) + 30}s", None, since=asked)[0]["log"]["entries"]), 20, step=2)
        har, _ = net.archive(udid, f"{int(time.time() - asked) + 30}s", None, since=asked)
        (out / f"{name}.har").write_text(json.dumps(har, indent=1) + "\n")
        found = entries_by_part(har).get("background", [])
        result["rounds"].append(dict(round=name, app=(said(udid, bundle) or {}).get("background"), recorded=found))
        say(f"{name}: the app said {(said(udid, bundle) or {}).get('background', {}).get('background')}; recorded {found}")

    try:
        xctest.boot_empty(udid, [*xctest.TEST_JOBS, *EXTRA_JOBS], out, lazy="services")
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        net.clear(home)
        result["on"] = net.command(udid, "on")
        (net.container(udid, bundle) / "Documents/web.json").unlink(missing_ok=True)
        launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, "-base", servers["base"], "-ws", servers["ws"], limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert net.until(lambda: "ready" in (said(udid, bundle) or {}), 90), "the app wrote nothing"
        pid = (said(udid, bundle) or {})["ready"]["pid"]
        one_round("recording-on")
        result["forPid"] = for_pid(udid, pid)
        one_round("pid-named")
        talk = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(time.time() - began) + 30}s", "--style", "compact", "--info", "--debug",
                             "--predicate", net.TALK, limit=600)
        (out / "har-talk.txt").write_text(talk.stdout[-2_000_000:])
        result["passed"] = bool(result["rounds"][-1]["recorded"]) and not result["rounds"][0]["recorded"]
        xctest.simctl("spawn", udid, "defaults", "delete", net.DOMAIN, "har-capture-pid-specific", limit=60)
        xctest.simctl("spawn", udid, "defaults", "delete", net.DOMAIN, "har-capture-pid-date", limit=60)
        net.record(udid, False)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for server in servers["servers"]:
            server.shutdown()
            server.server_close()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result.setdefault("passed", False)
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; evidence/{label}/result.json")
    return result


SOCKETS_SAID = 'eventMessage BEGINSWITH "attrapp-network: "'


def sockets(label, fixture, port):
    """The app's web socket, sent a line and read its echo, with the recording on: whether the library wrote its
    messages down and `har` puts them into the entry of its upgrade, and what each kind of rule for it did: fail, answer
    and play, the last with the echo server gone, so that what the app reads is what the recording says the server
    sent. Which loader's task it was is what the library says once in the device's log. Then a web socket to a server
    that talks by itself and closes it, recorded and played back with the server gone: the server's messages as long
    after the opening and the app's line as they came, and its close."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    app = net.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    servers, home = serve(out, port), net.folder(udid)
    result = dict(label=label, fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), library=str(net.newest().relative_to(ROOT)), rounds=[])
    began = time.time()

    def one_round(name):
        last = ((said(udid, bundle) or {}).get("socket") or {}).get("round", 0)
        asked = time.time()
        window = lambda: f"{int(time.time() - asked) + 30}s"
        xctest.simctl("spawn", udid, "notifyutil", "-p", NOTIFY + "socket", limit=60)
        net.until(lambda: ((said(udid, bundle) or {}).get("socket") or {}).get("round", 0) > last, 60)
        net.until(lambda: any(part_of(each["request"]["url"]) == "socket" for each in net.archive(udid, window(), bundle, since=asked)[0]["log"]["entries"]),
                  20, step=2)
        har, _ = net.archive(udid, window(), bundle, since=asked)
        (out / f"{name}.har").write_text(json.dumps(har, indent=1) + "\n")
        entries = [dict(url=each["request"]["url"], status=(each.get("response") or {}).get("status"), taskUUID=each.get("_taskUUID"),
                        served=each.get("_served"), rule=(each.get("_attrapp") or {}).get("kind"), messages=each.get("_webSocketMessages"))
                   for each in har["log"]["entries"] if part_of(each["request"]["url"]) == "socket"]
        app_said = (said(udid, bundle) or {}).get("socket") or {}
        result["rounds"].append(dict(round=name, rules=net.rules(home)[0], app=app_said, entries=entries))
        say(f"{name}: the app said {json.dumps(app_said)}; the archive has {json.dumps(entries)[:1500]}")
        return app_said, entries

    def talk_round(name):
        """The app's web socket to the server that talks by itself (Echo.talk), and the archive of its round."""
        last = ((said(udid, bundle) or {}).get("talk") or {}).get("round", 0)
        asked = time.time()
        window = lambda: f"{int(time.time() - asked) + 30}s"
        xctest.simctl("spawn", udid, "notifyutil", "-p", NOTIFY + "talk", limit=60)
        net.until(lambda: ((said(udid, bundle) or {}).get("talk") or {}).get("round", 0) > last, 60)
        net.until(lambda: any(part_of(each["request"]["url"]) == "talk" and each.get("_webSocketMessages")
                              for each in net.archive(udid, window(), bundle, since=asked)[0]["log"]["entries"]), 20, step=2)
        har, _ = net.archive(udid, window(), bundle, since=asked)
        (out / f"{name}.har").write_text(json.dumps(har, indent=1) + "\n")
        entries = [dict(status=(each.get("response") or {}).get("status"), started=each.get("startedDateTime"), time=each.get("time"),
                        served=each.get("_served"), messages=each.get("_webSocketMessages"))
                   for each in har["log"]["entries"] if part_of(each["request"]["url"]) == "talk"]
        app_said = (said(udid, bundle) or {}).get("talk") or {}
        result["rounds"].append(dict(round=name, rules=net.rules(home)[0], app=app_said, entries=entries))
        say(f"{name}: the app said {json.dumps(app_said)}; the archive has {json.dumps(entries)[:1500]}")
        return app_said, entries

    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, lazy="services")
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        net.clear(home)
        (home / "sockets.ndjson").unlink(missing_ok=True)
        result["on"] = net.command(udid, "on")
        (net.container(udid, bundle) / "Documents/web.json").unlink(missing_ok=True)
        launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, "-base", servers["base"], "-ws", servers["ws"], limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        assert net.until(lambda: "ready" in (said(udid, bundle) or {}), 90), "the app wrote nothing"
        app_said, entries = one_round("recorded")
        line = app_said.get("socket", "").removeprefix("echo ")
        messages = [(each.get("type"), each.get("opcode"), each.get("data")) for each in (entries[0].get("messages") or [])] if len(entries) == 1 else None
        result["recorded"] = dict(echoed=app_said.get("socket", "").startswith("echo hello"), upgrade=[each["status"] for each in entries],
                                  messages=messages == [("send", 1, line), ("receive", 1, line), ("send", 8, "")])
        # A server that talks by itself: recorded now, with its timing and its close, and played back below once the
        # echo server has gone.
        talked, talk_entries = talk_round("talk-recorded")
        # What a rule does to it: no connection; a server that will not open it; the recording played back as the whole
        # network with the echo server gone, whose server in the app says what the echo server said then, not what an
        # echo of this round's line would be.
        def played_alone():
            echo = servers["servers"][1]
            echo.shutdown()
            echo.server_close()
            net.play(home, out / "recorded.har", only=True)

        def played(came, found):
            heard = [(each.get("type"), each.get("opcode"), each.get("data")) for each in (found[0].get("messages") or [])] if len(found) == 1 else None
            return (came.get("socket") == f"echo {line}" and came.get("upgrade") == 101 and found[0]["served"] == "rule"
                    and heard == [("send", 1, f"hello {came.get('round')}"), ("receive", 1, line), ("send", 8, "")])

        changes = (("offline-by-rule", lambda: net.bad(home, "offline", "*/echo"), lambda came, found: came.get("socket") == "send failed -1009"),
                   ("answered-by-rule", lambda: net.answer(home, "*/echo", status=503, body="not now"),
                    lambda came, found: came.get("upgrade") == 503 and "failed" in came.get("socket", "")),
                   ("played-back-alone", played_alone, played))
        result["rules"] = {}
        for name, change, expected in changes:
            net.clear(home)
            change()
            app_said, entries = one_round(name)
            result["rules"][name] = dict(app=app_said.get("socket"), upgrade=app_said.get("upgrade"), asExpected=expected(app_said, entries),
                                         archive=[(each["status"], each["served"], each["rule"]) for each in entries])
        net.clear(home)
        net.play(home, out / "talk-recorded.har", only=True)
        replayed, replay_entries = talk_round("talk-played")
        net.clear(home)
        gaps = lambda came: ([came["got"][0]["at"]] + [each["at"] - came["sentAt"] for each in came["got"][1:]]
                             if len(came.get("got", [])) == 3 and came.get("sentAt", -1) >= 0 else [])
        heard = lambda found: [(each.get("type"), each.get("opcode"), each.get("data")) for each in (found[0].get("messages") or [])] if found else None
        result["talk"] = dict(recorded=gaps(talked), played=gaps(replayed), close=[(came.get("closeCode"), came.get("closeReason")) for came in (talked, replayed)],
                              messages=heard(talk_entries), playedBy=[each.get("served") for each in replay_entries])
        result["talk"]["asExpected"] = ([each.get("data") for each in talked.get("got", [])] == ["first", "second", "third"]
                                        and heard(talk_entries) == [("receive", 1, "first"), ("send", 1, "hello, talker"), ("receive", 1, "second"),
                                                                    ("receive", 1, "third"), ("receive", 8, "talked out")]
                                        and len(result["talk"]["played"]) == 3 == len(result["talk"]["recorded"])
                                        and all(abs(a - b) <= 0.25 for a, b in zip(result["talk"]["played"], result["talk"]["recorded"]))
                                        and result["talk"]["close"] == [(4001, "talked out")] * 2)
        say(f"talk: {json.dumps(result['talk'])}")
        shown = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(time.time() - began) + 30}s", "--style", "ndjson", "--info", "--debug",
                              "--predicate", SOCKETS_SAID, limit=600)
        # What the library said in the app: where it is, each reading of the rules, whether a web socket's opening
        # request came to it, and which loader's web sockets it wrote down.
        said_lines = [json.loads(line) for line in shown.stdout.splitlines() if line.startswith("{") and "eventMessage" in line]
        result["librarySaid"] = [f"{each.get('timestamp', '')[11:23]} {each.get('eventMessage', '')[:300]}" for each in said_lines
                                 if each.get("processImagePath", "").endswith("/Web")][:60]
        result["loaders"] = sorted({each["eventMessage"][:300] for each in said_lines if "messages of web sockets of" in each.get("eventMessage", "")})
        result["openingAsked"] = any("opening request comes to the library" in each.get("eventMessage", "") for each in said_lines)
        for name in ("sockets.ndjson", "answered.ndjson"):
            if (home / name).exists():
                (out / name).write_text((home / name).read_text())
        net.record(udid, False)
        result["passed"] = (all(result["recorded"].values()) and result["recorded"]["upgrade"] == [101] and bool(result["loaders"])
                            and all(each["asExpected"] for each in result["rules"].values()) and result["talk"]["asExpected"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        for server in servers["servers"]:
            server.shutdown()
            server.server_close()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        result.setdefault("passed", False)
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; evidence/{label}/result.json")
    return result


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if arguments[:1] == ["serve"] and len(arguments) == 2:
        servers = serve(pathlib.Path(arguments[1]), int(options.get("port", 5850)))
        print(json.dumps({key: value for key, value in servers.items() if key != "servers"}), flush=True)
        threading.Event().wait()
    if arguments[:1] == ["run"] and len(arguments) == 3:
        result = run(arguments[1], arguments[2], int(options.get("port", 5850)), options.get("extensions"))
        raise SystemExit(1 if "stopped" in result else 0)
    if arguments[:1] == ["background"] and len(arguments) == 3:
        raise SystemExit(0 if background(arguments[1], arguments[2], int(options.get("port", 5850)))["passed"] else 1)
    if arguments[:1] == ["sockets"] and len(arguments) == 3:
        raise SystemExit(0 if sockets(arguments[1], arguments[2], int(options.get("port", 5850)))["passed"] else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
