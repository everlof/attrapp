#!/usr/bin/env python3
"""A phone as the camera, the microphone, the motion and the position of the apps in a Simulator device (TODO T54).

A page that the Mac serves to a phone on its network, over https, sends what the phone's camera sees, what its
microphone hears, how it is held and moved, and where it is. This hands each to the stand-in that gives an app in the
device that sensor: the pictures to the camera host (camera-host.swift, its `phone` source), the sound and the motion to
the audio and motion libraries in the apps (their `live` kinds, which read them over a link on 127.0.0.1), and the
position to `simctl location`. Nothing is installed on the phone: its browser asks the person holding it for each.

    phone_device.py serve DEVICE [--port=5891] [--feed=5890] [--camera=5820] [--address=IP]
                                        the page on the Mac's address in its network, with a key of its own in the
                                        address, until it is stopped; prints the address and a QR code of it. Links the
                                        three libraries into the apps the device opens from then on, starts a camera host
                                        where none serves, and puts back what it changed when it stops. Boots nothing
    phone_device.py probe LABEL [--motion=BUILD] [--audio=BUILD]
                                        the host asked as a phone asks it and as the libraries ask it, by clients of
                                        this script's: a QR code in a picture, a tone at 44.1 kHz, a phone tilted and
                                        turned, a position and a wrong key; then the motion and audio libraries of
                                        build/motion-BUILD and build/audio-BUILD (the newest unless given) in their probe
                                        tools, run against the Simulator runtime as ordinary processes, told a phone
                                        held up and turning and a tone as it streams. Into evidence/LABEL. Boots
                                        nothing; no phone
    phone_device.py page LABEL [--engine=chromium|webkit]
                                        the page itself in a desktop browser of Playwright's (WebKit as an iPhone's
                                        Safari), its camera, microphone and motion made up by phone/try.js before the
                                        page's own script runs, so no real one is opened and nobody is asked, against
                                        the host with no device: a QR code its camera sees, its tone, the phone held up,
                                        its position, and that Stop stops them. Into evidence/LABEL. Boots nothing
    phone_device.py run LABEL           a phone of this script's, through `serve` as `attrapp phone` runs it, to the
                                        fixtures' apps in the lab's almost-empty device, which it boots: Scanner reads
                                        a QR code the phone's camera sees, Ears hears the phone's tone, Moves is told the
                                        phone held up, and the position goes to simctl. Then `serve` stopped and what it
                                        changed checked as put back, and the device shut down. Into evidence/LABEL

What a phone's browser gives and what this makes of it (the W3C's Device Orientation and Motion, Media Capture and
Geolocation; how Safari on an iPhone gives each is read in WebKit's documentation and **not yet seen on a phone**):
  - The attitude: deviceorientation's alpha, beta and gamma are the same Euler angles in the same order as the motion
    library's yaw, pitch and roll (about z, then x, then y), so pitch is beta and roll gamma. Its yaw is measured from
    magnetic north to the phone's x axis, the web's alpha from north to its top, so yaw is alpha less 90 degrees; on an
    iPhone alpha starts wherever the phone pointed, and webkitCompassHeading (clockwise) gives north.
  - The accelerometer: the W3C's accelerationIncludingGravity of a phone lying face up is +9.8 on z, CoreMotion's -1 g,
    and Safari on iOS has been reported to give CoreMotion's sign. So the sign is found from the samples themselves: the
    one that puts the reading along the gravity that the attitude says.
  - The rotation rate is worked out from the attitude's change between samples, in the phone's axes, so that it is the
    rate that turns the attitude an app is told, whatever order a browser gives rotationRate's three angles in.
  - The sound comes at the rate of the page's AudioContext and is put at the library's 48 kHz by straight lines between
    samples.
"""
import array
import base64
import http.server
import ipaddress
import json
import math
import os
import pathlib
import plistlib
import queue
import secrets
import signal
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down
import audio_device                                # what the apps hear: hear.json in the device
import camera_device                               # the camera host and its protocol
import motion_device                               # how the phone moves for the apps: motion.json in the device

ROOT = xctest.ROOT
PAGE = HERE / "phone"                              # page.html and worklet.js, what the phone opens
STATE = ROOT / "devices" / "phone"                 # the page's certificate, this Mac's own
PORT, FEED, CAMERA = 5891, 5890, 5820
RATE = audio_device.RATE                           # the libraries' microphone: 48 kHz, one channel, 32-bit float
G = 9.80665                                        # m/s² in a g, as the web's accelerations are given and CoreMotion's are not
MOST_BODY = 8 << 20                                # the largest thing a phone may send at once: a picture
LOCATED_EVERY = 1.0                                # seconds between two positions handed to simctl, at most one a second


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


# The motion, in the motion library's terms.

def times(a, b):
    """Two quaternions (w, x, y, z) multiplied, as attrapp-motion.m's Times."""
    return (a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3], a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
            a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1], a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0])


def attitude(pitch, roll, yaw):
    """CoreMotion's attitude of Euler angles in radians: the yaw about the vertical, then the pitch about the phone's x
    axis, then the roll about its y axis (attrapp-motion.m's Attitude; the web's Z-X'-Y'' order too)."""
    z = (math.cos(yaw / 2), 0, 0, math.sin(yaw / 2))
    x = (math.cos(pitch / 2), math.sin(pitch / 2), 0, 0)
    y = (math.cos(roll / 2), 0, math.sin(roll / 2), 0)
    return times(times(z, x), y)


def into_phone(q, v):
    """A vector of the reference frame in the phone's axes: the attitude's inverse rotation (attrapp-motion.m's IntoPhone)."""
    r = times(times((q[0], -q[1], -q[2], -q[3]), (0, *v)), q)
    return r[1:]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def triple(value):
    """Three numbers from the page, or None where the browser had none."""
    if not isinstance(value, list) or len(value) != 3 or not all(isinstance(each, (int, float)) for each in value):
        return None
    return [float(each) for each in value]


class Motion:
    """A phone's motion as its page reports it, turned into the motion library's samples: the attitude as pitch, roll
    and yaw in degrees, the rotation rate in radians a second, the user's acceleration and what the accelerometer reads
    in g, all in the phone's axes, which are the web's too (x to the right of the screen, y to its top, z out of it)."""

    def __init__(self):
        self.votes = 0                             # for CoreMotion's sign (+) against the W3C's (-), from the samples
        self.previous = None                       # (seconds, attitude) of the last sample with an attitude
        self.rotation = [0.0, 0.0, 0.0]

    def sign(self, ios):
        if abs(self.votes) >= 3:
            return 1 if self.votes > 0 else -1
        return 1 if ios else -1

    def sample(self, given, ios=False):
        """One of the page's samples, {"t": ms, "o": [alpha, beta, gamma], "h": compass, "a": [...], "g": [...]}, as
        the library's; None where it says nothing the library takes."""
        found = {}
        oriented, compass = triple(given.get("o")), given.get("h")
        q = None
        if oriented:
            alpha, beta, gamma = oriented
            if isinstance(compass, (int, float)) and 0 <= compass <= 360:
                alpha = (360 - compass) % 360
            yaw = alpha - 90
            found["attitude"] = [round(beta, 3), round(gamma, 3), round(yaw, 3)]
            q = attitude(math.radians(beta), math.radians(gamma), math.radians(yaw))
            seconds = float(given.get("t", 0)) / 1000
            if self.previous and 0 < seconds - self.previous[0] < 0.5:
                turned = times((self.previous[1][0], -self.previous[1][1], -self.previous[1][2], -self.previous[1][3]), q)
                if turned[0] < 0:
                    turned = tuple(-each for each in turned)
                rate = [2 * each / (seconds - self.previous[0]) for each in turned[1:]]
                self.rotation = [0.5 * old + 0.5 * new for old, new in zip(self.rotation, rate)]
            elif not self.previous or seconds - self.previous[0] >= 0.5:
                self.rotation = [0.0, 0.0, 0.0]
            self.previous = (seconds, q)
            found["rotation"] = [round(each, 5) for each in self.rotation]
        total, user = triple(given.get("g")), triple(given.get("a"))
        if total:
            reading = [each / G for each in total]
            if q:
                gravity = into_phone(q, (0, 0, -1))
                size = math.sqrt(dot(reading, reading))
                along = dot(reading, gravity)
                if 0.5 < size < 1.5 and abs(along) > 0.5 * size:
                    self.votes = max(-20, min(20, self.votes + (1 if along > 0 else -1)))
            found["acceleration"] = [round(self.sign(ios) * each, 5) for each in reading]
        if user:
            found["user"] = [round(self.sign(ios) * each / G, 5) for each in user]
        elif total and q:
            gravity = into_phone(q, (0, 0, -1))
            found["user"] = [round(a - b, 5) for a, b in zip(found["acceleration"], gravity)]
        return found or None


class Sound:
    """The phone's microphone put at the library's rate: what the page sends at its AudioContext's rate, made 48 kHz by
    straight lines between samples, with where it is carried from one piece to the next."""

    def __init__(self):
        self.rate = None
        self.position = 0.0                        # of the next sample made, in the given samples, from the last one kept
        self.last = 0.0

    def resample(self, data, rate):
        """32-bit float samples (little-endian, one channel) at RATE as samples at the library's rate, as bytes."""
        given = array.array("f")
        given.frombytes(data[:len(data) - len(data) % 4])
        if sys.byteorder != "little":
            given.byteswap()
        if not given:
            return b""
        if rate != self.rate:
            self.rate, self.position, self.last = rate, 0.0, given[0]
        if abs(rate - RATE) < 0.5:
            made = given
        else:
            step, made, count, position = rate / RATE, array.array("f"), len(given), self.position
            before = self.last
            while position < count:
                index = int(position)
                fraction = position - index
                left = before if index == 0 else given[index - 1]
                made.append(left + (given[index] - left) * fraction)
                position += step
            self.position = position - count
        self.last = given[-1]
        if sys.byteorder != "little":
            made.byteswap()
        return made.tobytes()


# What the libraries take the phone's sound and motion from.

class Feed:
    """The link the libraries in the device's apps take the phone's sound and motion from, on 127.0.0.1: a client says
    what it wants in a first line of JSON, {"want": "audio"} or {"want": "motion"}, with its app's name, and is then sent
    it as it comes: the sound as 32-bit float samples at 48 kHz, one channel, and the motion as a line of JSON for each
    sample. A client that falls behind loses what it could not take."""

    def __init__(self, port):
        self.clients = dict(audio=[], motion=[])
        self.lock = threading.Lock()
        self.listener = socket.create_server(("127.0.0.1", port))
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try:
                link, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=(link,), daemon=True).start()

    def serve(self, link):
        client = None
        try:
            link.settimeout(10)
            hello = json.loads(link.makefile("rb").readline(4096) or b"{}")
            if not isinstance(hello, dict) or hello.get("want") not in self.clients:
                return
            client = (queue.Queue(maxsize=100), hello)
            with self.lock:
                self.clients[hello["want"]].append(client)
            say(f"{hello.get('app') or 'an app'} takes the phone's {hello['want']}")
            link.settimeout(5)                     # an app that stops reading, suspended, is let go
            while True:
                data = client[0].get()
                if data is None:
                    return
                link.sendall(data)
        except (OSError, ValueError):
            pass
        finally:
            if client:
                with self.lock:
                    self.clients[client[1]["want"]].remove(client)
                say(f"{client[1].get('app') or 'an app'} no longer takes the phone's {client[1]['want']}")
            link.close()

    def give(self, kind, data):
        with self.lock:
            clients = list(self.clients[kind])
        for out, _ in clients:
            try:
                out.put_nowait(data)
            except queue.Full:
                pass
        return len(clients)

    def taking(self):
        with self.lock:
            return {kind: sorted({hello.get("app") or "?" for _, hello in clients}) for kind, clients in self.clients.items()}

    def close(self):
        self.listener.close()
        with self.lock:
            for clients in self.clients.values():
                for out, _ in clients:
                    out.put(None)


class Pictures:
    """The phone's pictures handed to the camera host as 'P' messages, over one link kept open."""

    def __init__(self, port):
        self.port, self.link, self.sent = port, None, 0
        self.lock = threading.Lock()

    def give(self, jpeg, position):
        header = json.dumps(dict(position=position)).encode()
        message = camera_device.message(b"P", struct.pack(">I", len(header)) + header + jpeg)
        with self.lock:
            for _ in range(2):
                try:
                    if self.link is None:
                        self.link = socket.create_connection(("127.0.0.1", self.port), timeout=5)
                    self.link.sendall(message)
                    self.sent += 1
                    return True
                except OSError:
                    if self.link:
                        self.link.close()
                    self.link = None
        return False


class Place:
    """The phone's position handed to `simctl location`, one at a time apart from the page's requests: the newest
    waiting replaces one not yet given, and none more often than a second. Without a device, only kept."""

    def __init__(self, udid):
        self.udid, self.given, self.waiting = udid, [], None
        self.ready = threading.Condition()
        threading.Thread(target=self.run, daemon=True).start()

    def give(self, latitude, longitude):
        with self.ready:
            self.waiting = (latitude, longitude)
            self.ready.notify()

    def run(self):
        while True:
            with self.ready:
                while self.waiting is None:
                    self.ready.wait()
                latitude, longitude = self.waiting
                self.waiting = None
            began = time.time()
            entry = dict(at=round(began, 3), latitude=latitude, longitude=longitude)
            if self.udid:
                done = xctest.simctl("location", self.udid, "set", f"{latitude:.7f},{longitude:.7f}", limit=60)
                entry["exit"] = done.returncode
                if done.returncode:
                    say(f"simctl location exited {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}")
            self.given.append(entry)
            time.sleep(max(0.0, LOCATED_EVERY - (time.time() - began)))

    def clear(self):
        if self.udid and self.given:
            xctest.simctl("location", self.udid, "clear", limit=60)


class Host:
    """What the page's requests are handed to, and what it is told back."""

    def __init__(self, udid, name, key, feed_port, camera_port):
        self.udid, self.name, self.key = udid, name, key
        self.feed, self.pictures, self.place = Feed(feed_port), Pictures(camera_port), Place(udid)
        self.motion, self.sound = Motion(), Sound()
        self.counts = dict(camera=0, audio=0, motion=0, location=0)
        self.lock = threading.Lock()

    def count(self, kind, number=1):
        with self.lock:
            self.counts[kind] += number

    def picture(self, jpeg, position):
        if not jpeg.startswith(b"\xff\xd8"):
            raise ValueError("a picture is a JPEG")
        if not self.pictures.give(jpeg, "front" if position == "front" else "back"):
            raise ValueError(f"no camera host answers on 127.0.0.1:{self.pictures.port}")
        self.count("camera")

    def audio(self, data, rate):
        if not 8000 <= rate <= 192000:
            raise ValueError(f"a rate of {rate} Hz")
        made = self.sound.resample(data, rate)
        self.feed.give("audio", made)
        self.count("audio", len(made) // 4)

    def moved(self, given):
        samples, ios = given.get("samples"), bool(given.get("ios"))
        if not isinstance(samples, list):
            raise ValueError("no samples")
        lines = []
        for each in samples[:600]:
            found = self.motion.sample(each, ios) if isinstance(each, dict) else None
            if found:
                lines.append(json.dumps(found, separators=(",", ":")) + "\n")
        if lines:
            self.feed.give("motion", "".join(lines).encode())
        self.count("motion", len(lines))

    def located(self, given):
        latitude, longitude = float(given["lat"]), float(given["lon"])
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise ValueError("a position off the earth")
        self.place.give(latitude, longitude)
        self.count("location")

    def status(self):
        with self.lock:
            counts = dict(self.counts)
        return dict(device=self.name, given=counts, taking=self.feed.taking(), cameraPictures=self.pictures.sent,
                    located=self.place.given[-1] if self.place.given else None)


class Page(http.server.BaseHTTPRequestHandler):
    """The page and what it sends: GET / and /worklet.js are the page; everything else asks for the key in the header
    X-Attrapp-Key, which the page reads from its address's fragment, where the Mac's printed address has it."""
    protocol_version = "HTTP/1.1"
    server_version = "attrapp-phone"

    def log_message(self, *arguments):
        pass

    def answer(self, status, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        if secrets.compare_digest(self.headers.get("X-Attrapp-Key", "").encode(), self.server.host.key.encode()):
            return True
        self.answer(403, dict(problem="this page's address has no key, or an old one: open the address that `attrapp phone` printed"))
        return False

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            return self.answer(200, (PAGE / "page.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/worklet.js":
            return self.answer(200, (PAGE / "worklet.js").read_bytes(), "text/javascript; charset=utf-8")
        if path == "/status":
            if self.allowed():
                self.answer(200, self.server.host.status())
            return
        self.answer(404, dict(problem="no such page"))

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MOST_BODY:
            self.close_connection = True
            return self.answer(413, dict(problem=f"more than {MOST_BODY} bytes"))
        body = self.rfile.read(length)             # read whatever comes, so that the next request on the link is in step
        if not self.allowed():
            return
        parts = urllib.parse.urlparse(self.path)
        asked, host = urllib.parse.parse_qs(parts.query), self.server.host
        try:
            if parts.path == "/camera":
                host.picture(body, asked.get("position", ["back"])[0])
            elif parts.path == "/audio":
                host.audio(body, float(asked.get("rate", [RATE])[0]))
            elif parts.path == "/motion":
                host.moved(json.loads(body))
            elif parts.path == "/location":
                host.located(json.loads(body))
            else:
                return self.answer(404, dict(problem="no such thing to send"))
        except (ValueError, KeyError, TypeError) as error:
            return self.answer(400, dict(problem=str(error)))
        self.answer(200, host.status())


class Server(http.server.ThreadingHTTPServer):
    """The page's server, each connection's TLS handshake in that connection's own thread: a phone that is still
    showing the certificate's warning holds up nobody else."""
    daemon_threads = True

    def __init__(self, address, context, host):
        super().__init__(address, Page)
        self.context, self.host = context, host

    def finish_request(self, request, client_address):
        request.settimeout(60)
        try:
            request = self.context.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return                                 # the browser's first look, before the person accepted the certificate
        self.RequestHandlerClass(request, client_address, self)


# The Mac's side: its address, its certificate, the QR code.

def address():
    """This Mac's address on the network its traffic leaves by, which a phone on that network reaches. A UDP socket
    connected toward an address of the documentation's range sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))
            return probe.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def certificate(names):
    """A certificate of the Mac's own for the page, for NAMES (addresses and host names), made again when it names
    others or has less than ten days left: the key's file and the certificate's."""
    STATE.mkdir(parents=True, exist_ok=True)
    key, cert, named = STATE / "key.pem", STATE / "cert.pem", STATE / "names.json"
    wanted = sorted(set(names))
    try:
        fresh = json.loads(named.read_text()) == wanted and cert.stat().st_mtime > time.time() - 20 * 86400
    except (OSError, ValueError):
        fresh = False
    if not fresh:
        def kind(name):
            try:
                ipaddress.ip_address(name)
                return f"IP:{name}"
            except ValueError:
                return f"DNS:{name}"
        new_key, new_cert = STATE / f"key-{os.getpid()}.pem", STATE / f"cert-{os.getpid()}.pem"
        subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(new_key), "-out", str(new_cert),
                        "-days", "30", "-subj", "/CN=attrapp phone", "-addext", "subjectAltName=" + ",".join(kind(name) for name in wanted),
                        "-addext", "extendedKeyUsage=serverAuth"], check=True, capture_output=True, timeout=60)
        os.chmod(new_key, 0o600)
        os.replace(new_key, key)
        os.replace(new_cert, cert)
        named.write_text(json.dumps(wanted) + "\n")
    return key, cert


QR = """
ObjC.import('CoreImage'); ObjC.import('AppKit');
function run(argv) {
  const filter = $.CIFilter.filterWithName('CIQRCodeGenerator');
  filter.setValueForKey($(argv[0]).dataUsingEncoding($.NSUTF8StringEncoding), 'inputMessage');
  filter.setValueForKey($('M'), 'inputCorrectionLevel');
  const picture = $.NSBitmapImageRep.alloc.initWithCIImage(filter.outputImage);
  const rows = [];
  for (let y = 0; y < picture.pixelsHigh; y++) {
    let row = '';
    for (let x = 0; x < picture.pixelsWide; x++) row += picture.colorAtXY(x, y).brightnessComponent < 0.5 ? '1' : '0';
    rows.push(row);
  }
  return rows.join('\\n');
}
"""


def qr_lines(text):
    """TEXT as a QR code for a terminal, two of its rows to a line, dark on light whatever the terminal's colours;
    None where CoreImage could not be asked (osascript's JavaScript)."""
    try:
        done = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", QR, text], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    rows = [row for row in done.stdout.split() if row and set(row) <= {"0", "1"}]
    if done.returncode or not rows:
        return None
    width = len(rows[0])
    rows = ["0" * width] * 2 + rows + ["0" * width] * 3
    halves = {("0", "0"): " ", ("1", "0"): "▀", ("0", "1"): "▄", ("1", "1"): "█"}
    return ["\033[30;47m  " + "".join(halves[top, bottom] for top, bottom in zip(rows[index], rows[index + 1])) + "  \033[0m"
            for index in range(0, len(rows) - 1, 2)]


# Serving a device.

def library(name, pattern):
    """The newest build of a stand-in's library, or None."""
    builds = sorted((ROOT / "build").glob(f"{pattern}/{name}"), key=lambda path: path.stat().st_mtime)
    return builds[-1] if builds else None


def camera_build():
    """The label of the newest build of the camera host, build/camera-LABEL."""
    newest = library(camera_device.HOST, "camera-*")
    assert newest, "no camera host is built; run `python3 experiments/camera_device.py build LABEL` first"
    return newest.parent.name[len("camera-"):]


def put(home, name, content):
    """A file of the device's that a library reads, written in one move under a name of this process's own; None
    takes it away. Unlike audio_device.keep, nothing else in the folder goes: a sound file that was set stays."""
    if content is None:
        (home / name).unlink(missing_ok=True)
        return
    home.mkdir(parents=True, exist_ok=True)
    temporary = home / f".{name}.{os.getpid()}"
    temporary.write_text(json.dumps(content, indent=1) + "\n")
    os.replace(temporary, home / name)


def take_back(hear_home, motion_home, heard_before, feed_port):
    """What `serve` wrote into the device's sound and motion taken back, where it is still what it wrote: a sound set
    meanwhile with `attrapp audio` stays, and so does a motion set with `attrapp motion`, which keeps the phone's entry
    until it is taken out here. Whether each is set now."""
    if audio_device.held(hear_home) == dict(kind="live", port=feed_port):
        put(hear_home, "hear.json", dict(hear=heard_before) if heard_before else None)
    moved = motion_device.held(motion_home)
    if moved and moved.get("live") == dict(port=feed_port):
        rest = {key: value for key, value in moved.items() if key != "live"}
        put(motion_home, "motion.json", rest or None)
    return dict(audio=audio_device.held(hear_home) is not None, motion=motion_device.held(motion_home) is not None)


def serve(device, port=PORT, feed_port=FEED, camera_port=CAMERA, address_given=None, camera_log=None):
    """`serve`: the page for a phone until this process is stopped, then everything put back as it was. A camera host
    that this starts writes its record to CAMERA_LOG, or beside the certificate."""
    udid, state = motion_device.find(device)
    listing = json.loads(subprocess.check_output(xctest.SIMCTL + ["list", "devices", "-j"], timeout=180))
    name = next((each["name"] for group in listing["devices"].values() for each in group if each["udid"] == udid), udid)
    # What can fail comes before anything in the device is changed: the certificate, and the ports of the page and of
    # the feed, which another `serve` may hold.
    mac = address_given or address()
    key_file, cert_file = certificate([mac, "127.0.0.1", socket.gethostname()])
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert_file, key_file)
    key = secrets.token_urlsafe(12)
    host = Host(udid, name, key, feed_port, camera_port)
    try:
        server = Server(("0.0.0.0", port), context, host)
    except OSError:
        host.feed.close()
        raise
    threading.Thread(target=server.serve_forever, daemon=True).start()

    inserted = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    linked_before = {link.name for link in inserted.glob("*.dylib") if link.is_symlink()} if inserted.is_dir() else set()
    hear_home, motion_home = audio_device.folder(udid), motion_device.folder(udid)
    heard_before, moved_before = audio_device.held(hear_home), motion_device.held(motion_home)
    shown_before, started = camera_device.sources(camera_port), None
    try:
        libraries = {}
        for kind, built in (("camera", library(camera_device.LIBRARY, "camera-*")), ("audio", audio_device.newest()), ("motion", motion_device.newest())):
            libraries[kind] = xctest.into_apps(udid, built) if built else dict(inApps="none: no build of the library")
        put(hear_home, "hear.json", dict(hear=dict(kind="live", port=feed_port)))
        put(motion_home, "motion.json", {**(moved_before or {}), "live": dict(port=feed_port)})
        if shown_before is None:
            STATE.mkdir(parents=True, exist_ok=True)
            started = camera_device.start_newest(camera_port, "phone", log=camera_log or STATE / "camera-host.log")
            if not started:
                say(f"no camera host serves on 127.0.0.1:{camera_port} and none could be started: the phone's camera reaches no app")
        elif not camera_device.show("phone", "both", camera_port).get("ok"):
            say(f"the camera host on 127.0.0.1:{camera_port} cannot show a phone, an older build: stop it, and this starts the newest")
        where = f"https://{mac}:{port}/#k={key}"
        say(f"{name} ({state.lower()}) takes this phone's camera, microphone, motion and position, in apps opened from now on")
        for kind, linked in libraries.items():
            say(f"  {kind}: {linked['inApps']}")
        print(flush=True)
        for line in qr_lines(where) or []:
            print(line)
        print(f"\nOn a phone on this Mac's network, open\n\n    {where}\n\naccept the certificate this Mac made for itself "
              f"(the browser warns of it once), and tap Start. Stop with Ctrl-C.\n", flush=True)
        stopping = threading.Event()
        for each in (signal.SIGINT, signal.SIGTERM):
            signal.signal(each, lambda *_: stopping.set())
        last = None
        while not stopping.wait(5):
            now = host.status()
            if now["given"] != (last or {}).get("given") or now["taking"] != (last or {}).get("taking"):
                say("given", json.dumps(now["given"]), "taken by", json.dumps(now["taking"]))
            last = now
    finally:
        # Put back whatever came about, even when something above failed or was interrupted; what was set meanwhile
        # with attrapp's other commands stays.
        server.shutdown()
        server.server_close()
        host.feed.close()
        still = take_back(hear_home, motion_home, heard_before, feed_port)
        for kind, built in (("camera", camera_device.LIBRARY), ("audio", audio_device.LIBRARY), ("motion", motion_device.LIBRARY)):
            if built not in linked_before and not still.get(kind) and (inserted / built).is_symlink():
                (inserted / built).unlink()      # an app opened from now on is as it was before the phone
        host.place.clear()
        if started:
            os.kill(started, signal.SIGTERM)
        elif shown_before:
            now = camera_device.sources(camera_port) or {}
            for position in ("back", "front"):
                if now.get(position) == "phone":     # not shown something else meanwhile
                    camera_device.show(shown_before.get(position, "pattern"), position, camera_port)
    say("stopped: apps opened from now on hear, move and see as before the phone, and simctl's location is cleared")
    return 0


# The probe: the host asked as a phone and the libraries ask it, with no device.

def tone(frequency, seconds, rate, level=0.5):
    samples = array.array("f", (level * math.sin(2 * math.pi * frequency * index / rate) for index in range(int(seconds * rate))))
    if sys.byteorder != "little":
        samples.byteswap()
    return samples.tobytes()


def frequency_of(data, rate=RATE):
    """The pitch of a tone by its rising zero crossings, and its RMS."""
    samples = array.array("f")
    samples.frombytes(data[:len(data) - len(data) % 4])
    if sys.byteorder != "little":
        samples.byteswap()
    crossings = [index for index in range(1, len(samples)) if samples[index - 1] < 0 <= samples[index]]
    pitch = (len(crossings) - 1) * rate / (crossings[-1] - crossings[0]) if len(crossings) > 2 else 0
    return pitch, math.sqrt(sum(each * each for each in samples) / max(len(samples), 1))


class Phone:
    """A phone of this script's: the page's requests, over https to the host, with its certificate trusted."""

    def __init__(self, port, key, cert_file):
        self.port, self.key = port, key
        self.context = ssl.create_default_context(cafile=str(cert_file))

    def post(self, path, body, kind="application/json", key=None):
        import http.client
        link = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.context, timeout=30)
        try:
            link.request("POST", path, body=body, headers={"X-Attrapp-Key": self.key if key is None else key, "Content-Type": kind})
            answer = link.getresponse()
            return answer.status, json.loads(answer.read() or b"{}")
        finally:
            link.close()

    def page(self, path="/"):
        import http.client
        link = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.context, timeout=30)
        try:
            link.request("GET", path, headers={"X-Attrapp-Key": self.key})
            answer = link.getresponse()
            return answer.status, answer.read()
        finally:
            link.close()

    def status(self):
        status, body = self.page("/status")
        return json.loads(body) if status == 200 else {}


def taker(port, want, app="probe"):
    """A client of the feed, as a library is."""
    link = socket.create_connection(("127.0.0.1", port), timeout=10)
    link.sendall(json.dumps(dict(want=want, app=app)).encode() + b"\n")
    return link


def read_for(link, seconds, until_bytes=None):
    data, end = b"", time.time() + seconds
    link.settimeout(0.5)
    while time.time() < end and (until_bytes is None or len(data) < until_bytes):
        try:
            part = link.recv(1 << 16)
        except socket.timeout:
            continue
        if not part:
            break
        data += part
    return data


def streaming(phone, path, piece, every, kind):
    """A phone of this script's sending PIECE(n) to PATH every EVERY seconds, in time, until the event it gives back is set."""
    stop = threading.Event()

    def run():
        index, began = 0, time.time()
        while not stop.is_set():
            try:
                phone.post(path, piece(index), kind)
            except OSError:
                pass
            index += 1
            stop.wait(max(0.0, began + index * every - time.time()))
    threading.Thread(target=run, daemon=True).start()
    return stop


def held_up(pitch_degrees, turning=0.0):
    """Samples of a phone held up at PITCH_DEGREES, turning to the left at TURNING degrees a second, six to a tenth of a
    second as Safari on iOS sends them (CoreMotion's signs), for `streaming`."""
    pitch = math.radians(pitch_degrees)

    def piece(index):
        samples = []
        for each in range(6):
            t = (index * 6 + each) / 60
            samples.append(dict(t=t * 1000, o=[0, pitch_degrees, 0], h=(360 - turning * t) % 360,
                                g=[0, -G * math.sin(pitch), -G * math.cos(pitch)], a=[0, 0, 0]))
        return json.dumps(dict(samples=samples, ios=True))
    return piece


def libraries_probe(out, phone, host, feed_port, motion_build, audio_build, check):
    """The motion and audio libraries in their probe tools, as ordinary processes against the Simulator runtime, told
    the phone of this script's as it sends."""
    sys.path.insert(0, str(HERE / "audit"))
    import ask_uikit                                 # what a process needs to find the runtime's frameworks
    motion_built, audio_built = ROOT / "build" / f"motion-{motion_build}", ROOT / "build" / f"audio-{audio_build}"
    motion_home, audio_home = out / "motion", out / "audio"
    put(motion_home, "motion.json", dict(live=dict(port=feed_port)))
    put(audio_home, "hear.json", dict(hear=dict(kind="live", port=feed_port)))
    base = ask_uikit.environment(out)

    # The motion: held up at 60 degrees, then turning to the left at 90 degrees a second, then no phone.
    with open(out / "motion-probe-stderr.txt", "w") as errors:
        tool = subprocess.Popen([str(motion_built / "probe")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True,
                                env=dict(base, DYLD_INSERT_LIBRARIES=str(motion_built / motion_device.LIBRARY), ATTRAPP_MOTION=str(motion_home),
                                         ATTRAPP_MOTION_PERMISSION="granted"))
    try:
        assert "ready" in json.loads(tool.stdout.readline())

        def ask(seconds=1.5):
            tool.stdin.write(f"ask {seconds}\n")
            tool.stdin.flush()
            return json.loads(tool.stdout.readline())

        sending = streaming(phone, "/motion", held_up(60), 0.1, "application/json")
        time.sleep(0.5)
        came = ask()
        newest = came["deviceMotion"].get("newest", {})           # the probe tool says the attitude in degrees
        check("CoreMotion in a process with the library tells the phone held up at 60 degrees: pitch, gravity and the accelerometer",
              abs(newest.get("attitude", [0])[0] - 60) < 0.5 and motion_device.close(newest.get("gravity"), [0, -0.866, -0.5], 0.01)
              and motion_device.close(came["accelerometer"].get("newest", {}).get("g"), [0, -0.866, -0.5], 0.01),
              dict(deviceMotion=newest, accelerometer=came["accelerometer"].get("newest"), taking=host.feed.taking()["motion"]))
        sending.set()
        sending = streaming(phone, "/motion", held_up(0, turning=90), 0.1, "application/json")
        time.sleep(0.5)
        came = ask()
        check("turning to the left at 90 degrees a second, its gyroscope reads pi/2 about z",
              abs((came["gyro"].get("newest", {}).get("rate") or [0, 0, 0])[2] - math.pi / 2) < 0.1,
              dict(gyro=came["gyro"].get("newest"), deviceMotion=came["deviceMotion"].get("newest")))
        sending.set()
        time.sleep(1.5)
        came = ask()
        check("a phone that stops sending leaves the motion that is set (here none: flat) after a second",
              motion_device.close(came["deviceMotion"].get("newest", {}).get("gravity"), [0, 0, -1], 0.01), came["deviceMotion"].get("newest"))
        tool.stdin.write("quit\n")
        tool.stdin.flush()
        tool.wait(timeout=30)
    finally:
        if tool.poll() is None:
            tool.kill()

    # The microphone: a tone of 1 kHz at half of full scale, from a phone whose AudioContext runs at 44.1 kHz.
    pieces = tone(1000, 10.0, 44100)
    sending = streaming(phone, "/audio?rate=44100", lambda index: pieces[(index % 100) * 17640:(index % 100 + 1) * 17640], 0.1,
                        "application/octet-stream")
    try:
        time.sleep(0.5)
        done = subprocess.run([str(audio_built / "probe"), "engine", "2"], capture_output=True, text=True, timeout=120,
                              env=dict(base, DYLD_INSERT_LIBRARIES=str(audio_built / audio_device.LIBRARY), ATTRAPP_AUDIO=str(audio_home)))
        (out / "audio-probe-stderr.txt").write_text(done.stderr[-20000:])
        lines = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        heard = next((line["engine"] for line in lines if "engine" in line), {})
        check("AVAudioEngine in a process with the library hears the phone's 1 kHz tone at -9 dB RMS",
              audio_device.heard_as(heard, 1000, -9.0, within=1.5, tonal=True), dict(heard=heard, exit=done.returncode))
    finally:
        sending.set()


def probe(label, motion_build=None, audio_build=None, feed_port=5892, port=5893, camera_port=5894, maker_port=5895):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    checks, result = {}, dict(label=label)
    hosts = []

    def check(name, passed, details=None):
        checks[name] = bool(passed)
        say("ok  " if passed else "FAIL", name, json.dumps(details) if details is not None else "")
        if details is not None:
            result.setdefault("details", {})[name] = details

    try:
        # A camera host showing the phone, and another that makes the picture the phone sends: a QR code.
        record, maker_record = out / "camera-host.log", out / "maker-host.log"
        hosts.append(camera_device.serve(camera_build(), record, camera_port, "phone"))
        hosts.append(camera_device.serve(camera_build(), maker_record, maker_port, "qr:attrapp phone probe"))
        _, picture = camera_device.look(maker_port, pictures=2)
        (out / "sent.jpg").write_bytes(picture)
        key_file, cert_file = certificate(["127.0.0.1"])
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_file, key_file)
        key = secrets.token_urlsafe(12)
        host = Host(None, "no device", key, feed_port, camera_port)
        server = Server(("127.0.0.1", port), context, host)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        phone = Phone(port, key, cert_file)

        status, page = phone.page()
        check("the page is served over https", status == 200 and b"attrapp" in page, dict(status=status, bytes=len(page)))
        status, said = phone.post("/motion", json.dumps(dict(samples=[])), key="not the key")
        check("a request without the key is refused", status == 403, dict(status=status))

        status, said = phone.post("/camera?position=back", picture, "image/jpeg")
        header, seen = camera_device.look(camera_port, pictures=20)
        (out / "seen.jpg").write_bytes(seen)
        codes = [code.get("string") for code in header.get("codes", [])]
        check("the phone's picture is what an app's camera sees, its QR code read", status == 200 and "attrapp phone probe" in codes,
              dict(status=status, source=header.get("source"), codes=codes))

        listening = taker(feed_port, "audio")
        until = time.time() + 5
        while time.time() < until and not host.feed.taking()["audio"]:
            time.sleep(0.1)
        sent = tone(1000, 1.0, 44100)
        for start in range(0, len(sent), 4410 * 4):
            phone.post("/audio?rate=44100", sent[start:start + 4410 * 4], "application/octet-stream")
        heard = read_for(listening, 10, until_bytes=RATE * 4 * 99 // 100)
        listening.close()
        pitch, rms = frequency_of(heard)
        check("the phone's microphone at 44.1 kHz is heard at 48 kHz, its pitch and level kept",
              abs(len(heard) / 4 - RATE) < RATE * 0.02 and abs(pitch - 1000) < 5 and abs(rms - 0.5 / math.sqrt(2)) < 0.02,
              dict(samples=len(heard) // 4, pitch=round(pitch, 1), rms=round(rms, 4)))

        moving = taker(feed_port, "motion")
        until = time.time() + 5
        while time.time() < until and not host.feed.taking()["motion"]:
            time.sleep(0.1)
        # Lying face up, then held up at 60 degrees, then turned to the left at 90 degrees a second; Safari on iOS's
        # signs (CoreMotion's), the top to the north by the compass.
        samples, t = [], 0.0
        for index in range(20):
            samples.append(dict(t=t, o=[0, 0, 0], h=0, g=[0, 0, -G], a=[0, 0, 0]))
            t += 16.7
        for index in range(20):
            pitch_now = math.radians(60)
            samples.append(dict(t=t, o=[0, 60, 0], h=0, g=[0, -G * math.sin(pitch_now), -G * math.cos(pitch_now)], a=[0, 0, 0]))
            t += 16.7
        for index in range(30):
            samples.append(dict(t=t, o=[0, 0, 0], h=(360 - 90 * index * 0.0167) % 360, g=[0, 0, -G], a=[0, 0, 0]))
            t += 16.7
        phone.post("/motion", json.dumps(dict(samples=samples, ios=True)))
        taken, until = b"", time.time() + 10
        while taken.count(b"\n") < len(samples) and time.time() < until:
            taken += read_for(moving, 1)
        moving.close()
        lines = [json.loads(line) for line in taken.split(b"\n")[:len(samples)] if line.strip()]
        flat, tilted, turning = (lines[19], lines[39], lines[-1]) if len(lines) >= len(samples) else ({}, {}, {})
        check("the phone lying face up is flat, its top to the north (yaw -90), the accelerometer at -1 g on z",
              flat.get("attitude") == [0.0, 0.0, -90.0] and abs(flat.get("acceleration", [0, 0, 0])[2] + 1) < 0.01, flat)
        check("held up at 60 degrees it is pitched 60",
              (tilted.get("attitude") or [0])[0] == 60.0 and abs((tilted.get("acceleration") or [0, 0])[1] + math.sin(math.radians(60))) < 0.01, tilted)
        check("turned to the left at 90 degrees a second, it turns at pi/2 radians a second about its z axis",
              abs((turning.get("rotation") or [0, 0, 0])[2] - math.pi / 2) < 0.05, turning)

        status, said = phone.post("/location", json.dumps(dict(lat=59.3326, lon=18.0649, accuracy=5)))
        until = time.time() + 5
        while time.time() < until and not host.place.given:
            time.sleep(0.1)
        check("the phone's position is handed on (to simctl, with a device)", status == 200 and host.place.given[:1] and
              host.place.given[0]["latitude"] == 59.3326, host.place.given[:1])

        motion_build = motion_build or motion_device.newest().parent.name[len("motion-"):]
        audio_build = audio_build or audio_device.newest().parent.name[len("audio-"):]
        result["libraries"] = dict(motion=motion_build, audio=audio_build)
        libraries_probe(out, phone, host, feed_port, motion_build, audio_build, check)
        result["status"] = host.status()
        server.shutdown()
        host.feed.close()
    except (AssertionError, OSError, ValueError, subprocess.SubprocessError) as error:
        check("the probe ran to its end", False, f"{type(error).__name__}: {error}")
    finally:
        for each in hosts:
            each.terminate()
            each.wait(timeout=10)
    result["checks"], result["passed"] = checks, bool(checks) and all(checks.values())
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    say(f"{'passed' if result['passed'] else 'FAILED'}: {sum(checks.values())} of {len(checks)} checks; evidence/{label}/result.json")
    return 0 if result["passed"] else 1


PAGE_CODE = "attrapp phone page"                     # what the made-up camera sees in `page`


def page(label, engine="chromium", port=5884, feed_port=5885, camera_port=5886, maker_port=5887):   # 5900 is the flight server's
    """`page`: the page in a desktop browser, with try.js standing in for the phone's sensors, against the host with no
    device."""
    try:
        from playwright.sync_api import Error as BrowserError, sync_playwright
    except ImportError:
        say("`page` needs Playwright for Python and its browsers (python3 -m pip install playwright; playwright install)")
        return 2
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    checks, result, hosts, server, host = {}, dict(label=label, engine=engine), [], None, None

    def check(name, passed, details=None):
        checks[name] = bool(passed)
        say("ok  " if passed else "FAIL", name, json.dumps(details)[:600] if details is not None else "")
        if details is not None:
            result.setdefault("details", {})[name] = details

    def counts():
        return dict(host.status()["given"])

    def wait(test, limit):
        end = time.time() + limit
        while time.time() < end and not test():
            time.sleep(0.1)
        return test()

    try:
        hosts.append(camera_device.serve(camera_build(), out / "camera-host.log", camera_port, "phone"))
        hosts.append(camera_device.serve(camera_build(), out / "maker-host.log", maker_port, f"qr:{PAGE_CODE}"))
        _, picture = camera_device.look(maker_port, pictures=2)
        key_file, cert_file = certificate(["127.0.0.1"])
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_file, key_file)
        key = secrets.token_urlsafe(12)
        host = Host(None, "no device", key, feed_port, camera_port)
        server = Server(("127.0.0.1", port), context, host)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stand_ins = (PAGE / "try.js").read_text().replace("__PICTURE__", "data:image/jpeg;base64," + base64.b64encode(picture).decode())
        errors, said = [], []
        with sync_playwright() as playwright:
            # Should the page reach the browser's own camera or microphone, Chromium's are made up too.
            browser = getattr(playwright, engine).launch(**({"args": ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"]}
                                                           if engine == "chromium" else {}))
            try:
                # WebKit as Safari on an iPhone: its user agent, its screen, touch.
                device = dict(playwright.devices["iPhone 15"]) if engine == "webkit" else {}
                device.pop("default_browser_type", None)
                result["userAgent"] = device.get("user_agent", "the engine's own")
                window = browser.new_context(**device, ignore_https_errors=True, permissions=["geolocation"],
                                             geolocation=dict(latitude=59.3326, longitude=18.0649, accuracy=5))
                window.add_init_script(script=stand_ins)
                tab = window.new_page()
                tab.on("pageerror", lambda error: errors.append(str(error)))
                tab.on("console", lambda message: said.append(f"{message.type}: {message.text}"))
                tab.goto(f"https://127.0.0.1:{port}/#k={key}")
                tab.wait_for_function("document.getElementById('device').textContent === 'no device'", timeout=20000)
                check("the page loads over https and reads the host's status with its key", True,
                      dict(secure=tab.evaluate("window.isSecureContext"), ios=tab.evaluate("ios")))

                tab.click("#start")
                wait(lambda: (lambda given: given["camera"] >= 10 and given["audio"] >= RATE and given["motion"] >= 60
                              and given["location"] >= 1)(counts()), 30)
                given = counts()
                result["afterStart"] = given
                header, seen = camera_device.look(camera_port, pictures=20)
                (out / "seen.jpg").write_bytes(seen)
                codes = [code.get("string") for code in header.get("codes", [])]
                check("its camera's pictures reach the camera host, the QR code in them read", given["camera"] >= 10 and PAGE_CODE in codes,
                      dict(pictures=given["camera"], codes=codes, size=[header.get("width"), header.get("height")]))

                hearing = taker(feed_port, "audio", "page")
                wait(lambda: host.feed.taking()["audio"], 10)
                pitch, rms = frequency_of(read_for(hearing, 10, until_bytes=RATE * 4))
                hearing.close()
                check("its microphone's tone reaches the feed at 48 kHz: 1 kHz at -9 dB RMS",
                      abs(pitch - 1000) < 10 and abs(20 * math.log10(max(rms, 1e-9)) + 9.03) < 1.5,
                      dict(pitch=round(pitch, 1), rms=round(rms, 4), rate=tab.evaluate("state.last.audio || null")))

                moving = taker(feed_port, "motion", "page")
                wait(lambda: host.feed.taking()["motion"], 10)
                lines = [line for line in read_for(moving, 1.5).split(b"\n") if line.strip()]
                moving.close()
                newest = json.loads(lines[-2]) if len(lines) >= 2 else {}     # the last may be cut short
                check("its motion reaches the feed: held up at 60 degrees, its top to the north, gravity read as CoreMotion reads it",
                      newest.get("attitude") == [60.0, 0.0, -90.0] and motion_device.close(newest.get("acceleration"), [0, -0.86603, -0.5], 0.001),
                      newest)

                check("its position is handed on", host.place.given[:1] and host.place.given[0]["latitude"] == 59.3326
                      and host.place.given[0]["longitude"] == 18.0649, host.place.given[:1])
                shown = {name: tab.inner_text(f"#{name}-status") for name in ("camera", "microphone", "motion", "position")}
                result["shown"] = shown
                check("the page says what it sends", "pictures" in shown["camera"] and "s sent" in shown["microphone"] and "pitch 60°" in shown["motion"]
                      and "59.33260" in shown["position"] and not tab.inner_text("#problem").strip(), dict(shown=shown, problem=tab.inner_text("#problem")))
                tab.screenshot(path=str(out / "page.png"), full_page=True)

                tab.click("#start")
                time.sleep(1.5)                      # what was on its way arrives
                stopped = counts()
                time.sleep(2.0)
                later = counts()
                check("Stop stops the camera, the microphone and the motion", all(later[kind] == stopped[kind] for kind in ("camera", "audio", "motion")),
                      dict(stopped=stopped, later=later))

                tab.goto(f"https://127.0.0.1:{port}/")
                tab.wait_for_function("document.getElementById('problem').textContent.length > 0", timeout=10000)
                check("without the key the page says to open the printed address", "no key" in tab.inner_text("#problem"), tab.inner_text("#problem"))
            finally:
                browser.close()
        result["said"] = said[-200:]
        check("no error in the page's script", not errors, errors[:10])
    except (AssertionError, OSError, ValueError, subprocess.SubprocessError, BrowserError) as error:
        check("the page's test ran to its end", False, f"{type(error).__name__}: {error}")
    finally:
        if server:
            server.shutdown()
        if host:
            host.feed.close()
        for each in hosts:
            each.terminate()
            each.wait(timeout=10)
    result["checks"], result["passed"] = checks, bool(checks) and all(checks.values())
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
    say(f"{'passed' if result['passed'] else 'FAILED'}: {sum(checks.values())} of {len(checks)} checks; evidence/{label}/result.json")
    return 0 if result["passed"] else 1


FIXTURES = dict(camera=("scanner-1", camera_device), audio=("audio-fixture-12", audio_device), motion=("moves-2", motion_device))
RUN_CODE = "attrapp phone run"                       # what the phone's camera sees in `run`


def run(label, port=5896, feed_port=5897, camera_port=5898, maker_port=5899):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    apps = {}
    for kind, (fixture, module) in FIXTURES.items():
        app = module.fixture_app(fixture)
        apps[kind] = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"], app
    name = xctest.NAMES["empty"]
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    assert camera_device.sources(camera_port) is None and camera_device.sources(maker_port) is None, "a camera host serves on a port of the journey's"
    inserted = xctest.SIMULATORS / udid / "data/Library/attrapp/insert"
    hear_home, motion_home = audio_device.folder(udid), motion_device.folder(udid)

    def device_files():
        return dict(linked=sorted(link.name for link in inserted.glob("*.dylib") if link.is_symlink()) if inserted.is_dir() else [],
                    hear=audio_device.held(hear_home), motion=motion_device.held(motion_home))

    checks, result = {}, dict(label=label, device=dict(name=name, udid=udid), fixtures={kind: fixture for kind, (fixture, _) in FIXTURES.items()})

    def check(what, passed, details=None):
        checks[what] = bool(passed)
        say("ok  " if passed else "FAIL", what, json.dumps(details)[:600] if details is not None else "")
        if details is not None:
            result.setdefault("details", {})[what] = details

    before, began, hosts, serving, streams = set(xctest.tool.processes()), time.time(), [], None, []
    camera_log, serve_log = out / "camera-host.log", out / "serve.log"
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
        result["afterBoot"] = xctest.weight(udid, before)
        for kind, (bundle, app) in apps.items():
            installed = xctest.simctl("install", udid, str(app), limit=300)
            assert installed.returncode == 0, f"installing {bundle} exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        hosts.append(camera_device.serve(camera_build(), out / "maker-host.log", maker_port, f"qr:{RUN_CODE}"))
        _, picture = camera_device.look(maker_port, pictures=2)
        (out / "sent.jpg").write_bytes(picture)

        # The phone's host, as `attrapp phone DEVICE` runs it, with what it changes read before it.
        result["before"] = device_files()
        with open(serve_log, "w") as log:
            serving = subprocess.Popen([sys.executable, str(HERE / "phone_device.py"), "serve", udid, f"--port={port}", f"--feed={feed_port}",
                                        f"--camera={camera_port}", "--address=127.0.0.1", f"--camera-log={camera_log}"],
                                       stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        address = f"https://127.0.0.1:{port}/#k="
        assert camera_device.until(lambda: address in serve_log.read_text() or serving.poll() is not None, 120), "serve printed no address"
        key = serve_log.read_text().split(address, 1)[1].split()[0]
        phone = Phone(port, key, STATE / "cert.pem")
        during = device_files()
        check("serve links the camera, audio and motion libraries into the apps and names its feed in the device",
              {camera_device.LIBRARY, audio_device.LIBRARY, motion_device.LIBRARY} <= set(during["linked"])
              and (during["hear"] or {}).get("kind") == "live" and (during["motion"] or {}).get("live", {}).get("port") == feed_port, during)

        # The camera: the phone sees a QR code; Scanner, opened with the camera host's port, reads it.
        streams.append(streaming(phone, "/camera?position=back", lambda index: picture, 0.2, "image/jpeg"))
        bundle = apps["camera"][0]
        environment = dict(os.environ, SIMCTL_CHILD_ATTRAPP_CAMERA=f"127.0.0.1:{camera_port}")
        launched = subprocess.run(xctest.SIMCTL + ["launch", "--terminate-running-process", udid, bundle], env=environment,
                                  capture_output=True, text=True, timeout=120)
        assert launched.returncode == 0, f"launching {bundle} exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        found = lambda: [line for line in camera_device.lines(camera_log) if line.get("event") == "code" and line.get("string") == RUN_CODE]
        camera_device.until(lambda: found(), 90)
        xctest.simctl("io", udid, "screenshot", str(out / "scanner.png"), limit=60)
        check("Scanner reads the QR code the phone's camera sees", found(),
              dict(codes=[line for line in camera_device.lines(camera_log) if line.get("event") in ("code", "phone pictures")][:6]))

        # The microphone: a tone of 1 kHz from a phone whose AudioContext runs at 44.1 kHz; Ears listens at its launch.
        pieces = tone(1000, 10.0, 44100)
        streams.append(streaming(phone, "/audio?rate=44100", lambda index: pieces[(index % 100) * 17640:(index % 100 + 1) * 17640], 0.1,
                                 "application/octet-stream"))
        bundle = apps["audio"][0]
        (audio_device.container(udid, bundle) / "Documents/audio.json").unlink(missing_ok=True)
        launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launching {bundle} exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        first, _ = audio_device.watch(udid, bundle, lambda s: s.get("rounds", 0) >= 1 or s.get("permission") == "denied", 150)
        heard = audio_device.ways((first or {}).get("round"), lambda came: audio_device.heard_as(came, 1000, -9.0, within=2.0, tonal=True))
        xctest.simctl("io", udid, "screenshot", str(out / "ears.png"), limit=60)
        check("Ears hears the phone's tone, 1 kHz at -9 dB RMS, through the recorder, the engine and an audio queue", all(heard.values()),
              dict(heard=heard, round=(first or {}).get("round"), permission=(first or {}).get("permission")))

        # The motion: the phone held up at 60 degrees; Moves reads its device motion.
        streams.append(streaming(phone, "/motion", held_up(60), 0.1, "application/json"))
        bundle = apps["motion"][0]
        (motion_device.container(udid, bundle) / "Documents/moves.json").unlink(missing_ok=True)
        launched = xctest.simctl("launch", "--terminate-running-process", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launching {bundle} exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        moved, seen, _ = motion_device.watch(udid, bundle, lambda s: abs((s.get("attitude") or [0])[0] - 60) < 0.5
                                             and motion_device.close(s.get("gravity"), [0, -0.866, -0.5], 0.01), 90)
        xctest.simctl("io", udid, "screenshot", str(out / "moves.png"), limit=60)
        check("Moves is told the phone held up at 60 degrees: its pitch and gravity", seen,
              {key: (moved or {}).get(key) for key in ("attitude", "gravity", "acceleration", "rotation")})

        # The position, handed to simctl.
        status, said = phone.post("/location", json.dumps(dict(lat=59.3326, lon=18.0649, accuracy=5)))
        camera_device.until(lambda: "exit" in (phone.status().get("located") or {}), 90)
        located = phone.status().get("located") or {}
        check("the phone's position goes to simctl location", status == 200 and located.get("exit") == 0 and located.get("latitude") == 59.3326,
              located)
        result["status"] = phone.status()
        result["withThePhone"] = xctest.weight(udid, before)
        for each in streams:
            each.set()

        # Stopped as a person stops it, with Ctrl-C: the device as it was.
        serving.send_signal(signal.SIGINT)
        serving.wait(timeout=120)
        after = device_files()
        result["after"] = after
        check("stopped, serve puts back the device's libraries, sound and motion, and its camera host is gone",
              serving.returncode == 0 and after == result["before"] and camera_device.sources(camera_port) is None,
              dict(exit=serving.returncode, after=after))
    except (AssertionError, OSError, ValueError, subprocess.SubprocessError, RuntimeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        check("the journey ran to its end", False, result["stopped"])
    finally:
        for each in streams:
            each.set()
        if serving and serving.poll() is None:
            serving.send_signal(signal.SIGINT)
            try:
                serving.wait(timeout=120)
            except subprocess.TimeoutExpired:
                serving.kill()
        for each in hosts:
            each.terminate()
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except subprocess.TimeoutExpired:
            result["shutdown"] = "timed out"
        xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        result["checks"], result["passed"] = checks, bool(checks) and all(checks.values())
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{'passed' if result['passed'] else 'FAILED'}: {sum(checks.values())} of {len(checks)} checks; {name} is "
            f"{result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return 0 if result["passed"] else 1


def options(words):
    return {word[2:].split("=", 1)[0]: word.split("=", 1)[1] for word in words if word.startswith("--") and "=" in word}


def main():
    words = sys.argv[1:]
    given, plain = options(words), [word for word in words if not word.startswith("--")]
    if plain[:1] == ["serve"] and len(plain) == 2:
        return serve(plain[1], int(given.get("port", PORT)), int(given.get("feed", FEED)), int(given.get("camera", CAMERA)), given.get("address"),
                     pathlib.Path(given["camera-log"]) if "camera-log" in given else None)
    if plain[:1] == ["run"] and len(plain) == 2:
        return run(plain[1])
    if plain[:1] == ["page"] and len(plain) == 2:
        return page(plain[1], given.get("engine", "chromium"))
    if plain[:1] == ["probe"] and len(plain) == 2:
        return probe(plain[1], given.get("motion"), given.get("audio"))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
