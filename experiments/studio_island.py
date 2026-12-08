#!/usr/bin/env python3
"""Whether the newest Live Activity is in the Dynamic Island on the device's screen (TODO T43).

    studio_island.py DEVICE OUT [--port=8767]

For a device that a studio demo has booted with the studio's library and Leverans's activity started (studio_device.py
demo … --leverans --library), its server on PORT. In turn: the island as it is when this starts; the activity changed;
the activity ended; another started. Each time the library is asked what the island is (livehost.m, "The Dynamic
Island"), the screen is pictured as the home-screen process draws it, and the picture is looked at where the library
says the island and its two views are: the app's leading and trailing views are there, nothing else is in the
island, and the status bar has made way for it. What is found goes to OUT/island.json with the pictures. Boots
nothing; exits 0 when every look passed.

In studio-island-9 all four passed: the island 181 points wide with a box and "25m", 163 with "7m", gone with the
activity, and back with the next one.
"""
import json
import pathlib
import sys
import time
import urllib.request

from PIL import Image

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import shared_device                                # how the home-screen process is asked
import studio_page                                  # the booted device a name stands for

COMPACT = "3"                                       # SpringBoard's number for the layout, as the renderer says it back
LIT = 120                                           # a pixel's red, green and blue together: over it something is drawn


def main():
    arguments = [a for a in sys.argv[1:] if not a.startswith("--")]
    given = dict(a[2:].split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    if len(arguments) != 2:
        raise SystemExit(__doc__)
    udid, _ = studio_page.booted(arguments[0])
    out, port = pathlib.Path(arguments[1]).resolve(), int(given.get("port", 8767))
    out.mkdir(parents=True)                          # a folder is used once
    home = dict(socket=str(studio_page.DEVICES / f"com.apple.CoreSimulator.SimDevice.{udid}" / "attrapp.sock"))
    found = dict(device=udid, looks=[])

    def post(path, body):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(request, timeout=30).read())

    def island():
        return shared_device.ask({"ask": "island"}, home).get("island")

    def until(test, limit):
        began = time.time()
        while time.time() - began < limit:
            value = test()
            if value:
                return value
            time.sleep(0.5)
        return None

    def laid_out(other_than=None):
        now = island()
        return now if now and now.get("applied") == COMPACT and now["leading"][2] > 0 and now["trailing"][2] > 0 and now["activity"] != other_than else None

    def look(name, state):
        """The screen pictured, and what is drawn where the library says the island and its views are."""
        time.sleep(1.5)                              # the island's own animation, and the renderer's
        state = island() if state else None
        picture = out / f"{name}.png"
        shared_device.ask({"ask": "screen", "path": str(picture)}, home)
        image = Image.open(picture).convert("RGB")
        one = dict(name=name, picture=picture.name, island=state and {key: value for key, value in state.items() if key != "views"})
        if state:
            scale = image.width / state["screen"][0]
            x, y, width, height = state["frame"]

            def middle(left, right):
                """The pixels between two points across, in the island's middle rows."""
                box = (round(left * scale), round((y + height * 0.2) * scale), round(right * scale), round((y + height * 0.8) * scale))
                if box[2] <= box[0]:
                    return []
                part = image.crop(box)
                return list((getattr(part, "get_flattened_data", None) or part.getdata)())   # Pillow 12's name, and the one before

            def lit(left, right):
                """The share of them that have something drawn in the island's black."""
                pixels = middle(left, right)
                return round(sum(sum(pixel) > LIT for pixel in pixels) / len(pixels), 4) if pixels else 0.0

            def marked(left, right):
                """The share of them that are not the colour most of them have: what a status bar's text or symbol leaves."""
                pixels = middle(left, right)
                usual = max(set(pixels), key=pixels.count) if pixels else None
                return round(sum(sum(abs(a - b) for a, b in zip(pixel, usual)) > 60 for pixel in pixels) / len(pixels), 4) if pixels else 0.0

            # The shape's ends are round: in the middle rows its edge is a fifth of its height in at the most.
            leading, trailing, sensor, end = state["leading"], state["trailing"], state["sensor"], height * 0.2
            one["drawn"] = dict(leadingView=lit(leading[0], leading[0] + leading[2]), trailingView=lit(trailing[0], trailing[0] + trailing[2]),
                                beforeTheLeadingView=lit(x + end, leading[0] - 0.5), betweenTheViews=lit(leading[0] + leading[2] + 0.5, trailing[0] - 0.5),
                                afterTheTrailingView=lit(trailing[0] + trailing[2] + 0.5, x + width - end),
                                leftOfTheIsland=marked(x - 6, x - 0.5), rightOfTheIsland=marked(x + width + 0.5, x + width + 6))
            one["passed"] = dict(compact=state["applied"] == COMPACT, onTop=bool(state["onTop"]),
                                 widerThanTheHousing=width > sensor[2] + 1, aroundTheHousing=abs((x + width / 2) - (sensor[0] + sensor[2] / 2)) < 0.5,
                                 theAppsLeadingView=one["drawn"]["leadingView"] > 0.02, theAppsTrailingView=one["drawn"]["trailingView"] > 0.02,
                                 nothingElseInIt=one["drawn"]["beforeTheLeadingView"] == one["drawn"]["betweenTheViews"] == one["drawn"]["afterTheTrailingView"] == 0,
                                 statusBarsToldOfIt=bool(state["statusBarsKeepClearOf"]) and all(abs(bar[0] - x) < 0.01 and abs(bar[2] - width) < 0.01
                                                                                              for bar in state["statusBarsKeepClearOf"]),
                                 statusBarClearOfIt=one["drawn"]["leftOfTheIsland"] == one["drawn"]["rightOfTheIsland"] == 0)
            image.crop((0, 0, image.width, round((y + height + 14) * scale))).save(out / f"{name}-top.png")
        found["looks"].append(one)
        print(json.dumps(one, ensure_ascii=False), flush=True)
        return one

    first = until(laid_out, 40)
    assert first, f"the library has laid out no island: {shared_device.ask({'ask': 'island'}, home)}"
    look("1-as-found", first)

    post("/activity", {"activity": {"state": {"status": "På väg", "minutes": 7, "progress": 0.6, "driver": "Sara"}}})
    changed = until(lambda: (lambda now: now if now and now["trailing"] != first["trailing"] else None)(laid_out()), 20)
    found["changed"] = dict(trailingBefore=first["trailing"], trailingAfter=changed and changed["trailing"], frameBefore=first["frame"], frameAfter=changed and changed["frame"])
    look("2-changed", changed or laid_out())

    post("/activity", {"activity": {"end": True}})
    found["goneWithTheActivity"] = bool(until(lambda: island() is None, 30))
    look("3-ended", None)

    post("/activity", {"activity": {"state": {"status": "Packas", "minutes": 25, "progress": 0.1, "driver": "Sara"}}})
    again = until(lambda: laid_out(other_than=first["activity"]), 60)
    found["backWithTheNext"] = bool(again)
    look("4-another", again)

    found["passed"] = bool(changed and found["goneWithTheActivity"] and again
                           and all(all(one["passed"].values()) for one in found["looks"] if one["island"]) and sum(1 for one in found["looks"] if one["island"]) == 3)
    (out / "island.json").write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n")
    print("passed" if found["passed"] else "not passed", flush=True)
    return 0 if found["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
