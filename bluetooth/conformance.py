#!/usr/bin/env python3
"""Checks a host of the Bluetooth protocol (PROTOCOL.md beside this file) against the page, as a central.

    conformance.py [HOST:PORT]              127.0.0.1:5810 when none is given

It says hello, scans, connects to the first connectable peripheral it is told of, discovers its table, reads
what can be read, is notified by what notifies, asks for its signal strength, makes a request the host must
refuse, and disconnects; each check is one line, ok or FAIL, and the exit code is the number of failures.
It writes nothing to the peripheral. Nothing of attrapp's is needed: only Python's own library.
"""
import json
import re
import socket
import sys
import time

HEX = re.compile(r"^([0-9a-fA-F]{2})*$")
UUID = re.compile(r"^([0-9A-Fa-f]{4}|[0-9A-Fa-f]{8}|[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12})$")
PROPERTIES = {"broadcast", "read", "writeWithoutResponse", "write", "notify", "indicate", "authenticatedSignedWrites", "extendedProperties"}


class Central:
    def __init__(self, where):
        host, port = where.rsplit(":", 1)
        self.socket = socket.create_connection((host, int(port)), timeout=10)
        self.pending, self.failures, self.seen = b"", 0, []

    def send(self, **message):
        self.socket.sendall((json.dumps(message) + "\n").encode())

    def line(self, end):
        """The next line from the host before `end`, or None."""
        while b"\n" not in self.pending:
            left = end - time.time()
            if left <= 0:
                return None
            self.socket.settimeout(left)
            try:
                got = self.socket.recv(65536)
            except (TimeoutError, socket.timeout):
                return None
            if not got:
                return None
            self.pending += got
        line, self.pending = self.pending.split(b"\n", 1)
        return line

    def next(self, test, limit=10):
        """The first event that passes `test` within `limit` seconds; the ones before it are kept in `seen`."""
        end = time.time() + limit
        while (line := self.line(end)) is not None:
            event = json.loads(line)
            self.seen.append(event)
            if test(event):
                return event
        return None

    def check(self, what, passed, detail=""):
        print(("ok    " if passed else "FAIL  ") + what + (f": {detail}" if detail else ""), flush=True)
        self.failures += 0 if passed else 1
        return passed


def kind(name, **fields):
    return lambda event: event.get("event") == name and all(event.get(key) == value for key, value in fields.items())


def main():
    where = next((a for a in sys.argv[1:] if not a.startswith("--")), "127.0.0.1:5810")
    central = Central(where)
    central.send(op="hello", version=1, app="conformance.py", process=0)
    hello = central.next(lambda event: True, 5)
    central.check("the host answers hello first, with version 1", bool(hello) and hello.get("event") == "hello" and hello.get("version") == 1, hello)

    central.send(op="scan", services=[], duplicates=False)
    advertisement = central.next(kind("advertisement"), 5)
    if not central.check("an advertisement comes after scan", bool(advertisement)):
        raise SystemExit(central.failures)
    central.check("it names the peripheral, its signal and its services",
                  bool(UUID.match(str(advertisement.get("peripheral")))) and isinstance(advertisement.get("rssi"), int)
                  and all(UUID.match(str(uuid)) for uuid in advertisement.get("services", [])), advertisement)
    peripheral = advertisement["peripheral"]
    central.send(op="stop")
    time.sleep(2.5)                                      # an advertisement already sent may still be on its way
    central.seen.clear()
    late = central.next(kind("advertisement"), 2)
    central.check("advertisements stop after stop", late is None, late)

    central.send(op="read", peripheral=peripheral, handle=1)
    problem = central.next(lambda event: event.get("event") in ("problem", "value"), 5)
    central.check("a request about a peripheral not connected is a problem", bool(problem) and problem.get("event") == "problem", problem)

    central.send(op="connect", peripheral=peripheral)
    connected = central.next(lambda event: event.get("event") in ("connected", "failed") and event.get("peripheral") == peripheral, 10)
    if not central.check("connect is answered by connected", bool(connected) and connected["event"] == "connected", connected):
        raise SystemExit(central.failures)

    central.send(op="discover", peripheral=peripheral)
    table = central.next(kind("services", peripheral=peripheral), 10)
    services = table.get("services", []) if table else []
    characteristics = [c for s in services for c in s.get("characteristics", [])]
    handles = [s.get("handle") for s in services] + [c.get("handle") for c in characteristics]
    central.check("discover is answered by the whole table", bool(table) and bool(services), table)
    central.check("every service and characteristic has its own handle, 1 to 65535",
                  all(isinstance(h, int) and 1 <= h <= 65535 for h in handles) and len(set(handles)) == len(handles), handles)
    central.check("every UUID and property is one the page names",
                  all(UUID.match(str(x.get("uuid"))) for x in services + characteristics)
                  and all(set(c.get("properties", [])) <= PROPERTIES for c in characteristics))

    for characteristic in [c for c in characteristics if "read" in c.get("properties", [])]:
        central.send(op="read", peripheral=peripheral, handle=characteristic["handle"])
        value = central.next(kind("value", peripheral=peripheral, handle=characteristic["handle"]), 10)
        central.check(f"read {characteristic['uuid']} (handle {characteristic['handle']}) is answered with bytes in hex",
                      bool(value) and (HEX.match(str(value.get("value", ""))) is not None or "error" in value), value)

    for characteristic in [c for c in characteristics if {"notify", "indicate"} & set(c.get("properties", []))][:1]:
        handle = characteristic["handle"]
        central.send(op="notify", peripheral=peripheral, handle=handle, on=True)
        central.check(f"notify {characteristic['uuid']} is answered by notifying",
                      bool(central.next(kind("notifying", peripheral=peripheral, handle=handle, on=True), 10)))
        note = central.next(kind("value", peripheral=peripheral, handle=handle), 15)
        central.check("a notification comes, marked as one", bool(note) and note.get("notification") is True and HEX.match(str(note.get("value", ""))) is not None, note)
        central.send(op="notify", peripheral=peripheral, handle=handle, on=False)
        central.check("notify off is answered by notifying, off", bool(central.next(kind("notifying", peripheral=peripheral, handle=handle, on=False), 10)))

    unused = max(handles or [0]) + 1
    central.send(op="read", peripheral=peripheral, handle=unused)
    refused = central.next(kind("value", peripheral=peripheral, handle=unused), 10)
    central.check("a read of a handle the table does not have is refused with error 1", bool(refused) and refused.get("error") == 1, refused)

    central.send(op="rssi", peripheral=peripheral)
    rssi = central.next(kind("rssi", peripheral=peripheral), 10)
    central.check("rssi is answered with a number", bool(rssi) and isinstance(rssi.get("rssi"), int), rssi)

    central.send(op="no-such-op")
    problem = central.next(kind("problem"), 5)
    central.check("an op the host does not know is answered by a problem", bool(problem), problem)

    central.send(op="disconnect", peripheral=peripheral)
    gone = central.next(kind("disconnected", peripheral=peripheral), 10)
    central.check("disconnect is answered by disconnected, with no error", bool(gone) and "error" not in gone, gone)
    print(f"{central.failures} failed", flush=True)
    raise SystemExit(central.failures)


if __name__ == "__main__":
    main()
