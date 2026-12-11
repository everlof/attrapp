"""The notification studio's page (TODO T43): a notification for one app edited on the left; on the right the device's
screen as it changes, and the banner as the device last showed it.

    studio_device.py serve BUILD DEVICE BUNDLE [--port=8767]
    attrapp studio DEVICE BUNDLE [--port 8767]

The device must be booted, whole, slim or almost empty. Each change is handed to the device's notification server by
attrapp's notification tool under the same identifier, as APNs hands one that has an apns-collapse-id, and the server
replaces the notification it has. What the device then shows is iOS's own doing (studio-slim-3): a banner that goes by
itself is put in its place by a new one with the new words two seconds after it came on, at the earliest; a persistent
one (the app's banner style, as in Settings) is not, and the change waits until it has gone, so with that style the
page takes the notification away and sends it again.

The screen on the page is the device's own: in an almost-empty device the home-screen process draws its root view into
a surface 30 times a second ({"ask": "stream", "screen": true}), the page's server reads the surface on the Mac, and a
picture goes to the page only when the screen has changed. A device with SpringBoard has no such process, and its
screen comes by `simctl io screenshot`, which took 12 s at a load average of 100 (studio-demo-1). The banner beside it
is a picture of the screen taken when BannerKit says in the device's log that a banner is all the way on, cut to the
frame BannerKit gives it; it stays on the page after the device has taken the banner away, with the ones before it.
The page draws nothing of iOS.

A window on the Mac (experiments/studio/window.swift) asks the same server for the same things, but for no pictures:
it asks which surfaces the device draws into (/surface/screen, /surface/activity, /surface/widget, and /surface/island
for the top of the screen with the Dynamic Island, with the width in pixels it shows them at) and shows those surfaces
itself. They are the studio's library's (experiments/studio/
livehost.m, "Whole pictures"): it draws each picture into a surface the window is not showing and says when one is
whole, a picture for each frame the device's display got and WINDOW_RATE a second at the most, for as long as the
window asks; nothing is read or packed here.
"""
import collections
import http.server
import io
import json
import os
import pathlib
import queue
import re
import struct
import subprocess
import tempfile
import threading
import time
import urllib.parse

import empty_device                                  # Surface: a device's surface opened on the Mac by its number
import processes                                     # in_script: JSON fit to stand in a <script> element
import shared_device                                 # how the home-screen process of an almost-empty device is asked

SIMCTL = ["/usr/bin/xcrun", "simctl"]
DEVICES = pathlib.Path("/private/var/tmp")
RATE = 30                                            # pictures a second the home-screen process draws the screen
WINDOW_RATE = 60                                     # and the library its whole pictures at the most, for a window on the Mac
SCALE = 0.6                                          # of the screen's pixels: 724 of 1206 across on an iPhone 18 Pro
QUALITY = 84                                         # of the JPEG a picture of the live screen goes to the page as
IDLE = 15                                            # seconds after the page last looked that the device still draws
KEPT = 8                                             # banners the page can go back to
LAYER_SCALE = 2 / 3                                  # of a library layer's pixels: two to a point, for a page on a Retina screen
LEVERANS = "dev.scratch.simulacrum.leverans"         # the studio's app with a Live Activity (experiments/studio/leverans)
CF_EPOCH = 978307200                                 # CFAbsoluteTime's 0 in Unix time: the library says when in the one


class Tool:
    """attrapp's notification tool kept running in the device (`notify-tool serve`), one request at a time."""

    def __init__(self, tool_path, udid):
        self.command, self.lock, self.process, self.count = SIMCTL + ["spawn", udid, str(tool_path), "serve"], threading.Lock(), None, 0

    def ask(self, request):
        with self.lock:
            for _ in range(2):                       # once more with a new process if the last one is gone
                if not self.process or self.process.poll() is not None:
                    self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
                self.count += 1
                try:
                    self.process.stdin.write(json.dumps(dict(request, id=self.count)) + "\n")
                    self.process.stdin.flush()
                    line = self.process.stdout.readline()
                except OSError:
                    line = ""
                if line:
                    return json.loads(line)
                self.process.kill()
            return dict(error="the tool in the device did not answer")

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.kill()


class Events:
    """What happens, for every page that listens (Server-Sent Events): the last of each kind is told to a page that
    comes later, so that it starts where the others are."""

    def __init__(self):
        self.lock, self.listeners, self.last = threading.Lock(), [], {}

    def tell(self, kind, **what):
        event = dict(what, type=kind)
        with self.lock:
            self.last[kind] = event
            listeners = list(self.listeners)
        for listener in listeners:
            listener.put(event)

    def listen(self):
        listener = queue.Queue()
        with self.lock:
            self.listeners.append(listener)
            for event in self.last.values():
                listener.put(event)
        return listener

    def leave(self, listener):
        with self.lock:
            self.listeners.remove(listener)


def picture(udid, home, folder):
    """The device's screen as a PNG at its own size: drawn by the home-screen process in milliseconds, or by
    `simctl io screenshot` where there is none."""
    path = folder / f"screen-{threading.get_ident()}.png"
    try:
        drawn = shared_device.ask({"ask": "screen", "path": str(path)}, home, limit=10).get("written")
    except (OSError, ValueError):
        drawn = False
    if not drawn:
        drawn = subprocess.run(SIMCTL + ["io", udid, "screenshot", str(path)], capture_output=True, timeout=120).returncode == 0
    try:
        return path.read_bytes() if drawn else b""
    finally:
        path.unlink(missing_ok=True)


class Live:
    """The device's screen as it changes, as JPEGs, numbered. The device draws only while somebody watches, and for
    IDLE seconds after; a picture is made only when the screen is not what it was. The surface is read as soon as its
    seed says the device has drawn into it again, and two threads make the JPEGs of the newest pixels, so that reading
    never waits for the making. Read in one thread at the device's own rate, both took 43 ms a picture on this Mac
    (load average 350) and a banner coming on was seen at 15 to 24 pictures a second; the device drew 30 (33 ms apart),
    reading took 1.5 ms and a JPEG 25 ms."""

    def __init__(self, udid, folder, layer=None, drawn=None):
        self.udid, self.folder, self.home = udid, folder, dict(socket=str(DEVICES / f"com.apple.CoreSimulator.SimDevice.{udid}" / "attrapp.sock"))
        self.layer, self.again = layer, False            # a layer of the home screen's library instead of the screen, by name
        self.told, self.expected = drawn, None           # told the milliseconds from a change to the first picture after it
        self.changed, self.handed = threading.Condition(), threading.Condition()
        self.frame, self.number, self.size, self.way, self.pixels, self.handed_count, self.published = b"", 0, None, None, None, 0, -1
        self.viewers, self.watched, self.surface, self.stopped = 0, 0.0, None, False
        self.drawn = collections.deque(maxlen=RATE * 2)          # when the last pictures were made, for the rate shown
        threading.Thread(target=self.run, daemon=True).start()
        for _ in range(2):
            threading.Thread(target=self.make, daemon=True).start()

    def watch(self, change):
        # A change that somebody asked for (0) keeps the device drawing for a page that looks or has just looked. Where
        # no page does, it starts nothing: a window on the Mac gets its pictures another way, and three streams drawn
        # for nobody for IDLE seconds after each of its changes took a fifth of a core (studio-window-6).
        with self.changed:
            self.viewers += change
            if change or self.viewers or time.monotonic() - self.watched < IDLE:
                self.watched = time.monotonic()
            self.changed.notify_all()

    def wanted(self):
        return self.viewers > 0 or time.monotonic() - self.watched < IDLE

    def source(self, rate):
        if self.layer:
            return {"ask": "stream", "layer": self.layer, "rate": rate, "scale": LAYER_SCALE}
        return {"ask": "stream", "screen": True, "rate": rate, "scale": SCALE}

    def begin(self):
        """The home-screen process's stream, opened on the Mac; None where there is no such process or layer."""
        try:
            answer = shared_device.ask(self.source(RATE), self.home, limit=10)
            return empty_device.Surface(answer["surface"]) if "surface" in answer else None
        except (OSError, ValueError, LookupError):
            return None

    def end(self):
        if self.surface:
            try:
                shared_device.ask(self.source(0), self.home, limit=10)
            except (OSError, ValueError):
                pass
        self.surface = None

    def restart(self, layer=None):
        """Drawn from the layer of that name as it is now (another activity's, once a new one has come), or another."""
        self.layer = layer or self.layer
        self.again = True
        with self.changed:
            self.changed.notify_all()

    def expect(self):
        """The page has changed something: the next picture that differs is timed from now."""
        self.expected = time.time()

    def publish(self, image, order=None):
        """A picture for the page; one made from older pixels than the last published is left out."""
        out = io.BytesIO()
        image.save(out, "JPEG", quality=QUALITY)
        with self.changed:
            if order is not None:
                if order <= self.published:
                    return
                self.published = order
            self.frame, self.number, self.size = out.getvalue(), self.number + 1, image.size
            self.drawn.append(time.monotonic())
            self.changed.notify_all()
        if self.expected and self.told:
            self.told(round((time.time() - self.expected) * 1000))
            self.expected = None

    def make(self):
        """The JPEG of the newest pixels handed over; pixels that were handed over while one was being made and are
        no longer the newest are left out."""
        from PIL import Image
        while not self.stopped:
            with self.handed:
                self.handed.wait_for(lambda: self.pixels is not None or self.stopped)
                pixels, self.pixels = self.pixels, None
            if pixels:
                order, width, height, row, data = pixels
                self.publish(Image.frombuffer("RGBX", (width, height), data, "raw", "BGRX", row, 1), order)

    def run(self):
        from PIL import Image
        last, seed = None, None
        while not self.stopped:
            if not self.wanted() or self.again:
                self.again = False
                self.end()
                last, seed = None, None
                if not self.wanted():
                    with self.changed:
                        self.changed.wait(1)
                continue
            if not self.surface:
                self.surface = self.begin()
                self.way = "stream" if self.surface else None if self.layer else "screenshot"
            if self.surface:
                try:
                    now = self.surface.seed()
                    if now == seed:                  # not drawn into since it was last read
                        time.sleep(0.004)
                        continue
                    seed, pixels = now, self.surface.rows(0, self.surface.height)
                except Exception:
                    self.surface = None
                    continue
                if pixels != last:                   # compared as memory is: a millisecond for 4.5 MB
                    last = pixels
                    with self.handed:
                        self.handed_count += 1
                        self.pixels = (self.handed_count, self.surface.width, self.surface.height, self.surface.row, pixels)
                        self.handed.notify()
            elif self.layer:                          # no such layer yet: no activity
                time.sleep(0.5)
            else:
                taken = picture(self.udid, self.home, self.folder)
                if taken:
                    whole = Image.open(io.BytesIO(taken)).convert("RGB")
                    self.publish(whole.resize((round(whole.width * SCALE), round(whole.height * SCALE)), Image.LANCZOS))
                time.sleep(1)

    def next(self, after, limit=5):
        """The newest picture once there is one newer than `after`: (JPEG, number); (None, after) when none came."""
        with self.changed:
            self.changed.wait_for(lambda: self.number != after and self.frame, timeout=limit)
            return (self.frame, self.number) if self.number != after and self.frame else (None, after)

    def rate(self):
        recent = [at for at in self.drawn if time.monotonic() - at < 1]
        return len(recent)

    def stop(self):
        self.stopped = True
        with self.handed:
            self.handed.notify_all()
        self.end()


class Leverans:
    """The studio's app with a Live Activity and a widget (experiments/studio/leverans). What the page wants goes to it as
    Documents/studio.json, written whole and renamed into place, and the app does with it what an app does: it reads the
    file as soon as its folder changes, and updates its activity with ActivityKit or writes the widget's data and asks
    WidgetKit to reload the widget's timeline. Each wish is numbered, so that the same one twice is two."""

    def __init__(self, udid, home):
        self.udid, self.home, self.documents, self.count, self.sent, self.fronted, self.looked = udid, home, None, 0, {}, -1e9, -1e9
        self.changes = collections.deque(maxlen=200)     # when the activity's last changes were asked for

    def folder(self):
        # An install over the app gives it a new data container here (studio-demo-12), so one that is gone is looked
        # up again; not more often than every two seconds, as the page asks five times a second.
        if self.documents and not self.documents.parent.exists():
            self.documents = None
        if not self.documents and time.monotonic() - self.looked > 2:
            self.looked = time.monotonic()
            found = subprocess.run(SIMCTL + ["get_app_container", self.udid, LEVERANS, "data"], capture_output=True, text=True, timeout=60)
            if found.returncode == 0 and found.stdout.strip():
                self.documents = pathlib.Path(found.stdout.strip()) / "Documents"
        return self.documents

    def wish(self, part, wanted):
        folder = self.folder()
        if not folder:
            return dict(error="Leverans is not installed in the device")
        self.count += 1
        try:
            folder.mkdir(exist_ok=True)
            (folder / ".studio.json").write_text(json.dumps({part: wanted, "number": self.count}, ensure_ascii=False))
            os.replace(folder / ".studio.json", folder / "studio.json")
        except OSError as error:
            return dict(error=f"Leverans's folder cannot be written: {error.strerror}")
        self.sent[part] = time.time()
        if part == "activity" and "state" in (wanted or {}):
            self.changes.append(self.sent[part])
        return dict(written=True, at=self.sent[part])

    def state(self):
        try:
            return json.loads((self.folder() / "state.json").read_text()) if self.folder() else {}
        except (OSError, ValueError):
            return {}

    def front(self):
        """The app on the screen, as a tap on its icon would put it there, so that the page shows the app it changes.
        Every app in the almost-empty device runs in the foreground, the ones under it too. One that runs is only
        brought forward: `simctl launch` started it again, its log gone and a white screen meanwhile (studio-demo-11),
        since its request carries debug options, which the home-screen process takes for a new start."""
        if time.monotonic() - self.fronted < 5:
            return dict(front=LEVERANS, already=True)
        self.fronted = time.monotonic()
        threading.Thread(target=self.bring_forward, daemon=True).start()
        return dict(front=LEVERANS)

    def bring_forward(self):
        listed = subprocess.run(SIMCTL + ["spawn", self.udid, "launchctl", "list"], capture_output=True, text=True, timeout=60)
        running = [int(line.split()[0]) for line in listed.stdout.splitlines()
                   if f"UIKitApplication:{LEVERANS}[" in line and line.split()[0].isdigit()]
        try:
            if running and "error" not in shared_device.ask({"ask": "front", "pid": running[0]}, self.home, limit=10):
                return
        except (OSError, ValueError):
            pass
        subprocess.run(SIMCTL + ["launch", self.udid, LEVERANS], capture_output=True, timeout=120)


class Activity:
    """Leverans's Live Activity (TODO T43). liveactivitiesd tells the home-screen process of it, whose library
    (experiments/studio/livehost.m) hosts its Lock Screen view as SpringBoard does; the library says how large the
    renderer made the view, in what colour, and when liveactivitiesd told of a change, and the app what it did."""

    def __init__(self, home, events, live, app):
        self.home, self.events, self.live, self.app = home, events, live, app
        self.last, self.identifier, self.stopped, self.held = None, None, False, None
        threading.Thread(target=self.run, daemon=True).start()

    def look(self):
        try:
            answer = shared_device.ask({"ask": "activities"}, self.home, limit=5)
        except (OSError, ValueError):
            answer = {}
        app, sent = self.app.state(), self.app.sent.get("activity")
        newest = answer.get("newest") or {}
        newest_update = max((update for update in answer.get("updates", []) if "at" in update), key=lambda update: update["at"], default={})
        told = newest_update["at"] + CF_EPOCH if newest_update else None
        # liveactivitiesd calls an activity "chatty" once an app has updated it some 240 times, and from then on hands
        # on one update a second at the most, for minutes after (studio-window-5: "Activity has become chatty", then
        # "Publishing pended activity update … after pended delay"). A new activity starts free. Seen from here: of the
        # changes asked for in the last seconds, a third or fewer were told of.
        now = time.time()
        asked = [at for at in self.app.changes if now - 3.5 < at < now - 0.5]
        heard = [update for update in answer.get("updates", []) if "at" in update and now - 3.5 < update["at"] + CF_EPOCH]
        if newest.get("identifier") and len(asked) >= 6 and len(heard) * 3 <= len(asked):
            self.held = newest["identifier"]
        return dict(present=bool(newest), identifier=newest.get("identifier"), width=newest.get("width"), height=newest.get("height"),
                    layerWidth=newest.get("layerWidth"), layerHeight=newest.get("layerHeight"), tint=newest.get("tint"),
                    library=bool(answer) and "error" not in answer, told=told, dismissed=newest_update.get("state") == "2",
                    held=bool(newest.get("identifier")) and self.held == newest.get("identifier"),
                    # Only a change told within seconds of the studio's is the studio's: the system tells of others, as
                    # when an install over the app ends its activity (studio-demo-12).
                    milliseconds=round((told - sent) * 1000) if told and sent and 0 <= told - sent < 10 else None,
                    app=dict(activity=app.get("activity"), widget=app.get("widget"), enabled=app.get("activitiesEnabled"),
                             said=app.get("said", [])[-6:]))

    def run(self):
        while not self.stopped:
            state = self.look()
            if state["identifier"] and state["identifier"] != self.identifier:
                self.identifier = state["identifier"]
                self.live.restart()
            if state != self.last:
                self.last = state
                self.events.tell("activity", **state)
            time.sleep(0.2)

    def stop(self):
        self.stopped = True


# A widget's size on the home screen, in points, and its corner radius. SpringBoard works them out from its grid of
# icons for the device and hands them to chronod (CHSWidgetMetricsSpecification); the lab has no such grid. These are
# for a 402-point-wide iPhone (the 18 Pro) between Apple's sizes for 393 points (158, 338 by 158, 338 by 354) and 430
# (170, 364 by 170, 364 by 382): near SpringBoard's, not SpringBoard's.
WIDGET_SIZES = {"systemSmall": (161, 161), "systemMedium": (344, 161), "systemLarge": (344, 361)}
WIDGET_CORNER = 22


class Widget:
    """Leverans's widget on the home screen (TODO T43). The home-screen process's library hosts it as SpringBoard's home
    screen does, one host for each family the page has shown, and the page sees the one it chose."""

    def __init__(self, home, events, live):
        self.home, self.events, self.live, self.family, self.hosted = home, events, live, None, {}

    def show(self, family):
        if family not in WIDGET_SIZES:
            return dict(error="no such family")
        if family not in self.hosted:
            width, height = WIDGET_SIZES[family]
            try:
                answer = shared_device.ask({"ask": "widget host", "family": family, "width": width, "height": height, "corner": WIDGET_CORNER},
                                           self.home, limit=20)
            except (OSError, ValueError) as error:
                answer = dict(error=str(error))
            if "error" in answer:
                self.events.tell("widget", family=family, error=answer["error"])
                return answer
            self.hosted[family] = answer
        self.family = family
        self.live.restart(f"widget:{family}")
        width, height = WIDGET_SIZES[family]
        self.events.tell("widget", family=family, width=width, height=height, corner=WIDGET_CORNER)
        return dict(shown=family, width=width, height=height)


class Banner:
    """The banners as the device showed them: BannerKit's own account in the device's log says where a banner is and
    when it is all the way on, and a picture of the screen is cut to it then."""

    FRAME = re.compile(r"Banner frame: .*-> final=\{\{([-\d.]+), ([-\d.]+)\}, \{([\d.]+), ([\d.]+)\}\} \(presented=1")
    ON = re.compile(r"Presentable did appear as banner: .*?requestIdentifier: ([^;]+);")

    def __init__(self, udid, home, folder, events, posted):
        self.udid, self.home, self.folder, self.events, self.posted = udid, home, folder, events, posted
        self.frame, self.kept, self.count = None, collections.deque(maxlen=KEPT), 0
        predicate = 'subsystem == "com.apple.BannerKit" AND category == "Presenting"'
        self.stream = subprocess.Popen(SIMCTL + ["spawn", udid, "log", "stream", "--style", "compact", "--level", "info", "--predicate", predicate],
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        threading.Thread(target=self.follow, daemon=True).start()

    def follow(self):
        for line in self.stream.stdout:
            found = self.FRAME.search(line)
            if found:
                self.frame = tuple(float(part) for part in found.groups())
            found = self.ON.search(line)
            if found and self.frame:
                self.cut(found.group(1).strip(), time.time())

    def cut(self, identifier, seen):
        from PIL import Image
        taken = picture(self.udid, self.home, self.folder)
        if not taken:
            return
        whole = Image.open(io.BytesIO(taken))
        x, y, width, height = self.frame
        scale = whole.width / (2 * x + width)             # a banner is as far from either side of the screen
        margin = 4 * scale
        box = tuple(round(value) for value in (max(0, (x * scale) - margin), max(0, (y * scale) - margin),
                                                min(whole.width, (x + width) * scale + margin), min(whole.height, (y + height) * scale + margin)))
        out = io.BytesIO()
        cut = whole.crop(box)
        cut.save(out, "PNG")
        sent = self.posted.get(identifier)
        self.count += 1
        still = dict(index=self.count, taken=seen, identifier=identifier, width=cut.width, height=cut.height,
                     after=round(seen - sent, 2) if sent and seen >= sent else None)
        self.kept.append(dict(still, picture=out.getvalue()))
        self.events.tell("banner", **still)

    def find(self, index):
        return next((still["picture"] for still in self.kept if still["index"] == index), None)

    def stop(self):
        self.stream.kill()


def whole(home, what, pixels, rate):
    """For a window on the Mac: the surfaces the studio's library draws whole pictures of that thing into, `pixels` wide
    and `rate` a second at the most, and the one that says which is whole. The window asks every second, and the
    library goes on drawing for as long as it is asked; another activity or another size is another layer, and the
    library then answers with new ones."""
    try:
        return shared_device.ask({"ask": "frames", "what": what, "pixels": pixels, "rate": rate}, home, limit=5)
    except (OSError, ValueError) as error:
        return dict(error=f"the home-screen process did not answer: {error}")


def booted(device):
    """The booted device a name or UDID stands for: (udid, name)."""
    listing = json.loads(subprocess.check_output(SIMCTL + ["list", "devices", "-j"], timeout=180))
    found = [each for group in listing["devices"].values() for each in group if device in (each["udid"], each["name"])]
    assert found, f"no device is called {device}"
    assert found[0]["state"] == "Booted", f"{found[0]['name']} is {found[0]['state']}; the studio shows a device that is booted"
    return found[0]["udid"], found[0]["name"]


def serve(tool_path, device, bundle, port=8767, activities=None, ready=None):
    """The page, until it is stopped. Where the device's home-screen process has the studio's library (studio_device.py
    demo --library; looked for when `activities` is None), the page has a tab for Leverans's Live Activity. `ready` is
    called with the page's address once the server listens."""
    udid, name = booted(device)
    folder = pathlib.Path(tempfile.mkdtemp(prefix="attrapp-studio-"))
    events, posted, style = Events(), {}, {}         # style: the app's banner style as the tool last answered it
    tool, live = Tool(tool_path, udid), Live(udid, folder)
    banner = Banner(udid, live.home, folder, events, posted)
    if activities is None:
        try:
            activities = "activities" in shared_device.ask({"ask": "activities"}, live.home, limit=10)
        except (OSError, ValueError):
            activities = False
    app = Leverans(udid, live.home) if activities else None
    lock = Live(udid, folder, layer="activity", drawn=lambda milliseconds: events.tell("drawn", what="activity", milliseconds=milliseconds)) if activities else None
    activity = Activity(live.home, events, lock, app) if activities else None
    shelf = Live(udid, folder, layer="widget:systemSmall", drawn=lambda milliseconds: events.tell("drawn", what="widget", milliseconds=milliseconds)) if activities else None
    widget = Widget(live.home, events, shelf) if activities else None
    # A device's name is whatever its maker chose, and one holding </script> would end the element.
    page = (PAGE.replace("__DEVICE__", processes.in_script(name)).replace("__BUNDLE__", processes.in_script(bundle))
            .replace("__FEATURES__", processes.in_script(dict(activities=bool(activities), app=LEVERANS))))

    def settings(request):
        answer = tool.ask(request)
        # Read right after a change, the settings centre still has the style from before it, so the page went on as
        # if the banners went by themselves and sent each change straight into a persistent banner's queue
        # (studio-demo-11). The style asked for is the app's once the centre says it changed.
        if request.get("style") and answer.get("changed"):
            answer["style"] = request["style"]
        if "style" in answer:
            style["now"] = answer["style"]
            events.tell("settings", **{key: answer.get(key) for key in ("style", "authorization", "alerts")})
        return answer

    def deliver(request):
        began = time.monotonic()
        if request["do"] == "post" and style.get("now") == "persistent":
            # A persistent banner is not changed by iOS while it is on; taken away and sent again, it is.
            tool.ask(dict(do="withdraw", bundle=bundle, identifier=request.get("identifier")))
        answer = tool.ask(request)
        if request["do"] == "post" and "posted" in answer:
            posted[request["identifier"]] = time.time()
        events.tell("sent", do=request["do"], identifier=request.get("identifier"), error=answer.get("error"),
                    milliseconds=round((time.monotonic() - began) * 1000), at=time.time())
        return answer

    class Handler(http.server.BaseHTTPRequestHandler):
        def reply(self, body, kind="application/json", status=200):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def begin(self, kind):
            """A reply that goes on until the page leaves: no length, and the connection closed at its end."""
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

        def screen(self, live):
            # Each picture as four bytes of its length and the JPEG; a length of 0 says that nothing changed.
            self.begin("application/octet-stream")
            live.watch(+1)
            try:
                number = -1
                while True:
                    frame, number = live.next(number)
                    self.wfile.write(struct.pack(">I", len(frame)) + frame if frame else struct.pack(">I", 0))
            except OSError:
                pass
            finally:
                live.watch(-1)

        def happenings(self):
            self.begin("text/event-stream; charset=utf-8")
            listener = events.listen()
            try:
                for still in list(banner.kept):      # the banners before this page came, oldest first
                    self.wfile.write(f"data: {json.dumps(dict({k: v for k, v in still.items() if k != 'picture'}, type='banner'))}\n\n".encode())
                while True:
                    try:
                        event = listener.get(timeout=2)
                        self.wfile.write(f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode())
                    except queue.Empty:
                        self.wfile.write(f"data: {json.dumps(dict(type='live', rate=live.rate(), way=live.way, size=live.size))}\n\n".encode())
                        if lock:
                            self.wfile.write(f"data: {json.dumps(dict(type='lockLive', rate=lock.rate(), way=lock.way, size=lock.size))}\n\n".encode())
                            self.wfile.write(f"data: {json.dumps(dict(type='shelfLive', rate=shelf.rate(), way=shelf.way, size=shelf.size))}\n\n".encode())
            except OSError:
                pass
            finally:
                events.leave(listener)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                return self.reply(page.encode(), "text/html; charset=utf-8")
            if path == "/live":
                return self.screen(live)
            if path == "/live/activity" and lock:
                return self.screen(lock)
            if path == "/live/widget" and shelf:
                return self.screen(shelf)
            if path == "/events":
                return self.happenings()
            if path == "/frame.jpg":
                frame, _ = live.next(-1, limit=20)
                return self.reply(frame, "image/jpeg") if frame else self.reply(b'{"error": "no picture yet"}', status=503)
            found = re.fullmatch(r"/banner/(\d+)\.png", path)
            if found:
                still = banner.find(int(found.group(1)))
                return self.reply(still, "image/png") if still else self.reply(b'{"error": "no such banner"}', status=404)
            if path == "/settings":
                return self.reply(json.dumps(settings({"do": "settings", "bundle": bundle})).encode())
            if path == "/features":
                return self.reply(json.dumps(dict(device=name, bundle=bundle, activities=bool(activities), app=LEVERANS), ensure_ascii=False).encode())
            found = re.fullmatch(r"/surface/(screen|activity|widget|island)", path)
            if found:
                asked = urllib.parse.parse_qs(self.path.partition("?")[2])
                pixels, rate = (int(asked[name][0]) if asked.get(name, [""])[0].isdigit() else 0 for name in ("pixels", "rate"))
                what = found.group(1) if found.group(1) != "widget" else f"widget:{widget.family}" if widget and widget.family else None
                answer = whole(live.home, what, pixels, min(rate, WINDOW_RATE) or WINDOW_RATE) if what else dict(error="no widget is shown yet")
                return self.reply(json.dumps(answer).encode())
            self.reply(b'{"error": "no such page"}', status=404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            try:
                asked = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self.reply(b'{"error": "not JSON"}', status=400)
            if self.path in ("/post", "/withdraw", "/settings"):
                request = dict(asked, bundle=bundle, do=self.path.strip("/"))
                answer = settings(request) if request["do"] == "settings" else deliver(request)
                live.watch(0)
                return self.reply(json.dumps(answer, ensure_ascii=False).encode())
            if self.path in ("/activity", "/widget") and app:
                part = self.path.strip("/")
                answer = app.wish(part, asked.get(part))
                (lock if part == "activity" else shelf).expect()
                for each in (live, lock, shelf):
                    each.watch(0)
                return self.reply(json.dumps(answer, ensure_ascii=False).encode())
            if self.path == "/leverans/front" and app:
                return self.reply(json.dumps(app.front(), ensure_ascii=False).encode())
            if self.path == "/widget/family" and widget:
                answer = widget.show(asked.get("family"))
                shelf.watch(0)
                return self.reply(json.dumps(answer, ensure_ascii=False).encode())
            self.reply(b'{"error": "no such request"}', status=404)

        def log_message(self, *arguments):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(json.dumps(dict(page=f"http://127.0.0.1:{port}/", device=name, udid=udid, bundle=bundle)), flush=True)
    try:
        if ready:
            ready(f"http://127.0.0.1:{port}/")
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        banner.stop()
        live.stop()
        tool.stop()
        if activity:
            activity.stop()
            lock.stop()
            shelf.stop()
    return 0


PAGE = r"""<!doctype html>
<html lang="sv">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Studio</title>
<style>
:root {
  --bg: #f4f4f6; --card: #ffffff; --ink: #1c1c1e; --muted: #6c6c72; --faint: #9a9aa0; --line: #e2e2e7; --field: #f6f6f8;
  --accent: #0a66d8; --accent-soft: rgba(10, 102, 216, .12); --good: #1f8a45; --bad: #c4291c; --wait: #b26b00;
  --shadow: 0 1px 2px rgba(0, 0, 0, .04), 0 6px 20px rgba(0, 0, 0, .05); --stage: #e9e9ee;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #111113; --card: #1c1c1f; --ink: #f2f2f5; --muted: #a3a3aa; --faint: #74747b; --line: #2e2e33; --field: #242428;
    --accent: #4c9bff; --accent-soft: rgba(76, 155, 255, .16); --good: #4cc27a; --bad: #ff6b5e; --wait: #f0b44c;
    --shadow: 0 1px 2px rgba(0, 0, 0, .3), 0 8px 24px rgba(0, 0, 0, .3); --stage: #18181b;
  }
}
:root[data-theme="dark"] {
  --bg: #111113; --card: #1c1c1f; --ink: #f2f2f5; --muted: #a3a3aa; --faint: #74747b; --line: #2e2e33; --field: #242428;
  --accent: #4c9bff; --accent-soft: rgba(76, 155, 255, .16); --good: #4cc27a; --bad: #ff6b5e; --wait: #f0b44c;
  --shadow: 0 1px 2px rgba(0, 0, 0, .3), 0 8px 24px rgba(0, 0, 0, .3); --stage: #18181b;
}
* { box-sizing: border-box; }
html, body { margin: 0; background: var(--bg); color: var(--ink); }
body { font: 14px/1.45 -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", sans-serif; -webkit-font-smoothing: antialiased; }
code { font: 12.5px ui-monospace, "SF Mono", Menlo, monospace; }
.top { position: sticky; top: 0; z-index: 5; display: flex; align-items: center; justify-content: space-between; gap: 16px;
       padding: 12px 24px; background: color-mix(in srgb, var(--bg) 82%, transparent); backdrop-filter: saturate(1.6) blur(14px);
       -webkit-backdrop-filter: saturate(1.6) blur(14px); border-bottom: 1px solid var(--line); }
.top h1 { font-size: 17px; margin: 0; letter-spacing: -.01em; }
.top .where { color: var(--muted); font-size: 13px; margin-top: 1px; overflow-wrap: anywhere; }
.pill { display: inline-flex; align-items: center; gap: 7px; padding: 5px 11px; border-radius: 999px; background: var(--card);
        border: 1px solid var(--line); font-size: 12.5px; color: var(--muted); white-space: nowrap; font-variant-numeric: tabular-nums; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: var(--faint); flex: none; }
.pill.on .dot { background: var(--good); box-shadow: 0 0 0 0 color-mix(in srgb, var(--good) 60%, transparent); animation: pulse 1.8s ease-out infinite; }
.pill.on { color: var(--ink); }
@keyframes pulse { 0% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--good) 55%, transparent); } 100% { box-shadow: 0 0 0 9px transparent; } }
main { display: grid; grid-template-columns: minmax(320px, 420px) minmax(0, 1fr); gap: 22px; padding: 20px 24px 40px; align-items: start; max-width: 1480px; margin: 0 auto; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 14px; box-shadow: var(--shadow); }
.editor { padding: 18px; position: sticky; top: 72px; max-height: calc(100vh - 92px); overflow: auto; }
.group + .group { margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--line); }
.group h2 { font-size: 12px; font-weight: 600; letter-spacing: .04em; text-transform: uppercase; color: var(--faint); margin: 0 0 10px; }
.field { display: block; margin-top: 10px; }
.field:first-of-type { margin-top: 0; }
.field > span { display: block; font-size: 12.5px; color: var(--muted); margin-bottom: 4px; }
input, textarea, select { width: 100%; font: inherit; color: var(--ink); background: var(--field); border: 1px solid transparent; border-radius: 9px;
                          padding: 8px 10px; outline: none; transition: border-color .15s, box-shadow .15s, background .15s; }
select { -webkit-appearance: none; appearance: none; padding-right: 30px; cursor: pointer;
         background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' viewBox='0 0 10 6'%3E%3Cpath d='M1 1l4 4 4-4' fill='none' stroke='%238e8e93' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E");
         background-repeat: no-repeat; background-position: right 11px center; }
input:focus, textarea:focus, select:focus { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); background: var(--card); }
textarea { resize: vertical; }
.row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-top: 10px; }
.row .field { margin-top: 0; }
.inline { display: flex; gap: 8px; }
.inline input { flex: 1; }
.segments { display: grid; grid-template-columns: 1fr 1fr; gap: 3px; padding: 3px; background: var(--field); border-radius: 10px; }
.segments button { border: 0; background: transparent; padding: 7px 8px; border-radius: 8px; color: var(--muted); font-weight: 500; }
.segments button[aria-pressed="true"] { background: var(--card); color: var(--ink); box-shadow: 0 1px 3px rgba(0, 0, 0, .12); }
.note { font-size: 12.5px; color: var(--muted); margin: 8px 0 0; }
details { margin-top: 2px; }
summary { cursor: pointer; font-size: 13px; color: var(--muted); list-style: none; display: flex; align-items: center; gap: 6px; }
summary::-webkit-details-marker { display: none; }
summary::before { content: "›"; display: inline-block; transition: transform .15s; font-size: 15px; }
details[open] summary::before { transform: rotate(90deg); }
textarea.json { font: 12px/1.5 ui-monospace, "SF Mono", Menlo, monospace; min-height: 170px; margin-top: 8px; }
.handmade { display: none; align-items: center; justify-content: space-between; gap: 8px; margin-top: 6px; font-size: 12.5px; color: var(--wait); }
.handmade.shown { display: flex; }
button { font: inherit; cursor: pointer; border-radius: 9px; padding: 8px 13px; border: 1px solid var(--line); background: var(--card); color: var(--ink);
         transition: background .15s, transform .05s; }
button:hover { background: var(--field); }
button:active { transform: scale(.98); }
button.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
button.primary:hover { filter: brightness(1.06); background: var(--accent); }
button.link { border: 0; background: none; color: var(--accent); padding: 0; }
.actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-top: 16px; }
.actions .hint { margin-left: auto; font-size: 12px; color: var(--faint); }
.status { display: flex; align-items: center; gap: 8px; margin-top: 12px; min-height: 20px; font-size: 13px; color: var(--muted); overflow-wrap: anywhere; }
.status .dot { transition: background .2s; }
.status.busy .dot { background: var(--wait); animation: blink 1s ease-in-out infinite; }
.status.good .dot { background: var(--good); }
.status.bad { color: var(--bad); }
.status.bad .dot { background: var(--bad); }
@keyframes blink { 50% { opacity: .35; } }
.stage { display: grid; grid-template-columns: minmax(260px, 380px) minmax(0, 1fr); gap: 22px; align-items: start; }
.screen { padding: 14px; background: var(--stage); border-radius: 18px; border: 1px solid var(--line); }
.screen canvas { display: block; width: 100%; height: auto; aspect-ratio: 1206 / 2622; border-radius: 12px; background: #000; }
.caption { display: flex; justify-content: space-between; gap: 8px; font-size: 12.5px; color: var(--muted); margin: 0 2px 8px; font-variant-numeric: tabular-nums; }
.side { display: grid; grid-template-columns: minmax(0, 1fr); gap: 18px; min-width: 0; }   /* the banners' row scrolls, not the page */
.still { padding: 16px; }
.still h2, .facts h2 { font-size: 14px; margin: 0 0 2px; }
.still .meta { font-size: 12.5px; color: var(--muted); margin: 0 0 12px; font-variant-numeric: tabular-nums; min-height: 1.45em; }
.frame { position: relative; display: grid; place-items: center; min-height: 120px; border-radius: 12px; background: var(--stage); overflow: hidden; }
.frame img { grid-area: 1 / 1; width: 100%; height: auto; display: block; opacity: 0; transition: opacity .35s ease; }
.frame img.shown { opacity: 1; }
.frame .empty { grid-area: 1 / 1; color: var(--muted); font-size: 13px; padding: 30px 16px; text-align: center; transition: opacity .2s; }
.frame.has .empty { opacity: 0; }
.history { display: flex; gap: 8px; overflow-x: auto; padding: 12px 0 2px; scrollbar-width: thin; }
.history button { flex: none; width: 118px; padding: 4px; border-radius: 10px; background: var(--field); border: 2px solid transparent; text-align: left; }
.history button[aria-current="true"] { border-color: var(--accent); }
.history img { display: block; width: 100%; border-radius: 6px; }
.history small { display: block; font-size: 11px; line-height: 1.35; color: var(--muted); margin: 4px 2px 0; font-variant-numeric: tabular-nums;
                 white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.facts { padding: 16px; }
.facts ul { margin: 8px 0 0; padding-left: 18px; color: var(--muted); font-size: 13px; }
.facts li + li { margin-top: 6px; }
.brand { min-width: 0; }
.tabs { display: inline-grid; grid-auto-flow: column; gap: 3px; padding: 3px; background: var(--field); border: 1px solid var(--line); border-radius: 11px; }
.tabs button { border: 0; background: transparent; padding: 6px 14px; border-radius: 8px; color: var(--muted); font-weight: 550; white-space: nowrap; }
.tabs button:hover { background: transparent; color: var(--ink); }
.tabs button[aria-selected="true"] { background: var(--card); color: var(--ink); box-shadow: 0 1px 3px rgba(0, 0, 0, .14); }
[hidden] { display: none !important; }
.slider > span { display: flex !important; justify-content: space-between; }
.slider output { color: var(--ink); font-variant-numeric: tabular-nums; font-weight: 550; }
input[type="range"] { padding: 0; height: 26px; background: transparent; border: 0; accent-color: var(--accent); cursor: pointer; }
input[type="range"]:focus { box-shadow: none; background: transparent; }
.segments.three { grid-template-columns: 1fr 1fr 1fr; }
.shelf canvas { border-radius: 22px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 14px; }
.chips button { padding: 5px 11px; border-radius: 999px; font-size: 12.5px; background: var(--field); border-color: transparent; }
.chips button:hover { border-color: var(--line); }
pre.json { font: 12px/1.5 ui-monospace, "SF Mono", Menlo, monospace; margin: 8px 0 0; padding: 10px; border-radius: 9px; background: var(--field); overflow: auto; }
.lock { padding: 16px; }
.lock h2 { font-size: 14px; margin: 0; }
.lock .caption { margin: 0 0 2px; align-items: baseline; }
.lock .meta { font-size: 12.5px; color: var(--muted); margin: 0 0 12px; font-variant-numeric: tabular-nums; min-height: 1.45em; }
.lockstage { position: relative; display: grid; place-items: center; padding: 22px 16px; border-radius: 14px; background: var(--stage); min-height: 170px; }
.lockstage canvas { grid-area: 1 / 1; display: block; width: min(100%, 370px); height: auto; border-radius: 24px; opacity: 0; transition: opacity .3s ease; }
.lockstage.has canvas { opacity: 1; }
.lockstage .empty { grid-area: 1 / 1; color: var(--muted); font-size: 13px; text-align: center; transition: opacity .2s; }
.lockstage.has .empty { opacity: 0; pointer-events: none; }
.timeline { list-style: none; margin: 12px 0 0; padding: 0; display: grid; gap: 4px; font-size: 12.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
.timeline li { display: flex; justify-content: space-between; gap: 12px; padding: 5px 8px; border-radius: 7px; background: var(--field); }
.timeline li:first-child { color: var(--ink); }
.timeline li span:last-child { white-space: nowrap; }
@media (max-width: 1180px) { .stage { grid-template-columns: 1fr; } .screen { max-width: 420px; } }
@media (max-width: 820px) {
  main { grid-template-columns: 1fr; padding: 16px; }
  .editor { position: static; max-height: none; }
  .top { padding: 10px 16px; flex-wrap: wrap; }
  .tabs { order: 3; width: 100%; }
}
</style>
</head>
<body>
<header class="top">
  <div class="brand">
    <h1>Studio</h1>
    <div class="where"><span id="device"></span> · <code id="bundle"></code></div>
  </div>
  <nav class="tabs" role="tablist" aria-label="Vad som ändras">
    <button type="button" role="tab" data-tab="notis" aria-selected="true">Notis</button>
    <button type="button" role="tab" data-tab="activity" aria-selected="false">Live Activity</button>
    <button type="button" role="tab" data-tab="widget" aria-selected="false">Widget</button>
  </nav>
  <div class="pill" id="livePill" title="Enhetens skärm"><span class="dot"></span><span id="liveText">Ansluter…</span></div>
</header>
<main>
  <section class="editor card" aria-label="Notisen" data-panel="notis">
    <div class="group">
      <h2>Innehåll</h2>
      <label class="field"><span>Titel</span><input id="title" value="Paketet är på väg" autocomplete="off"></label>
      <label class="field"><span>Undertitel</span><input id="subtitle" value="" placeholder="ingen" autocomplete="off"></label>
      <label class="field"><span>Text</span><textarea id="body" rows="3">Leveransen kommer mellan 14 och 16.</textarea></label>
    </div>
    <div class="group">
      <h2>Leverans</h2>
      <label class="field" for="identifier"><span>Notisens id</span></label>
      <div class="inline"><input id="identifier" value="studio-1" autocomplete="off" aria-describedby="identifierNote"><button id="fresh" type="button" title="Nästa id, och skicka">Ny notis</button></div>
      <p class="note" id="identifierNote">Samma id byter ut notisen, som <code>apns-collapse-id</code> gör. Ett nytt id ger en notis till.</p>
      <div class="row">
        <label class="field"><span>Märke</span><input id="badge" inputmode="numeric" placeholder="inget"></label>
        <label class="field"><span>Ljud</span><select id="sound"><option value="default">Standard</option><option value="">Inget</option></select></label>
      </div>
      <div class="row">
        <label class="field"><span>Tråd</span><input id="thread" placeholder="thread-id" autocomplete="off"></label>
        <label class="field"><span>Avbrottsnivå</span>
          <select id="level"><option value="">Standard (active)</option><option>passive</option><option>active</option><option>time-sensitive</option><option>critical</option></select></label>
      </div>
    </div>
    <div class="group">
      <h2>Bannerstil</h2>
      <div class="segments" role="group" aria-label="Bannerstil">
        <button type="button" data-style="temporary" aria-pressed="false">Tillfällig</button>
        <button type="button" data-style="persistent" aria-pressed="false">Beständig</button>
      </div>
      <p class="note" id="styleNote">Appens egen inställning, som i Inställningar.</p>
    </div>
    <div class="group">
      <details id="jsonBox">
        <summary>Det som skickas (aps-payload)</summary>
        <textarea id="json" class="json" spellcheck="false" aria-label="Payload som JSON"></textarea>
        <div class="handmade" id="handmade"><span>Ändrad för hand: fälten ovan används inte.</span><button class="link" id="reset" type="button">Ta fälten igen</button></div>
      </details>
    </div>
    <div class="actions">
      <button class="primary" id="send" type="button">Skicka nu</button>
      <button id="withdraw" type="button">Ta bort</button>
      <span class="hint">Ändringar skickas medan du skriver · ⌘↵</span>
    </div>
    <div class="status" id="status" role="status" aria-live="polite"><span class="dot"></span><span id="statusText">Inget skickat än.</span></div>
  </section>

  <section class="editor card" id="activityEditor" aria-label="Live Activity" data-panel="activity" hidden>
    <div class="group">
      <h2>Innehåll</h2>
      <label class="field"><span>Status</span><input id="aStatus" value="På väg" autocomplete="off"></label>
      <label class="field"><span>Bud</span><input id="aDriver" value="Sara" autocomplete="off"></label>
      <label class="field slider"><span>Minuter kvar <output id="aMinutesOut">12 min</output></span><input type="range" id="aMinutes" min="0" max="60" value="12"></label>
      <label class="field slider"><span>Förlopp <output id="aProgressOut">45 %</output></span><input type="range" id="aProgress" min="0" max="100" value="45"></label>
      <div class="chips" role="group" aria-label="Exempel">
        <button type="button" data-preset='{"status": "Packas", "minutes": 25, "progress": 10}'>Packas</button>
        <button type="button" data-preset='{"status": "På väg", "minutes": 12, "progress": 45}'>På väg</button>
        <button type="button" data-preset='{"status": "Strax framme", "minutes": 2, "progress": 90}'>Strax framme</button>
        <button type="button" data-preset='{"status": "Levererad", "minutes": 0, "progress": 100}'>Levererad</button>
      </div>
    </div>
    <div class="group">
      <h2>Aktiviteten</h2>
      <p class="note" id="aInfo">Väntar på appen…</p>
      <div class="actions">
        <button class="primary" id="aStart" type="button">Starta</button>
        <button id="aEnd" type="button">Avsluta</button>
        <span class="hint">Ändringar går till appen medan du drar</span>
      </div>
    </div>
    <div class="group">
      <details>
        <summary>Det appen får (content-state)</summary>
        <pre class="json" id="aJson"></pre>
      </details>
    </div>
    <div class="status" id="aLine" role="status" aria-live="polite"><span class="dot"></span><span id="aLineText">Inget ändrat än.</span></div>
  </section>

  <section class="editor card" id="widgetEditor" aria-label="Widget" data-panel="widget" hidden>
    <div class="group">
      <h2>Storlek</h2>
      <div class="segments three" role="group" aria-label="Widgetens storlek">
        <button type="button" data-family="systemSmall" aria-pressed="true">Liten</button>
        <button type="button" data-family="systemMedium" aria-pressed="false">Mellan</button>
        <button type="button" data-family="systemLarge" aria-pressed="false">Stor</button>
      </div>
    </div>
    <div class="group">
      <h2>Innehåll</h2>
      <label class="field"><span>Rubrik</span><input id="wTitle" value="Paket från Lådan" autocomplete="off"></label>
      <label class="field"><span>Status</span><input id="wStatus" value="På väg" autocomplete="off"></label>
      <label class="field slider"><span>Minuter kvar <output id="wMinutesOut">12 min</output></span><input type="range" id="wMinutes" min="0" max="60" value="12"></label>
      <label class="field slider"><span>Förlopp <output id="wProgressOut">40 %</output></span><input type="range" id="wProgress" min="0" max="100" value="40"></label>
      <div class="chips" role="group" aria-label="Exempel">
        <button type="button" data-widget='{"status": "Packas", "minutes": 25, "progress": 10}'>Packas</button>
        <button type="button" data-widget='{"status": "På väg", "minutes": 12, "progress": 40}'>På väg</button>
        <button type="button" data-widget='{"status": "Strax framme", "minutes": 2, "progress": 90}'>Strax framme</button>
        <button type="button" data-widget='{"status": "Levererad", "minutes": 0, "progress": 100}'>Levererad</button>
      </div>
      <div class="actions"><span class="hint">Ändringar går till appen medan du drar</span></div>
    </div>
    <div class="group">
      <details>
        <summary>Det widgeten får (appens data)</summary>
        <pre class="json" id="wJson"></pre>
      </details>
    </div>
    <div class="status" id="wLine" role="status" aria-live="polite"><span class="dot"></span><span id="wLineText">Inget ändrat än.</span></div>
  </section>

  <section class="stage">
    <div class="screen">
      <div class="caption"><span>Skärmen just nu</span><span id="rate"></span></div>
      <canvas id="screen" width="724" height="1573" aria-label="Enhetens skärm"></canvas>
    </div>
    <div class="side" data-panel="notis">
      <figure class="still card" style="margin:0">
        <h2>Som iOS visade den</h2>
        <p class="meta" id="stillMeta">Bannern stannar här när enheten har tagit bort den.</p>
        <div class="frame" id="frame">
          <img id="stillA" alt="Bannern som enheten visade den"><img id="stillB" alt="">
          <div class="empty">Ingen banner än. Skriv något till vänster.</div>
        </div>
        <div class="history" id="history" aria-label="Tidigare banners"></div>
      </figure>
      <div class="facts card">
        <h2>Så gör iOS när en notis ändras</h2>
        <ul>
          <li>Notisservern byter ut notisen med samma id. Orden i en banner som syns byts aldrig.</li>
          <li><b>Tillfällig</b>: ändringen kommer som en ny banner i den gamlas ställe, tidigast två sekunder efter att den förra kom fram, med ljud igen.</li>
          <li><b>Beständig</b>: bannern står kvar tills någon gör något, och iOS väntar med ändringen så länge. Därför tar studion bort notisen och skickar den igen vid varje ändring.</li>
          <li>Allt till höger är enhetens egna bilder. Sidan ritar inget av iOS.</li>
        </ul>
      </div>
    </div>
    <div class="side" data-panel="activity" hidden>
      <figure class="lock card" style="margin:0">
        <div class="caption"><h2>Låsskärmen</h2><span id="lockRate"></span></div>
        <p class="meta" id="aMeta">Systemets renderare ritar appens egen vy.</p>
        <div class="lockstage" id="lockStage">
          <canvas id="lock" width="740" height="250" aria-label="Live Activityn som systemet ritar den"></canvas>
          <div class="empty">Ingen Live Activity. Starta en till vänster.</div>
        </div>
        <ol class="timeline" id="aTimeline" aria-label="Senaste ändringar"></ol>
      </figure>
      <div class="facts card" id="activityFacts">
        <h2>Så visar iOS en Live Activity</h2>
        <ul>
          <li>Appen startar och ändrar aktiviteten med ActivityKit. liveactivitiesd håller den och berättar för den som visar den, på en telefon SpringBoard.</li>
          <li>Vyn ritas av systemets renderare (WidgetRenderer_Activities) av det appens widget-extension gjort av innehållet. Renderaren animerar ändringar, som siffror med <code>contentTransition(.numericText)</code>.</li>
          <li>Här tar hemskärmsprocessen emot vyn som SpringBoard gör, och studion visar den. Plattan bakom har appens <code>activityBackgroundTint</code>; den plattan ritar studion.</li>
        </ul>
      </div>
    </div>
    <div class="side" data-panel="widget" hidden>
      <figure class="lock card" style="margin:0">
        <div class="caption"><h2>Hemskärmen</h2><span id="shelfRate"></span></div>
        <p class="meta" id="wMeta">Systemets renderare ritar appens widget.</p>
        <div class="lockstage shelf" id="shelfStage">
          <canvas id="shelf" width="340" height="340" aria-label="Widgeten som systemet ritar den"></canvas>
          <div class="empty" id="shelfEmpty">Widgeten kommer…</div>
        </div>
        <ol class="timeline" id="wTimeline" aria-label="Senaste ändringar"></ol>
      </figure>
      <div class="facts card">
        <h2>Så ändras en widget i iOS</h2>
        <ul>
          <li>Appen skriver det widgeten ska visa där widgeten kan läsa det (här i appgruppens mapp) och ber WidgetKit ladda om tidslinjen: <code>WidgetCenter.shared.reloadTimelines(ofKind:)</code>.</li>
          <li>chronod frågar appens widget-extension efter en ny tidslinje, och systemets renderare ritar den i hemskärmens värd för widgeten. En app i bakgrunden har en budget för omladdningar; en app som syns har ingen.</li>
          <li>Här har hemskärmsprocessen en värd av samma slag som SpringBoards hemskärm. Allt i rutan ritar systemet; storleken räknar SpringBoard annars fram ur sitt ikonrutnät, och här är den uppskattad.</li>
        </ul>
      </div>
    </div>
  </section>
</main>
<script>
const device = __DEVICE__, bundle = __BUNDLE__, features = __FEATURES__;
const $ = id => document.getElementById(id);
$("device").textContent = device;
$("bundle").textContent = bundle;
const fields = ["title", "subtitle", "body", "badge", "sound", "thread", "level", "identifier"];
const json = $("json");
let handmade = false, timer = null, sending = false, again = false, styleChosen = false, sentAt = {};

const time = seconds => new Date(seconds * 1000).toLocaleTimeString("sv-SE");
const decimal = number => number.toLocaleString("sv-SE", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

function payload() {
  const value = id => $(id).value.trim();
  const alert = { title: value("title"), body: value("body") };
  if (value("subtitle")) alert.subtitle = value("subtitle");
  const aps = { alert };
  if (value("sound")) aps.sound = value("sound");
  if (value("badge") !== "" && !isNaN(Number(value("badge")))) aps.badge = Number(value("badge"));
  if (value("thread")) aps["thread-id"] = value("thread");
  if (value("level")) aps["interruption-level"] = value("level");
  return { aps };
}

function status(text, kind) {
  $("statusText").textContent = text;
  $("status").className = "status" + (kind ? " " + kind : "");
}

async function ask(path, body) {
  const answer = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  return answer.json();
}

const identifier = () => $("identifier").value.trim() || "studio-1";

async function send() {
  clearTimeout(timer);
  if (sending) { again = true; return; }
  let sent;
  try { sent = JSON.parse(json.value); } catch (error) { status("Det som skickas är inte giltig JSON: " + error.message, "bad"); return; }
  sending = true;
  const id = identifier();
  status("Skickar " + id + "…", "busy");
  try {
    const answer = await ask("/post", { identifier: id, payload: sent });
    if (answer.error) status("Enheten svarade: " + answer.error + (answer.code !== undefined ? " (" + answer.domain + " " + answer.code + ")" : ""), "bad");
    else { sentAt[id] = Date.now() / 1000; status("Levererad som " + id + " " + time(sentAt[id]) + ". Väntar på bannern…", "busy"); }
  } catch (error) { status("Studion svarar inte: " + error.message, "bad"); }
  sending = false;
  if (again) { again = false; send(); }
}

function changed(wait) {
  if (!handmade) json.value = JSON.stringify(payload(), null, 2);
  clearTimeout(timer);
  timer = setTimeout(send, wait || 320);
}

fields.forEach(id => $(id).addEventListener("input", () => changed()));
json.addEventListener("input", () => { handmade = true; $("handmade").classList.add("shown"); clearTimeout(timer); timer = setTimeout(send, 600); });
$("reset").addEventListener("click", () => { handmade = false; $("handmade").classList.remove("shown"); changed(10); });
$("send").addEventListener("click", send);
document.addEventListener("keydown", event => { if ((event.metaKey || event.ctrlKey) && event.key === "Enter") { event.preventDefault(); send(); } });
$("fresh").addEventListener("click", () => {
  const field = $("identifier"), found = field.value.match(/^(.*?)(\d+)$/);
  field.value = found ? found[1] + (Number(found[2]) + 1) : field.value + "-2";
  changed(10);
});
$("withdraw").addEventListener("click", async () => {
  clearTimeout(timer);
  const answer = await ask("/withdraw", { identifier: identifier() });
  status(answer.error ? "Enheten svarade: " + answer.error : identifier() + " är borttagen.", answer.error ? "bad" : "good");
});

const styleNotes = {
  temporary: "Tillfällig: bannern går efter sex sekunder. En ändring blir en ny banner i den gamlas ställe, tidigast två sekunder efter att den förra kom fram.",
  persistent: "Beständig: bannern står kvar. iOS byter inte orden i den, så studion tar bort notisen och skickar den igen vid varje ändring."
};
function showStyle(style) {
  document.querySelectorAll("[data-style]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.style === style)));
  if (styleNotes[style]) $("styleNote").textContent = styleNotes[style];
}
document.querySelectorAll("[data-style]").forEach(button => button.addEventListener("click", async () => {
  styleChosen = true;
  showStyle(button.dataset.style);
  const answer = await ask("/settings", { style: button.dataset.style });
  if (answer.error) status("Enheten svarade: " + answer.error, "bad");
}));

// A stream of pictures from the server (four bytes of length, then a JPEG; a length of 0 says nothing changed): the
// newest is painted, and any the page could not keep up with is left out.
function follower(path, paint, told) {
  let control = null, waiting = null, drawing = false;
  async function draw() {
    drawing = true;
    while (waiting) {
      const bytes = waiting;
      waiting = null;
      try {
        const picture = await createImageBitmap(new Blob([bytes], { type: "image/jpeg" }));
        paint(picture);
        picture.close();
      } catch (error) {}
    }
    drawing = false;
  }
  async function start() {
    if (control || document.hidden) return;
    const mine = control = new AbortController();
    try {
      const answer = await fetch(path, { signal: mine.signal, cache: "no-store" });
      const reader = answer.body.getReader();
      let held = new Uint8Array(0);
      if (told) told(true);
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        const joined = new Uint8Array(held.length + value.length);
        joined.set(held); joined.set(value, held.length);
        held = joined;
        while (held.length >= 4) {
          const length = new DataView(held.buffer, held.byteOffset, 4).getUint32(0);
          if (held.length < 4 + length) break;
          if (length) { waiting = held.slice(4, 4 + length); if (!drawing) draw(); }
          held = held.slice(4 + length);
        }
      }
    } catch (error) {}
    if (told) told(false);
    if (control === mine) control = null;
    if (!mine.signal.aborted) setTimeout(start, 1000);
  }
  function stop() { if (control) { control.abort(); control = null; } }
  return { start, stop };
}

// The device's screen.
const canvas = $("screen"), context = canvas.getContext("2d");
let lastPicture = 0;
const screenStream = follower("/live", picture => {
  if (canvas.width !== picture.width || canvas.height !== picture.height) {
    canvas.width = picture.width; canvas.height = picture.height;
    canvas.style.aspectRatio = picture.width + " / " + picture.height;
  }
  context.drawImage(picture, 0, 0);
  lastPicture = performance.now();
}, on => pill(on));
const watch = screenStream.start;

// The Live Activity's Lock Screen view as the system's renderer draws it: the surface is as tall as the view may be,
// and the part it takes is shown.
const lock = $("lock"), lockContext = lock.getContext("2d");
let lockShape = { height: 0, layerHeight: 0 }, lastLock = 0;
const lockStream = follower("/live/activity", picture => {
  const share = lockShape.height && lockShape.layerHeight ? Math.min(1, lockShape.height / lockShape.layerHeight) : 1;
  const height = Math.max(1, Math.round(picture.height * share));
  if (lock.width !== picture.width || lock.height !== height) { lock.width = picture.width; lock.height = height; }
  lockContext.drawImage(picture, 0, 0, picture.width, height, 0, 0, picture.width, height);
  lastLock = performance.now();
});

// The widget as the system's renderer draws it, at the size it has on the home screen.
const shelf = $("shelf"), shelfContext = shelf.getContext("2d");
let shelfShape = { width: 170, height: 170 }, lastShelf = 0;
const shelfStream = follower("/live/widget", picture => {
  if (shelf.width !== picture.width || shelf.height !== picture.height) { shelf.width = picture.width; shelf.height = picture.height; }
  shelfContext.drawImage(picture, 0, 0);
  shelf.style.width = shelfShape.width + "px";
  $("shelfStage").classList.add("has");
  lastShelf = performance.now();
});

let tab = "notis";
function choose(name) {
  if ((name === "activity" || name === "widget") && !features.activities) name = "notis";
  tab = name;
  document.querySelectorAll('[role="tab"]').forEach(button => button.setAttribute("aria-selected", String(button.dataset.tab === name)));
  document.querySelectorAll("[data-panel]").forEach(panel => { panel.hidden = panel.dataset.panel !== name; });
  try { localStorage.setItem("studio-tab", name); } catch (error) {}
  if (location.hash.slice(1) !== name) history.replaceState(null, "", "#" + name);
  if (name === "activity" || name === "widget") ask("/leverans/front").catch(() => {});
  if (name === "activity") lockStream.start(); else lockStream.stop();
  if (name === "widget") { shelfStream.start(); if (!familyShown) chooseFamily(family); } else shelfStream.stop();
}
document.querySelectorAll('[role="tab"]').forEach(button => {
  if (button.dataset.tab !== "notis" && !features.activities) { button.hidden = true; return; }
  button.addEventListener("click", () => choose(button.dataset.tab));
});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { screenStream.stop(); lockStream.stop(); pill(false, "Pausad"); }
  else { screenStream.start(); if (tab === "activity") lockStream.start(); if (tab === "widget") shelfStream.start(); }
});
function pill(on, text) {
  $("livePill").classList.toggle("on", on);
  $("liveText").textContent = text || (on ? "Live" : "Ansluter…");
}

// The banners, as the device showed them: the newest shown, the ones before it to go back to.
const stills = [];
let shownImage = $("stillA"), spareImage = $("stillB"), current = 0;
function showStill(still) {
  current = still.index;
  spareImage.onload = () => {
    spareImage.classList.add("shown"); shownImage.classList.remove("shown");
    [shownImage, spareImage] = [spareImage, shownImage];
    $("frame").classList.add("has");
  };
  spareImage.src = "/banner/" + still.index + ".png";
  const after = still.after != null ? ", " + decimal(still.after) + " s efter att den skickades" : "";
  $("stillMeta").textContent = "Visad " + time(still.taken) + after + " · " + still.identifier;
  document.querySelectorAll(".history button").forEach(button => button.setAttribute("aria-current", String(Number(button.dataset.index) === still.index)));
}
function addStill(still) {
  if (stills.some(each => each.index === still.index)) return;
  stills.unshift(still);
  stills.splice(8);
  const button = document.createElement("button");
  button.type = "button";
  button.dataset.index = still.index;
  button.innerHTML = '<img alt=""><small></small><small></small>';
  button.querySelector("img").src = "/banner/" + still.index + ".png";
  const lines = button.querySelectorAll("small");
  lines[0].textContent = time(still.taken);
  lines[1].textContent = still.identifier;
  button.title = time(still.taken) + " · " + still.identifier;
  button.addEventListener("click", () => showStill(still));
  const history = $("history");
  history.prepend(button);
  while (history.children.length > 8) history.lastChild.remove();
  showStill(still);
  if (sentAt[still.identifier] && still.after != null) status(still.identifier + " visades som banner " + decimal(still.after) + " s efter att den skickades.", "good");
}

// The Live Activity: what is changed goes to the app, which hands it to ActivityKit as an app does.
function contentState() {
  return { status: $("aStatus").value.trim() || "–", minutes: Number($("aMinutes").value), progress: Number($("aProgress").value) / 100,
           driver: $("aDriver").value.trim() || "–" };
}
function aLine(text, kind) {
  $("aLineText").textContent = text;
  $("aLine").className = "status" + (kind ? " " + kind : "");
}
function showOutputs() {
  $("aMinutesOut").textContent = $("aMinutes").value + " min";
  $("aProgressOut").textContent = $("aProgress").value + " %";
  $("aJson").textContent = JSON.stringify({ "content-state": contentState() }, null, 2);
}
let aTimer = null, aBusy = false, aNext = null, aPresent = false, lastTold = null;
// What is known of the last change: when the system had it (liveactivitiesd told the home screen) and when the view
// was drawn anew; either can come first.
let aFacts = {}, aEntry = null;
function aSay() {
  const told = aFacts.told != null ? "Systemet hade ändringen efter " + aFacts.told + " ms" : "";
  const drawn = aFacts.drawn != null ? "vyn ritades om efter " + aFacts.drawn + " ms" : "";
  if (told || drawn) aLine((told && drawn ? told + ", " + drawn : told || drawn.replace(/^v/, "V")) + ".", "good");
  if (aEntry && aFacts.drawn != null) aEntry.textContent = (aFacts.told != null ? aFacts.told + " ms · " : "") + "bild " + aFacts.drawn + " ms";
}
async function wish(wanted) {
  if (aBusy) { aNext = wanted; return; }
  aBusy = true;
  aFacts = {}, aEntry = null;
  try {
    const answer = await ask("/activity", { activity: wanted });
    if (answer.error) aLine("Studion svarade: " + answer.error, "bad");
    else if (aFacts.told != null || aFacts.drawn != null) aSay();
    else aLine(wanted.end ? "Appen ombedd att avsluta aktiviteten…" : "Hos appen " + time(answer.at) + ". Väntar på systemet…", "busy");
  } catch (error) { aLine("Studion svarar inte: " + error.message, "bad"); }
  aBusy = false;
  if (aNext) { const next = aNext; aNext = null; wish(next); }
}
function activityChanged(wait) {
  showOutputs();
  clearTimeout(aTimer);
  if (!aPresent) return;                                // a new one is started with the button
  aTimer = setTimeout(() => wish({ state: contentState() }), wait ?? 70);
}
["aStatus", "aDriver", "aMinutes", "aProgress"].forEach(id => $(id).addEventListener("input", () => activityChanged()));
document.querySelectorAll(".chips button").forEach(button => button.addEventListener("click", () => {
  const preset = JSON.parse(button.dataset.preset);
  $("aStatus").value = preset.status; $("aMinutes").value = preset.minutes; $("aProgress").value = preset.progress;
  activityChanged(0);
}));
$("aStart").addEventListener("click", () => { showOutputs(); wish({ state: contentState() }); });
$("aEnd").addEventListener("click", () => wish({ end: true }));

// The editors start from what the device shows: an activity's content as the app has it, once for each activity, and
// the widget's data once, unless somebody is already typing in them.
let aFilledFor = null, wFilled = false;
const typingIn = box => box.contains(document.activeElement) && document.activeElement.matches("input");
function fillActivity(identifier, state) {
  if (aFilledFor === identifier || typingIn($("activityEditor"))) return;
  aFilledFor = identifier;
  $("aStatus").value = state.status; $("aMinutes").value = state.minutes;
  if (state.progress != null) $("aProgress").value = Math.round(state.progress * 100);
  if (state.driver != null) $("aDriver").value = state.driver;
  showOutputs();
}
function fillWidget(data) {
  if (wFilled || typingIn($("widgetEditor"))) return;
  wFilled = true;
  $("wTitle").value = data.title; $("wStatus").value = data.status; $("wMinutes").value = data.minutes;
  $("wProgress").value = Math.round(data.progress * 100);
  showWidgetOutputs();
}

// What the app last said of its activity rather than of its widget, an identifier cut to its first part.
function activitySaid(said) {
  for (let i = said.length - 1; i >= 0; i--) {
    const words = said[i].replace(/^\S+ /, "");
    if (!words.startsWith("widget")) return words.replace(/\b([0-9A-F]{8})(-[0-9A-F]{4}){3}-[0-9A-F]{12}\b/g, "$1");
  }
  return "ändrad";
}

function showActivity(event) {
  aPresent = event.present;
  lockShape = { height: event.height || 0, layerHeight: event.layerHeight || 0 };
  $("lockStage").classList.toggle("has", event.present);
  $("aStart").textContent = event.present ? "Skicka igen" : "Starta";
  const app = event.app || {}, said = app.said || [];
  if (event.present && app.activity && app.activity.id === event.identifier) fillActivity(event.identifier, app.activity);
  if (app.widget) fillWidget(app.widget);
  if (!event.library) $("aMeta").textContent = "Hemskärmsprocessen har inte studions bibliotek: inget visas här.";
  else if (event.present) $("aMeta").textContent = "Ritad av systemets renderare, " + Math.round(event.width) + " × " + Math.round(event.height) + " punkter.";
  else $("aMeta").textContent = "Systemets renderare ritar appens egen vy.";
  $("aInfo").textContent = event.present ? "Aktiv · " + event.identifier.slice(0, 8) + (app.activity ? " · appen: " + app.activity.status + ", " + app.activity.minutes + " min" : "")
                                         : app.enabled === false ? "Live Activities är avslagna för appen." : "Ingen aktivitet. Starta en med knappen.";
  if (event.told && event.told !== lastTold) {
    lastTold = event.told;
    const item = document.createElement("li"), when = document.createElement("span"), how = document.createElement("span");
    when.textContent = time(event.told) + " · " + (event.dismissed ? "avslutad, borta från låsskärmen" : activitySaid(said));
    how.textContent = event.milliseconds != null ? event.milliseconds + " ms" : "";
    item.append(when, how);
    $("aTimeline").prepend(item);
    while ($("aTimeline").children.length > 6) $("aTimeline").lastChild.remove();
    if (event.milliseconds != null) { aFacts.told = event.milliseconds; aEntry = how; aSay(); }
  }
}

// The widget: its data goes to the app, which writes it for the widget and asks WidgetKit to reload the timeline.
let family = "systemSmall", familyShown = false, wTimer = null, wBusy = false, wNext = null;
function wLine(text, kind) {
  $("wLineText").textContent = text;
  $("wLine").className = "status" + (kind ? " " + kind : "");
}
function widgetData() {
  return { title: $("wTitle").value.trim() || "–", status: $("wStatus").value.trim() || "–", minutes: Number($("wMinutes").value),
           progress: Number($("wProgress").value) / 100 };
}
function showWidgetOutputs() {
  $("wMinutesOut").textContent = $("wMinutes").value + " min";
  $("wProgressOut").textContent = $("wProgress").value + " %";
  $("wJson").textContent = JSON.stringify(widgetData(), null, 2);
}
async function sendWidget(data) {
  if (wBusy) { wNext = data; return; }
  wBusy = true;
  try {
    const answer = await ask("/widget", { widget: data });
    if (answer.error) wLine("Studion svarade: " + answer.error, "bad");
    else wLine("Hos appen " + time(answer.at) + ". Väntar på systemet…", "busy");
  } catch (error) { wLine("Studion svarar inte: " + error.message, "bad"); }
  wBusy = false;
  if (wNext) { const next = wNext; wNext = null; sendWidget(next); }
}
function widgetChanged(wait) {
  showWidgetOutputs();
  clearTimeout(wTimer);
  wTimer = setTimeout(() => sendWidget(widgetData()), wait ?? 90);
}
["wTitle", "wStatus", "wMinutes", "wProgress"].forEach(id => $(id).addEventListener("input", () => { wFilled = true; widgetChanged(); }));
document.querySelectorAll("[data-widget]").forEach(button => button.addEventListener("click", () => {
  const preset = JSON.parse(button.dataset.widget);
  wFilled = true;
  $("wStatus").value = preset.status; $("wMinutes").value = preset.minutes; $("wProgress").value = preset.progress;
  widgetChanged(0);
}));
async function chooseFamily(name) {
  family = name;
  familyShown = true;
  document.querySelectorAll("[data-family]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.family === name)));
  $("shelfStage").classList.remove("has");
  $("shelfEmpty").textContent = "Widgeten kommer…";
  try {
    const answer = await ask("/widget/family", { family: name });
    if (answer.error) { $("shelfEmpty").textContent = "Ingen widget: " + answer.error; wLine("Enheten svarade: " + answer.error, "bad"); }
  } catch (error) { wLine("Studion svarar inte: " + error.message, "bad"); }
}
document.querySelectorAll("[data-family]").forEach(button => button.addEventListener("click", () => chooseFamily(button.dataset.family)));
function addTimeline(list, text, milliseconds) {
  const item = document.createElement("li"), what = document.createElement("span"), how = document.createElement("span");
  what.textContent = text;
  how.textContent = milliseconds != null ? milliseconds + " ms" : "";
  item.append(what, how);
  list.prepend(item);
  while (list.children.length > 6) list.lastChild.remove();
}

const events = new EventSource("/events");
events.onmessage = message => {
  const event = JSON.parse(message.data);
  if (event.type === "banner") addStill(event);
  else if (event.type === "activity") showActivity(event);
  else if (event.type === "lockLive") {
    const quiet = performance.now() - lastLock > 1500;
    $("lockRate").textContent = !aPresent ? "" : quiet ? "stilla" : event.rate + " bilder/s";
  } else if (event.type === "shelfLive") {
    const quiet = performance.now() - lastShelf > 1500;
    $("shelfRate").textContent = !lastShelf ? "" : quiet ? "stilla" : event.rate + " bilder/s";
  } else if (event.type === "widget") {
    if (event.error) { $("shelfEmpty").textContent = "Ingen widget: " + event.error; return; }
    shelfShape = { width: event.width, height: event.height };
    shelf.style.width = event.width + "px";
    $("wMeta").textContent = "Ritad av systemets renderare, " + event.width + " × " + event.height + " punkter, ungefär som på en iPhone 18 Pro.";
  } else if (event.type === "drawn") {
    const text = time(Date.now() / 1000) + " · ny bild";
    if (event.what === "widget") {
      addTimeline($("wTimeline"), text, event.milliseconds);
      wLine("Widgeten ritades om " + event.milliseconds + " ms efter att studion skrev ändringen.", "good");
    } else {
      aFacts.drawn = event.milliseconds;
      aSay();
    }
  }
  else if (event.type === "settings") {
    if (!styleChosen && event.style) showStyle(event.style);
    if (event.authorization && event.authorization !== "authorized") status("Appen får inte visa notiser än (" + event.authorization + ").", "bad");
  } else if (event.type === "live") {
    const quiet = performance.now() - lastPicture > 1500;
    $("rate").textContent = event.way === "screenshot" ? "skärmbild via simctl" : quiet ? "stilla" : event.rate + " bilder/s";
  }
};

json.value = JSON.stringify(payload(), null, 2);
showOutputs();
showWidgetOutputs();
fetch("/settings").catch(() => status("Studion svarar inte.", "bad"));
let chosen = location.hash.slice(1);
try { chosen = chosen || localStorage.getItem("studio-tab") || "notis"; } catch (error) { chosen = chosen || "notis"; }
choose(chosen);
watch();
</script>
</body>
</html>
"""
