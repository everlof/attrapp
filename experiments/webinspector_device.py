#!/usr/bin/env python3
"""WebKit's own Web Inspector as attrapp's way into what a WKWebView loads (TODO T48): every load of an inspectable page
recorded with its body, and answered by attrapp's network rules, from a host on the Mac through the device's
webinspectord, with no certificate and nothing in WebKit's networking process.

    webinspector_device.py build LABEL      the library that makes an app's web views inspectable
                                            (experiments/network/web/attrapp-inspectable.m), built for the iOS Simulator,
                                            into build/webinspector-LABEL. Boots nothing
    webinspector_device.py list DEVICE      what the device's webinspectord shows: each application with its inspectable
                                            pages, as JSON. Boots nothing
    webinspector_device.py host DEVICE [--app=BUNDLE] [--seconds=N] [--out=FOLDER] [--hold=S] [--megabytes=M]
                               [--errors=inspector] [--log]
                                            the host: attaches to every inspectable page of every app (or of BUNDLE) as
                                            it appears, records what each loads and answers it by the device's network
                                            rules and kind, until stopped or for N seconds. Each load is a line of
                                            web.ndjson in the device's folder for the network; the archive goes to
                                            FOLDER/web.har, or to stdout at the end. --hold asks the library to hold each
                                            web view's first navigation, up to S seconds, until the host is ready (apps
                                            opened from then on); bodies are kept up to M megabytes (1); --errors=inspector
                                            fails every request by the inspector rather than by CFNetwork; --log keeps
                                            every message of the relay, in FOLDER/protocol.json. Boots nothing
    webinspector_device.py up LABEL         boot the lab's almost-empty device "SIMULACRUM WEB" with the services that
                                            start when asked for (webinspectord is one), and leave it up for trying things
                                            by hand; evidence/LABEL keeps the boot
    webinspector_device.py down             shut that device down again
    webinspector_device.py run LABEL FIXTURE LIBRARY [--port=5860]
                                            the journey: boot "SIMULACRUM WEB", open FIXTURE's app Web (a build of
                                            experiments/network/web) as it is and then with build LIBRARY's library in it,
                                            and with the host attached record its page and answer the page's parts by each
                                            kind of rule; what the page and the app's navigation delegate were told, the
                                            archive, the host's protocol log and the device's weight go to evidence/LABEL;
                                            the device is shut down again
    webinspector_device.py first LABEL FIXTURE LIBRARY [--port=5860] [--times=10]
                                            the first load: the app is opened TIMES times for each way and asked for its
                                            page as soon as it is ready, with the host running before the app or started
                                            only once the page is asked for, each with and without the library's hold;
                                            how often the host saw the page's own request, and what the hold cost; into
                                            evidence/LABEL, the device shut down again
    webinspector_device.py https LABEL FIXTURE LIBRARY [--port=5860] [--address=https://example.com/]
                                            a page over https from a public server, with no certificate in the device:
                                            the fixture's web view sent there through the host, recorded, answered by a
                                            rule, failed by rules and cut by the kind, and what the page then showed; into
                                            evidence/LABEL, the device shut down again. Needs the Mac online
    webinspector_device.py app LABEL        the app First (experiments/network/web/first), which asks for its page as it
                                            starts, built for the iOS Simulator into build/webinspector-app-LABEL. Boots
                                            nothing
    webinspector_device.py atlaunch LABEL APP LIBRARY [--port=5860] [--times=10] [--ways=A,B] [--delegates=A,B]
                                            the first load of an app that asks for its page as it starts: First (build
                                            APP) with no navigation delegate, with one that decides only responses and
                                            with one that decides actions, opened TIMES times for each with the host
                                            running before it, started once simctl says it runs or a second after the
                                            web view was made, with and without the library's hold, and with no host:
                                            the hold file taken away as the app asks for its page, taken away while it
                                            waits, left behind, or left behind naming a host that has ended; --ways
                                            and --delegates name some of them; into
                                            evidence/LABEL, the device shut down again
    webinspector_device.py cost LABEL FIXTURE LIBRARY [--port=5860] [--rounds=10]
                                            what the host costs: `host` run as a process of its own beside the fixture,
                                            its memory and webinspectord's, and the page's chain of loads with no host,
                                            with the host recording and with every request stopped at the host; and
                                            whether the host leaves nothing behind when it ends; into evidence/LABEL, the
                                            device shut down again

How it talks. A booted device's webinspectord listens on a Unix socket on the Mac, which the device's launchd_sim makes
(`com.apple.webinspectord_sim.socket`, named in launchd's environment as RWI_LISTEN_SOCKET). Each message is a 4-byte
big-endian length and a binary property list {__selector, __argument}: the relay protocol Safari speaks
(-[RWIRelay _rpc_…] in the runtime's WebInspector.framework). A page is a target of type web-page; the Network domain
belongs to the page targets inside it, which are reached through Target.sendMessageToTarget and answer through
Target.dispatchMessageFromTarget.

Nothing here runs a tool of the Mac's but simctl, the clang that builds the library and First, and codesign for First.
"""
import base64
import ctypes
import ctypes.util
import datetime
import http.client
import ipaddress
import itertools
import json
import os
import pathlib
import plistlib
import re
import resource
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import network_device as net                        # the rules, the kind, the archive's shape, the device's folders
import web_device as web                            # the fixture Web's page and its servers
xctest = net.xctest

ROOT = net.ROOT
DEVICE = "SIMULACRUM WEB"
LIBRARY = "attrapp-inspectable.dylib"
SOURCE = HERE / "network" / "web" / "attrapp-inspectable.m"
SOCKET_NAME = "com.apple.webinspectord_sim.socket"
SOCKET_VARIABLE = "RWI_LISTEN_SOCKET"


def say(*words):
    net.say(*words)


# The relay protocol: frames and messages.

def encode(selector, argument):
    """One message as webinspectord reads it: the length of a binary property list, big-endian in four bytes, and the
    list, {__selector, __argument}."""
    body = plistlib.dumps({"__selector": selector, "__argument": argument}, fmt=plistlib.FMT_BINARY)
    return len(body).to_bytes(4, "big") + body


class Frames:
    """Messages out of a stream of bytes, however the bytes are cut."""

    def __init__(self):
        self.buffer = b""

    def feed(self, data):
        self.buffer += data
        messages = []
        while len(self.buffer) >= 4:
            length = int.from_bytes(self.buffer[:4], "big")
            if len(self.buffer) < 4 + length:
                break
            body, self.buffer = self.buffer[4:4 + length], self.buffer[4 + length:]
            messages.append(plistlib.loads(body))
        return messages


def report_identifier(connection):
    return "_rpc_reportIdentifier:", {"WIRConnectionIdentifierKey": connection}


def get_connected_applications(connection):
    return "_rpc_getConnectedApplications:", {"WIRConnectionIdentifierKey": connection}


def get_listing(connection, app):
    return "_rpc_forwardGetListing:", {"WIRConnectionIdentifierKey": connection, "WIRApplicationIdentifierKey": app}


def socket_setup(connection, app, page, sender, pause=False):
    """Attaches the sender to a page, as a debugger does; the page's inspector answers to the sender."""
    return "_rpc_forwardSocketSetup:", {"WIRConnectionIdentifierKey": connection, "WIRApplicationIdentifierKey": app, "WIRPageIdentifierKey": page,
                                        "WIRSenderKey": sender, "WIRAutomaticallyPause": bool(pause), "WIRMessageDataTypeChunkSupportedKey": 0}


def socket_data(connection, app, page, sender, message):
    """One protocol message for the page, JSON in the bytes of WIRSocketDataKey."""
    return "_rpc_forwardSocketData:", {"WIRConnectionIdentifierKey": connection, "WIRApplicationIdentifierKey": app, "WIRPageIdentifierKey": page,
                                       "WIRSenderKey": sender, "WIRSocketDataKey": json.dumps(message, separators=(",", ":")).encode()}


def did_close(connection, app, page, sender):
    return "_rpc_forwardDidClose:", {"WIRConnectionIdentifierKey": connection, "WIRApplicationIdentifierKey": app, "WIRPageIdentifierKey": page,
                                     "WIRSenderKey": sender}


def to_target(target, message, outer):
    """A message for a page target inside a web page, wrapped as the Target domain carries it."""
    return {"id": outer, "method": "Target.sendMessageToTarget", "params": {"targetId": target, "message": json.dumps(message, separators=(",", ":"))}}


def from_target(message):
    """(target, message) for what a page target said through the Target domain, or None for anything else."""
    if message.get("method") != "Target.dispatchMessageFromTarget":
        return None
    params = message.get("params") or {}
    return params.get("targetId"), json.loads(params.get("message") or "{}")


def pages(listing):
    """The web pages of an application's listing, by their number: {page: {type, url, title, attached}}. A JSContext or
    a service worker is listed too, with its own type."""
    found = {}
    for key, page in (listing or {}).items():
        number = page.get("WIRPageIdentifierKey", key)
        found[int(number)] = dict(type=page.get("WIRTypeKey"), url=page.get("WIRURLKey"), title=page.get("WIRTitleKey"),
                                  attached=page.get("WIRConnectionIdentifierKey"), name=page.get("WIROverrideNameKey"))
    return found


def application(details):
    """What the relay says of one application, in fewer words. webinspectord names an app `process-NAME` when it cannot
    tell its bundle identifier, as for an app built with no Xcode (First, webinspector-up-2): the bundle identifier is
    then the one of the app whose executable the process runs, read on the Mac."""
    pid = pid_of(details.get("WIRApplicationIdentifierKey"))
    named = details.get("WIRApplicationBundleIdentifierKey")
    bundle = (bundle_of(pid) or named) if pid and (not named or str(named).startswith("process-")) else named
    return dict(id=details.get("WIRApplicationIdentifierKey"), bundle=bundle, name=details.get("WIRApplicationNameKey"),
                proxy=details.get("WIRIsApplicationProxyKey"), active=details.get("WIRIsApplicationActiveKey"),
                ready=details.get("WIRIsApplicationReadyKey"), host=details.get("WIRHostApplicationIdentifierKey"), pid=pid,
                **({"namedByWebinspectord": named} if named != bundle else {}))


def executable_of(pid):
    """The path of the executable a process runs, from the Mac's kernel (a device's processes are the Mac's), or None."""
    try:
        libproc = ctypes.CDLL(ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib")
        path = ctypes.create_string_buffer(4096)
        if libproc.proc_pidpath(int(pid), path, ctypes.sizeof(path)) <= 0:
            return None
        return pathlib.Path(path.value.decode())
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def bundle_of(pid):
    """The bundle identifier of the app whose executable a process runs, or None."""
    executable = executable_of(pid)
    for folder in (executable.parents if executable else ()):
        if folder.suffix == ".app":
            try:
                return plistlib.loads((folder / "Info.plist").read_bytes()).get("CFBundleIdentifier")
            except (OSError, ValueError, plistlib.InvalidFileException):
                return None
    return None


def pid_of(identifier):
    """An application's pid from its relay identifier, PID:1234."""
    found = re.fullmatch(r"PID:(\d+)", str(identifier or ""))
    return int(found.group(1)) if found else None


def readable(value):
    """A message as the log keeps it: JSON's bytes as text, an icon as its length."""
    if isinstance(value, dict):
        return {key: readable(each) for key, each in value.items()}
    if isinstance(value, bytes):
        try:
            return value.decode() if len(value) < 1 << 20 and not value.startswith(b"\x89PNG") else f"<{len(value)} bytes>"
        except UnicodeDecodeError:
            return f"<{len(value)} bytes>"
    return value


def socket_path(udid):
    """Where a booted device's webinspectord listens on the Mac: launchd_sim's socket, named in its environment."""
    found = xctest.simctl("getenv", udid, SOCKET_VARIABLE, limit=60)
    path = found.stdout.strip()
    if found.returncode == 0 and path.endswith(SOCKET_NAME):
        return path
    raise RuntimeError(f"the device has no {SOCKET_VARIABLE} ({(found.stderr or found.stdout).strip()[:200]}); is it booted?")


# The relay client.

class Relay:
    """A connection to the device's webinspectord, as a debugger: the applications and their pages as the relay
    reports them, and the pages attached to. Every message both ways is kept in `log`, with the time."""

    def __init__(self, path, log=None, on_application=None, on_listing=None, on_gone=None, on_closed=None):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.connect(path)
        self.connection = str(uuid.uuid4()).upper()
        self.applications, self.listings, self.sessions = {}, {}, {}
        self.changed = threading.Condition()
        self.log, self.closed, self.lock = log, False, threading.Lock()
        # Told of each application as the relay reports it (relay, details), of each listing of pages (relay, app,
        # pages) and of an application that went away (relay, app); called on the reader's thread, so they must not wait
        # for an answer. `on_closed(relay)` is told once the connection has ended, from either side.
        self.on_application, self.on_listing, self.on_gone, self.on_closed = on_application, on_listing, on_gone, on_closed
        self.began = time.time()
        threading.Thread(target=self.read, daemon=True).start()
        self.send(*report_identifier(self.connection))

    def note(self, way, selector, argument):
        if self.log is not None:
            self.log.append(dict(at=round(time.time() - self.began, 4), way=way, selector=selector, argument=readable(argument)))

    def send(self, selector, argument):
        self.note("sent", selector, argument)
        with self.lock:
            self.socket.sendall(encode(selector, argument))

    def read(self):
        frames = Frames()
        while not self.closed:
            try:
                data = self.socket.recv(1 << 16)
            except OSError:
                break
            if not data:
                break
            for message in frames.feed(data):
                try:
                    self.handle(message.get("__selector"), message.get("__argument") or {})
                except Exception as error:               # one bad message must not end the reader
                    self.note("error", type(error).__name__, dict(error=str(error)[:300]))
        self.closed = True
        with self.changed:
            self.changed.notify_all()
        if self.on_closed:
            self.on_closed(self)

    def handle(self, selector, argument):
        data = argument.get("WIRMessageDataKey")
        self.note("received", selector, argument if selector != "_rpc_applicationSentData:" else {key: value for key, value in argument.items()})
        if selector == "_rpc_reportConnectedApplicationList:":
            self.applications = {key: application(value) for key, value in (argument.get("WIRApplicationDictionaryKey") or {}).items()}
            for details in list(self.applications.values()):
                if self.on_application:
                    self.on_application(self, details)
        elif selector in ("_rpc_applicationConnected:", "_rpc_applicationUpdated:"):
            details = application(argument)
            self.applications[details["id"]] = details
            if self.on_application:
                self.on_application(self, details)
        elif selector == "_rpc_applicationDisconnected:":
            app = argument.get("WIRApplicationIdentifierKey")
            self.applications.pop(app, None)
            self.listings.pop(app, None)
            if self.on_gone:
                self.on_gone(self, app)
        elif selector == "_rpc_applicationSentListing:":
            app = argument.get("WIRApplicationIdentifierKey")
            self.listings[app] = pages(argument.get("WIRListingKey"))
            if self.on_listing:
                self.on_listing(self, app, self.listings[app])
        elif selector == "_rpc_applicationSentData:" and data is not None:
            session = self.sessions.get(argument.get("WIRDestinationKey"))
            if session:
                session.receive(json.loads(data))
        with self.changed:
            self.changed.notify_all()

    def wait(self, test, limit):
        """Waits until test() holds, with a limit; what test() last said."""
        end = time.time() + limit
        with self.changed:
            while not test() and time.time() < end and not self.closed:
                self.changed.wait(min(0.25, max(0.0, end - time.time())))
        return test()

    def listing(self, app, limit=10):
        self.listings.pop(app, None)
        self.send(*get_listing(self.connection, app))
        self.wait(lambda: app in self.listings, limit)
        return self.listings.get(app)

    def attach(self, app, page, pause=False, on_target=None, on_event=None):
        session = Session(self, app, page, on_target, on_event)
        self.sessions[session.sender] = session
        self.send(*socket_setup(self.connection, app, page, session.sender, pause))
        return session

    def close(self):
        for session in list(self.sessions.values()):
            session.close()
        self.closed = True
        try:
            self.socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.socket.close()


class Session:
    """One page attached: its page targets (the committed one and any provisional one) and the commands sent to them.
    `on_target(session, info)` is told of each target as it is made; `on_event(session, target, message)` of each event a
    target sends."""

    def __init__(self, relay, app, page, on_target=None, on_event=None):
        self.relay, self.app, self.page = relay, app, page
        self.sender = str(uuid.uuid4()).upper()
        self.targets, self.main = {}, None
        self.numbers = itertools.count(1)
        self.pending, self.answers, self.then = {}, {}, {}
        self.on_target, self.on_event = on_target, on_event
        self.attached_at = time.time()

    def send(self, message):
        self.relay.send(*socket_data(self.relay.connection, self.app, self.page, self.sender, message))

    def command(self, method, params=None, target=None, wait=True, limit=10.0, then=None):
        """A command for a page target (the committed one unless named), or for the web page itself with target=False.
        With wait, its answer: {result} or {error}. Without, the number it was sent with, and `then(answer)` is called
        with the answer when it comes, on the reader's thread: what is told of an event must not wait."""
        number = next(self.numbers)
        inner = {"id": number, "method": method, **({"params": params} if params is not None else {})}
        target = self.main if target is None else target
        if wait:
            self.pending[number] = threading.Event()
        elif then:
            self.then[number] = then
        if target is False:
            self.send(inner)
        else:
            self.send(to_target(target, inner, next(self.numbers)))
        if not wait:
            return number
        self.pending[number].wait(limit)
        self.pending.pop(number, None)
        return self.answers.pop(number, {"error": {"message": f"no answer in {limit} s"}})

    def answered(self, message):
        number = message["id"]
        if number in self.pending:
            self.answers[number] = message
            self.pending[number].set()
        elif number in self.then:
            self.then.pop(number)(message)

    def receive(self, message):
        if "id" in message and "method" not in message:
            self.answered(message)                       # an answer of the web page's own, or of a page target unwrapped below
            return
        method = message.get("method")
        if method == "Target.targetCreated":
            info = message["params"]["targetInfo"]
            self.targets[info["targetId"]] = info
            if not info.get("isProvisional") or self.main is None:
                self.main = info["targetId"] if not info.get("isProvisional") else self.main or info["targetId"]
            if self.on_target:
                self.on_target(self, info)
        elif method == "Target.targetDestroyed":
            self.targets.pop(message["params"]["targetId"], None)
        elif method == "Target.didCommitProvisionalTarget":
            self.main = message["params"]["newTargetId"]
            self.targets.pop(message["params"].get("oldTargetId"), None)
        unwrapped = from_target(message)
        if unwrapped:
            target, inner = unwrapped
            if "id" in inner and "method" not in inner:
                self.answered(inner)
            elif self.on_event:
                self.on_event(self, target, inner)

    def close(self):
        try:
            self.relay.send(*did_close(self.relay.connection, self.app, self.page, self.sender))
        except OSError:
            pass
        self.relay.sessions.pop(self.sender, None)


def show(udid, limit=10):
    """What the device's webinspectord shows a debugger: each application with its pages."""
    relay = Relay(socket_path(udid))
    try:
        relay.wait(lambda: relay.applications, limit)
        found = []
        for app, details in sorted(relay.applications.items()):
            listing = relay.listing(app, limit)
            found.append(dict(details, pages={str(number): page for number, page in sorted((listing or {}).items())}))
        return found
    finally:
        relay.close()


# The rules, as attrapp's network library reads them (network/attrapp-answers.m), for a web view's requests.

def fits(pattern, url):
    """A rule's URL is the request's whole URL, where * stands for any run of characters; none, or *, is every URL."""
    if not pattern or pattern == "*":
        return True
    return re.fullmatch(re.escape(pattern).replace(r"\*", ".*"), url, re.DOTALL) is not None


def as_expression(pattern):
    """A rule's URL as the regular expression that the inspector stops requests by (Network.addInterception with isRegex,
    which JavaScriptCore's engine reads): the whole URL, * any run of characters. "" is every URL."""
    if not pattern or pattern == "*":
        return ""
    return "^" + re.escape(pattern).replace(r"\*", ".*") + "$"


class Archives:
    """The HTTP archives that `play` rules name, read again when one changes, and how many answers to each request have
    been given: several answers to one request in the order recorded, the last one again after that, and where the
    archive has answers to the very body that was sent, one of those (AttrappArchive in attrapp-answers.m). An answer
    whose body was cut when it was recorded is not played."""

    def __init__(self):
        self.read, self.given = {}, {}

    def entries(self, path):
        try:
            stamp = os.stat(path)
        except (OSError, TypeError):
            return {}
        key = (stamp.st_ino, stamp.st_size, stamp.st_mtime_ns)
        if self.read.get(path, (None,))[0] != key:
            found = {}
            try:
                listed = json.loads(pathlib.Path(path).read_text())["log"]["entries"]
            except (OSError, ValueError, KeyError, TypeError):
                listed = []
            for entry in listed if isinstance(listed, list) else []:
                request, response = entry.get("request") or {}, entry.get("response")
                if not isinstance(response, dict) or not isinstance(response.get("status"), int) or response["status"] < 100:
                    continue
                if not net.whole(response) or not request.get("url"):
                    continue
                found.setdefault(f"{str(request.get('method') or 'GET').upper()} {request['url']}", []).append(entry)
            self.read[path] = (key, found)
        return self.read[path][1]

    def has(self, path, key):
        return bool(self.entries(path).get(key))

    def next(self, path, key, body=None):
        listed = self.entries(path).get(key) or []
        alike = [entry for entry in listed if body and ((entry.get("request") or {}).get("postData") or {}).get("text") == body]
        chosen = alike or listed
        if not chosen:
            return None
        counted = (path, key, body if alike else None)
        index = min(self.given.get(counted, 0), len(chosen) - 1)
        self.given[counted] = index + 1
        return chosen[index]


def rule_for(rules, method, url, app, archives):
    """The first rule that is for a request, or None: the app's own bundle for `app`, the method, the URL, and an
    archive only for what it holds unless it is the whole network (`others` offline)."""
    for rule in rules:
        if rule.get("app") and rule["app"] != app:
            continue
        if rule.get("method") and str(rule["method"]).upper() != method.upper():
            continue
        if not fits(rule.get("url"), url):
            continue
        if rule.get("kind") == "play" and rule.get("others") != "offline" and not archives.has(rule.get("archive"), f"{method.upper()} {url}"):
            continue
        return rule
    return None


def kind_for(own, device):
    """The kind an app's processes go by (network/attrapp-path.m): the app's own value if it counts, else the device's."""
    return own if own & 1 else device if device & 1 else 0


def loopback(url):
    """Whether a URL names the loopback: by its address, or as localhost. A name that the Mac resolves to the loopback in
    some other way is not known here; the library, which sees the address a socket connects to, would know it."""
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def offline_for(kind_value, url):
    """Whether the network's kind cuts a request to URL: offline cuts every place but the loopback, which `loopback` cuts
    too (network_device.kind_value: 1 the value counts, 2 offline, 16 the loopback as well). A phone reaches itself
    when it is offline; in a Simulator 127.0.0.1 is the Mac."""
    if not kind_value & 1 or not kind_value & 2:
        return False
    return bool(kind_value & 16) or not loopback(url)


# How the host fails a request with each of the rules' errors. CFNetwork fails it itself where a place on the Mac's
# loopback fails in that way: the request is sent on there (Network.interceptWithRequest, the URL's scheme, host and port
# changed and its path and query kept), and the app's navigation delegate is told URLSession's own code, words and
# underlying error, as on a phone, though its failing URL names that place (measured, 9 December). Otherwise WebKit's
# inspector fails it (Network.interceptRequestWithError with one of the types below), and the delegate is told domain
# InspectorNetworkAgent, code 0, "Blocked by Web Inspector", which no phone says. A page's own fetch, picture, style sheet
# or script is told nothing but that it failed either way ("Load failed"), as on a phone. Offline has no such place:
# CFNetwork says -1009 only when the device has no network, and WebKit's networking process does not have the library.
# So the host writes down each failure before it gives it (failed.json beside the hold file: the URL, the error's word
# and where it was sent), and attrapp-inspectable.dylib in the app makes of the inspector's error URLSession's, and
# puts the URL the app asked for back into CFNetwork's (since 10 December).
INSPECTOR_ERRORS = dict(offline="General", timeout="Timeout", dns="General", lost="General", refused="General", tls="General")
NOWHERE = "attrapp-nowhere.invalid"                  # a name no resolver knows (RFC 6761): CFNetwork's -1003
# A timeout that the inspector gives, with no time of its own, takes as long as a request allows by default (URLRequest's
# 60 s): the inspector does not say what a web view's request allows. CFNetwork's own timeout (`held`) takes the request's.
DEFAULT_TIMEOUT = 60.0
FAILURES_KEPT, FAILURES_MAX = 600.0, 200            # seconds and number of the failures failed.json keeps
BODY_WAIT = 30.0                                     # seconds a body asked for is waited for before its load is written down without it
HOW = ("id", "kind", "after", "rate", "error", "archive", "others")
DROPPED = ("content-encoding", "transfer-encoding", "content-length")


def failing_url(url, error, places):
    """Where a request is sent so that CFNetwork fails it with `error`, its path and query kept; None where no place fails
    so. `places` are the ports of the host's failing servers on the loopback (Failures.ports)."""
    parts = urllib.parse.urlsplit(url)
    if error == "dns":
        return urllib.parse.urlunsplit((parts.scheme, NOWHERE + (f":{parts.port}" if parts.port else ""), parts.path, parts.query, ""))
    port = dict(refused=places.get("closed"), lost=places.get("lost"), timeout=places.get("held"), tls=places.get("plain")).get(error)
    if not port:
        return None
    return urllib.parse.urlunsplit(("https" if error == "tls" else parts.scheme, f"127.0.0.1:{port}", parts.path, parts.query, ""))


def failure(error, after, how, url, places):
    """A request failed with one of the rules' errors (`after` None when the rule gives no time of its own): by CFNetwork
    where a place on the loopback fails so, else by the inspector. A timeout with a time of its own is the inspector's,
    since CFNetwork's comes when the request's own time is up."""
    if places is not None and error != "offline" and not (error == "timeout" and after):
        sent_to = failing_url(url, error, places)
        if sent_to:
            return dict(do="rewrite", url=sent_to, error=error, after=float(after or 0), rule=how)
    wait = after if after is not None else (DEFAULT_TIMEOUT if error == "timeout" else 0.0)
    return dict(do="fail", error=error, errorType=INSPECTOR_ERRORS.get(error, "General"), after=float(wait or 0), rule=how)


def answer_fields(headers, body):
    """The headers of an answer the host gives: the body is handed over decoded and whole, so what said how it travelled
    no longer holds, and its length is said again (as attrapp-answers.m does)."""
    fields = {str(name): str(value) for name, value in (headers or {}).items() if str(name).lower() not in DROPPED}
    fields["Content-Length"] = str(len(body))
    return fields


def content_of(response):
    """An archive entry's body as bytes: base64 or text, as CFNetwork's archive keeps it."""
    content = response.get("content") or {}
    text = content.get("text")
    if text is None:
        return b""
    return base64.b64decode(text) if content.get("encoding") == "base64" else text.encode()


def decide(rules, method, url, app, kind_value, archives, sent=None, places=None):
    """What the host does with one stopped request of a web view, as the network library does with an app's own request:
    the first rule that is for it, then, for a request that goes out, the network's kind. A dict: `do` is continue,
    answer, rewrite (sent on to a place that fails) or fail (by the inspector); `after` the seconds it is held first;
    `rule` what the archive says of the rule. `places` None makes every error the inspector's."""
    rule = rule_for(rules, method, url, app, archives)
    kind = (rule or {}).get("kind")
    how = {key: rule[key] for key in HOW if key in rule} if rule else None
    after = float(rule.get("after") or 0) if rule else 0.0
    if kind == "answer":
        if rule.get("bodyFile"):
            body = pathlib.Path(rule["bodyFile"]).read_bytes()
        elif rule.get("bodyBase64"):
            body = base64.b64decode(rule["bodyBase64"])
        else:
            body = str(rule.get("body") or "").encode()
        rate = float(rule.get("rate") or 0)
        # The inspector hands an answer over whole: one that the rule hands over at a rate comes whole once the time it
        # would have taken is up.
        return dict(do="answer", after=after + (len(body) / rate if rate > 0 else 0.0), status=int(rule.get("status") or 200),
                    headers=answer_fields(rule.get("headers"), body), body=body, rule=how)
    if kind == "play":
        entry = archives.next(rule.get("archive"), f"{method.upper()} {url}", sent)
        if entry is None:                            # not in the archive, which is the whole network
            return failure("offline" if rule.get("others") == "offline" else "lost", after, how, url, places)
        response = entry["response"]
        body = content_of(response)
        fields = answer_fields({each["name"]: each["value"] for each in response.get("headers") or [] if "name" in each and "value" in each}, body)
        return dict(do="answer", after=after, status=int(response["status"]), statusText=response.get("statusText") or "", headers=fields, body=body,
                    rule=how)
    if kind == "fail":
        return failure(rule.get("error") or "offline", rule.get("after"), how, url, places)
    if offline_for(kind_value, url):                 # the request would go out, and the network is not there
        return dict(failure("offline", after if kind == "slow" else 0.0, how if kind == "slow" else None, url, places), byKind=kind_value)
    if kind == "slow":
        return dict(do="continue", after=after, rate=float(rule.get("rate") or 0) or None, rule=how)
    return dict(do="continue", after=0.0, rule=how if kind == "pass" else None)


def answer_command(request_id, decision):
    """Network.interceptRequestWithResponse for an answer the host gives in place of the network."""
    fields = dict(decision["headers"])
    kind = next((value for name, value in fields.items() if name.lower() == "content-type"), "application/octet-stream")
    status = decision["status"]
    return ("Network.interceptRequestWithResponse", {
        "requestId": request_id, "content": base64.b64encode(decision["body"]).decode(), "base64Encoded": True, "mimeType": kind.split(";")[0].strip(),
        "status": status, "statusText": decision.get("statusText") or http.client.responses.get(status, ""), "headers": fields})


def command_for(request_id, decision):
    """The inspector's command that carries out a decision on a stopped request."""
    if decision["do"] == "answer":
        return answer_command(request_id, decision)
    if decision["do"] == "rewrite":
        return "Network.interceptWithRequest", {"requestId": request_id, "url": decision["url"]}
    if decision["do"] == "fail":
        return "Network.interceptRequestWithError", {"requestId": request_id, "errorType": decision["errorType"]}
    return "Network.interceptContinue", {"requestId": request_id, "stage": "request"}


def interception_plan(rules, kind_value, app):
    """The URLs whose requests a page of APP must stop at the host, as the inspector's expressions ("" is every URL), and
    those whose answers must stop too (a slow rule with a rate). None while no rule is for the app and the kind cuts
    nothing: then nothing waits for the host."""
    mine = [rule for rule in rules if not rule.get("app") or rule["app"] == app]
    requests = {""} if kind_value & 1 and kind_value & 2 else {as_expression(rule.get("url")) for rule in mine}
    responses = {as_expression(rule.get("url")) for rule in mine if rule.get("kind") == "slow" and rule.get("rate")}
    return sorted({""} if "" in requests else requests), sorted({""} if "" in responses else responses)


def interception(url, stage):
    return {"url": url, "stage": stage, "caseSensitive": True, **({"isRegex": True} if url else {})}


def interception_changes(had, requests, responses):
    """The commands that take a page target from the interceptions it has to those wanted, and the set it then has."""
    wanted = {("request", url) for url in requests} | {("response", url) for url in responses}
    commands = [("Network.setInterceptionEnabled", {"enabled": True})] if wanted and not had else []
    commands += [("Network.removeInterception", interception(url, stage)) for stage, url in sorted(had - wanted)]
    commands += [("Network.addInterception", interception(url, stage)) for stage, url in sorted(wanted - had)]
    if had and not wanted:
        commands.append(("Network.setInterceptionEnabled", {"enabled": False}))
    return commands, wanted


def content_length(headers):
    for name, value in (headers or {}).items():
        if name.lower() == "content-length" and str(value).strip().isdigit():
            return int(value)
    return None


# The archive: what the inspector says of a load, as an entry of the HTTP archive that `attrapp network DEVICE har`
# prints (HAR 1.2, with CFNetwork's and the library's extra fields where they mean the same).

CREATOR = dict(name="WebKit's Web Inspector, read by attrapp's host", version="1")
VERSIONS = {"http/0.9": "HTTP/0.9", "http/1.0": "HTTP/1.0", "http/1.1": "HTTP/1.1", "h2": "HTTP/2.0", "h3": "HTTP/3.0"}


def http_version(protocol):
    """HAR's name for the protocol that the inspector's metrics name (ALPN's): h2 is HTTP/2.0, h3 HTTP/3.0."""
    return VERSIONS.get(str(protocol or "").lower(), str(protocol or "").upper())


def har_headers(fields):
    return [dict(name=name, value=str(value)) for name, value in sorted((fields or {}).items(), key=lambda item: item[0].lower())]


def iso(walltime):
    return datetime.datetime.fromtimestamp(walltime).astimezone().isoformat(timespec="milliseconds")


def har_timings(timing, total):
    """HAR's timings from WebKit's ResourceTiming (milliseconds from the fetch's start, where 0 is "not measured", as for a
    connection that was kept); `total` is the load's whole time as the host saw it."""
    timing = timing or {}

    def span(start, end):
        if timing.get(end, 0) > 0 and timing[end] >= timing.get(start, 0):
            return round(timing[end] - timing.get(start, 0), 3)
        return -1
    dns, connect, wait = span("domainLookupStart", "domainLookupEnd"), span("connectStart", "connectEnd"), span("requestStart", "responseStart")
    ssl = round(timing["connectEnd"] - timing["secureConnectionStart"], 3) if timing.get("secureConnectionStart", 0) > 0 and timing.get("connectEnd", 0) > 0 else -1
    used = sum(value for value in (dns, connect, wait) if value > 0)
    return dict(blocked=-1, dns=dns, connect=connect, ssl=ssl, send=0, wait=wait, receive=round(max(0.0, total - used), 3))


def har_content(body, encoded, mime, size, limit):
    """A body as CFNetwork's archive keeps it: text, or base64 for what is not text, cut at the limit with nothing but the
    size to say so."""
    content = dict(size=size if isinstance(size, int) else -1, mimeType=mime or "")
    if body is None:
        return content
    data = base64.b64decode(body) if encoded else body.encode()
    if encoded:
        content.update(text=base64.b64encode(data[:limit]).decode(), encoding="base64")
    else:
        content["text"] = data[:limit].decode(errors="ignore")
    if not isinstance(size, int) or size < len(data):
        content["size"] = len(data)
    return content


def har_entry(record, body=None, encoded=False, limit=net.BODY_LIMIT):
    """One load of a web view as an archive entry. `record` is what the host gathered of it from the inspector's events;
    `body` what Network.getResponseBody said of it, or the host's own answer."""
    request, response, metrics = record["request"], record.get("response") or {}, record.get("metrics") or {}
    decision = record.get("decision") or {}
    by_rule = decision.get("do") in ("answer", "fail", "rewrite") and bool(decision.get("rule"))
    address = str(metrics.get("remoteAddress") or "")
    total = round((record.get("ended", record["seen"]) - record["seen"]) * 1000, 3)
    post = request.get("postData")
    version = http_version(metrics.get("protocol")) or "HTTP/1.1"
    asked = dict(method=request.get("method") or "GET", url=request.get("url") or "", httpVersion=version,
                 headers=har_headers(metrics.get("requestHeaders") or request.get("headers")), cookies=[],
                 queryString=[dict(name=name, value=value) for name, value in
                              urllib.parse.parse_qsl(urllib.parse.urlsplit(request.get("url") or "").query, keep_blank_values=True)],
                 headersSize=metrics.get("requestHeaderBytesSent", -1), bodySize=len(post.encode()) if post else 0)
    if post:
        asked["postData"] = dict(mimeType=next((value for name, value in (request.get("headers") or {}).items() if name.lower() == "content-type"), ""),
                                 text=post)
    networked = decision.get("do") not in ("answer", "fail") and not record.get("cached")
    entry = dict(startedDateTime=iso(record["walltime"]), time=total, request=asked, cache={}, timings=har_timings(response.get("timing"), total),
                 connection=str(metrics.get("connectionIdentifier") or ""), _bundle=record.get("bundle"),
                 _sourceApplicationBundleIdentifier=record.get("bundle"),
                 _process=dict(name="com.apple.WebKit.Networking", pid=None) if networked else dict(name="attrapp", pid=os.getpid()),
                 _webView=dict(appPid=record.get("pid"), page=record.get("page"), target=record.get("target"), requestId=record.get("requestId"),
                               type=record.get("type"), frameId=record.get("frameId"), loaderId=record.get("loaderId"),
                               initiator=(record.get("initiator") or {}).get("type"), source=response.get("source")),
                 _recordedBy="webinspector", _macTime=round(record.get("seen") or record["walltime"], 3))   # when the host heard of it
    if address and networked:
        entry["serverIPAddress"] = address.rsplit(":", 1)[0].strip("[]") if address.count(":") == 1 or address.startswith("[") else address
    if response:
        size = metrics.get("responseBodyDecodedSize", record.get("received"))
        entry["response"] = dict(status=response.get("status", 0), statusText=response.get("statusText", ""), httpVersion=version,
                                 headers=har_headers(response.get("headers")), cookies=[],
                                 content=har_content(body, encoded, response.get("mimeType"), size, limit), redirectURL=record.get("redirectURL", ""),
                                 headersSize=metrics.get("responseHeaderBytesReceived", -1), bodySize=metrics.get("responseBodyBytesReceived", -1))
    entry["_fetchType"] = "attrapp" if by_rule else "Local Cache" if record.get("cached") or response.get("source") in ("memory-cache", "disk-cache") \
        else "Network Load"
    if decision.get("rule") or decision.get("byKind"):
        told = dict(decision.get("rule") or dict(kind="kind", value=decision["byKind"], words=net.kind_words(decision["byKind"])), by="webinspector")
        if decision.get("errorType"):
            told["errorType"] = decision["errorType"]
        if decision.get("do") == "rewrite":
            told["sentTo"] = decision["url"]
        if decision.get("heldAnswer"):
            told["answerHeld"] = decision["heldAnswer"]
        entry["_attrapp"] = told
    if record.get("failed") is not None:
        entry["_error"] = dict(text=record["failed"], canceled=bool(record.get("canceled")))
        if decision.get("do") == "fail":
            entry["_error"].update(domain="InspectorNetworkAgent", code=0)
    if record.get("unfinished"):
        entry["_unfinished"] = True
    if record.get("bodyMissing"):
        entry["_bodyMissing"] = record["bodyMissing"]
    entry["_served"] = net.served(entry)
    return entry


def har(entries):
    return dict(log=dict(version="1.2", creator=CREATOR, entries=sorted(entries, key=net.started)))


def moved(archive, old, new):
    """A recorded round of the fixture's page moved on to another round: the page's URLs carry their round
    (web_device.page_html), so an archive of one round is played for the next with each round=OLD in its URLs, and the
    page's own words for its round, made NEW. Nothing else in it changes."""
    archive = json.loads(json.dumps(archive))
    for entry in archive["log"]["entries"]:
        request = entry["request"]
        request["url"] = request["url"].replace(f"round={old}", f"round={new}")
        request["queryString"] = [dict(each, value=str(new)) if each.get("name") == "round" and each.get("value") == str(old) else each
                                  for each in request.get("queryString", [])]
        content = (entry.get("response") or {}).get("content") or {}
        if content.get("text") and content.get("encoding") != "base64" and "text/html" in content.get("mimeType", ""):
            text = content["text"]
            for before, after in ((f"round={old}", f"round={new}"), (f"round: {old},", f"round: {new},"), (f"Web, round {old}<", f"Web, round {new}<")):
                text = text.replace(before, after)
            content["text"], content["size"] = text, len(text.encode())
            entry["response"]["headers"] = [dict(each, value=str(content["size"])) if each.get("name", "").lower() == "content-length" else each
                                            for each in entry["response"].get("headers", [])]
    return archive


# The network's kind, as the host follows it.

def posted(line, name):
    """The state in one line of `notifyutil -v -w NAME` ("[2] 1796796398.315 NAME 3 port"), or None for another line."""
    parts = line.split()
    if len(parts) >= 4 and parts[2] == name and parts[3].isdigit():
        return int(parts[3])
    return None


class Kinds:
    """The network's kind for the device and for each app in it, as the library reads it (attrapp-path.m), kept up to
    date by a notifyutil in the device that waits on each name and prints its state when it is posted, as `attrapp
    network DEVICE kind` posts it. The device's is read before the host starts; an app's when the app is first seen,
    and until then the device's holds for it."""

    def __init__(self, udid, on_change=None):
        self.udid, self.on_change = udid, on_change
        self.values, self.processes, self.lock, self.closed = {}, {}, threading.Lock(), False
        self.watch(net.KIND, now=True)

    def watch(self, name, now=False):
        with self.lock:
            if name in self.processes or self.closed:
                return
            self.processes[name] = None
        if now:
            self.start(name)
        else:
            threading.Thread(target=self.start, args=(name,), daemon=True).start()

    def start(self, name):
        try:
            process = subprocess.Popen(xctest.SIMCTL + ["spawn", self.udid, "notifyutil", "-v", "-w", name], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError:
            return
        with self.lock:
            self.processes[name] = process
        threading.Thread(target=self.follow, args=(name, process), daemon=True).start()
        self.set(name, net.state_device.read(self.udid, name))

    def follow(self, name, process):
        for line in process.stdout:
            value = posted(line, name)
            if value is not None:
                self.set(name, value)

    def set(self, name, value):
        with self.lock:
            changed = self.values.get(name, 0) != value
            self.values[name] = value
        if changed and self.on_change:
            self.on_change(name, value)

    def value(self, bundle):
        with self.lock:
            return kind_for(self.values.get(f"{net.KIND}.{bundle}", 0) if bundle else 0, self.values.get(net.KIND, 0))

    def close(self):
        with self.lock:
            self.closed = True
            processes = [each for each in self.processes.values() if each]
        for process in processes:
            process.terminate()
        for process in processes:
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                process.kill()


class Failures:
    """Places on the Mac's loopback where CFNetwork's request fails as a rule asks: `held` accepts and never answers (a
    timeout, when the request's own time is up), `lost` reads the request and closes (-1005), `plain` answers TLS's
    hello in plain text (-1200), and `closed` is a port nothing listens on (-1004). A device reaches the Mac's loopback
    as its own."""

    def __init__(self):
        self.sockets, self.kept, self.closing = [], [], False
        self.ports = dict(held=self.listen("held"), lost=self.listen("lost"), plain=self.listen("plain"), closed=self.free())

    def listen(self, kind):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(64)
        self.sockets.append(server)
        threading.Thread(target=self.accept, args=(server, kind), daemon=True).start()
        return server.getsockname()[1]

    def accept(self, server, kind):
        while not self.closing:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            if kind == "held":
                self.kept.append(connection)
            else:
                threading.Thread(target=self.answer, args=(connection, kind), daemon=True).start()

    @staticmethod
    def answer(connection, kind):
        try:
            connection.settimeout(10)
            connection.recv(1 << 16)
            if kind == "plain":
                connection.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
        except OSError:
            pass
        finally:
            connection.close()

    @staticmethod
    def free():
        """A port of the loopback that nothing listens on: one the system gave and that was let go at once. WebKit refuses
        the ports it calls restricted (9 is one: WebKitErrorDomain 103, measured), so it is not a well-known one."""
        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        return port

    def close(self):
        self.closing = True
        for each in self.sockets + self.kept:
            try:
                each.close()
            except OSError:
                pass


# The host.

class Host:
    """The host for one booted device: attached through its webinspectord to every inspectable page of every app (or of
    one bundle) as it appears, it records what each page loads and answers it by the device's network rules and kind,
    as attrapp's network library does for an app's own requests.

    A page's requests stop at the host only while a rule is for its app or the kind cuts something (interception_plan),
    and then only those of the rules' URLs. Each finished load is a line of web.ndjson beside the library's
    answered.ndjson in the device's folder for the network, and `har()` is all of them. The library
    attrapp-inspectable.dylib makes the app's pages inspectable; with a hold file it holds each web view's first
    navigation until the host has written ready-PID (the number of the process's pages the host has set up)."""

    def __init__(self, udid, only=None, out=None, limit=net.BODY_LIMIT, hold=None, errors="network", path=None, keep_log=True, on_entry=None):
        self.udid, self.only, self.limit, self.on_entry = udid, only, int(limit), on_entry
        self.home = net.folder(udid)
        self.web = self.home / "web"
        self.web.mkdir(parents=True, exist_ok=True)
        self.out = pathlib.Path(out) if out else None
        self.log = [] if keep_log else None
        self.lock, self.refreshing = threading.RLock(), threading.Lock()
        self.entries, self.records, self.decisions, self.timeline, self.problems = [], {}, [], [], []
        self.apps, self.sessions, self.set_up, self.ready, self.intercepting = {}, {}, {}, {}, {}
        self.pending, self.bodies, self.trips, self.failed = set(), {}, [], []
        self.archives, self.rules, self.stamp = Archives(), [], None
        self.done, self.began = threading.Event(), time.time()
        self.claim()
        self.wrote_hold = hold is not None
        if self.wrote_hold:
            (self.web / "hold").write_text(f"{float(hold)} {os.getpid()}\n")    # the library holds nothing for a host that has ended
        self.places = Failures() if errors == "network" else None
        self.read_rules()
        self.kinds = Kinds(udid, on_change=lambda name, value: self.refresh(f"kind {name} {value}"))
        self.relay = Relay(path or socket_path(udid), log=self.log, on_application=self.application, on_listing=self.listing, on_gone=self.gone,
                           on_closed=self.relay_closed)
        threading.Thread(target=self.follow_rules, daemon=True).start()
        threading.Thread(target=self.follow_bodies, daemon=True).start()

    # Bookkeeping.

    def claim(self):
        """One host for a device at a time."""
        held = self.web / "host.json"
        try:
            other = json.loads(held.read_text())
            os.kill(int(other["pid"]), 0)
            if int(other["pid"]) != os.getpid():
                raise RuntimeError(f"a host runs for this device already (pid {other['pid']})")
        except (OSError, ValueError, KeyError, TypeError):
            pass
        held.write_text(json.dumps(dict(pid=os.getpid(), started=time.time())) + "\n")

    def note(self, what, details):
        with self.lock:
            self.timeline.append(dict(time=time.time(), what=what, details=details))

    def note_failure(self, url, decision):
        """A failure the host is about to give, written into failed.json for the library in the app, which tells the app
        what a phone would: the URL, the rules' word for the error and, for a request sent on to a place that fails, the
        place. The newest are kept, for some minutes, since CFNetwork's own timeout comes when the request's time is up."""
        with self.lock:
            now = time.time()
            self.failed = [each for each in self.failed if now - each["at"] < FAILURES_KEPT][-(FAILURES_MAX - 1):]
            self.failed.append(dict(url=url, error=decision.get("error") or "offline", sentTo=decision["url"] if decision["do"] == "rewrite" else None,
                                    at=round(now, 3)))
            kept = self.web / "failed.json"
            partial = kept.with_name(f".failed-{os.getpid()}.json")
            try:
                partial.write_text(json.dumps(dict(failures=self.failed)) + "\n")
                os.replace(partial, kept)
            except OSError as error:
                self.problem("failed.json", str(error), url)

    def problem(self, what, error, about=None):
        with self.lock:
            self.problems.append(dict(at=round(time.time() - self.began, 3), what=what, error=error, about=about))

    def send(self, session, method, params, target, then=None, track=True):
        """A command for a page target, never waited for; an error in its answer is kept. `track` counts it among the
        interception's commands that sync() waits for."""
        token, sent = object(), time.time()
        if track:
            with self.lock:
                self.pending.add(token)

        def answered(answer):
            with self.lock:
                self.pending.discard(token)
                if len(self.trips) < 5000:           # how long a command takes there and back, by method
                    self.trips.append((method, round(time.time() - sent, 4)))
            if "error" in answer:
                self.problem(method, answer["error"].get("message"), params if method != "Network.interceptRequestWithResponse" else params.get("requestId"))
            if then:
                then(answer)
        try:
            session.command(method, params, target=target, wait=False, then=answered)
        except OSError as error:
            with self.lock:
                self.pending.discard(token)
            self.problem(method, str(error))

    # The rules and the kind.

    def read_rules(self):
        try:
            found = os.stat(self.home / "rules.json")
            stamp = (found.st_ino, found.st_size, found.st_mtime_ns)
        except OSError:
            stamp = None
        if stamp == self.stamp:
            return False
        self.stamp, self.rules = stamp, net.rules(self.home)[0] if stamp else []
        return True

    def follow_rules(self):
        while not self.done.wait(0.2):
            with self.refreshing:
                if self.read_rules():
                    self.refresh("rules")

    def refresh(self, why):
        """Each page target's interceptions made what the rules and the kind now want."""
        with self.lock:
            targets = [(session, target) for session in self.sessions.values() for target in list(session.targets)
                       if (session.sender, target) in self.intercepting]
        for session, target in targets:
            self.intercept(session, target)
        self.note("refresh", dict(why=why, rules=len(self.rules)))

    def intercept(self, session, target):
        bundle = session.details.get("bundle")
        requests, responses = interception_plan(self.rules, self.kinds.value(bundle), bundle)
        with self.lock:
            commands, now = interception_changes(self.intercepting.get((session.sender, target), set()), requests, responses)
            self.intercepting[(session.sender, target)] = now
        for method, params in commands:
            self.send(session, method, params, target)

    def sync(self, limit=10.0):
        """Waits, with a limit, until the rules on disk are the ones the pages stop requests by: read now, and every
        command that changes an interception answered."""
        with self.refreshing:
            if self.read_rules():
                self.refresh("rules")
        end = time.time() + limit
        while time.time() < end:
            with self.lock:
                if not self.pending:
                    return True
            self.done.wait(0.02)
        return False

    def quiet(self, since):
        """Whether every load that began after `since` has its entry."""
        with self.lock:
            return not self.bodies and not any(record["seen"] >= since for record in self.records.values())

    # The applications and their pages.

    def application(self, relay, details):
        app = details.get("id")
        if not app or (self.only and details.get("bundle") != self.only):
            return
        with self.lock:
            known = app in self.apps
            self.apps[app] = details
        if details.get("bundle"):
            self.kinds.watch(f"{net.KIND}.{details['bundle']}")
        if not known:
            self.note("application", dict(app=app, bundle=details.get("bundle"), pid=details.get("pid"), proxy=details.get("proxy")))
            relay.send(*get_listing(relay.connection, app))

    def listing(self, relay, app, pages):
        with self.lock:
            details = self.apps.get(app)
        if not details:
            return
        self.note("listing", dict(app=app, pid=details.get("pid"), pages={str(number): page.get("type") for number, page in pages.items()}))
        for number, page in sorted(pages.items()):
            if page.get("type") != "WIRTypeWebPage":
                continue
            with self.lock:
                if (app, number) in self.sessions:
                    continue
                session = relay.attach(app, number, on_target=self.target, on_event=self.event)
                session.details = details
                self.sessions[(app, number)] = session
            self.note("attach", dict(app=app, page=number, pid=details.get("pid")))
            # A page that a navigation moves to another process is a new target: it waits until the host has set it up.
            self.send(session, "Target.setPauseOnStart", {"pauseOnStart": True}, False, track=False)
        with self.lock:
            gone = {self.sessions.pop(key).sender for key in [key for key in self.sessions if key[0] == app and key[1] not in pages]}
            for sender in gone:
                relay.sessions.pop(sender, None)
        self.settle_bodies("the page went away before its body came", gone)

    def gone(self, relay, app):
        with self.lock:
            details = self.apps.pop(app, None)
            senders = {self.sessions.pop(key).sender for key in [key for key in self.sessions if key[0] == app]}
            for sender in senders:
                relay.sessions.pop(sender, None)
        self.settle_bodies("the app went away before its body came", senders)
        if details and details.get("pid"):
            (self.web / f"ready-{details['pid']}").unlink(missing_ok=True)
            self.note("gone", dict(app=app, pid=details.get("pid")))

    def relay_closed(self, relay):
        if not self.done.is_set():                   # when the host ends, close() settles them
            self.settle_bodies("the connection to webinspectord ended before the body came")

    def target(self, session, info):
        target = info["targetId"]
        self.note("target", dict(page=session.page, pid=session.details.get("pid"), target=target, provisional=bool(info.get("isProvisional")),
                                 paused=bool(info.get("isPaused"))))
        self.send(session, "Inspector.enable", None, target)
        self.send(session, "Network.enable", None, target)
        self.intercept(session, target)

        def set_up(answer):
            if info.get("isPaused"):
                self.send(session, "Target.resume", {"targetId": target}, False, track=False)
            self.target_ready(session, target)
        self.send(session, "Inspector.initialized", None, target, then=set_up)

    def target_ready(self, session, target):
        pid = session.details.get("pid")
        with self.lock:
            first = session.sender not in self.set_up
            self.set_up.setdefault(session.sender, set()).add(target)
            count = sum(1 for each in self.sessions.values() if each.sender in self.set_up and each.details.get("pid") == pid)
            if pid:
                self.ready[pid] = count
        self.note("ready", dict(page=session.page, pid=pid, target=target, pages=count))
        if first and pid:
            beside = self.web / f".ready-{pid}.{os.getpid()}"
            beside.write_text(f"{count}\n")
            os.replace(beside, self.web / f"ready-{pid}")    # in one move: the library reads a number or none

    # The loads.

    def event(self, session, target, message):
        method, params = message.get("method") or "", message.get("params") or {}
        if not method.startswith("Network."):
            return
        key, now = (session.sender, target, params.get("requestId")), time.time()
        if method == "Network.requestWillBeSent":
            with self.lock:
                previous = self.records.pop(key, None)
            if previous is not None and params.get("redirectResponse"):
                previous.update(response=params["redirectResponse"], redirectURL=(params.get("request") or {}).get("url", ""), ended=now)
                self.finish(previous)
            record = dict(request=params.get("request") or {}, walltime=params.get("walltime") or now, seen=now, requestId=params.get("requestId"),
                          type=params.get("type"), frameId=params.get("frameId"), loaderId=params.get("loaderId"), initiator=params.get("initiator"),
                          bundle=session.details.get("bundle"), pid=session.details.get("pid"), page=session.page, target=target, received=0)
            if previous is not None and previous.get("decision") and not params.get("redirectResponse"):
                record["decision"] = previous["decision"]  # the same request sent again, as after interceptWithRequest
            with self.lock:
                self.records[key] = record
        elif method == "Network.requestIntercepted":
            self.intercepted(session, target, key, params)
        elif method == "Network.responseIntercepted":
            self.response_intercepted(session, target, key, params)
        elif method in ("Network.responseReceived", "Network.dataReceived"):
            with self.lock:
                record = self.records.get(key)
                if record is not None and method == "Network.responseReceived":
                    record["response"], record["type"] = params.get("response") or {}, params.get("type") or record.get("type")
                elif record is not None:
                    record["received"] += int(params.get("dataLength") or 0)
        elif method == "Network.loadingFinished":
            with self.lock:
                record = self.records.pop(key, None)
            if record is None:
                return
            record.update(metrics=params.get("metrics") or {}, ended=now)
            if record.get("response") is None:
                self.finish(record)
                return
            token = object()
            with self.lock:                          # kept until its body comes, or it is settled without one
                self.bodies[token] = dict(record=record, sender=session.sender, asked=time.monotonic())
            self.send(session, "Network.getResponseBody", {"requestId": params.get("requestId")}, target,
                      then=lambda answer, token=token: self.settle_body(token, answer), track=False)
        elif method == "Network.loadingFailed":
            with self.lock:
                record = self.records.pop(key, None)
            if record is not None:
                record.update(failed=params.get("errorText") or "", canceled=bool(params.get("canceled")), ended=now)
                self.finish(record)
        elif method == "Network.requestServedFromMemoryCache":
            resource = params.get("resource") or {}
            response = resource.get("response") or dict(url=resource.get("url"), status=resource.get("status", 200), mimeType=resource.get("mimeType"))
            self.finish(dict(request=dict(url=resource.get("url") or "", method="GET", headers={}), walltime=params.get("walltime") or now, seen=now,
                             ended=now, requestId=params.get("requestId"), type=resource.get("type"), frameId=params.get("frameId"),
                             loaderId=params.get("loaderId"), initiator=params.get("initiator"), bundle=session.details.get("bundle"),
                             pid=session.details.get("pid"), page=session.page, target=target, response=dict(response, source="memory-cache"),
                             received=resource.get("bodySize") or 0, cached=True))

    def intercepted(self, session, target, key, params):
        request, request_id = params.get("request") or {}, params.get("requestId")
        bundle = session.details.get("bundle")
        try:
            decision = decide(self.rules, request.get("method") or "GET", request.get("url") or "", bundle, self.kinds.value(bundle), self.archives,
                              request.get("postData"), self.places.ports if self.places else None)
        except Exception as error:                   # a rule that cannot be carried out: the request goes on as with none
            self.problem("decide", f"{type(error).__name__}: {error}", request.get("url"))
            decision = dict(do="continue", after=0.0, rule=None)
        with self.lock:
            record = self.records.get(key)
            if record is not None:
                record["decision"] = decision
            self.decisions.append(dict(at=round(time.time() - self.began, 3), pid=session.details.get("pid"), method=request.get("method"),
                                       url=request.get("url"), do=decision["do"], after=decision.get("after"), rule=decision.get("rule"),
                                       byKind=decision.get("byKind"), sentTo=decision.get("url"), errorType=decision.get("errorType")))

        def act():
            method, arguments = command_for(request_id, decision)
            if decision["do"] in ("fail", "rewrite"):
                self.note_failure(request.get("url") or "", decision)
            self.send(session, method, arguments, target, track=False)
        if decision.get("after", 0) > 0:
            timer = threading.Timer(decision["after"], act)
            timer.daemon = True
            timer.start()
        else:
            act()

    def response_intercepted(self, session, target, key, params):
        """An answer stopped at the host: a slow rule's rate holds it for as long as handing it over would take, then it
        goes on whole, as the inspector hands every answer over."""
        with self.lock:
            record = self.records.get(key) or {}
        decision = record.get("decision") or {}
        size = content_length((params.get("response") or {}).get("headers"))
        hold = round(size / decision["rate"], 3) if decision.get("rate") and size else 0.0
        if hold:
            decision["heldAnswer"] = hold

        def go():
            self.send(session, "Network.interceptContinue", {"requestId": params.get("requestId"), "stage": "response"}, target, track=False)
        if hold > 0:
            timer = threading.Timer(hold, go)
            timer.daemon = True
            timer.start()
        else:
            go()

    def settle_body(self, token, answer=None, why=None):
        """A load whose body was asked for, written down once: with the body when it came, else without it and why. An
        answer that comes after the load was settled is passed over."""
        with self.lock:
            waiting = self.bodies.pop(token, None)
        if waiting is None:
            return
        record, result = waiting["record"], (answer or {}).get("result")
        if not (isinstance(result, dict) and result.get("body") is not None) and (record.get("decision") or {}).get("do") != "answer":
            record["bodyMissing"] = why or str(((answer or {}).get("error") or {}).get("message") or "no body in the answer")
        self.finish(record, answer)

    def settle_bodies(self, why, senders=None):
        """The loads still waiting for a body, of the pages of `senders` or of every page, written down without it: a page
        or app that went away, or the connection's end, never answers, and the load was lost from the archive."""
        with self.lock:
            tokens = [token for token, waiting in self.bodies.items() if senders is None or waiting["sender"] in senders]
        for token in tokens:
            self.settle_body(token, why=why)

    def follow_bodies(self):
        """A body that is never answered, as when the inspector drops the command, is waited for BODY_WAIT seconds."""
        while not self.done.wait(1.0):
            now = time.monotonic()
            with self.lock:
                late = [token for token, waiting in self.bodies.items() if now - waiting["asked"] >= BODY_WAIT]
            for token in late:
                self.settle_body(token, why=f"no answer to Network.getResponseBody in {BODY_WAIT:g} s")

    def finish(self, record, answer=None):
        body, encoded = None, False
        result = (answer or {}).get("result")
        if isinstance(result, dict) and result.get("body") is not None:
            body, encoded = result["body"], bool(result.get("base64Encoded"))
        elif (record.get("decision") or {}).get("do") == "answer":
            body, encoded = base64.b64encode(record["decision"]["body"]).decode(), True
        try:
            entry = har_entry(record, body, encoded, self.limit)
        except Exception as error:                   # one load that cannot be written down must not end the host
            self.problem("entry", f"{type(error).__name__}: {error}", (record.get("request") or {}).get("url"))
            return
        with self.lock:
            self.entries.append(entry)
            try:
                with open(self.home / "web.ndjson", "a") as kept:
                    kept.write(json.dumps(entry) + "\n")
            except OSError as error:
                self.problem("web.ndjson", str(error))
        if self.on_entry:
            self.on_entry(entry)

    def har(self):
        with self.lock:
            return har(list(self.entries))

    def close(self):
        if self.done.is_set():
            return
        self.done.set()
        with self.lock:
            sessions = list(self.sessions.values())
        for session in sessions:
            session.close()
        self.relay.close()
        self.kinds.close()
        if self.places:
            self.places.close()
        self.settle_bodies("the host ended before the body came")
        with self.lock:
            leftovers, self.records = list(self.records.values()), {}
        for record in leftovers:
            record.setdefault("ended", time.time())
            record["unfinished"] = True
            self.finish(record)
        for path in self.web.glob("ready-*"):
            path.unlink(missing_ok=True)
        (self.web / "failed.json").unlink(missing_ok=True)
        if self.wrote_hold:
            (self.web / "hold").unlink(missing_ok=True)
        (self.web / "host.json").unlink(missing_ok=True)
        if self.out:
            self.out.mkdir(parents=True, exist_ok=True)
            (self.out / "web.har").write_text(json.dumps(self.har(), indent=1) + "\n")
            (self.out / "host.json").write_text(json.dumps(dict(decisions=self.decisions, problems=self.problems, timeline=self.timeline,
                                                                places=self.places.ports if self.places else None, trips=self.trips,
                                                                maxResidentMegabytes=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 << 20), 1)),
                                                           indent=1, default=str) + "\n")
            if self.log is not None:
                (self.out / "protocol.json").write_text(json.dumps(self.log, indent=1, default=str) + "\n")


CLANG = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
         "-framework", "Foundation"]


def build(label):
    """The library, which links Foundation only: an app with no web view gets no WebKit from it."""
    folder = ROOT / "build" / f"webinspector-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(CLANG + ["-dynamiclib", str(SOURCE), "-o", str(folder / LIBRARY)], capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr)
    say(f"clang exited {made.returncode}; build/webinspector-{label}")
    return made.returncode


def library(label):
    path = ROOT / "build" / f"webinspector-{label}" / LIBRARY
    assert path.exists(), f"build/webinspector-{label} has no {LIBRARY}; run `build` first"
    return path


def newest():
    """The newest build of the library, built now if there is none or its source is newer."""
    builds = sorted((ROOT / "build").glob(f"webinspector-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    if builds and builds[-1].stat().st_mtime >= SOURCE.stat().st_mtime:
        return builds[-1]
    label = time.strftime("auto-%Y%m%d-%H%M%S")
    if build(label):
        raise RuntimeError(f"the library did not build; build/webinspector-{label}/build.txt says why")
    return ROOT / "build" / f"webinspector-{label}" / LIBRARY


# The lab's device for this.

JOBS = (*xctest.TEST_JOBS, *web.EXTRA_JOBS)


def up(label):
    """The device booted almost empty, with what starts when asked for (webinspectord does), and left up."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    before, began = set(xctest.tool.processes()), time.time()
    xctest.boot_empty(udid, list(JOBS), out, lazy="services")
    result = dict(label=label, device=dict(name=DEVICE, udid=udid), secondsToBoot=round(time.time() - began, 1), afterBoot=xctest.weight(udid, before),
                  socket=socket_path(udid))
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    say(f"{DEVICE} is up in {result['secondsToBoot']} s: {result['afterBoot']['megabytesInTheDevice']} MB; webinspectord at {result['socket']}")
    return udid


def down():
    udid, state = xctest.device(DEVICE, make=False)
    if udid and state != "Shutdown":
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            say("shutdown timed out")
    if udid:
        xctest.leave_empty(udid)
    say(f"{DEVICE} is {xctest.device(DEVICE, make=False)[1]}")


# The journeys.

def read_report(path):
    """What the fixture last wrote of its parts (Documents/web.json), or {}."""
    try:
        return json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return {}


def launch(udid, bundle, base, ws, report):
    """The fixture opened anew: its pid, and when it said it was ready, which it does once its web view is made."""
    pathlib.Path(report).unlink(missing_ok=True)
    launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, "-base", base, "-ws", ws, limit=120)
    assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
    pid = int(launched.stdout.strip().rpartition(" ")[2])
    assert net.until(lambda: (read_report(report).get("ready") or {}).get("pid") == pid, 90, step=0.01), "the app wrote nothing"
    return pid, read_report(report)["ready"]["at"]


def parts(entries):
    """The archive's entries of the fixture's page, a line each: the part, what came of it and who answered."""
    found = []
    for entry in entries:
        response = entry.get("response") or {}
        content, told = response.get("content") or {}, entry.get("_attrapp") or {}
        found.append(dict(part=web.part_of(entry["request"]["url"]), url=entry["request"]["url"], status=response.get("status"), served=entry.get("_served"),
                          rule=told.get("kind"), error=(entry.get("_error") or {}).get("text"), errorType=told.get("errorType"), sentTo=told.get("sentTo"),
                          answerHeld=told.get("answerHeld"), size=content.get("size"), kept=len(content.get("text") or ""),
                          source=entry["_webView"].get("source"), seconds=round(entry["time"] / 1000, 3), httpVersion=entry["request"].get("httpVersion")))
    return found


HELD = re.compile(r"attrapp-inspectable: web view (\d+)'s first navigation held ([\d.]+) s: (.*)")


def held_lines(udid, seconds):
    """What the library said of each first navigation it held in the last SECONDS, by pid."""
    shown = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(seconds)}s", "--style", "ndjson", "--predicate",
                          'eventMessage BEGINSWITH "attrapp-inspectable: "', limit=600)
    found = {}
    for line in shown.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        matched = HELD.search(event.get("eventMessage", ""))
        if matched:
            found.setdefault(event.get("processID"), []).append(dict(webView=int(matched.group(1)), seconds=float(matched.group(2)), why=matched.group(3)))
    return found


def told_lines(udid, seconds):
    """What the library said in the last SECONDS of each error it made as a phone's: the app's log lines, oldest first."""
    shown = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(seconds)}s", "--style", "ndjson", "--predicate",
                          'eventMessage BEGINSWITH "attrapp-inspectable: " AND (eventMessage CONTAINS "URLSession\'s" OR eventMessage CONTAINS " again")',
                          limit=600)
    lines = []
    for line in shown.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("eventMessage"):
            lines.append(event["eventMessage"].removeprefix("attrapp-inspectable: "))
    return lines


def middle(values):
    values = [value for value in values if value is not None]
    return round(statistics.median(values), 3) if values else None


def run(label, fixture, build_label, port=5860):
    """The journey: the fixture's page recorded and answered by each kind of rule and kind through the host."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = library(build_label)
    app = net.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    servers, home = web.serve(out, port), net.folder(udid)
    base, ws = servers["base"], servers["ws"]
    result = dict(label=label, fixture=fixture, library=f"build/webinspector-{build_label}/{LIBRARY}", app=bundle, device=dict(name=DEVICE, udid=udid),
                  servers=dict(base=base, ws=ws), weights={}, rounds=[])
    before, began, host, inserted, report = set(xctest.tool.processes()), time.time(), None, False, None

    def page_round(name, change=None, kind=None, limit=45):
        """The rules cleared and changed, then a round of the page: what the app was told, and each part's entry."""
        net.clear(home)
        if change:
            change()
        if kind is not None:
            net.kind(udid, kind)
            wanted = net.kind_value(kind)
            assert net.until(lambda: host.kinds.value(bundle) == wanted, 30, step=0.05), f"the host did not see the kind {kind}"
        synced = host.sync(15)
        last = (read_report(report).get("page") or {}).get("at", 0)
        mark, asked = len(host.entries), time.time()
        xctest.simctl("spawn", udid, "notifyutil", "-p", web.NOTIFY + "page", limit=60)
        told = net.until(lambda: (read_report(report).get("page") or {}).get("at", 0) > last, limit, step=0.05)
        net.until(lambda: host.quiet(asked), 20, step=0.05)
        page = read_report(report).get("page") if told else None
        with host.lock:
            entries = [entry for entry in host.entries[mark:] if net.started(entry) >= asked - 0.05]
        index = len(result["rounds"]) + 1
        (out / f"{index:02d}-{name}.har").write_text(json.dumps(har(entries), indent=1) + "\n")
        xctest.simctl("io", udid, "screenshot", str(out / f"{index:02d}-{name}.png"), limit=60)
        step = dict(name=name, rules=net.rules(home)[0], kind=net.kind_words(host.kinds.value(bundle)), synced=synced, app=page,
                    pageSeconds=round(page["at"] - asked, 3) if page else None, parts=parts(entries),
                    decisions=[each for each in host.decisions if each["at"] >= asked - host.began - 0.05], picture=f"{index:02d}-{name}.png")
        result["rounds"].append(step)
        say(f"{name}: {json.dumps(page)[:500]}")
        for each in step["parts"]:
            say(f"   {each['part']}: {each['status']} {each['served']} {each['rule'] or ''} {each['error'] or ''} {each['seconds']} s")
        return step

    def next_round():
        return (read_report(report).get("page") or {}).get("round", 0) + 1

    try:
        # The services that start only when asked for are on, as in a device that the stand-in makes light:
        # webinspectord is one.
        xctest.boot_empty(udid, list(JOBS), out, lazy="services")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        report = net.container(udid, bundle) / "Documents/web.json"
        net.clear(home)
        for name in ("answered.ndjson", "web.ndjson"):
            (home / name).unlink(missing_ok=True)
        net.kind(udid, ["none"])

        # As built: webinspectord lists no page of the app.
        pid, _ = launch(udid, bundle, base, ws, report)
        result["asBuilt"] = dict(pid=pid, relay=show(udid))
        say(f"as built: {json.dumps(result['asBuilt']['relay'])[:600]}")

        # With the library, put where the device's home screen puts libraries into every app it opens.
        inserted = xctest.insert(udid, dylib)
        result["inserted"] = inserted
        assert inserted, f"{DEVICE} has no folder of libraries"
        resident = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        host = Host(udid, only=bundle, out=out)
        pid, ready_at = launch(udid, bundle, base, ws, report)
        ready = net.until(lambda: host.ready.get(pid, 0) >= 1, 30, step=0.02)
        event = next((each for each in host.timeline if each["what"] == "ready" and each["details"].get("pid") == pid), None)
        result["withTheLibrary"] = dict(pid=pid, hostReady=ready, hostReadyAfterTheApp=round(event["time"] - ready_at, 3) if event else None,
                                        timeline=[dict(what=each["what"], after=round(each["time"] - ready_at, 3), **each["details"])
                                                  for each in host.timeline if each["details"].get("pid") == pid])
        say(f"with the library: {json.dumps(result['withTheLibrary'])[:600]}")

        page_round("recorded")
        page_round("passed", lambda: net.let_pass(home, "*"))
        page_round("answered", lambda: net.answer(home, "*/web/data.json*", body=json.dumps(dict(said="from a rule"))))
        own = web.page_html(next_round()).replace("<h1>Web, round", "<h1>Answered by a rule, round")
        page_round("answered-document", lambda: net.answer(home, "*/web/page.html*", status=201, headers=["Content-Type: text/html; charset=utf-8"],
                                                           body=own))
        page_round("answered-after", lambda: net.answer(home, "*/web/data.json*", body=json.dumps(dict(said="from a rule, later")), after=1.5))
        for error in net.ERRORS:
            page_round(f"fetch-{error}", lambda error=error: net.bad(home, error, "*/web/data.json*", after=1.0 if error == "timeout" else None))
        for error in net.ERRORS:                     # a timeout of the page's own takes the 20 s its request allows
            page_round(f"document-{error}", lambda error=error: net.bad(home, error, "*/web/page.html*"))
        page_round("document-timeout-after", lambda: net.bad(home, "timeout", "*/web/page.html*", after=1.0))
        page_round("slow", lambda: net.bad(home, "slow", "*/web/data.json*", after=1.5))
        page_round("slow-rate", lambda: net.bad(home, "slow", "*/web/page.js*", rate=100))
        page_round("pass-exception", lambda: (net.bad(home, "offline", "*/web/p*"), net.let_pass(home, "*/web/page.html*")))
        page_round("kind-offline", kind=["offline"])
        page_round("kind-offline-loopback", kind=["offline", "loopback"])
        own = web.page_html(next_round()).replace("<h1>Web, round", "<h1>Answered by a rule, round")
        page_round("kind-offline-loopback-answered", lambda: net.answer(home, "*/web/page.html*", headers=["Content-Type: text/html; charset=utf-8"],
                                                                        body=own), kind=["offline", "loopback"])
        recorded = page_round("kind-none", kind=["none"])

        # A recording played back with the servers gone. The page's URLs carry their round, so the round just recorded
        # is played for the next one (moved).
        number = (recorded["app"] or {}).get("round")
        source = json.loads((out / f"{len(result['rounds']):02d}-kind-none.har").read_text())
        (out / "play.har").write_text(json.dumps(moved(source, number, number + 1), indent=1) + "\n")
        for server in servers["servers"]:
            server.shutdown()
            server.server_close()
        page_round("played-servers-gone", lambda: net.play(home, out / "play.har", only=True))
        servers = web.serve(out, port)
        page_round("cleared")

        # A navigation to another site moves the page to a new web content process: a provisional page target, which
        # waits until the host has set it up.
        session = next(each for each in host.sessions.values() if each.details.get("pid") == pid)
        mark, asked = len(host.entries), time.time()
        evaluated = session.command("Runtime.evaluate", {"expression": f"location.href = 'http://localhost:{port}/web/page.html?round=900'"})
        whole = {"page", "page.css", "page.image", "page.script", "page.fetch"}
        found = lambda: {web.part_of(each["request"]["url"]) for each in host.entries[mark:] if "localhost" in each["request"]["url"]}
        net.until(lambda: found() >= whole, 30, step=0.05)
        net.until(lambda: host.quiet(asked), 10, step=0.05)
        with host.lock:
            entries = [each for each in host.entries[mark:] if net.started(each) >= asked - 0.05]
        (out / "crosssite.har").write_text(json.dumps(har(entries), indent=1) + "\n")
        result["crossSite"] = dict(evaluated=evaluated, allParts=found() >= whole, parts=parts(entries),
                                   targets=[dict(what=each["what"], after=round(each["time"] - asked, 3), **each["details"])
                                            for each in host.timeline if each["time"] >= asked and each["what"] in ("target", "ready")])
        say(f"cross-site: {json.dumps(result['crossSite'])[:800]}")

        # What the app's delegate was told of each document that failed, beside what a phone's URLSession says: its
        # domain and code, a URLError for Swift, and the URL the app asked for (since 10 December).
        result["errors"] = {step["name"]: dict(document=step["app"].get("document"), domain=step["app"].get("domain"), urlError=step["app"].get("urlError"),
                                               words=step["app"].get("words"), failingURL=step["app"].get("failingURLObject"),
                                               ownURL=step["app"].get("failingURLObject") == f"{base}/web/page.html?round={step['app'].get('round')}")
                            for step in result["rounds"] if (step["app"] or {}).get("domain")}
        result["errorsAsAPhone"] = bool(result["errors"]) and all(each["domain"] == "NSURLErrorDomain" and each["urlError"] not in (None, "no") and each["ownURL"]
                                                                  for each in result["errors"].values())
        result["toldAsAPhone"] = told_lines(udid, time.time() - began + 30)
        say(f"errors as a phone's: {result['errorsAsAPhone']}; the library said {len(result['toldAsAPhone'])} times that it changed one")

        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        recorded_round, passed_round = result["rounds"][0], result["rounds"][1]
        result["costs"] = dict(
            hostMegabytes=dict(before=round(resident / (1 << 20), 1), atTheMost=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1 << 20), 1)),
            webinspectord=[row for row in result["weights"]["withTheApp"]["inTheDevice"] if row.startswith("webinspectord")],
            pageSeconds=dict(recorded=recorded_round["pageSeconds"], passed=passed_round["pageSeconds"]),
            partSeconds=dict(recorded={each["part"]: each["seconds"] for each in recorded_round["parts"]},
                             passed={each["part"]: each["seconds"] for each in passed_round["parts"]}),
            entries=len(host.entries), problems=host.problems[:40])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if host:
            host.close()
            result["problems"] = host.problems
        for server in servers["servers"]:
            try:
                server.shutdown()
                server.server_close()
            except OSError:
                pass
        if inserted:                                 # the library is this journey's, not the device's
            (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY).unlink(missing_ok=True)
        net.clear(home)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


# The ways of starting: the host before the app or only once the page is asked for, with the library's hold or without.
WAYS = (("host-first", None, False), ("host-first-hold", 5.0, False), ("host-late", None, True), ("host-late-hold", 5.0, True))


def first(label, fixture, build_label, port=5860, times=10):
    """The first load: the fixture opened TIMES times for each way and asked for its page as soon as it is ready."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = library(build_label)
    app = net.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    servers, home = web.serve(out, port), net.folder(udid)
    base, ws = servers["base"], servers["ws"]
    hold_file = home / "web" / "hold"
    result = dict(label=label, fixture=fixture, library=f"build/webinspector-{build_label}/{LIBRARY}", app=bundle, device=dict(name=DEVICE, udid=udid),
                  times=times, weights={}, ways={})
    before, began, host, inserted = set(xctest.tool.processes()), time.time(), None, False
    try:
        xctest.boot_empty(udid, list(JOBS), out, lazy="services")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        report = net.container(udid, bundle) / "Documents/web.json"
        net.clear(home)
        net.kind(udid, ["none"])
        inserted = xctest.insert(udid, dylib)
        assert inserted, f"{DEVICE} has no folder of libraries"
        path = socket_path(udid)
        for way, hold, late in WAYS:
            hold_file.parent.mkdir(parents=True, exist_ok=True)
            if hold:
                hold_file.write_text(f"{hold}\n")    # read by the library as the app starts
            else:
                hold_file.unlink(missing_ok=True)
            host = None if late else Host(udid, only=bundle, path=path, keep_log=False)
            tries, since = [], time.time()
            for number in range(1, times + 1):
                pid, ready_at = launch(udid, bundle, base, ws, report)
                asked = time.time()
                xctest.simctl("spawn", udid, "notifyutil", "-p", web.NOTIFY + "page", limit=60)
                posted = time.time()
                if late:
                    host = Host(udid, only=bundle, path=path, keep_log=False)
                told = net.until(lambda: (read_report(report).get("page") or {}).get("round") == 1, 40, step=0.02)
                page = read_report(report).get("page") if told else None
                net.until(lambda: host.quiet(asked), 10, step=0.05)
                with host.lock:
                    mine = [each for each in host.entries if each["_webView"].get("appPid") == pid]
                    timeline = [dict(what=each["what"], after=round(each["time"] - ready_at, 3)) for each in host.timeline if each["details"].get("pid") == pid]
                recorded = sorted({web.part_of(each["request"]["url"]) for each in mine if "round=1" in each["request"]["url"]} - {None})
                tries.append(dict(number=number, pid=pid, recorded=recorded, caught="page" in recorded,
                                  hostReadyAfterTheApp=next((each["after"] for each in timeline if each["what"] == "ready"), None),
                                  askedAfterTheApp=round(asked - ready_at, 3), postedAfterTheApp=round(posted - ready_at, 3),
                                  pageSeconds=round(page["at"] - asked, 3) if page else None, app=page, timeline=timeline))
                say(f"{way} {number}: recorded {recorded}; host ready {tries[-1]['hostReadyAfterTheApp']} s after the app, "
                    f"asked {tries[-1]['askedAfterTheApp']} s after; page in {tries[-1]['pageSeconds']} s")
                if late:
                    host.close()
                    host = None
            if host:
                host.close()
                host = None
            held = held_lines(udid, time.time() - since + 30)
            for each in tries:
                each["held"] = held.get(each["pid"])
            result["ways"][way] = dict(hold=hold, late=late, tries=tries, summary=dict(
                times=len(tries), caught=sum(each["caught"] for each in tries), allParts=sum(len(each["recorded"]) == 5 for each in tries),
                hostReadyAfterTheApp=middle(each["hostReadyAfterTheApp"] for each in tries), askedAfterTheApp=middle(each["askedAfterTheApp"] for each in tries),
                pageSeconds=middle(each["pageSeconds"] for each in tries), held=middle((each["held"] or [{}])[0].get("seconds") for each in tries),
                heldUntilReady=sum(1 for each in tries if each["held"] and "is ready" in each["held"][0]["why"])))
            say(f"{way}: {json.dumps(result['ways'][way]['summary'])}")
        hold_file.unlink(missing_ok=True)
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if host:
            host.close()
        for server in servers["servers"]:
            server.shutdown()
            server.server_close()
        hold_file.unlink(missing_ok=True)
        if inserted:
            (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY).unlink(missing_ok=True)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


PUBLIC_PAGE = "https://example.com/"


def secure(label, fixture, build_label, port=5860, address=PUBLIC_PAGE):
    """A page over https from a public server, with no certificate in the device: the fixture's web view sent there,
    recorded through the host, answered by a rule, failed by rules and cut by the kind; what the page then shows, as
    WebKit tells it to Runtime.evaluate. The address's server is the Mac's network's, so it needs the Mac online."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = library(build_label)
    app = net.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    servers, home = web.serve(out, port), net.folder(udid)
    base, ws = servers["base"], servers["ws"]
    result = dict(label=label, fixture=fixture, library=f"build/webinspector-{build_label}/{LIBRARY}", app=bundle, address=address,
                  device=dict(name=DEVICE, udid=udid), visits=[])
    before, began, host, inserted = set(xctest.tool.processes()), time.time(), None, False
    try:
        xctest.boot_empty(udid, list(JOBS), out, lazy="services")
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        report = net.container(udid, bundle) / "Documents/web.json"
        net.clear(home)
        (home / "web.ndjson").unlink(missing_ok=True)
        net.kind(udid, ["none"])
        inserted = xctest.insert(udid, dylib)
        assert inserted, f"{DEVICE} has no folder of libraries"
        host = Host(udid, only=bundle, out=out)
        pid, _ = launch(udid, bundle, base, ws, report)
        assert net.until(lambda: host.ready.get(pid, 0) >= 1, 30, step=0.02), "the host did not set the page up"
        session = next(each for each in host.sessions.values() if each.details.get("pid") == pid)

        def visit(name, change=None, kind=None, query=""):
            net.clear(home)
            if change:
                change()
            net.kind(udid, kind or ["none"])
            wanted = net.kind_value(kind or ["none"])
            assert net.until(lambda: host.kinds.value(bundle) == wanted, 30, step=0.05), f"the host did not see the kind {kind}"
            synced = host.sync(15)
            url = address + query
            mark, asked = len(host.entries), time.time()
            evaluated = session.command("Runtime.evaluate", {"expression": f"location.href = {json.dumps(url)}"})
            mine = lambda: [each for each in host.entries[mark:] if each["request"]["url"] == url]
            net.until(lambda: mine(), 40, step=0.05)
            net.until(lambda: host.quiet(asked), 10, step=0.05)
            there = f"location.href === {json.dumps(url)} && document.readyState === 'complete'"
            arrived = net.until(lambda: session.command("Runtime.evaluate", {"expression": there, "returnByValue": True}, limit=5)
                                .get("result", {}).get("result", {}).get("value") is True, 15, step=0.2)
            said = session.command("Runtime.evaluate", {"expression": "JSON.stringify({href: location.href, title: document.title, "
                                                                      "text: (document.body ? document.body.innerText : '').slice(0, 160)})",
                                                        "returnByValue": True})
            shown = dict(json.loads(said.get("result", {}).get("result", {}).get("value") or "{}"), arrived=arrived)
            with host.lock:
                entries = [each for each in host.entries[mark:] if net.started(each) >= asked - 0.05]
            index = len(result["visits"]) + 1
            (out / f"{index:02d}-{name}.har").write_text(json.dumps(har(entries), indent=1) + "\n")
            xctest.simctl("io", udid, "screenshot", str(out / f"{index:02d}-{name}.png"), limit=60)
            step = dict(name=name, url=url, rules=net.rules(home)[0], kind=kind or ["none"], synced=synced, evaluated=evaluated, shown=shown,
                        entries=[dict(url=each["request"]["url"], status=(each.get("response") or {}).get("status"), served=each["_served"],
                                      error=(each.get("_error") or {}).get("text"), told=each.get("_attrapp"), httpVersion=each["request"]["httpVersion"],
                                      serverIPAddress=each.get("serverIPAddress"), ssl=each["timings"]["ssl"],
                                      size=((each.get("response") or {}).get("content") or {}).get("size"),
                                      kept=len(((each.get("response") or {}).get("content") or {}).get("text") or ""),
                                      source=each["_webView"].get("source"), seconds=round(each["time"] / 1000, 3)) for each in entries],
                        targets=[dict(what=each["what"], after=round(each["time"] - asked, 3), **each["details"])
                                 for each in host.timeline if each["time"] >= asked and each["what"] in ("target", "ready")],
                        decisions=[each for each in host.decisions if each["at"] >= asked - host.began - 0.05], picture=f"{index:02d}-{name}.png")
            result["visits"].append(step)
            say(f"{name}: shown {json.dumps(shown)[:300]}")
            for each in step["entries"]:
                say(f"   {each['url']}: {each['status']} {each['served']} {each['httpVersion']} ssl {each['ssl']} {each['error'] or ''} {each['seconds']} s")
            return step

        visit("recorded", query="?visit=1")
        visit("answered", lambda: net.answer(home, address + "*", headers=["Content-Type: text/html; charset=utf-8"],
                                             body="<!doctype html><title>From a rule</title><p>Answered by a rule for an https page.</p>"),
              query="?visit=2")
        visit("bad-offline", lambda: net.bad(home, "offline", address + "*"), query="?visit=3")
        visit("bad-refused", lambda: net.bad(home, "refused", address + "*"), query="?visit=4")
        visit("bad-dns", lambda: net.bad(home, "dns", address + "*"), query="?visit=5")
        visit("kind-offline", kind=["offline"], query="?visit=6")
        visit("cleared", query="?visit=7")
        result["problems"] = host.problems[:40]
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if host:
            host.close()
        for server in servers["servers"]:
            server.shutdown()
            server.server_close()
        if inserted:
            (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY).unlink(missing_ok=True)
        net.clear(home)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


# The first load of an app that loads its page as soon as it starts: experiments/network/web/first/First.m.

APP_SOURCE = HERE / "network" / "web" / "first" / "First.m"
APP_BUNDLE = "dev.scratch.simulacrum.first"
DELEGATES = ("none", "response", "action")
# The first-load ways; two with the host started a second after the web view was made, later than the page's own
# request goes out (about 0.67 s after), without the hold and with it; and three with no host: the hold file taken
# away as soon as the app has asked for its page, as the host does when it ends and `attrapp network DEVICE off`
# would; taken away while the app waits at its first navigation (the server not asked a second after the app asked);
# left behind with no host named, as an older host left it; and left behind naming a host that has ended, as by a host
# that was killed.
NO_HOST = ("none", "held", "left", "ended")
AT_LAUNCH_WAYS = (*WAYS, ("host-after-1-s", None, 1.0), ("host-after-1-s-hold", 5.0, 1.0),
                  ("no-host-hold-taken-away", 5.0, "none"), ("no-host-hold-taken-away-while-held", 5.0, "held"),
                  ("no-host-hold-left", 5.0, "left"), ("no-host-hold-left-ended", 5.0, "ended"))


def chosen(names, among, what):
    """The entries of AMONG (named by their first field, or themselves) that NAMES asks for; all of them for none."""
    known = [each[0] if isinstance(each, tuple) else each for each in among]
    unknown = sorted(set(names or ()) - set(known))
    assert not unknown, f"no such {what}: {', '.join(unknown)}; there are {', '.join(known)}"
    return [each for each, name in zip(among, known) if not names or name in names]


def build_app(label):
    """The app First, built for the iOS Simulator into build/webinspector-app-LABEL/First.app and signed ad hoc."""
    folder = ROOT / "build" / f"webinspector-app-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    app = folder / "First.app"
    app.mkdir()
    clang = [*CLANG[:CLANG.index("-framework")], "-framework", "Foundation", "-framework", "UIKit", "-framework", "WebKit"]
    made = subprocess.run(clang + [str(APP_SOURCE), "-o", str(app / "First")], capture_output=True, text=True, timeout=600)
    info = dict(CFBundleIdentifier=APP_BUNDLE, CFBundleExecutable="First", CFBundleName="First", CFBundleDisplayName="First",
                CFBundlePackageType="APPL", CFBundleShortVersionString="1.0", CFBundleVersion="1", CFBundleInfoDictionaryVersion="6.0",
                CFBundleSupportedPlatforms=["iPhoneSimulator"], DTPlatformName="iphonesimulator", MinimumOSVersion="17.0", UIDeviceFamily=[1],
                UILaunchScreen={}, UIApplicationSceneManifest=dict(UIApplicationSupportsMultipleScenes=False),
                NSAppTransportSecurity=dict(NSAllowsArbitraryLoads=True))
    (app / "Info.plist").write_bytes(plistlib.dumps(info, fmt=plistlib.FMT_BINARY))
    signed = subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", str(app)], capture_output=True, text=True,
                            timeout=300) if made.returncode == 0 else None
    (folder / "build.txt").write_text(made.stdout + made.stderr + (signed.stdout + signed.stderr if signed else ""))
    say(f"clang exited {made.returncode}, codesign {signed.returncode if signed else '-'}; build/webinspector-app-{label}")
    return made.returncode or (signed.returncode if signed else 1)


def open_first(udid, base, delegate, report, then=None):
    """First opened anew with DELEGATE: its pid, what `then` returned (called as soon as simctl says the app runs) and
    what the app said when it had asked for its page."""
    pathlib.Path(report).unlink(missing_ok=True)
    launched = xctest.simctl("launch", "--terminate-running-process", udid, APP_BUNDLE, "-base", base, "-delegate", delegate, limit=120)
    assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
    pid = int(launched.stdout.strip().rpartition(" ")[2])
    made = then() if then else None
    assert net.until(lambda: (read_report(report).get("ready") or {}).get("pid") == pid, 90, step=0.01), "the app wrote nothing"
    return pid, made, read_report(report)["ready"]


def server_hits(log, since, path="/web/page.html"):
    """When the page's server was asked for PATH since SINCE, from its log."""
    found = []
    try:
        lines = pathlib.Path(log).read_text().splitlines()
    except OSError:
        return found
    for line in lines:
        try:
            hit = json.loads(line)
        except ValueError:
            continue
        if hit.get("at", 0) >= since and hit.get("path", "").split("?")[0] == path:
            found.append(hit["at"])
    return found


def atlaunch(label, app_label, build_label, port=5860, times=10, ways=None, delegates=None):
    """The first load of an app that asks for its page as it starts (First), with each kind of navigation delegate, the
    host running before the app or started once simctl says the app runs, each with and without the library's hold;
    and with no host, the hold file taken away as soon as the app has asked for its page, taken away while the app
    waits at its first navigation, left behind, or left behind by a host that has ended. WAYS and DELEGATES name some
    of them; all when None."""
    at_launch_ways, delegates = chosen(ways, AT_LAUNCH_WAYS, "way"), chosen(delegates, DELEGATES, "delegate")
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = library(build_label)
    app = ROOT / "build" / f"webinspector-app-{app_label}" / "First.app"
    assert (app / "First").exists(), f"build/webinspector-app-{app_label} has no app; run `app {app_label}` first"
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    servers, home = web.serve(out, port), net.folder(udid)
    base = servers["base"]
    hold_file = home / "web" / "hold"
    result = dict(label=label, app=f"build/webinspector-app-{app_label}/First.app", library=f"build/webinspector-{build_label}/{LIBRARY}",
                  device=dict(name=DEVICE, udid=udid), times=times, weights={}, delegates={})
    before, began, host, inserted = set(xctest.tool.processes()), time.time(), None, False
    ended = subprocess.Popen(["/usr/bin/true"])      # a process that has ended, for the hold file of a host that has
    ended.wait()
    try:
        xctest.boot_empty(udid, list(JOBS), out, lazy="services")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        report = net.container(udid, APP_BUNDLE) / "Documents/first.json"
        net.clear(home)
        net.kind(udid, ["none"])
        inserted = xctest.insert(udid, dylib)
        assert inserted, f"{DEVICE} has no folder of libraries"
        path = socket_path(udid)
        for delegate in delegates:
            ways = result["delegates"][delegate] = {}
            for way, hold, late in at_launch_ways:
                nobody = late in NO_HOST
                hold_file.parent.mkdir(parents=True, exist_ok=True)
                if not hold:
                    hold_file.unlink(missing_ok=True)
                host = None if late else Host(udid, only=APP_BUNDLE, path=path, keep_log=False)
                tries, since = [], time.time()
                for number in range(1, times + 1):
                    if hold:                                  # read by the library as the app starts
                        hold_file.write_text(f"{hold} {ended.pid}\n" if late == "ended" else f"{hold}\n")
                    started = time.time()
                    pid, made, ready = open_first(udid, base, delegate, report,
                                                  then=(lambda: Host(udid, only=APP_BUNDLE, path=path, keep_log=False)) if late is True else None)
                    taken = come = None
                    if late == "held":                        # the app waits: the server not asked a second after it asked
                        net.until(lambda: server_hits(out / "server.log", ready["made"]) or time.time() >= ready["asked"] + 1.0, 5, step=0.01)
                    if late in ("none", "held"):
                        hold_file.unlink(missing_ok=True)
                        taken = time.time()
                    if isinstance(late, float):               # the host comes LATE seconds after the web view was made
                        net.until(lambda: time.time() >= ready["made"] + late, late + 5, step=0.01)
                        made, come = Host(udid, only=APP_BUNDLE, path=path, keep_log=False), time.time()
                    host = made or host
                    told = net.until(lambda: "page" in read_report(report), 40, step=0.02)
                    page = read_report(report).get("page") if told else None
                    mine, timeline = [], []
                    if host:
                        net.until(lambda: host.quiet(started), 10, step=0.05)
                        with host.lock:
                            mine = [each for each in host.entries if each["_webView"].get("appPid") == pid]
                            timeline = [dict(what=each["what"], after=round(each["time"] - ready["made"], 3)) for each in host.timeline
                                        if each["details"].get("pid") == pid]
                    recorded = sorted({web.part_of(each["request"]["url"]) for each in mine} - {None})
                    # not before the web view was made: an earlier try's page that stalled can be asked for after this try began
                    hits = server_hits(out / "server.log", max(started, ready["made"]))
                    tries.append(dict(number=number, pid=pid, recorded=recorded, caught="page" in recorded,
                                      hostReadyAfterTheWebView=next((each["after"] for each in timeline if each["what"] == "ready"), None),
                                      requestAfterTheWebView=round(hits[0] - ready["made"], 3) if hits else None,
                                      askedAfterTheWebView=round(ready["asked"] - ready["made"], 3),
                                      takenAwayAfterTheWebView=round(taken - ready["made"], 3) if taken else None,
                                      requestAfterTakenAway=round(hits[0] - taken, 3) if hits and taken else None,
                                      hostStartedAfterTheWebView=round(come - ready["made"], 3) if come else None,
                                      pageSeconds=round(page["at"] - ready["asked"], 3) if page else None, app=page, timeline=timeline))
                    say(f"{delegate} {way} {number}: recorded {recorded}; host ready {tries[-1]['hostReadyAfterTheWebView']} s after the web view, "
                        f"the server asked {tries[-1]['requestAfterTheWebView']} s after; page in {tries[-1]['pageSeconds']} s")
                    if late is True or isinstance(late, float):
                        host.close()
                        host = None
                if host:
                    host.close()
                    host = None
                held = held_lines(udid, time.time() - since + 30)
                for each in tries:
                    each["held"] = held.get(each["pid"])
                ways[way] = dict(hold=hold, late=late, tries=tries, summary=dict(
                    times=len(tries), caught=sum(each["caught"] for each in tries), allParts=sum(len(each["recorded"]) == 5 for each in tries),
                    hostReadyAfterTheWebView=middle(each["hostReadyAfterTheWebView"] for each in tries),
                    requestAfterTheWebView=middle(each["requestAfterTheWebView"] for each in tries),
                    requestAfterTakenAway=middle(each["requestAfterTakenAway"] for each in tries),
                    pageSeconds=middle(each["pageSeconds"] for each in tries), held=middle((each["held"] or [{}])[0].get("seconds") for each in tries),
                    heldUntilReady=sum(1 for each in tries if each["held"] and "is ready" in each["held"][0]["why"]),
                    heldTooLong=sum(1 for each in tries if each["held"] and "in time" in each["held"][0]["why"]),
                    heldUntilTakenAway=sum(1 for each in tries if each["held"] and "no longer" in each["held"][0]["why"])))
                say(f"{delegate} {way}: {json.dumps(ways[way]['summary'])}")
        hold_file.unlink(missing_ok=True)
        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        said = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int(time.time() - began) + 60}s", "--style", "compact", "--predicate",
                             'eventMessage BEGINSWITH "attrapp-inspectable: " AND NOT eventMessage CONTAINS "first navigation held"', limit=600)
        result["librarySaid"] = sorted({line.split("attrapp-inspectable: ", 1)[1] for line in said.stdout.splitlines() if "attrapp-inspectable: " in line})
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if host:
            host.close()
        for server in servers["servers"]:
            server.shutdown()
            server.server_close()
        hold_file.unlink(missing_ok=True)
        if inserted:
            (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY).unlink(missing_ok=True)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def cost(label, fixture, build_label, port=5860, rounds=10):
    """What the host costs: its own memory as a process of its own (the way `host` runs), webinspectord's, and how long
    the page's chain of loads takes (the server's first request of a round to its last, page.html to data.json, which
    two stops lie on) with no host, with the host recording, and with every request stopped at the host and let go."""
    import signal
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = library(build_label)
    app = net.fixture_app(fixture)
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    servers, home = web.serve(out, port), net.folder(udid)
    base, ws = servers["base"], servers["ws"]
    result = dict(label=label, fixture=fixture, library=f"build/webinspector-{build_label}/{LIBRARY}", app=bundle, device=dict(name=DEVICE, udid=udid),
                  rounds=rounds, ways={}, weights={})
    before, began, process, inserted, report = set(xctest.tool.processes()), time.time(), None, False, None

    def hits(number):
        """When the server got each part of one round of the page."""
        found = {}
        for line in (out / "server.log").read_text().splitlines():
            hit = json.loads(line)
            if hit.get("path", "").endswith(f"?round={number}"):
                found.setdefault(hit["path"].split("?")[0].rsplit("/", 1)[-1], hit["at"])
        return found

    def page():
        last = (read_report(report).get("page") or {}).get("at", 0)
        xctest.simctl("spawn", udid, "notifyutil", "-p", web.NOTIFY + "page", limit=60)
        net.until(lambda: (read_report(report).get("page") or {}).get("at", 0) > last, 45, step=0.02)
        return read_report(report).get("page") or {}

    def rounds_of(way):
        found = []
        for _ in range(rounds):
            said = page()
            got = hits(said.get("round"))
            found.append(dict(round=said.get("round"), fetch=said.get("fetch"),
                              chain=round(got["data.json"] - got["page.html"], 4) if {"data.json", "page.html"} <= set(got) else None,
                              toReport=round(said["at"] - got["page.html"], 4) if said.get("at") and "page.html" in got else None))
        result["ways"][way] = dict(chain=middle(each["chain"] for each in found), toReport=middle(each["toReport"] for each in found), rounds=found)
        say(f"{way}: chain {result['ways'][way]['chain']} s, page.html to the app's word {result['ways'][way]['toReport']} s")

    def recorded(kind=None):
        try:
            lines = (home / "web.ndjson").read_text().splitlines()
        except OSError:
            return []
        return [entry for entry in map(json.loads, lines) if kind is None or (entry.get("_attrapp") or {}).get("kind") == kind]

    try:
        xctest.boot_empty(udid, list(JOBS), out, lazy="services")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        report = net.container(udid, bundle) / "Documents/web.json"
        net.clear(home)
        (home / "web.ndjson").unlink(missing_ok=True)
        net.kind(udid, ["none"])
        inserted = xctest.insert(udid, dylib)
        assert inserted, f"{DEVICE} has no folder of libraries"
        pid, _ = launch(udid, bundle, base, ws, report)
        # WebKit's own slow network for a page, which Safari's Web Inspector offers on a Mac.
        relay = Relay(socket_path(udid))
        try:
            relay.wait(lambda: any(each.get("pid") == pid for each in relay.applications.values()), 20)
            app_id = next(key for key, each in relay.applications.items() if each.get("pid") == pid)
            number = next(key for key, each in (relay.listing(app_id, 20) or {}).items() if each["type"] == "WIRTypeWebPage")
            session = relay.attach(app_id, number)
            relay.wait(lambda: session.main, 20)
            result["emulatedConditions"] = session.command("Network.setEmulatedConditions", {"bytesPerSecondLimit": 2000})
            session.close()
        finally:
            relay.close()
        say(f"Network.setEmulatedConditions: {result['emulatedConditions']}")
        rounds_of("no-host")
        result["weights"]["noHost"] = xctest.weight(udid, before)
        with open(out / "host.log", "w") as log:
            process = subprocess.Popen([sys.executable, str(pathlib.Path(__file__).resolve()), "host", udid, f"--app={bundle}", f"--out={out / 'host'}"],
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        assert net.until(lambda: (home / "web" / f"ready-{pid}").exists(), 60, step=0.05), "the host did not set the page up"
        rounds_of("host-recording")
        net.let_pass(home, "*")
        assert net.until(lambda: page() and recorded("pass"), 20, step=0.1), "the host did not stop requests"
        rounds_of("host-stopping")
        result["weights"]["withTheHost"] = xctest.weight(udid, before)
        net.clear(home)
        process.send_signal(signal.SIGINT)
        process.wait(60)
        result["hostEnded"] = dict(exit=process.returncode, readyLeft=(home / "web" / f"ready-{pid}").exists(),
                                   hostFileLeft=(home / "web" / "host.json").exists())
        result["weights"]["afterTheHost"] = xctest.weight(udid, before)
        kept = json.loads((out / "host" / "host.json").read_text())
        trips = {}
        for method, seconds in kept.get("trips", []):
            trips.setdefault(method, []).append(seconds)
        entries = recorded()
        by_way = lambda way: {each["round"] for each in result["ways"][way]["rounds"]}
        of = lambda way: [each for each in entries if any(each["request"]["url"].endswith(f"?round={number}") for number in by_way(way))]
        result["costs"] = dict(
            hostMaxResidentMegabytes=kept.get("maxResidentMegabytes"), problems=kept.get("problems"),
            trips={method: dict(count=len(values), median=middle(values), most=max(values)) for method, values in trips.items()},
            partSeconds={way: {part: middle(each["time"] / 1000 for each in of(way) if web.part_of(each["request"]["url"]) == part)
                               for part in ("page", "page.css", "page.image", "page.script", "page.fetch")} for way in ("host-recording", "host-stopping")},
            webinspectord=[row for row in result["weights"]["withTheHost"]["inTheDevice"] if row.startswith("webinspectord")],
            notifyutilWithTheHost=[row for row in result["weights"]["withTheHost"]["inTheDevice"] if row.startswith("notifyutil")],
            notifyutilAfterTheHost=[row for row in result["weights"]["afterTheHost"]["inTheDevice"] if row.startswith("notifyutil")])
        say(f"costs: {json.dumps(result['costs'])[:1500]}")
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, StopIteration) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if process and process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(60)
            except subprocess.TimeoutExpired:
                process.kill()
        for server in servers["servers"]:
            server.shutdown()
            server.server_close()
        if inserted:
            (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY).unlink(missing_ok=True)
        net.clear(home)
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
        say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return result


def serve(device, app=None, seconds=None, out=None, hold=None, megabytes=1.0, errors="network", log=False):
    """`host`: the host for a booted device until it is stopped (SIGINT or SIGTERM), the device shuts down, or for
    SECONDS."""
    import signal

    def stop(number, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    udid = xctest.device(device, make=False)[0] or device
    shown = lambda entry: say(f"{(entry.get('response') or {}).get('status', '-')} {entry['_served']} {entry['request']['method']} {entry['request']['url']}")
    host = Host(udid, only=app, out=out, limit=int(float(megabytes) * (1 << 20)), hold=None if hold is None else float(hold), errors=errors,
                keep_log=bool(out) and log, on_entry=shown)
    say(f"the host is attached to the webinspectord of {udid}{' for ' + app if app else ''}; ctrl-c ends it")
    end = time.time() + float(seconds) if seconds else None
    try:
        while not host.relay.closed and (end is None or time.time() < end):
            host.done.wait(0.5 if end is None else max(0.0, min(0.5, end - time.time())))
    except KeyboardInterrupt:
        pass
    finally:
        host.close()
    if not out:
        print(json.dumps(host.har(), indent=1))


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["up"] and len(arguments) == 2:
        up(arguments[1])
        return
    if arguments[:1] == ["down"] and len(arguments) == 1:
        down()
        return
    if arguments[:1] == ["list"] and len(arguments) == 2:
        udid = xctest.device(arguments[1], make=False)[0] or arguments[1]
        print(json.dumps(show(udid, float(options.get("seconds", 10))), indent=1, default=str))
        return
    if arguments[:1] == ["host"] and len(arguments) == 2:
        serve(arguments[1], options.get("app"), options.get("seconds"), options.get("out"), options.get("hold"), options.get("megabytes", 1.0),
              options.get("errors", "network"), "--log" in sys.argv[2:])
        return
    if arguments[:1] == ["run"] and len(arguments) == 4:
        run(arguments[1], arguments[2], arguments[3], int(options.get("port", 5860)))
        return
    if arguments[:1] == ["first"] and len(arguments) == 4:
        first(arguments[1], arguments[2], arguments[3], int(options.get("port", 5860)), int(options.get("times", 10)))
        return
    if arguments[:1] == ["cost"] and len(arguments) == 4:
        cost(arguments[1], arguments[2], arguments[3], int(options.get("port", 5860)), int(options.get("rounds", 10)))
        return
    if arguments[:1] == ["app"] and len(arguments) == 2:
        raise SystemExit(build_app(arguments[1]))
    if arguments[:1] == ["https"] and len(arguments) == 4:
        secure(arguments[1], arguments[2], arguments[3], int(options.get("port", 5860)), options.get("address", PUBLIC_PAGE))
        return
    if arguments[:1] == ["atlaunch"] and len(arguments) == 4:
        atlaunch(arguments[1], arguments[2], arguments[3], int(options.get("port", 5860)), int(options.get("times", 10)),
                 options["ways"].split(",") if options.get("ways") else None, options["delegates"].split(",") if options.get("delegates") else None)
        return
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
