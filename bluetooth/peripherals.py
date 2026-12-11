#!/usr/bin/env python3
"""A host of the Bluetooth protocol (PROTOCOL.md beside this file): peripherals played over TCP, for
attrapp's Bluetooth library in an app in a Simulator.

    peripherals.py [FILE] [--port=5810] [--host=127.0.0.1]

FILE says which peripherals there are (heart-rate-strap.json beside this file when none is given):

    {"peripherals": [{"identifier": UUID, "name": "Pulse Strap", "rssi": -52,
                      "advertisement": {"manufacturerData": "4c00", "serviceData": {"180D": "00"}, "txPower": 4},
                      "services": [{"uuid": "180D", "primary": true, "characteristics": [
                          {"uuid": "2A37", "properties": ["notify"], "play": "heartRate", "from": 64, "to": 82, "every": 1.0},
                          {"uuid": "2A38", "properties": ["read"], "value": "01"}]}]}]}

A characteristic has a value in hex, or plays one: "heartRate" is a rate that moves between `from` and `to`, in the
Heart Rate Measurement's form. A characteristic that notifies sends its value every `every` seconds to a central
that has asked. Handles are given in the order of the file, from 1. A value a central writes is that central's
alone: another central reads the file's, as no central sees what another does. Every line that comes and goes is
written to stdout with the time: the run's record of what the app asked and what it was told.
"""
import asyncio
import json
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION = 1
INVALID_HANDLE, NOT_READABLE, NOT_WRITABLE = 1, 2, 3
# CoreBluetooth's codes for a request the host could not take, sent with its problem.
INVALID_PARAMETERS, NOT_CONNECTED, UNKNOWN_DEVICE, NOT_SUPPORTED = 1, 3, 12, 13
BASE = "-0000-1000-8000-00805F9B34FB"
LONGEST = 1 << 20                                        # a line longer than this is answered with a problem


def short(uuid):
    """A UUID as one: in either case, and one on the Bluetooth base in its short form, as PROTOCOL.md has it."""
    text = str(uuid).upper()
    if len(text) == 36 and text.endswith(BASE):
        text = text[4:8] if text.startswith("0000") else text[:8]
    return text


def asked(message):
    """The request's own fields that say which request a problem is about, as PROTOCOL.md has them: the central gives
    the problem to the manager that made that request, as it gives an answer."""
    return {key: message[key] for key in ("peripheral", "handle", "response") if key in message}


def say(**line):
    print(json.dumps({"at": round(time.time(), 3), **line}), flush=True)


class Peripheral:
    def __init__(self, spec):
        self.id, self.name, self.rssi = spec["identifier"], spec["name"], spec.get("rssi", -60)
        self.advertisement = spec.get("advertisement", {})
        self.began = time.time()
        self.services, self.characteristics = [], {}     # the table as it is sent, and handle -> (spec, the file's value)
        handle = 0
        for service in spec["services"]:
            handle += 1
            entry = dict(uuid=service["uuid"], handle=handle, primary=service.get("primary", True), characteristics=[])
            for characteristic in service["characteristics"]:
                handle += 1
                entry["characteristics"].append(dict(uuid=characteristic["uuid"], handle=handle, properties=characteristic["properties"]))
                self.characteristics[handle] = (characteristic, bytes.fromhex(characteristic.get("value", "")))
            self.services.append(entry)

    def offers(self, uuids):
        offered = {short(service["uuid"]) for service in self.services}
        return not uuids or bool(offered & {short(uuid) for uuid in uuids})

    def value(self, handle):
        spec, stored = self.characteristics[handle]
        if spec.get("play") == "heartRate":
            low, high = spec.get("from", 60), spec.get("to", 80)
            rate = round(low + (high - low) * (0.5 + 0.5 * math.sin((time.time() - self.began) / 6)))
            return bytes([0x00, rate])                   # flags 0: the rate in one byte
        return stored


class Session:
    """One central: what it scans for, the peripherals it is connected to and what it is notified of."""

    def __init__(self, peripherals, reader, writer):
        self.peripherals, self.reader, self.writer = peripherals, reader, writer
        self.scan, self.connected, self.notifying, self.written = None, set(), {}, {}
        self.who = writer.get_extra_info("peername")
        self.draining = asyncio.Lock()               # Python before 3.10 lets one task at a time wait in drain()

    async def send(self, **event):
        say(to=self.who, event=event)
        self.writer.write((json.dumps(event) + "\n").encode())
        async with self.draining:
            await self.writer.drain()

    def value(self, peripheral, handle):
        """What this central reads: what it wrote itself, else the peripheral's own."""
        key = (peripheral.id, handle)
        return self.written[key] if key in self.written else peripheral.value(handle)

    async def advertise(self, uuids):
        try:
            while True:
                for peripheral in self.peripherals.values():
                    if peripheral.offers(uuids):
                        await self.send(event="advertisement", peripheral=peripheral.id, name=peripheral.name, rssi=peripheral.rssi,
                                        services=[service["uuid"] for service in peripheral.services], connectable=True,
                                        **peripheral.advertisement)
                await asyncio.sleep(1)
        except ConnectionError:                      # the central is gone; run() ends the session
            pass

    async def notify(self, peripheral, handle):
        try:
            while True:
                await self.send(event="value", peripheral=peripheral.id, handle=handle, value=self.value(peripheral, handle).hex(), notification=True)
                await asyncio.sleep(peripheral.characteristics[handle][0].get("every", 1.0))
        except ConnectionError:
            pass

    def stop(self, peripheral=None, handle=None):
        for key in [key for key in self.notifying if (peripheral is None or key[0] == peripheral) and (handle is None or key[1] == handle)]:
            self.notifying.pop(key).cancel()

    async def handle(self, message):
        op, peripheral = message.get("op"), self.peripherals.get(message.get("peripheral"))
        if op == "hello":
            await self.send(event="hello", version=VERSION, host="peripherals.py")
            if message.get("version") != VERSION:
                self.writer.close()
            return
        if op == "scan":
            if self.scan:
                self.scan.cancel()
            self.scan = asyncio.create_task(self.advertise(message.get("services") or []))
            return
        if op == "stop":
            if self.scan:
                self.scan.cancel()
            self.scan = None
            return
        if op not in ("connect", "disconnect", "discover", "read", "write", "notify", "rssi"):
            await self.send(event="problem", op=op, message="no such op", error=NOT_SUPPORTED, **asked(message))
            return
        if not peripheral:
            if op == "connect":
                await self.send(event="failed", peripheral=message.get("peripheral"), error=12)   # unknown device
            else:
                await self.send(event="problem", op=op, message="no such peripheral", error=UNKNOWN_DEVICE, **asked(message))
            return
        if op == "connect":
            self.connected.add(peripheral.id)
            await self.send(event="connected", peripheral=peripheral.id)
            return
        if peripheral.id not in self.connected:
            await self.send(event="problem", op=op, message="not connected to that peripheral", error=NOT_CONNECTED, **asked(message))
            return
        if op == "disconnect":
            self.connected.discard(peripheral.id)
            self.stop(peripheral.id)
            await self.send(event="disconnected", peripheral=peripheral.id)
        elif op == "discover":
            await self.send(event="services", peripheral=peripheral.id, services=peripheral.services)
        elif op == "rssi":
            await self.send(event="rssi", peripheral=peripheral.id, rssi=peripheral.rssi)
        else:
            handle = message.get("handle")
            about = dict(peripheral=peripheral.id, handle=handle)
            if handle not in peripheral.characteristics:
                answer = {"read": "value", "write": "written", "notify": "notifying"}[op]
                if op != "write" or message.get("response"):
                    await self.send(event=answer, error=INVALID_HANDLE, **about, **({"on": False} if op == "notify" else {}))
                return
            spec = peripheral.characteristics[handle][0]
            properties = set(spec["properties"])
            if op == "read":
                if "read" in properties:
                    await self.send(event="value", value=self.value(peripheral, handle).hex(), **about)
                else:
                    await self.send(event="value", error=NOT_READABLE, **about)
            elif op == "write":
                allowed = bool(properties & {"write", "writeWithoutResponse"})
                if allowed and not spec.get("play"):
                    self.written[(peripheral.id, handle)] = bytes.fromhex(message.get("value", ""))
                if message.get("response"):
                    await self.send(event="written", **about, **({} if allowed else {"error": NOT_WRITABLE}))
            else:
                on = bool(message.get("on"))
                if not properties & {"notify", "indicate"}:
                    await self.send(event="notifying", on=False, error=NOT_READABLE, **about)
                    return
                self.stop(peripheral.id, handle)
                if on:
                    self.notifying[(peripheral.id, handle)] = asyncio.create_task(self.notify(peripheral, handle))
                await self.send(event="notifying", on=on, **about)

    async def run(self):
        say(central=self.who, state="connected")
        try:
            while True:
                try:
                    line = await self.reader.readline()
                except ValueError:                   # longer than the reader's limit; what there was of it is dropped
                    await self.send(event="problem", message=f"a line longer than {LONGEST} bytes")
                    continue
                if not line:
                    break
                try:
                    message = json.loads(line)
                except ValueError:
                    await self.send(event="problem", message="not a line of JSON")
                    continue
                say(**{"from": self.who, "message": message})
                if not isinstance(message, dict):
                    continue
                try:
                    await self.handle(message)
                except (ValueError, TypeError, KeyError) as error:     # a field of the wrong kind: bad hex, a list for a handle
                    await self.send(event="problem", op=str(message.get("op")), message=f"{type(error).__name__}: {error}",
                                    error=INVALID_PARAMETERS, **asked(message))
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if self.scan:
                self.scan.cancel()
            self.stop()
            self.writer.close()
            say(central=self.who, state="gone")


async def serve(path, host, port):
    spec = json.loads(Path(path).read_text())
    peripherals = {each["identifier"]: Peripheral(each) for each in spec["peripherals"]}
    server = await asyncio.start_server(lambda r, w: Session(peripherals, r, w).run(), host, port, limit=LONGEST)
    say(serving=f"{host}:{port}", version=VERSION, peripherals=[p.name for p in peripherals.values()])
    async with server:
        await server.serve_forever()


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    options = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    path = arguments[0] if arguments else HERE / "heart-rate-strap.json"
    try:
        asyncio.run(serve(path, options.get("host", "127.0.0.1"), int(options.get("port", 5810))))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
