"""attrapp's Bluetooth library (bluetooth/attrapp-bluetooth.m) with two central managers in one process, as an app that
makes a second one has: each scans, connects and is answered as its own, as CoreBluetooth's are, over the one
connection the process has to its host.

The library is built for the Mac with a small program that makes managers A and B and does what each line on its stdin
says; bluetooth/peripherals.py plays the strap on a free port of this Mac's loopback. Nothing of the Simulator's is run.
ATTRAPP_BLUETOOTH_SOURCE names another source of the library to try, such as an older one.
"""
import asyncio
import os
import pathlib
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bluetooth"))
import peripherals

LIBRARY = pathlib.Path(os.environ.get("ATTRAPP_BLUETOOTH_SOURCE", ROOT / "bluetooth" / "attrapp-bluetooth.m"))

# Managers A and B, each with a delegate of its own on a queue of its own. A line on stdin is "A scan [UUID|-]
# [duplicates]", "A stop", "A connect", "A cancel", "A discover", "A read UUID" or "A notify UUID on|off"; what the
# delegates hear is written to stdout, a line each, with an error's domain after its code, and "A did VERB" once a call
# has returned.
PROGRAM = r"""
#import <CoreBluetooth/CoreBluetooth.h>
#import <Foundation/Foundation.h>

static void Out(NSString *line) {
    @synchronized (NSProcessInfo.processInfo) { printf("%s\n", line.UTF8String); fflush(stdout); }
}

@interface Watcher : NSObject <CBCentralManagerDelegate, CBPeripheralDelegate>
@property (copy) NSString *name;
@property CBCentralManager *manager;
@property CBPeripheral *strap;
@end

@implementation Watcher
- (void)centralManagerDidUpdateState:(CBCentralManager *)central {
    Out([NSString stringWithFormat:@"%@ state %ld", self.name, (long)central.state]);
}
- (void)centralManager:(CBCentralManager *)central didDiscoverPeripheral:(CBPeripheral *)peripheral advertisementData:(NSDictionary *)data RSSI:(NSNumber *)rssi {
    self.strap = peripheral;
    peripheral.delegate = self;
    Out([NSString stringWithFormat:@"%@ discovered %@", self.name, peripheral.name]);
}
- (void)centralManager:(CBCentralManager *)central didConnectPeripheral:(CBPeripheral *)peripheral {
    Out([NSString stringWithFormat:@"%@ connected", self.name]);
}
- (void)centralManager:(CBCentralManager *)central didFailToConnectPeripheral:(CBPeripheral *)peripheral error:(NSError *)error {
    Out([NSString stringWithFormat:@"%@ failed %ld", self.name, (long)error.code]);
}
- (void)centralManager:(CBCentralManager *)central didDisconnectPeripheral:(CBPeripheral *)peripheral error:(NSError *)error {
    Out([NSString stringWithFormat:@"%@ disconnected %ld", self.name, (long)error.code]);
}
- (void)peripheral:(CBPeripheral *)peripheral didDiscoverServices:(NSError *)error {
    Out([NSString stringWithFormat:@"%@ services %lu", self.name, (unsigned long)peripheral.services.count]);
    for (CBService *service in peripheral.services) [peripheral discoverCharacteristics:nil forService:service];
}
- (void)peripheral:(CBPeripheral *)peripheral didDiscoverCharacteristicsForService:(CBService *)service error:(NSError *)error {
    Out([NSString stringWithFormat:@"%@ characteristics %@", self.name, service.UUID.UUIDString]);
}
- (void)peripheral:(CBPeripheral *)peripheral didUpdateValueForCharacteristic:(CBCharacteristic *)characteristic error:(NSError *)error {
    Out([NSString stringWithFormat:@"%@ value %@ %ld%@", self.name, characteristic.UUID.UUIDString, (long)error.code,
         error ? [@" " stringByAppendingString:error.domain] : @""]);
}
- (void)peripheral:(CBPeripheral *)peripheral didUpdateNotificationStateForCharacteristic:(CBCharacteristic *)characteristic error:(NSError *)error {
    Out([NSString stringWithFormat:@"%@ notifying %@ %d", self.name, characteristic.UUID.UUIDString, characteristic.isNotifying]);
}
- (CBCharacteristic *)named:(NSString *)uuid {
    for (CBService *service in self.strap.services)
        for (CBCharacteristic *characteristic in service.characteristics)
            if ([characteristic.UUID isEqual:[CBUUID UUIDWithString:uuid]]) return characteristic;
    return nil;
}
@end

int main(void) {
    NSMutableDictionary<NSString *, Watcher *> *watchers = [NSMutableDictionary dictionary];
    for (NSString *name in @[@"A", @"B"]) {
        Watcher *watcher = [Watcher new];
        watcher.name = name;
        watcher.manager = [[CBCentralManager alloc] initWithDelegate:watcher queue:dispatch_queue_create(name.UTF8String, DISPATCH_QUEUE_SERIAL)];
        watchers[name] = watcher;
    }
    char buffer[256];
    while (fgets(buffer, sizeof buffer, stdin)) {
        NSArray<NSString *> *words = [[@(buffer) stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet]
                                      componentsSeparatedByString:@" "];
        Watcher *watcher = watchers[words[0]];
        NSString *verb = words.count > 1 ? words[1] : @"";
        if (!watcher) break;
        if ([verb isEqual:@"scan"]) {
            NSArray *services = words.count > 2 && ![words[2] isEqual:@"-"] ? @[[CBUUID UUIDWithString:words[2]]] : nil;
            [watcher.manager scanForPeripheralsWithServices:services options:@{CBCentralManagerScanOptionAllowDuplicatesKey: @(words.count > 3)}];
        } else if ([verb isEqual:@"stop"]) {
            [watcher.manager stopScan];
        } else if ([verb isEqual:@"connect"]) {
            [watcher.manager connectPeripheral:watcher.strap options:nil];
        } else if ([verb isEqual:@"cancel"]) {
            [watcher.manager cancelPeripheralConnection:watcher.strap];
        } else if ([verb isEqual:@"discover"]) {
            [watcher.strap discoverServices:nil];
        } else if ([verb isEqual:@"read"]) {
            [watcher.strap readValueForCharacteristic:[watcher named:words[2]]];
        } else if ([verb isEqual:@"notify"]) {
            [watcher.strap setNotifyValue:[words[3] isEqual:@"on"] forCharacteristic:[watcher named:words[2]]];
        }
        Out([NSString stringWithFormat:@"%@ did %@", watcher.name, verb]);
    }
    return 0;
}
"""


class Troubled(peripherals.Session):
    """The strap's host as it is, until a test sets `trouble`: then the first read it is asked for finds it not connected
    to the strap, and it answers with the problem it gives then. "named" as peripherals.py sends it, with the request's
    peripheral, handle and code; "bare" as a host that names none of them, with the op and the message alone."""
    trouble = None

    async def handle(self, message):
        if not (self.trouble and message.get("op") == "read"):
            return await super().handle(message)
        trouble, self.trouble, strap = self.trouble, None, message.get("peripheral")
        self.connected.discard(strap)
        try:
            self.bare = trouble == "bare"
            await super().handle(message)
        finally:
            self.connected.add(strap)
            self.bare = False

    async def send(self, **event):
        if getattr(self, "bare", False) and event.get("event") == "problem":
            event = {key: event[key] for key in ("event", "op", "message")}
        await super().send(**event)


def clang():
    """The Mac's clang with the Mac's SDK, or None where there is none."""
    if sys.platform != "darwin" or not shutil.which("xcrun"):
        return None
    found = subprocess.run(["xcrun", "--sdk", "macosx", "--find", "clang"], capture_output=True, text=True)
    return ["xcrun", "--sdk", "macosx", "clang"] if found.returncode == 0 else None


@unittest.skipUnless(clang(), "needs the Mac's clang")
class TwoManagers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = pathlib.Path(tempfile.mkdtemp())
        (cls.folder / "managers.m").write_text(PROGRAM)
        made = subprocess.run([*clang(), "-fobjc-arc", "-Wall", "-Werror", "-framework", "Foundation", "-framework", "CoreBluetooth",
                               str(LIBRARY), str(cls.folder / "managers.m"), "-o", str(cls.folder / "managers")],
                              capture_output=True, text=True, timeout=300)
        if made.returncode:
            shutil.rmtree(cls.folder)
            raise AssertionError(made.stderr)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)

    def setUp(self):
        # The strap, played on a free port by a loop of its own.
        self.loop = asyncio.new_event_loop()
        found = {spec["identifier"]: peripherals.Peripheral(spec) for spec in peripherals.json.loads(
            (ROOT / "bluetooth" / "heart-rate-strap.json").read_text())["peripherals"]}
        quiet = mock.patch.object(peripherals, "say")
        quiet.start()
        self.addCleanup(quiet.stop)
        self.sessions = []
        self.server = self.loop.run_until_complete(asyncio.start_server(
            lambda r, w: (self.sessions.append(Troubled(found, r, w)) or self.sessions[-1]).run(), "127.0.0.1", 0,
            limit=peripherals.LONGEST))
        port = self.server.sockets[0].getsockname()[1]
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.process = subprocess.Popen([str(self.folder / "managers")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                        env=dict(os.environ, ATTRAPP_BLUETOOTH=f"127.0.0.1:{port}"))
        self.lines, self.heard, self.unmatched = queue.Queue(), [], []
        self.listener = threading.Thread(target=lambda: [self.lines.put(line.strip()) for line in self.process.stdout], daemon=True)
        self.listener.start()
        self.hear_all("A state 5", "B state 5")                         # powered on

    def tearDown(self):
        self.process.stdin.close()
        self.process.kill()
        self.process.wait()
        self.listener.join(10)
        self.process.stdout.close()

        async def close():                                              # the strap's sessions end with the process
            self.server.close()
            left = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
            for task in left:
                task.cancel()
            await asyncio.gather(*left, return_exceptions=True)
        asyncio.run_coroutine_threadsafe(close(), self.loop).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(10)
        self.loop.close()

    def hear(self, wanted, limit=10):
        """Waits for a line that matches `wanted`, one already heard and not yet matched among them, and returns it: a
        delegate's line may come before the "did" of the call that caused it. Every line heard is kept in self.heard."""
        for line in self.unmatched:
            if re.fullmatch(wanted, line):
                self.unmatched.remove(line)
                return line
        end = time.monotonic() + limit
        while time.monotonic() < end:
            try:
                line = self.lines.get(timeout=max(0.01, end - time.monotonic()))
            except queue.Empty:
                break
            self.heard.append(line)
            if re.fullmatch(wanted, line):
                return line
            self.unmatched.append(line)
        self.fail(f"never heard {wanted!r}; heard {self.heard}")

    def hear_all(self, *wanted):
        """Waits for each of the lines, in any order: two managers' queues run side by side."""
        left = set(wanted)
        while left:
            left.discard(self.hear("|".join(re.escape(line) for line in left)))

    def quiet(self, seconds):
        """What was heard in the next `seconds`."""
        end, heard = time.monotonic() + seconds, []
        while (left := end - time.monotonic()) > 0:
            try:
                heard.append(self.lines.get(timeout=left))
            except queue.Empty:
                break
        self.heard += heard
        self.unmatched += heard
        return heard

    def do(self, line):
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()
        self.hear(f"{line.split()[0]} did {line.split()[1]}")

    def connected(self, *names):
        for name in names:
            self.do(f"{name} scan 180D")
            self.hear(f"{name} discovered Pulse Strap")
            self.do(f"{name} stop")
        self.do(f"{names[0]} connect")
        self.hear(f"{names[0]} connected")

    def test_one_managers_stop_leaves_the_others_scan(self):
        self.do("A scan 180D duplicates")
        self.do("B scan -")
        self.hear_all("A discovered Pulse Strap", "B discovered Pulse Strap")
        self.do("B stop")
        self.quiet(0.3)
        self.assertIn("A discovered Pulse Strap", self.quiet(2.5))     # the strap advertises every second
        self.do("A stop")
        self.quiet(0.3)
        self.assertEqual(self.quiet(1.5), [])

    def test_a_connection_is_told_to_the_manager_that_asked(self):
        self.connected("A", "B")
        self.assertNotIn("B connected", self.quiet(1) + self.heard)
        self.do("B connect")                                            # the link is up: B is connected at once
        self.hear("B connected")
        self.do("A cancel")
        self.hear("A disconnected 0")
        self.do("B discover")                                           # B's connection outlived A's
        self.hear("B characteristics 180D")
        self.do("B read 2A38")
        self.hear("B value 2A38 0")
        self.do("B cancel")
        self.hear("B disconnected 0")
        self.assertFalse([line for line in self.quiet(0.5) + self.heard if re.match(r"A (services|characteristics|value)|B disconnected 7", line)])

    def test_answers_and_notifications_go_to_the_manager_that_asked(self):
        self.connected("A", "B")
        self.do("B connect")
        self.hear("B connected")
        self.do("A discover")
        self.hear("A characteristics 180D")
        self.do("B discover")
        self.hear("B characteristics 180D")
        self.do("A read 2A38")
        self.hear("A value 2A38 0")
        self.do("B notify 2A37 on")
        self.hear("B notifying 2A37 1")
        self.hear("B value 2A37 0")
        self.do("A notify 2A37 on")
        self.hear("A notifying 2A37 1")
        self.do("A notify 2A37 off")                                    # B still wants them: the strap goes on
        self.hear("A notifying 2A37 0")
        self.quiet(0.3)
        heard = self.quiet(2.5)
        self.assertIn("B value 2A37 0", heard)
        self.assertNotIn("A value 2A37 0", heard)
        self.assertNotIn("B value 2A38 0", self.heard)
        self.assertEqual([line for line in self.heard if line.startswith("B notifying")], ["B notifying 2A37 1"])

    def troubled_read(self, trouble):
        """A's read is one the host could not take, and B's read of the same characteristic after it one it answers: A
        is told of the problem as its read's error, and B gets the value. The problem had been written to the app's log
        alone and A's read left waiting, so the value went to A and B heard nothing (third review, 10 December)."""
        self.connected("A", "B")
        self.do("B connect")
        self.hear("B connected")
        self.do("A discover")
        self.hear("A characteristics 180D")
        self.do("B discover")
        self.hear("B characteristics 180D")
        self.sessions[0].trouble = trouble
        self.do("A read 2A38")
        told = self.hear(r"A value 2A38 \d+.*")
        self.do("B read 2A38")
        self.hear("B value 2A38 0")
        self.quiet(0.5)
        self.assertEqual([line for line in self.heard if re.match(r"[AB] value 2A38", line)], [told, "B value 2A38 0"])
        return told

    def test_a_request_the_host_could_not_take_is_the_error_of_the_manager_that_made_it(self):
        self.assertEqual(self.troubled_read("named"), "A value 2A38 3 CBErrorDomain")      # not connected

    def test_a_problem_that_names_no_request_settles_the_oldest_waiting_for_its_answer(self):
        self.assertEqual(self.troubled_read("bare"), "A value 2A38 0 CBErrorDomain")       # CBErrorUnknown


if __name__ == "__main__":
    unittest.main()
