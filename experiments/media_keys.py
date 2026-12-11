#!/usr/bin/env python3
"""The media keys, as a phone's SpringBoard takes them (TODO T74).

    media_keys.py run LABEL [--slim] [--audio=N] [--fixture=FIXTURE]
                                            play/pause, next and previous pressed into a device's HID system by the
                                            flight player, as a keyboard's, a Bluetooth remote's or a watch's come,
                                            pressed and held, while Ears (FIXTURE, audio-fixture-12 by default) plays
                                            music behind another app with the audio library (build/audio-N, 17 by
                                            default): what Ears's remote command centre is told after each, and whether
                                            its music plays. Last, play/pause once more after the time in which a light
                                            device ends a daemon that is idle. In the lab's almost-empty device
                                            "SIMULACRUM AUDIO", booted as attrapp makes a light device by default, the
                                            home-screen process takes the keys; with --slim the device is "SIMULACRUM
                                            XCTEST" booted slim, whose own SpringBoard takes them: what the almost-empty
                                            device has to match. The evidence goes to evidence/LABEL; the device is shut
                                            down again.
"""
import json
import os
import pathlib
import plistlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import audio_device as audio                       # Ears, the audio library and the device's audio settings
import flight_device as flight                     # the flight player, which sends HID events into a device
import volume_keys                                 # the devices, the app in front and a key's presses
import xctest_device as xctest                     # the lab's devices and how they are booted and shut down

PLAY_PAUSE, NEXT, PREVIOUS = 0xCD, 0xB5, 0xB6      # on the consumer page
presses = volume_keys.presses


def held(usage, seconds):
    """A key down, and up again `seconds` later."""
    return [dict(page=12, key=usage, at=0, down=True), dict(page=12, key=usage, at=seconds, down=False)]


# Each plan, what a slim Simulator's SpringBoard had Ears's remote command centre told after it, and whether the music
# played then (mediakeys-2, -3): play/pause toggles as the key goes down, held or not; next and previous go as the key
# is let go, or, held past 0.63 s, seek from then until it is let go.
PLANS = [
    ("play/pause pressed", presses(PLAY_PAUSE, [0]), ["togglePlayPause"], False),
    ("play/pause pressed again", presses(PLAY_PAUSE, [0]), ["togglePlayPause"], True),
    ("next pressed", presses(NEXT, [0]), ["nextTrack"], True),
    ("previous pressed", presses(PREVIOUS, [0]), ["previousTrack"], True),
    ("next held 1.5 s", held(NEXT, 1.5), ["seekForward begin", "seekForward end"], True),
    ("previous held 1.5 s", held(PREVIOUS, 1.5), ["seekBackward begin", "seekBackward end"], True),
    ("next held 0.4 s", held(NEXT, 0.4), ["nextTrack"], True),
    ("play/pause held 1.5 s", held(PLAY_PAUSE, 1.5), ["togglePlayPause"], False),
]
LAST = ("play/pause pressed after the idle time", presses(PLAY_PAUSE, [0]), ["togglePlayPause"], True)
SEEK_AFTER = 0.63
IDLE_EXIT = 60                                      # the seconds after which a light device ends an idle daemon (simctl.lightIdleExit)


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True)


def told(udid, bundle):
    """What Ears's remote command centre was told so far, with when (the Mac's uptime), and whether its music plays."""
    music = (audio.said(udid, bundle) or {}).get("music") or {}
    lines = list(zip(music.get("told") or [], music.get("toldAt") or []))
    return [(line[len("remote "):], at) for line, at in lines if line.startswith("remote ")], music.get("playing")


def seek_began(steps, commands):
    """How long after its key went down a held key's seek began: the time it was held less the time the seek lasted."""
    held_for = max(step["at"] for step in steps) - min(step["at"] for step in steps)
    times = [at for name, at in commands if name.endswith(" begin") or name.endswith(" end")]
    return round(held_for - (times[1] - times[0]), 3) if len(times) == 2 else None


def run(label, slim, audio_label, fixture, plans=PLANS, last=LAST):
    """The journey, with `plans` of (meaning, steps, what a whole SpringBoard has the app told, whether it plays after),
    and `last` one more after the idle time, or None."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    name = volume_keys.SLIM if slim else volume_keys.LIGHT
    udid, state = xctest.device(name)
    assert state == "Shutdown", f"{name} is {state}; shut it down first"
    player = flight.newest() / flight.PLAYER
    dylib = ROOT / "build" / f"audio-{audio_label}" / audio.LIBRARY
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert dylib.exists() and app, f"build/audio-{audio_label} or build/{fixture} is missing"
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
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
            audio.unlink_library(udid)
            # As attrapp makes a light device by default: daemons started when asked for and ended when idle, and no
            # Apple Watch's companions; the microphone question answered allow, for Ears plays only once it has its
            # session for recording too.
            xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow", lazy="copies", idle_exit=IDLE_EXIT, watch=False)
        for each in (app, volume_keys.OTHER_APP):
            installed = xctest.simctl("install", udid, str(each), limit=600)
            assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        if slim:
            granted = xctest.simctl("privacy", udid, "grant", "microphone", bundle, limit=120)
            assert granted.returncode == 0, f"privacy grant exited {granted.returncode}: {granted.stderr.strip()[:300]}"
            # A whole Simulator has no light device's library list: the audio library goes in with the launch.
            launched = subprocess.run(xctest.SIMCTL + ["launch", udid, bundle, "-music", "YES"], capture_output=True, text=True, timeout=120,
                                      env=dict(os.environ, SIMCTL_CHILD_DYLD_INSERT_LIBRARIES=str(dylib)))
        else:
            result["library"] = audio.change(udid, ["hear", "silence"], library=dylib)["library"]
            (audio.container(udid, bundle) / "Documents/audio.json").unlink(missing_ok=True)
            launched = xctest.simctl("launch", udid, bundle, "-music", "YES", limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        _, playing = audio.watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True, 90)
        other = xctest.simctl("launch", udid, volume_keys.OTHER, limit=120)
        result["musicBehindAnotherApp"] = playing and other.returncode == 0
        result["weightAfterBoot"] = xctest.weight(udid, before)
        time.sleep(3)                                # a moment for the device to settle, not a wait for a condition
        say(f"{name} booted, {result['weightAfterBoot']['megabytesInTheDevice']} MB; music behind another app: {result['musicBehindAnotherApp']}")
        for index, (meaning, steps, expected, plays) in enumerate([*plans, *([last] if last else [])]):
            if last and index == len(plans):
                # Long enough for the idle daemons to be ended: the home-screen process looks every 10 s.
                say(f"waiting {IDLE_EXIT + 20} s, the idle time and two of its looks")
                time.sleep(IDLE_EXIT + 20)
            plan = out / f"plan-{index + 1}.json"
            plan.write_text(json.dumps(steps))
            earlier, _ = told(udid, bundle)
            sent_at = time.time()
            sent = xctest.simctl("spawn", udid, str(player), str(plan), "0", limit=120)
            entry = dict(meaning=meaning, expected=expected, plays=plays, sentAt=round(sent_at - began, 2), player=sent.stdout.strip().splitlines()[-1:] or None)
            waited = time.time() + 15
            commands, now_playing = told(udid, bundle)
            while len(commands) < len(earlier) + len(expected) and time.time() < waited:
                time.sleep(0.5)
                commands, now_playing = told(udid, bundle)
            time.sleep(1.5)                          # for a command that should not come
            commands, now_playing = told(udid, bundle)
            entry["told"] = [name for name, _ in commands[len(earlier):]]
            entry["playing"] = now_playing
            if any(each.endswith(" begin") for each in expected):
                entry["seekBeganAfter"] = seek_began(steps, commands[len(earlier):])
            result["plans"].append(entry)
            say(f"{meaning}: told {entry['told']} (a whole SpringBoard {expected}), playing {now_playing}"
                + (f", seek began after {entry['seekBeganAfter']} s" if "seekBeganAfter" in entry else ""))
        if not slim:
            lines = volume_keys.audio_lines(out / "home.ndjson")
            result["homeScreen"] = [line for line in lines if line.get("step") in ("media key", "media command")]
            result["idleEnded"] = [line["detail"] for line in lines if line.get("step") == "idle daemon ended"]
        result["weightAtTheEnd"] = xctest.weight(udid, before)
        checks = result["checks"]
        checks["Ears played music behind another app"] = result["musicBehindAnotherApp"]
        checks["each key had Ears told what a whole SpringBoard has it told"] = all(entry["told"] == entry["expected"] for entry in result["plans"])
        checks["play/pause paused and played the music"] = all(entry["playing"] == entry["plays"] for entry in result["plans"])
        seeks = [entry["seekBeganAfter"] for entry in result["plans"] if "seekBeganAfter" in entry]
        if seeks:
            checks[f"a held key's seek began {SEEK_AFTER} s after it went down"] = all(seek is not None and abs(seek - SEEK_AFTER) < 0.1 for seek in seeks)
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


def main():
    arguments = sys.argv[1:]
    options = {part.split("=", 1)[0]: part.split("=", 1)[1] if "=" in part else True for part in arguments if part.startswith("--")}
    words = [part for part in arguments if not part.startswith("--")]
    if len(words) != 2 or words[0] != "run":
        print(__doc__)
        return 2
    return run(words[1], "--slim" in options, options.get("--audio", "17"), options.get("--fixture", "audio-fixture-12"))


if __name__ == "__main__":
    sys.exit(main())
