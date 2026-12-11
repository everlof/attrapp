#!/usr/bin/env python3
"""The volume keys, as a phone's SpringBoard takes them (TODO T74).

    volume_keys.py run LABEL [--slim] [--audio=N] [--fixture=FIXTURE]
                                            the volume keys pressed into a device's HID system by the flight player, as
                                            a Bluetooth remote's come: twenty taps down, six presses 300 ms apart (a
                                            watch's held gesture), a key held two seconds, three quick taps and four
                                            presses down 300 ms apart, the device's volume read after each. In the lab's
                                            almost-empty device "SIMULACRUM AUDIO", whose home-screen process takes the
                                            keys, Ears (FIXTURE, audio-fixture-10 by default) plays music behind another
                                            app with the audio library (build/audio-N, 16 by default), and the volume it
                                            is told and the level of what it plays are measured too. With --slim the
                                            device is "SIMULACRUM XCTEST" booted slim, whose own SpringBoard takes them:
                                            what the almost-empty device has to match. The evidence goes to
                                            evidence/LABEL; the device is shut down again.
"""
import json
import math
import pathlib
import plistlib
import statistics
import struct
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import audio_device as audio                       # Ears, the audio library and the device's audio settings
import flight_device as flight                     # the flight player, which sends HID events into a device
import xctest_device as xctest                     # the lab's devices and how they are booted and shut down

ROOT = xctest.ROOT
LIGHT, SLIM = audio.DEVICE, xctest.NAMES["slim"]
OTHER_APP, OTHER = ROOT / "build/simctl-probe-sim-2/SimulacrumProbe.app", "dev.scratch.simulacrum.probe"
UP, DOWN = 0xE9, 0xEA                               # the consumer page's volume increment and decrement


def presses(usage, times, gap=0.015):
    """A key down at each time and up `gap` after it, as a remote sends a report and then its release."""
    steps = []
    for at in times:
        steps += [dict(page=12, key=usage, at=round(at, 3), down=True), dict(page=12, key=usage, at=round(at + gap, 3), down=False)]
    return steps


# Each plan and the volume a slim Simulator's SpringBoard left after it (volumekeys-2, -3): a sixteenth a press, and
# while a key is held one at once, one 352 ms later and one every 43 ms after that, said as whole percents rounded down.
PLANS = [
    ("twenty taps down", presses(DOWN, [i * 0.12 for i in range(20)]), 0),
    ("six presses up 300 ms apart", presses(UP, [i * 0.3 for i in range(6)]), 37),
    ("up held two seconds", [dict(page=12, key=UP, at=0, down=True), dict(page=12, key=UP, at=2.0, down=False)], 100),
    ("three taps down 100 ms apart", presses(DOWN, [i * 0.1 for i in range(3)], gap=0.03), 81),
    ("four presses down 300 ms apart", presses(DOWN, [i * 0.3 for i in range(4)]), 56),
]
HELD = 2                                            # the plan whose steps are timed
FIRST_REPEAT, REPEAT = 0.352, 0.043


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def volume(udid):
    """The device's volume: SpringBoard's notify state, and the audio settings CoreSimulatorBridge writes from it."""
    state = xctest.simctl("spawn", udid, "notifyutil", "-g", audio.VOLUME_STATE, limit=60).stdout.split()
    return dict(state=int(state[-1]) if state and state[-1].isdigit() else None, settings=(audio.settings(udid) or {}).get("sim_volume"))


def seconds_kept(path):
    """How many seconds a kept WAV file holds so far, counted from its length, and its format."""
    data = path.read_bytes()[:4096]
    at, form = 12, None
    while at + 8 <= len(data):
        tag, size = data[at:at + 4], struct.unpack("<I", data[at + 4:at + 8])[0]
        if tag == b"fmt ":
            form = struct.unpack("<HHIIHH", data[at + 8:at + 24])
        elif tag == b"data":
            _, channels, rate, _, _, bits = form
            frame = channels * bits // 8
            return (path.stat().st_size - at - 8) // frame / rate, dict(offset=at + 8, frame=frame, rate=rate, channels=channels, bits=bits)
        at += 8 + size + (size & 1)
    return 0, None


def level_of_last(path, seconds=1.0, skip=0.25):
    """The level of a kept file's last `seconds`, leaving out the `skip` before its end, which may still be written."""
    kept, form = seconds_kept(path)
    if not form or kept < seconds + skip:
        return None
    frames = int(seconds * form["rate"])
    start = form["offset"] + (int((kept - skip) * form["rate"]) - frames) * form["frame"]
    with path.open("rb") as file:
        file.seek(start)
        body = file.read(frames * form["frame"])
    count = len(body) // (form["bits"] // 8)
    values = struct.unpack(f"<{count}{'f' if form['bits'] == 32 else 'h'}", body[:count * form["bits"] // 8])
    scale = 1.0 if form["bits"] == 32 else 32768.0
    mixed = [sum(values[i:i + form["channels"]]) / (scale * form["channels"]) for i in range(0, len(values), form["channels"])]
    return audio.decibels(math.sqrt(sum(value * value for value in mixed) / len(mixed)))


def steps_timed(times):
    """The gap from the first step to the second, and the usual gap after it."""
    gaps = [b - a for a, b in zip(times, times[1:])]
    return dict(first=round(gaps[0], 3) if gaps else None, then=round(statistics.median(gaps[1:]), 3) if len(gaps) > 1 else None, steps=len(times))


def springboard_steps(udid, began):
    """When a whole SpringBoard stepped the volume, from its log: each new volume it took from its audio server."""
    logged = xctest.simctl("spawn", udid, "log", "show", "--start", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(began)), "--style", "compact",
                           "--predicate", 'process == "SpringBoard" AND eventMessage CONTAINS "Caching newEffectiveVolume"', limit=600)
    found = []
    for line in logged.stdout.splitlines():
        try:
            moment = time.mktime(time.strptime(line[:19], "%Y-%m-%d %H:%M:%S")) + float(line[19:23])
        except ValueError:
            continue
        found.append(moment)
    return found, logged.stdout


def run(label, slim, audio_label, fixture, plans=PLANS, held=HELD):
    """The journey, with `plans` of (meaning, steps, the volume a whole SpringBoard leaves), and `held` the index of
    the plan whose steps are timed, or None."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    name = SLIM if slim else LIGHT
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    player = flight.newest() / flight.PLAYER
    result = dict(label=label, device=dict(name=name, udid=udid, slim=slim), player=str(player.relative_to(ROOT)), plans=[], checks={})
    before, began = set(xctest.tool.processes()), time.time()
    try:
        if slim:
            xctest.boot_real(udid, xctest.simslim_off(), out)
            booted = xctest.simctl("boot", udid, limit=600)
            assert booted.returncode == 0, f"simctl boot exited {booted.returncode}: {booted.stderr.strip()[:300]}"
            status = xctest.simctl("bootstatus", udid, limit=900)
            (out / "bootstatus.txt").write_text(status.stdout + status.stderr)
        else:
            dylib = ROOT / "build" / f"audio-{audio_label}" / audio.LIBRARY
            app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
            assert dylib.exists() and app, f"build/audio-{audio_label} or build/{fixture} is missing"
            bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
            home = audio.folder(udid)
            for old in audio.recordings(home) if home.is_dir() else []:
                old.unlink()
            audio.unlink_library(udid)
            # The microphone question answered allow: Ears plays only once it has its session for recording too.
            xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
            for each in (app, OTHER_APP):
                installed = xctest.simctl("install", udid, str(each), limit=600)
                assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
            result["library"] = audio.change(udid, ["hear", "silence"], library=dylib)["library"]
            (audio.container(udid, bundle) / "Documents/audio.json").unlink(missing_ok=True)
            launched = xctest.simctl("launch", udid, bundle, "-music", "YES", limit=120)
            assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
            _, playing = audio.watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True, 90)
            other = xctest.simctl("launch", udid, OTHER, limit=120)
            result["musicBehindAnotherApp"] = playing and other.returncode == 0
        result["weightAfterBoot"] = xctest.weight(udid, before)
        time.sleep(5)                                # a moment for the device to settle, not a wait for a condition
        result["before"] = volume(udid)
        say(f"{name} booted, {result['weightAfterBoot']['megabytesInTheDevice']} MB; volume {result['before']}")
        for index, (meaning, steps, expected) in enumerate(plans):
            plan = out / f"plan-{index + 1}.json"
            plan.write_text(json.dumps(steps))
            sent_at = time.time()
            sent = xctest.simctl("spawn", udid, str(player), str(plan), "0", limit=120)
            entry = dict(meaning=meaning, expected=expected, sentAt=round(sent_at - began, 2), player=sent.stdout.strip().splitlines()[-1:] or None)
            entry["volume"] = now = volume(udid)
            waited = time.time() + 30                # CoreSimulatorBridge writes the settings a moment after the state
            while now["settings"] != now["state"] and time.time() < waited:
                time.sleep(0.5)
                entry["volume"] = now = volume(udid)
            if not slim:
                kept = sorted(audio.recordings(home), key=lambda path: path.stat().st_birthtime)
                if kept:
                    # What was rendered after the change: two seconds more of the kept sound, whenever they come.
                    grown, _ = seconds_kept(kept[-1])
                    waited = time.time() + 90
                    while seconds_kept(kept[-1])[0] < grown + 2.5 and time.time() < waited:
                        time.sleep(0.5)
                    entry["level"] = level_of_last(kept[-1])
            entry["readAt"] = round(time.time() - began, 2)
            result["plans"].append(entry)
            say(f"{meaning}: {now} (a whole SpringBoard {expected}), level {entry.get('level')}")
        # The steps of the held plan: from when it was sent to when the volume after it was read.
        window = (began + result["plans"][held]["sentAt"], began + result["plans"][held]["readAt"]) if held is not None else (0, 0)
        if slim:
            moments, logged = springboard_steps(udid, began)
            (out / "springboard-volume.txt").write_text(logged)
            stepped = [moment for moment in moments if window[0] <= moment <= window[1]]
        else:
            lines = [line for line in audio_lines(out / "home.ndjson") if line.get("step") in ("volume key", "volume stepped", "button")]
            result["homeScreen"] = lines
            # The home-screen process says its time as CFAbsoluteTime, seconds from 2001.
            stepped = [line["at"] + 978307200 for line in lines if line["step"] == "volume stepped" and window[0] <= line["at"] + 978307200 <= window[1]]
            music = (audio.said(udid, bundle) or {}).get("music") or {}
            result["told"] = [each for each in music.get("told") or [] if each.startswith("volume")]
        if held is not None:
            result["heldSteps"] = steps_timed(stepped)
            say(f"held: {result['heldSteps']}")
        checks = result["checks"]
        checks["the volume after each plan was a whole SpringBoard's"] = all(entry["volume"]["state"] == entry["expected"] for entry in result["plans"])
        checks["CoreSimulatorBridge wrote each into the audio settings"] = all(entry["volume"]["settings"] == entry["expected"] for entry in result["plans"])
        if held is not None:
            timed = result["heldSteps"]
            checks["a held key stepped at once, 352 ms later and every 43 ms after"] = (
                timed["first"] is not None and abs(timed["first"] - FIRST_REPEAT) < 0.08 and timed["then"] is not None and abs(timed["then"] - REPEAT) < 0.015)
        if not slim:
            checks["Ears played music behind another app"] = result["musicBehindAnotherApp"]
            told = [round(float(each.split()[-1]) * 100) for each in result["told"] if each.startswith("volume told")]
            checks["Ears was told each volume a plan left"] = all(entry["expected"] in told for entry in result["plans"][1:])
            # The level of what it played after each plan, from the first that left it some volume: 20 log10 of the ratio.
            levels = [(entry["expected"], entry.get("level")) for entry in result["plans"][1:] if entry["expected"]]
            base = levels[0] if levels else (None, None)
            result["levelsFromFirst"] = [dict(volume=volume, dB=round(level - base[1], 2) if level is not None and base[1] is not None else None,
                                              expected=round(20 * math.log10(volume / base[0]), 2)) for volume, level in levels]
            checks["what it played followed the volume"] = bool(levels) and all(
                each["dB"] is not None and abs(each["dB"] - each["expected"]) < 0.5 for each in result["levelsFromFirst"])
        for meaning, seen in checks.items():
            say(f"{'ok  ' if seen else 'FAIL'} {meaning}")
        result["passed"] = all(checks.values())
    except Exception as error:                      # a failed run is evidence too: say so and keep what it found
        result["stopped"] = f"{type(error).__name__}: {error}"
        say(result["stopped"])
    finally:
        try:
            xctest.simctl("shutdown", udid, limit=300)
        except Exception as error:
            result["shutdown"] = f"{type(error).__name__}: {error}"
        if not slim:
            xctest.leave_empty(udid)
        result["secondsUp"] = round(time.time() - began, 1)
        result["stateAtTheEnd"] = xctest.device(name)[1]
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{name} is {result['stateAtTheEnd']} after {result['secondsUp']} s; evidence/{label}/result.json")
    return 0 if result.get("passed") else 1


def audio_lines(path):
    found = []
    for line in path.read_text(errors="replace").splitlines() if path.exists() else []:
        try:
            found.append(json.loads(line))
        except ValueError:
            pass
    return found


def main():
    arguments = sys.argv[1:]
    options = {part.split("=", 1)[0]: part.split("=", 1)[1] if "=" in part else True for part in arguments if part.startswith("--")}
    words = [part for part in arguments if not part.startswith("--")]
    if len(words) != 2 or words[0] != "run":
        print(__doc__)
        return 2
    return run(words[1], "--slim" in options, options.get("--audio", "16"), options.get("--fixture", "audio-fixture-10"))


if __name__ == "__main__":
    sys.exit(main())
