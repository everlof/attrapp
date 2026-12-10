#!/usr/bin/env python3
"""Whether a window on the Mac that shows a device's surface sees whole pictures (TODO T43).

    studio_pictures.py DEVICE OUT [--port=8767] [--seconds=8]

For a device that a studio demo has booted with the studio's library (studio_device.py demo … --library), its server
on PORT. The activity is changed three times a second, so that its picture moves all the while, and a picture is held
and read twice, 6 ms apart: a second reading that is another was drawn into while it was held, which a window shows
as a flicker. Twice over: the home-screen process's own stream, one surface drawn into again and again, and the
newest of the library's four, held as the window holds it (livehost.m, "Whole pictures"). Then, with the picture at
rest, what each way of drawing costs the device's processes. What is found goes to OUT/pictures.json. Boots nothing.

In studio-window-5 the one surface was drawn into under the reader in 46 % of 946 readings, and the newest of four in
none of 939; at rest the one surface took 39 % of a core, 60 pictures a second, and the four 4 %, one picture a second.
"""
import ctypes
import json
import pathlib
import sys
import threading
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "scripts"), str(HERE.parent / "device")]
import empty_device                                 # a device's surface opened on the Mac, and its processes weighed
import shared_device                                # how the home-screen process is asked
import studio_page                                  # the booted device a name stands for


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    given = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if len(arguments) != 2:
        raise SystemExit(__doc__)
    udid, _ = studio_page.booted(arguments[0])
    out, port, seconds = pathlib.Path(arguments[1]), int(given.get("port", 8767)), float(given.get("seconds", 8))
    out.mkdir(parents=True, exist_ok=True)
    home = dict(socket=str(studio_page.DEVICES / f"com.apple.CoreSimulator.SimDevice.{udid}" / "attrapp.sock"))
    found, going = {}, [True]

    def post(path, body):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(request, timeout=30).read())

    def change():
        step = 0
        while going[0]:
            step += 1
            post("/activity", {"activity": {"state": {"status": "På väg", "minutes": 5 + step % 50, "progress": (step * 7 % 100) / 100, "driver": "Sara"}}})
            time.sleep(0.3)

    def twice(hold, label):
        began, readings, others, pictures, last = time.time(), 0, 0, 0, None
        while time.time() - began < seconds:
            surface = hold()
            if surface is None:
                time.sleep(0.002)
                continue
            first = surface.rows(0, surface.height)
            time.sleep(0.006)
            second = surface.rows(0, surface.height)
            readings += 1
            others += first != second
            pictures += first != last
            last = first
        found[label] = dict(heldAndReadTwice=readings, drawnIntoMeanwhile=others, percent=round(others / readings * 100, 2) if readings else None,
                            differentFromTheOneBefore=pictures)
        print(label, found[label], flush=True)

    class Four:
        """The library's four surfaces of one thing, and the newest whole picture taken as the window takes it."""

        def __init__(self, what, pixels, rate=60):
            self.ask = {"ask": "frames", "what": what, "pixels": pixels, "rate": rate}
            answer = shared_device.ask(self.ask, home)
            assert "surfaces" in answer, f"the home-screen process's library draws no whole pictures: {answer}"
            self.places = [empty_device.Surface(number) for number in answer["surfaces"]]
            control = empty_device.Surface(answer["control"])
            control.library.IOSurfaceLock(control.reference, 0, None)
            self.words = ctypes.cast(control.library.IOSurfaceGetBaseAddress(control.reference), ctypes.POINTER(ctypes.c_uint32))
            control.library.IOSurfaceUnlock(control.reference, 0, None)
            self.control, self.shown, self.asked = control, -1, time.time()

        def newest(self):
            if time.time() - self.asked > 2:         # still wanted: the library stops when nobody has asked for five seconds
                shared_device.ask(self.ask, home)
                self.asked = time.time()
            word = self.words[0]
            if not word:
                return None
            self.words[2] = self.shown + 1
            for _ in range(4):
                self.words[1] = (word & 0xff) + 1
                again = self.words[0]
                if again == word:
                    break
                word = again
            self.shown = word & 0xff
            return self.places[self.shown]

        def stop(self):
            return shared_device.ask(dict(self.ask, rate=0), home)

    def spent(run, label):
        """The share of one core each of the device's processes used while `run` ran, in percent."""
        weights = empty_device.weigh(udid)
        pids = {row["pid"]: row["name"] for row in weights["inTheDevice"] + weights["onTheMac"]}
        before, began = {pid: empty_device.processor_seconds(pid) or 0 for pid in pids}, time.time()
        run()
        took = time.time() - began
        shares = {f"{pids[pid]} {pid}": round(((empty_device.processor_seconds(pid) or before[pid]) - before[pid]) / took * 100, 1) for pid in pids}
        found[label] = dict(percentOfOneCore=round(sum(shares.values()), 1), busiest={name: share for name, share in sorted(shares.items(), key=lambda item: -item[1]) if share >= 1})
        print(label, found[label], flush=True)

    changing = threading.Thread(target=change, daemon=True)
    changing.start()
    time.sleep(1)
    one = empty_device.Surface(shared_device.ask({"ask": "stream", "layer": "activity", "rate": 60, "scale": 2 / 3}, home)["surface"])
    twice(lambda: one, "one surface, the activity changing")
    shared_device.ask({"ask": "stream", "layer": "activity", "rate": 0}, home)
    four = Four("activity", one.width)
    twice(four.newest, "the newest of four, the activity changing")
    going[0] = False
    changing.join(5)
    found["the library's own account, the activity changing"] = four.stop()

    time.sleep(2)                                    # the last change's animation
    spent(lambda: time.sleep(5), "at rest, nothing drawn for the Mac")
    shared_device.ask({"ask": "stream", "screen": True, "rate": 60, "scale": 0.56}, home)
    spent(lambda: time.sleep(seconds), "at rest, one surface of the screen")
    shared_device.ask({"ask": "stream", "screen": True, "rate": 0}, home)
    screen = Four("screen", 675)
    spent(lambda: [screen.newest() or time.sleep(0.5) for _ in range(int(seconds * 2)) if not time.sleep(0.5)], "at rest, four surfaces of the screen")
    found["the library's own account, at rest"] = screen.stop()
    (out / "pictures.json").write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n")
    return 0 if found["the newest of four, the activity changing"]["drawnIntoMeanwhile"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
