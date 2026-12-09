"""The Bluetooth host (bluetooth/peripherals.py) as two centrals see it, over TCP on this Mac's loopback: what one
central writes the other does not read, a scan for a UUID in its long form finds the short one, and a request with a
field of the wrong kind, or a line too long, is answered with a problem and the session goes on.

Nothing of the Simulator's is run: the host is served on a free port inside the test.
"""
import asyncio
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "bluetooth"))
import peripherals

STRAP = "7A6B2A2E-3C1F-4C7E-9C55-2F1E5D0B1A01"
SPEC = {"identifier": STRAP, "name": "Strap", "services": [
    {"uuid": "180D", "characteristics": [{"uuid": "2A39", "properties": ["read", "write"], "value": "00"}]}]}
SETTING = 2                                              # the service is handle 1, its characteristic 2


class Central:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer

    async def ask(self, **message):
        self.writer.write((json.dumps(message) + "\n").encode())
        await self.writer.drain()

    async def told(self, event):
        """The next event of that kind; others, advertisements among them, are passed over."""
        while True:
            line = json.loads(await asyncio.wait_for(self.reader.readline(), 5))
            if line.get("event") == event:
                return line


class HostTests(unittest.TestCase):
    def run_with_host(self, steps):
        async def main():
            found = {STRAP: peripherals.Peripheral(SPEC)}
            server = await asyncio.start_server(lambda r, w: peripherals.Session(found, r, w).run(), "127.0.0.1", 0,
                                                limit=peripherals.LONGEST)
            port = server.sockets[0].getsockname()[1]
            centrals = []
            try:
                for _ in range(2):
                    central = Central(*await asyncio.open_connection("127.0.0.1", port))
                    await central.ask(op="hello", version=1)
                    await central.told("hello")
                    centrals.append(central)
                await steps(*centrals)
            finally:
                for central in centrals:
                    central.writer.close()
                server.close()
                await server.wait_closed()
        with mock.patch.object(peripherals, "say"):            # the host's record of each line, not wanted here
            asyncio.run(main())

    def test_what_one_central_writes_the_other_does_not_read(self):
        async def steps(one, other):
            for central in (one, other):
                await central.ask(op="connect", peripheral=STRAP)
                await central.told("connected")
            await one.ask(op="write", peripheral=STRAP, handle=SETTING, value="2a", response=True)
            self.assertNotIn("error", await one.told("written"))
            await one.ask(op="read", peripheral=STRAP, handle=SETTING)
            self.assertEqual((await one.told("value"))["value"], "2a")
            await other.ask(op="read", peripheral=STRAP, handle=SETTING)
            self.assertEqual((await other.told("value"))["value"], "00")
        self.run_with_host(steps)

    def test_a_scan_for_the_long_form_finds_the_short_one(self):
        self.assertEqual(peripherals.short("0000180d-0000-1000-8000-00805f9b34fb"), "180D")
        self.assertEqual(peripherals.short("6E400001-B5A3-F393-E0A9-E50E24DCCA9E"), "6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
        self.assertTrue(peripherals.Peripheral(SPEC).offers(["0000180D-0000-1000-8000-00805F9B34FB"]))
        self.assertFalse(peripherals.Peripheral(SPEC).offers(["180F"]))

    def test_a_field_of_the_wrong_kind_or_a_line_too_long_is_a_problem_and_the_session_goes_on(self):
        async def steps(one, _):
            await one.ask(op="connect", peripheral=STRAP)
            await one.told("connected")
            await one.ask(op="write", peripheral=STRAP, handle=SETTING, value="not hex", response=True)
            self.assertIn("ValueError", (await one.told("problem"))["message"])
            await one.ask(op="read", peripheral=STRAP, handle=[SETTING])
            self.assertIn("TypeError", (await one.told("problem"))["message"])
            one.writer.write(b"x" * (peripherals.LONGEST + 10) + b"\n")
            await one.writer.drain()
            self.assertIn("longer than", (await one.told("problem"))["message"])
            await one.ask(op="read", peripheral=STRAP, handle=SETTING)
            self.assertEqual((await one.told("value"))["value"], "00")
        self.run_with_host(steps)


if __name__ == "__main__":
    unittest.main()
