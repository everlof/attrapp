#!/usr/bin/env python3
"""attrapp's Bluetooth in a flight (flight_device.py, TODO T55): what an app's central and the host of its peripherals
said to each other (bluetooth/PROTOCOL.md), written down by a proxy between them while a flight is recorded, and played
to the replay's app by a host of the flight's own, so that the replay needs neither the peripherals nor their host.

    flight_bluetooth.py proxy READY TARGET LOG
                        listens on a free port of 127.0.0.1, which it writes to the file READY, and passes each
                        connection on to the host at TARGET (host:port), writing every line both ways to LOG
    flight_bluetooth.py play READY RECORDING LOG [--port=N]
                        listens on N, or on a free port, which it writes to READY, and answers each connection from the
                        next one of RECORDING, a proxy's LOG: each request of the app's by the same one of the flight's,
                        with the events that came after that one, as long after it as they came, and writes what it was
                        asked and what it answered to LOG. A connection that the flight's host refused, or one the
                        flight never had, is refused, as with no host

Both run until they are ended. A line of LOG is {"at": SECONDS, "connection": N, "side": "app" | "host", "line": {…}},
or one that says a connection opened, was refused or closed, or which of the flight's requests one was taken for;
SECONDS are of the Mac's CLOCK_UPTIME_RAW, as a flight's times are. Nothing here asks a device.
"""
import contextlib
import heapq
import itertools
import json
import os
import pathlib
import socket
import sys
import threading
import time

# What makes a request the same as the flight's: its kind and what it is about. A process number and the like differ.
KEYS = {"hello": (), "scan": ("services",), "stop": (), "connect": ("peripheral",), "disconnect": ("peripheral",),
        "discover": ("peripheral",), "read": ("peripheral", "handle"), "write": ("peripheral", "handle", "value", "response"),
        "notify": ("peripheral", "handle", "on"), "rssi": ("peripheral",)}
# And where none is, one that is about the same thing: a write of another value, as an app that writes the time makes.
LOOSE = dict(KEYS, write=("peripheral", "handle", "response"))


def now():
    return time.clock_gettime(time.CLOCK_UPTIME_RAW)


class Log:
    """LOG, a line of JSON for each thing, written whole as it happens."""

    def __init__(self, path):
        self.out = open(path, "a", buffering=1)
        self.lock = threading.Lock()

    def write(self, **line):
        with self.lock:
            self.out.write(json.dumps(dict(at=round(now(), 4), **line)) + "\n")

    def close(self):
        with self.lock:
            self.out.close()


def lines_of(link):
    """Each line that comes on the socket LINK, until it closes."""
    buffer = b""
    while True:
        try:
            data = link.recv(65536)
        except OSError:
            return
        if not data:
            return
        buffer += data
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            if line.strip():
                yield line.decode("utf-8", "replace")


def parsed(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def listen(port, ready):
    """A socket listening on 127.0.0.1:PORT (0 for a free one), its port and this process written to READY."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", port))
    server.listen(16)
    ready = pathlib.Path(ready)
    beside = ready.with_name(f".{ready.name}.{os.getpid()}")
    beside.write_text(json.dumps(dict(port=server.getsockname()[1], pid=os.getpid())))
    os.replace(beside, ready)                        # whole, for whoever waits for it
    return server


def closed(*links):
    for link in links:
        with contextlib.suppress(OSError):
            link.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            link.close()


def proxy(ready, target, path):
    """Each connection of an app's passed on to the host at TARGET, every line both ways written to PATH."""
    log, server, numbers = Log(path), listen(0, ready), itertools.count(1)
    host, port = target.rsplit(":", 1)
    while True:
        app, _ = server.accept()
        number = next(numbers)
        try:
            peer = socket.create_connection((host, int(port)), timeout=10)
            peer.settimeout(None)
        except OSError as error:                     # the app is told no more than with no host: its manager is off
            log.write(connection=number, refused=f"the host at {target} did not answer: {error}")
            closed(app)
            continue
        log.write(connection=number, opened=target)
        ends = threading.Event()
        for source, sink, side in ((app, peer, "app"), (peer, app, "host")):
            threading.Thread(target=relay, args=(source, sink, side, number, log, ends), daemon=True).start()


def relay(source, sink, side, number, log, ends):
    for text in lines_of(source):
        log.write(connection=number, side=side, line=parsed(text))
        try:
            sink.sendall(text.encode() + b"\n")
        except OSError:
            break
    if not ends.is_set():                            # the first side to close says so; the other is closed with it
        ends.set()
        log.write(connection=number, closed=side)
    closed(source, sink)


def sessions(path):
    """The connections a proxy or a player wrote to PATH, in the order they came: each a list of (at, side, message), or
    None for one that was refused."""
    found = {}
    for text in pathlib.Path(path).read_text().splitlines() if pathlib.Path(path).is_file() else []:
        each = parsed(text)
        if not isinstance(each, dict) or "connection" not in each:
            continue
        if "opened" in each:
            found.setdefault(each["connection"], [])
        elif "refused" in each:
            found.setdefault(each["connection"], None)
        elif each.get("side") in ("app", "host") and found.get(each["connection"]) is not None:
            found[each["connection"]].append((each["at"], each["side"], each["line"]))
    return [found[number] for number in sorted(found)]


def requests_of(session):
    """A session as the app's requests, each with the events that came after it and before the next, and how many
    seconds after it each came: [(request, at, [(after, event), …]), …]."""
    found = []
    for at, side, message in session:
        if side == "app":
            found.append((message, at, []))
        elif found:
            found[-1][2].append((round(at - found[-1][1], 4), message))
    return found


def same(asked, recorded, keys=KEYS):
    """Whether the request ASKED is the flight's RECORDED one: of the same kind, about the same thing, by KEYS."""
    return isinstance(asked, dict) and isinstance(recorded, dict) and asked.get("op") == recorded.get("op") and all(
        asked.get(key) == recorded.get(key) for key in keys.get(asked.get("op"), ()))


class Answers:
    """One connection of the replay's app answered from one of the flight's: each request by the first of the flight's
    that is the same and not yet answered, else by the first about the same thing; the events after it sent as long
    after it as they came, and those of the request before still to be sent when the app asks, sent first, as they came
    before the flight's next request."""

    def __init__(self, link, recorded, number, log):
        self.link, self.requests, self.number, self.log = link, requests_of(recorded), number, log
        self.used, self.pending, self.order = set(), [], itertools.count()
        self.lock = threading.Condition()
        self.open = True
        threading.Thread(target=self.sending, daemon=True).start()

    def asked(self, request):
        """The app's REQUEST answered as the flight's same request was; what became of it."""
        found, loose = None, False
        for keys in (KEYS, LOOSE):
            found = next((index for index in range(len(self.requests)) if index not in self.used and same(request, self.requests[index][0], keys)), None)
            if found is not None:
                loose = keys is LOOSE
                break
        if found is None:
            self.send({"event": "problem", "message": "not in the flight", "op": request.get("op") if isinstance(request, dict) else None})
            return dict(unmatched=True)
        skipped = [index for index in range(found) if index not in self.used]
        self.used.add(found)
        with self.lock:
            late = sorted(self.pending)
            self.pending.clear()
        for _, _, event in late:                     # what came before the flight's next request comes before its answer
            self.send(event)
        start = now()
        with self.lock:
            for after, event in self.requests[found][2]:
                heapq.heappush(self.pending, (start + after, next(self.order), event))
            self.lock.notify()
        return dict(matched=found, **({"skipped": skipped} if skipped else {}), **({"otherwise": self.requests[found][0]} if loose else {}))

    def send(self, event):
        try:
            self.link.sendall(json.dumps(event).encode() + b"\n")
        except OSError:
            return
        self.log.write(connection=self.number, side="host", line=event)

    def sending(self):
        while True:
            with self.lock:
                while self.open and not self.pending:
                    self.lock.wait()
                if not self.open:
                    return
                due = self.pending[0][0]
                if due > now():
                    self.lock.wait(due - now())
                    continue
                _, _, event = heapq.heappop(self.pending)
            self.send(event)

    def close(self):
        with self.lock:
            self.open = False
            self.lock.notify()


def play(ready, recording, path, port=0):
    """The flight's connections in RECORDING played to the app's, one each in turn, what was asked and answered written
    to PATH. One the flight's host refused, or one beyond the flight's, is refused: the app's Bluetooth is off, as with
    no host."""
    log, recorded, numbers = Log(path), sessions(recording), itertools.count(1)
    server = listen(port, ready)
    log.write(playing=str(recording), connections=len(recorded))
    while True:
        app, _ = server.accept()
        number = next(numbers)
        session = recorded[number - 1] if number <= len(recorded) else None
        if session is None:
            log.write(connection=number, refused="the flight's host refused it" if number <= len(recorded) else "the flight had no such connection")
            closed(app)
            continue
        log.write(connection=number, opened="the flight's")
        threading.Thread(target=answer, args=(app, session, number, log), daemon=True).start()


def answer(app, session, number, log):
    answers = Answers(app, session, number, log)
    for text in lines_of(app):
        request = parsed(text)
        log.write(connection=number, side="app", line=request)
        log.write(connection=number, **answers.asked(request))
    answers.close()
    log.write(connection=number, closed="app")
    closed(app)


def compared(recording, played):
    """The replay's requests beside the flight's, connection by connection: whether they came in the same order, those
    that were not the flight's or that the replay left out, and how far apart in time each came from its session's
    first, in seconds, at most."""
    flight, replay = sessions(recording), sessions(played)
    different, apart = [], 0.0
    for number, (flown, again) in enumerate(itertools.zip_longest(flight, replay, fillvalue=[]), 1):
        if (flown is None) != (again is None):       # refused in one and not in the other
            different.append(dict(connection=number, refused="flight" if flown is None else "replay"))
        asked = [(at, message) for at, side, message in flown or [] if side == "app"]
        asked_again = [(at, message) for at, side, message in again or [] if side == "app"]
        for index, pair in enumerate(itertools.zip_longest(asked, asked_again)):
            if pair[0] is None or pair[1] is None or not same(pair[1][1], pair[0][1]):
                different.append(dict(connection=number, index=index, flight=pair[0] and pair[0][1], replay=pair[1] and pair[1][1]))
            elif asked and asked_again:
                apart = max(apart, abs((pair[0][0] - asked[0][0]) - (pair[1][0] - asked_again[0][0])))
    return dict(flight=sum(1 for each in flight for _, side, _ in each or [] if side == "app"),
                replay=sum(1 for each in replay for _, side, _ in each or [] if side == "app"),
                sessions=dict(flight=len(flight), replay=len(replay)), sameOrder=not different, different=different[:20],
                apartMost=round(apart, 3))


def main():
    arguments = sys.argv[1:]
    port = next((int(each.split("=", 1)[1]) for each in arguments if each.startswith("--port=")), 0)
    words = [each for each in arguments if not each.startswith("--port=")]
    if words[:1] == ["proxy"] and len(words) == 4:
        proxy(words[1], words[2], words[3])
    elif words[:1] == ["play"] and len(words) == 4:
        play(words[1], words[2], words[3], port)
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
