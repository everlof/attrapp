#!/usr/bin/env python3
"""A microphone and a speaker for an app in a Simulator: what the app hears set from the Mac, and what it plays kept as a
file that an agent can have (TODO T49).

    audio_device.py build LABEL             attrapp's audio library (experiments/audio/attrapp-audio.m) and the probe
                                            tool, built for the iOS Simulator, into build/audio-LABEL. Boots nothing
    audio_device.py set DEVICE [WHAT …]     what the microphone of a Simulator device hears, or what its apps played;
                                            with no WHAT it only says what is set. WHAT is one of:
                                              hear tone HZ [LEVEL]      a sine of HZ, LEVEL its peak in dB (-12)
                                              hear noise [LEVEL]        white noise, LEVEL its RMS in dB (-20)
                                              hear silence              nothing, which is also what is heard unset
                                              hear file PATH [LEVEL]    a sound file, any format ExtAudioFile reads, LEVEL a
                                                                        gain in dB (0); round and round with a second
                                                                        between, or once with --once
                                              hear say "TEXT" [--voice NAME]
                                                                        TEXT spoken by the Mac's speech synthesis (`say -o`,
                                                                        which writes a file and plays nothing), then heard
                                                                        as a file
                                              played [--last]           what the apps played, kept as WAV files in the
                                                                        device: each one's length, level and main pitch
                                              interrupt [--reason R]    the device's audio interrupted, as a phone call
                                                                        interrupts it: the apps' audio stops and each
                                                                        whose session is active is told; R is default,
                                                                        mic-muted, route-disconnected or a number
                                              interrupt end [--resume]  and no longer: the apps told of the beginning are
                                                                        told of the end, with ShouldResume or not
                                              volume PERCENT            the device's volume, 0 to 100, as its buttons set it
                                              silent on|off             the device's silent switch
                                              headphones wired|off      wired headphones with a microphone in the jack, or
                                                                        out (`on` is wired): an app's route is theirs,
                                                                        and an app that uses audio is told it changed
                                              headphones bluetooth [--name NAME]
                                                                        Bluetooth headphones with a microphone, as
                                                                        AirPods are (NAME AirPods unless given), used
                                                                        where an app's category would use them
                                            The volume and the silent switch are a running device's: they are posted in it
                                            as SpringBoard posts them, CoreSimulatorBridge writes them into the device's
                                            audio settings, and each app's AudioSession plays the app at the volume the
                                            phone's rules give it (0 for the categories Ambient and SoloAmbient when the
                                            switch is on).
                                            Setting what is heard puts the newest library where the device's home-screen
                                            process puts it into every app it opens from then on (a device of attrapp's);
                                            an app that runs already hears the change within a fifth of a second once it
                                            has the library. Boots nothing; `attrapp audio` is meant to be this
    audio_device.py describe FILE           a WAV file's length, level and main pitch, as `played` gives them
    audio_device.py probe LABEL LIBRARY     build LIBRARY's probe tool run against the Simulator runtime with the library
                                            in it, as an ordinary process with no device, while what is heard changes; each
                                            step checked, into evidence/LABEL. Boots nothing
    audio_device.py run LABEL LIBRARY FIXTURE
                                            boot the lab's almost-empty device "SIMULACRUM AUDIO", install FIXTURE's app (a
                                            build of experiments/audio/app by `xctest_device.py build`), set what is heard,
                                            which puts build LIBRARY's library into the apps opened afterwards, open the app,
                                            and let it record three ways while the sound changes, and play; then music
                                            with AVAudioPlayer and with AVPlayer, each interrupted and resumed, the volume
                                            and the silent switch changed, wired and Bluetooth headphones in and out, and
                                            wired ones once more while AVPlayer plays; last a ring from the background
                                            behind another app, in a background task the app began before it went there,
                                            the volume turned up with MPVolumeView's slider. What the
                                            app said, what it played, pictures and the device's weight go to
                                            evidence/LABEL; the device is shut down again
    audio_device.py tests LABEL LIBRARY FIXTURE
                                            the same device, with a tone of 440 Hz set to be heard as `attrapp audio`
                                            sets it, and FIXTURE's UI tests run by xcodebuild: they open the app and read
                                            what it says it heard
    audio_device.py background LABEL LIBRARY FIXTURE
                                            the same device: FIXTURE's app, which has the audio background mode, plays
                                            music, goes to the background behind the lab's probe app and is watched for
                                            40 s, then stops playing and is watched for 20 s more: its processor time,
                                            the sound kept of it and what RunningBoard decided of it, from the device's
                                            log and what the home-screen process did. A phone keeps it running while it
                                            plays and suspends it once it stops, and so does the lab's light device: the
                                            library holds the audio server's assertion while the app plays, and the
                                            home-screen process freezes the app where RunningBoard in a Simulator does
                                            not (TODO T74, T76)

Never without the library: a process in a device that records reaches the Mac's own audio server, so its microphone,
and the Mac asks on its own screen. The fixture and the probe both refuse to listen when the library is not in them.

What is heard is a file in the device, Library/attrapp/audio/hear.json under its data folder, written in one move; a
sound file it names is copied beside it. What the apps play is kept in the same folder as played-*.wav, and whether
the audio is interrupted is session.json there (experiments/audio/attrapp-audio.m says how).
"""
import array
import cmath
import ctypes
import datetime
import json
import math
import os
import pathlib
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import xctest_device as xctest                     # the almost-empty device and how it is booted, weighed and shut down

ROOT = xctest.ROOT
# A lab device of its own, made like xctest_device's almost-empty one, so that a journey here need not wait for the
# journeys that hold that one.
DEVICE = "SIMULACRUM AUDIO"
LIBRARY = "attrapp-audio.dylib"
CLANG = ["/usr/bin/xcrun", "--sdk", "iphonesimulator", "clang", "-target", "arm64-apple-ios17.0-simulator", "-fobjc-arc", "-Wall", "-Werror",
         "-framework", "Foundation", "-framework", "CoreAudio", "-framework", "AudioToolbox"]
SAY = "/usr/bin/say"
RATE = 48000                                       # the library's hardware
DEFAULT_LEVEL = dict(tone=-12.0, noise=-20.0, file=0.0)
GAP = 1.0                                          # seconds of silence between two times round a file
QUIET = -50.0                                      # dB below which a stretch of a recording counts as silence
NOTIFY = "dev.scratch.simulacrum.ears"             # the fixture's steps, posted in the device: .listen, .long, .play
SESSION = "session.json"                           # whether the device's audio is interrupted
# What a phone's server answers an app that asks for its session to be active while a call has the audio, as developers'
# reports of phones show it: AVAudioSessionErrorCodeInsufficientPriority, '!pri'.
REFUSAL = dict(activated=False, domain="NSOSStatusErrorDomain", code=561017449, description="Session activation failed", active=False)
ROUTE = "route.json"                               # whether headphones are in, and which
HEADPHONES_NAME = "AirPods"                        # Bluetooth headphones' name unless one is given
# The device's volume and silent switch: SpringBoard's notify states, which CoreSimulatorBridge in the device writes into
# its audio settings as sim_volume and sim_ringer_state, where every app's AudioSession reads them.
VOLUME_STATE, RINGER_STATE = "com.apple.springboard.volumestate", "com.apple.springboard.ringerstate"
SETTINGS = "data/var/run/simulatoraudio/audiosettings.plist"
# AVAudioSessionInterruptionReason's values, as the SDK has them.
REASONS = {"default": 0, "mic-muted": 2, "route-disconnected": 4}


def say(*words):
    print(time.strftime("%H:%M:%S"), *words, flush=True, file=sys.stderr)


def until(test, limit, step=0.5):
    """Waits for a condition with a limit: this Mac is busy, and a launch can take half a minute."""
    end = time.time() + limit
    while time.time() < end:
        if test():
            return True
        time.sleep(step)
    return test()


def build(label):
    folder = ROOT / "build" / f"audio-{label}"
    folder.mkdir(parents=True)                       # a label is used once
    made = subprocess.run(CLANG + ["-dynamiclib", str(HERE / "audio" / "attrapp-audio.m"), "-o", str(folder / LIBRARY)],
                          capture_output=True, text=True, timeout=600)
    tool = subprocess.run(CLANG + ["-framework", "AVFAudio", "-framework", "AVFoundation", str(HERE / "audio" / "probe.m"), "-o", str(folder / "probe")],
                          capture_output=True, text=True, timeout=600)
    (folder / "build.txt").write_text(made.stdout + made.stderr + tool.stdout + tool.stderr)
    say(f"clang exited {made.returncode} for the library and {tool.returncode} for the probe; build/audio-{label}")
    return made.returncode or tool.returncode


def newest():
    """The newest build of the library, built now if there is none or its source is newer."""
    builds = sorted((ROOT / "build").glob(f"audio-*/{LIBRARY}"), key=lambda path: path.stat().st_mtime)
    if builds and builds[-1].stat().st_mtime >= (HERE / "audio" / "attrapp-audio.m").stat().st_mtime:
        return builds[-1]
    label = time.strftime("auto-%Y%m%d-%H%M%S")
    if build(label):
        raise RuntimeError(f"the audio library did not build; build/audio-{label}/build.txt says why")
    return ROOT / "build" / f"audio-{label}" / LIBRARY


def in_apps(udid, library=None):
    """The library where the device's home-screen process puts it into every app it opens, or what to do where the
    home screen is not attrapp's."""
    return xctest.into_apps(udid, library or newest())


def linked(udid):
    return (xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY).is_symlink()


# What is heard, as a file in the device.

def folder(udid):
    return xctest.SIMULATORS / udid / "data/Library/attrapp/audio"


def held(home):
    """What is set to be heard, or None."""
    try:
        found = json.loads((home / "hear.json").read_text())
    except (OSError, ValueError):
        return None
    return found.get("hear") if isinstance(found, dict) and isinstance(found.get("hear"), dict) else None


def keep(home, hear):
    """What is heard, written in one move so that the library never reads half a file; None takes it away (silence).
    Sound files that are no longer named go."""
    home.mkdir(parents=True, exist_ok=True)
    if hear is None:
        (home / "hear.json").unlink(missing_ok=True)
    else:
        temporary = home / "hear.json.new"
        temporary.write_text(json.dumps(dict(hear=hear), indent=1) + "\n")
        os.replace(temporary, home / "hear.json")
    for old in home.glob("heard-*"):
        if not hear or old.name != hear.get("file"):
            old.unlink()


def interruption(home):
    """Whether the device's audio is interrupted: what session.json says, or None."""
    try:
        found = json.loads((home / SESSION).read_text())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def interrupt(home, said):
    """The device's audio interrupted or no longer, written in one move, as hear.json is."""
    home.mkdir(parents=True, exist_ok=True)
    temporary = home / (SESSION + ".new")
    temporary.write_text(json.dumps(dict(said, at=time.time()), indent=1) + "\n")
    os.replace(temporary, home / SESSION)


def plugged(home):
    """Which headphones are in, as route.json says: dict(kind="wired"), dict(kind="bluetooth", name=NAME), or None."""
    try:
        found = json.loads((home / ROUTE).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(found, dict) or found.get("headphones") is not True:
        return None
    if found.get("kind") == "bluetooth":
        return dict(kind="bluetooth", name=found.get("name") or HEADPHONES_NAME)
    return dict(kind="wired")


def plug(home, headphones):
    """Headphones in, as plugged() says them, or out (None), written in one move, as hear.json is."""
    home.mkdir(parents=True, exist_ok=True)
    temporary = home / (ROUTE + ".new")
    temporary.write_text(json.dumps(dict(headphones=headphones is not None, **(headphones or {}), at=time.time()), indent=1) + "\n")
    os.replace(temporary, home / ROUTE)


def paused_by_route(ready, plugged, unplugged):
    """Whether the probe's AVPlayer played as the round began and on when the headphones came, and was paused when they
    went with one rate change of no reason of AVPlayer's (FigPlayer's StopForRouteChange), while its AVAudioPlayer
    played throughout."""
    playing = dict(rate=1, status=2, told=[])
    return ((ready.get("avPlayer") or {}).get("rate"), (ready.get("avPlayer") or {}).get("status")) == (1, 2) and \
        plugged.get("in", {}).get("avPlayer") == playing and unplugged.get("avPlayer") == dict(rate=0, status=0, told=[dict(rate=0, reason="none")]) and \
        ready.get("audioPlayerPlays") is True and plugged.get("in", {}).get("audioPlayerPlays") is True and unplugged.get("audioPlayerPlays") is True


def headphones_in_words(headphones):
    if headphones is None:
        return "out"
    return f"Bluetooth, {headphones['name']}" if headphones["kind"] == "bluetooth" else "wired"


def interrupted_in_words(said):
    if not said or not said.get("interrupted"):
        return "not interrupted" + (", the last interruption ended " + ("saying to resume" if said.get("resume") else "not saying to resume")
                                    if said else "")
    named = next((name for name, value in REASONS.items() if value == said.get("reason", 0)), f"reason {said.get('reason')}")
    return f"interrupted since {time.strftime('%H:%M:%S', time.localtime(said.get('at', 0)))}, {named}"


def number(word, what):
    try:
        value = float(word)
    except (TypeError, ValueError):
        raise ValueError(f"{what} takes a number, not {word!r}") from None
    if not math.isfinite(value):
        raise ValueError(f"{what} takes a number, not {word!r}")
    return value


def numeric(word):
    return isinstance(word, str) and word.lstrip("-+").replace(".", "", 1).isdigit()


WORDS = ('hear tone HZ [LEVEL] | hear noise [LEVEL] | hear silence | hear file PATH [LEVEL] [--once] | hear say "TEXT" [--voice NAME] | '
         'played [--last] | interrupt [--reason default|mic-muted|route-disconnected|N] | interrupt end [--resume] | volume PERCENT | '
         'silent on|off | headphones wired|bluetooth [--name NAME]|off')


def parse(words):
    """WHAT … as ("hear", what) with what to hear, ("played", only the last), ("interrupt", what session.json is to say),
    ("volume", percent), ("silent", on), ("headphones", which or None), or ("show", None)."""
    words = list(words)
    if not words:
        return ("show", None)
    verb = words.pop(0)
    if verb == "volume":
        if len(words) != 1 or not words[0].isdigit() or int(words[0]) > 100:
            raise ValueError(f"volume takes a whole percent from 0 to 100, not {' '.join(words)!r}")
        return ("volume", int(words[0]))
    if verb == "silent":
        if words not in (["on"], ["off"]):
            raise ValueError(f"silent takes on or off, not {' '.join(words)!r}")
        return ("silent", words == ["on"])
    if verb == "headphones":
        if words in (["wired"], ["on"]):
            return ("headphones", dict(kind="wired"))
        if words == ["off"]:
            return ("headphones", None)
        if words == ["bluetooth"] or (len(words) == 3 and words[:2] == ["bluetooth", "--name"] and words[2].strip()):
            return ("headphones", dict(kind="bluetooth", name=words[2].strip() if len(words) == 3 else HEADPHONES_NAME))
        raise ValueError(f"headphones takes wired, bluetooth [--name NAME] or off, not {' '.join(words)!r}")
    if verb == "played":
        if words not in ([], ["--last"]):
            raise ValueError(f"played takes only --last, not {' '.join(words)!r}")
        return ("played", bool(words))
    if verb == "interrupt":
        if words[:1] == ["end"]:
            if words[1:] not in ([], ["--resume"]):
                raise ValueError(f"interrupt end takes only --resume, not {' '.join(words[1:])!r}")
            return ("interrupt", dict(interrupted=False, resume=words[1:] == ["--resume"]))
        reason = 0
        if words[:1] == ["--reason"] and len(words) == 2:
            word = words[1]
            if word in REASONS:
                reason = REASONS[word]
            elif word.isdigit():
                reason = int(word)
            else:
                raise ValueError(f"--reason takes {', '.join(REASONS)} or a number, not {word!r}")
        elif words:
            raise ValueError(f"interrupt takes only --reason R, or end [--resume], not {' '.join(words)!r}")
        return ("interrupt", dict(interrupted=True, reason=reason))
    if verb != "hear" or not words:
        raise ValueError(f"{' '.join([verb] + words)!r} is none of: {WORDS}")
    kind = words.pop(0)
    once = "--once" in words
    words = [word for word in words if word != "--once"]
    if kind == "tone":
        frequency = number(words.pop(0) if words else None, "hear tone")
        if not 1 <= frequency < RATE / 2:
            raise ValueError(f"hear tone takes a frequency from 1 to {RATE // 2 - 1} Hz")
        level = number(words.pop(0), "the tone's level") if words else DEFAULT_LEVEL["tone"]
        hear = dict(kind="tone", frequency=frequency, level=level)
    elif kind == "noise":
        level = number(words.pop(0), "the noise's level") if words else DEFAULT_LEVEL["noise"]
        hear = dict(kind="noise", level=level)
    elif kind == "silence":
        hear = dict(kind="silence")
    elif kind == "file":
        if not words:
            raise ValueError("hear file takes the path of a sound file")
        path = words.pop(0)
        level = number(words.pop(0), "the file's level") if words and numeric(words[0]) else DEFAULT_LEVEL["file"]
        hear = dict(kind="file", source=path, level=level, loop=not once, gap=GAP)
    elif kind == "say":
        voice = None
        if "--voice" in words:
            at = words.index("--voice")
            if at + 1 >= len(words):
                raise ValueError("--voice takes the name of one of the Mac's voices (say -v '?' lists them)")
            voice = words[at + 1]
            del words[at:at + 2]
        text, words = " ".join(words).strip(), []
        if not text:
            raise ValueError('hear say takes the words to speak: hear say "Hello there"')
        hear = dict(kind="file", text=text, voice=voice, level=0.0, loop=not once, gap=GAP)
    else:
        raise ValueError(f"hear {kind!r} is none of: tone, noise, silence, file, say")
    if hear["kind"] in ("tone", "noise") and hear["level"] > 0:
        raise ValueError(f"a {hear['kind']}'s level is in dB below full scale: 0 or less")
    if hear["kind"] == "file" and hear["level"] > 40:
        raise ValueError("a file's gain is at most 40 dB")
    if words:
        raise ValueError(f"{' '.join(words)!r} is left over: {WORDS}")
    return ("hear", hear)


def spoken(text, voice, target):
    """TEXT spoken into an AIFF file by the Mac's speech synthesis; `say -o` plays nothing."""
    command = [SAY, "-o", str(target)] + (["-v", voice] if voice else []) + ["--", text]
    done = subprocess.run(command, capture_output=True, text=True, timeout=300)
    if done.returncode or not target.exists() or target.stat().st_size == 0:
        raise RuntimeError(f"say exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
    return target


def placed(hear, home, at):
    """The sound of a `file` or `say` copied into the device's folder, as the library reads it; the rest as it is."""
    if hear["kind"] != "file":
        return dict(hear)
    home.mkdir(parents=True, exist_ok=True)
    stamp = int(at * 1000)
    hear = dict(hear)
    if hear.get("text") is not None:
        name = f"heard-{stamp}.aiff"
        spoken(hear["text"], hear.get("voice"), home / name)
    else:
        source = pathlib.Path(hear.pop("source")).expanduser()
        if not source.is_file():
            raise ValueError(f"{source} is not a file")
        name = f"heard-{stamp}{source.suffix.lower() or '.audio'}"
        shutil.copyfile(source, home / name)
        hear["was"] = str(source)
    if not hear.get("voice"):
        hear.pop("voice", None)
    hear["file"] = name
    return hear


def worded(hear):
    """What is set, in words an agent reads."""
    if not hear or hear.get("kind") == "silence":
        return "silence"
    if hear["kind"] == "tone":
        return f"a tone of {hear['frequency']:g} Hz, its peak at {hear['level']:g} dB"
    if hear["kind"] == "noise":
        return f"white noise at {hear['level']:g} dB RMS"
    what = f"the words {hear['text']!r} spoken" if hear.get("text") else f"the file {hear.get('was', hear.get('file'))}"
    return what + (f", round and round with {hear.get('gap', GAP):g} s between" if hear.get("loop", True) else ", once") + \
        (f", {hear['level']:+g} dB" if hear.get("level") else "")


# What was played: WAV files, described.

def samples_of(path):
    """A WAV file's rate and its samples, the channels mixed to one, as floats from -1 to 1. The frames are counted from
    the file's length, not its header: the library's header may be a fifth of a second behind a file that grows."""
    data = pathlib.Path(path).read_bytes()
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError(f"{path} is not a WAV file")
    at, encoding, channels, rate, bits, body = 12, None, 0, 0, 0, None
    while at + 8 <= len(data):
        tag, size = data[at:at + 4], struct.unpack("<I", data[at + 4:at + 8])[0]
        if tag == b"fmt ":
            encoding, channels, rate, _, _, bits = struct.unpack("<HHIIHH", data[at + 8:at + 24])
        elif tag == b"data":
            body = data[at + 8:]                     # to the end of the file, whatever the header says
            break
        at += 8 + size + (size & 1)
    if body is None or not channels or (encoding, bits) not in ((1, 16), (3, 32)):
        raise ValueError(f"{path} is not 16-bit PCM or 32-bit float WAV")
    width = bits // 8
    body = body[:len(body) - len(body) % (width * channels)]
    values = array.array("h" if bits == 16 else "f")
    values.frombytes(body)
    if sys.byteorder != "little":
        values.byteswap()
    scale = 32768.0 if bits == 16 else 1.0
    if channels == 1:
        return rate, [value / scale for value in values]
    return rate, [sum(values[i:i + channels]) / (scale * channels) for i in range(0, len(values), channels)]


def decibels(value):
    return round(20 * math.log10(value), 1) if value > 1e-10 else -200.0


def fft(values):
    """Radix 2, in place on a list of complex numbers whose length is a power of two."""
    count = len(values)
    j = 0
    for i in range(1, count):
        bit = count >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            values[i], values[j] = values[j], values[i]
    size = 2
    while size <= count:
        step = cmath.exp(-2j * math.pi / size)
        for start in range(0, count, size):
            factor = 1
            for k in range(size // 2):
                even, odd = values[start + k], values[start + k + size // 2] * factor
                values[start + k], values[start + k + size // 2] = even + odd, even - odd
                factor *= step
        size *= 2
    return values


def strongest(samples, rate):
    """The strongest frequency of a stretch, with a Hann window and a parabola through the strongest bin and its
    neighbours, and how much of the power is near it: near 1 for a tone, small for noise or speech."""
    size = 1
    while size * 2 <= min(len(samples), 16384):
        size *= 2
    if size < 1024:
        return None, 0.0
    start = (len(samples) - size) // 2
    windowed = [complex(samples[start + i] * (0.5 - 0.5 * math.cos(2 * math.pi * i / (size - 1)))) for i in range(size)]
    power = [abs(value) ** 2 for value in fft(windowed)[:size // 2]]
    best = max(range(1, size // 2 - 1), key=power.__getitem__)
    if power[best] <= 0:
        return None, 0.0
    left, middle, right = (math.log(power[best + offset] + 1e-30) for offset in (-1, 0, 1))
    shift = 0.5 * (left - right) / (left - 2 * middle + right) if left - 2 * middle + right else 0
    near = sum(power[max(best - 2, 1):best + 3])
    return round((best + shift) * rate / size, 1), round(near / max(sum(power[1:]), 1e-30), 2)


def level_at(samples, rate, frequency):
    """How loud one frequency is in a stretch, as a tone's RMS in dB: Goertzel's sum with a Hann window, whose coherent
    gain is a half. A frequency between two bins reads up to 1.4 dB low."""
    count = len(samples)
    if count < 2:
        return -200.0
    coefficient, earlier, earliest = 2 * math.cos(2 * math.pi * frequency / rate), 0.0, 0.0
    for index, value in enumerate(samples):
        now = value * (0.5 - 0.5 * math.cos(2 * math.pi * index / (count - 1))) + coefficient * earlier - earliest
        earliest, earlier = earlier, now
    power = max(earlier * earlier + earliest * earliest - coefficient * earlier * earliest, 0.0)
    return decibels(2 * math.sqrt(power) / (count * 0.5) / math.sqrt(2))


def fundamental(samples, rate, low=70.0, high=1000.0):
    """The pitch of a voiced stretch, by autocorrelation at a quarter of the rate: the lag between 1/high and 1/low
    seconds where the stretch is most like itself, or None when nothing repeats."""
    quarter = [sum(samples[i:i + 4]) / 4 for i in range(0, len(samples) - 3, 4)]
    rate4 = rate / 4
    shortest, longest = int(rate4 / high), int(rate4 / low) + 1
    if len(quarter) < longest * 2:
        return None
    energy = sum(value * value for value in quarter[:len(quarter) - longest])
    if energy <= 0:
        return None
    scores = {}
    for lag in range(shortest, longest + 1):
        scores[lag] = sum(quarter[i] * quarter[i + lag] for i in range(len(quarter) - longest)) / energy
    best = max(scores, key=scores.get)
    if scores[best] < 0.5:
        return None
    # The shortest lag that repeats nearly as well: an octave below would score as high.
    for lag in sorted(scores):
        if scores[lag] >= 0.9 * scores[best] and (lag == shortest or scores[lag] >= scores.get(lag - 1, -1)) and \
                scores[lag] >= scores.get(lag + 1, -1):
            best = lag
            break
    before, at, after = scores.get(best - 1, scores[best]), scores[best], scores.get(best + 1, scores[best])
    shift = 0.5 * (before - after) / (before - 2 * at + after) if before - 2 * at + after else 0
    return round(rate4 / (best + shift), 1)


def describe(path):
    """A recording's length, level and main pitch, in numbers an agent reads."""
    rate, samples = samples_of(path)
    if not samples:
        return dict(file=pathlib.Path(path).name, seconds=0.0, level=-200.0, peak=-200.0, sound=None)
    block = max(rate // 100, 1)                      # 10 ms
    loud = [index for index in range(0, len(samples), block)
            if decibels(math.sqrt(sum(v * v for v in samples[index:index + block]) / len(samples[index:index + block]))) > QUIET]
    said = dict(file=pathlib.Path(path).name, seconds=round(len(samples) / rate, 2), rate=rate)
    rms = math.sqrt(sum(value * value for value in samples) / len(samples))
    said.update(level=decibels(rms), peak=decibels(max(abs(value) for value in samples)))
    if not loud:
        return dict(said, sound=None, mainPitch=None)
    begins, ends = loud[0], min(loud[-1] + block, len(samples))
    heard = samples[begins:ends]
    said["sound"] = dict(fromSecond=round(begins / rate, 2), toSecond=round(ends / rate, 2),
                         level=decibels(math.sqrt(sum(value * value for value in heard) / len(heard))))
    frequency, tonal = strongest(heard, rate)
    said.update(strongest=frequency, tonal=tonal)
    # The pitch: a tone's is its frequency; otherwise the median of the voiced stretches' fundamentals, the loudest first.
    if tonal >= 0.5:
        said["mainPitch"] = frequency
    else:
        stretch = 4096
        stretches = sorted(range(begins, max(ends - stretch, begins + 1), stretch),
                           key=lambda at: -sum(v * v for v in samples[at:at + stretch]))[:7]
        pitches = sorted(p for p in (fundamental(samples[at:at + stretch], rate) for at in stretches) if p)
        said["mainPitch"] = pitches[len(pitches) // 2] if pitches else None
        said["voicedStretches"] = f"{len(pitches)} of {len(stretches)}"
    return said


def recordings(home):
    return sorted(home.glob("played-*.wav"), key=lambda path: (path.stat().st_mtime, path.name))


def played(home, last=False):
    found = recordings(home)
    if last:
        found = found[-1:]
    listed = []
    for path in found:
        try:
            listed.append(dict(describe(path), path=str(path)))
        except (OSError, ValueError) as error:
            listed.append(dict(file=path.name, path=str(path), error=str(error)))
    return listed


# The device.

def settings(udid):
    """The device's audio settings as CoreSimulatorBridge last wrote them, or None."""
    try:
        found = plistlib.loads((xctest.SIMULATORS / udid / SETTINGS).read_bytes())
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return found if isinstance(found, dict) else None


def as_springboard(udid, key, value, written, limit=15):
    """A notify state set and posted in the running device, as SpringBoard sets it when a button or the switch moves,
    and whether CoreSimulatorBridge wrote it into the audio settings within the limit. Posted again every five seconds
    until it has: on a busy Mac the bridge wrote a post late, and one not at all (audio.md, "Traps")."""
    for posted in range(max(1, math.ceil(limit / 5.0))):
        done = xctest.simctl("spawn", udid, "notifyutil", "-s", key, str(value), "-p", key, limit=120)
        if done.returncode:
            raise RuntimeError(f"notifyutil in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")
        if until(lambda: written(settings(udid) or {}), min(5.0, limit - 5.0 * posted), step=0.25):
            return True
    return False


def find(device):
    """The UDID and state of the Simulator device of that UDID or name."""
    listing = json.loads(subprocess.check_output(xctest.SIMCTL + ["list", "devices", "-j"], timeout=180))
    found = [each for group in listing["devices"].values() for each in group if device in (each["udid"], each["name"])]
    if not found:
        raise ValueError(f"no Simulator device is called {device}")
    if len(found) > 1:
        raise ValueError(f"{len(found)} devices are called {device}; give its UDID")
    return found[0]["udid"], found[0]["state"]


def change(device, words, library=None):
    """`attrapp audio DEVICE [WHAT …]`: what is heard set, or what was played described; then what the device holds."""
    verb, value = parse(words)
    udid, state = find(device)
    home = folder(udid)
    if verb == "played":
        return dict(device=udid, state=state, folder=str(home), played=played(home, last=value),
                    transcribed="not done: no transcription runs without a permission of the Mac's")
    result = dict(device=udid, state=state)
    if verb == "hear":
        hear = placed(value, home, time.time())
        keep(home, None if hear["kind"] == "silence" else hear)
        result["library"] = in_apps(udid, library)
    elif verb == "interrupt":
        # Only an app with the library hears of it: one that runs without it has to be opened again first.
        interrupt(home, value)
        result["library"] = in_apps(udid, library)
    elif verb == "headphones":
        plug(home, value)
        result["library"] = in_apps(udid, library)
    elif verb in ("volume", "silent"):
        if state != "Booted":
            raise ValueError(f"{device} is {state.lower()}: the volume and the silent switch are a running device's, as "
                             "SpringBoard holds them; boot it first")
        if verb == "volume":
            result["written"] = as_springboard(udid, VOLUME_STATE, value, lambda now: now.get("sim_volume") == value)
        else:
            result["written"] = as_springboard(udid, RINGER_STATE, 0 if value else 1, lambda now: now.get("sim_ringer_state") == (0 if value else 1))
        # The library plays an app at the volume its session sets; without it the app plays to the Mac, at that volume.
        result["library"] = in_apps(udid, library)
    now = held(home)
    result.update(hears=worded(now), set=now, folder=str(home), recordings=len(recordings(home)) if home.is_dir() else 0,
                  audio=interrupted_in_words(interruption(home)), headphones=headphones_in_words(plugged(home)))
    hardware = settings(udid) if state == "Booted" else None
    if hardware and "sim_volume" in hardware:
        result["volume"] = hardware["sim_volume"]
    if hardware and "sim_ringer_state" in hardware:
        result["silent"] = "off" if hardware["sim_ringer_state"] else "on"
    if verb == "show":
        result["libraryInApps"] = linked(udid)
    return result


# The probe, with no device.

def tone_file(path, frequency, seconds=1.0, rate=44100, channels=2, peak=0.5):
    """A WAV file of a tone, 16-bit, in another rate and channel count than the library's, so that the conversion is
    tried as well."""
    frames = int(seconds * rate)
    values = array.array("h", (int(peak * 32767 * math.sin(2 * math.pi * frequency * i / rate)) for i in range(frames) for _ in range(channels)))
    if sys.byteorder != "little":
        values.byteswap()
    body = values.tobytes()
    header = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(body), b"WAVE", b"fmt ", 16, 1, channels, rate, rate * channels * 2, channels * 2, 16,
                         b"data", len(body))
    pathlib.Path(path).write_bytes(header + body)
    return pathlib.Path(path)


def heard_as(came, frequency=None, level=None, within=1.5, tonal=None):
    """Whether a measurement of the probe or the fixture is what was set: the frequency within 1 %, the RMS level within
    `within` dB, and tonal (or not) as asked."""
    if not isinstance(came, dict) or "error" in came:
        return False
    if frequency is not None and abs((came.get("frequency") or 0) - frequency) > max(frequency * 0.01, 2):
        return False
    if level is not None and abs(came.get("level", -200) - level) > within:
        return False
    if tonal is True and came.get("tonal", 0) < 0.5:
        return False
    if tonal is False and came.get("tonal", 1) >= 0.5:
        return False
    return True


def probe(label, build_label):
    """The probe tool against the Simulator runtime as an ordinary process, with the library in it, and what is heard in
    a folder that ATTRAPP_AUDIO names."""
    sys.path.insert(0, str(HERE / "audit"))
    import ask_uikit                                 # what a process needs to find the runtime's frameworks
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    built = ROOT / "build" / f"audio-{build_label}"
    assert (built / LIBRARY).exists() and (built / "probe").exists(), f"build/audio-{build_label} has no library and probe; run `build` first"
    home = out / "audio"
    environment = dict(ask_uikit.environment(out), DYLD_INSERT_LIBRARIES=str(built / LIBRARY), ATTRAPP_AUDIO=str(home))
    result = dict(label=label, library=f"build/audio-{build_label}", rounds=[], checks=[])

    def check(what, passed, saw):
        result["checks"].append(dict(what=what, passed=bool(passed), saw=saw))
        say(("ok   " if passed else "FAIL ") + what + ("" if passed else f": {json.dumps(saw)[:400]}"))

    def hear(*words):
        _, value = parse(["hear", *words])
        hear_now = placed(value, home, time.time())
        keep(home, None if hear_now["kind"] == "silence" else hear_now)
        return hear_now

    tool = None
    try:
        hear("tone", "440", "-12")
        errors = open(out / "probe-stderr.txt", "w")
        tool = subprocess.Popen([str(built / "probe"), "all", "1.5", str(out / "recorded.caf")], env=environment, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=errors, text=True)
        first = json.loads(tool.stdout.readline())
        result["rounds"].append(dict(name="lookups", came=first))
        check("the library is in the probe", first.get("library") is True, first)
        session = json.loads(tool.stdout.readline())
        result["rounds"].append(dict(name="session", came=session))
        check("AVAudioSession takes PlayAndRecord and is active, with an input", session["session"].get("active") and session["session"].get("inputAvailable"),
              session)
        # A tone's RMS is 3 dB below its peak.
        for way in ("engine", "recorder", "queue"):
            came = json.loads(tool.stdout.readline())
            result["rounds"].append(dict(name=f"tone 440 -12, {way}", came=came))
            check(f"{way}: hears the tone of 440 Hz at -15 dB RMS", heard_as(came.get(way), 440, -15.0, tonal=True), came)

        def ask(name, line, *words):
            if words:
                result["rounds"].append(dict(name=f"set {' '.join(words)}", hear=hear(*words)))
            tool.stdin.write(line + "\n")
            tool.stdin.flush()
            came = json.loads(tool.stdout.readline())
            result["rounds"].append(dict(name=name, came=came))
            return came

        came = ask("noise -20", "engine", "noise", "-20")
        check("noise -20: heard at -20 dB RMS, not tonal", heard_as(came["engine"], None, -20.0, tonal=False), came)
        came = ask("silence", "engine", "silence")
        check("silence: nothing", came["engine"].get("level", 0) <= -100, came)
        made = tone_file(out / "tone-523.wav", 523.25, seconds=2.0)
        came = ask("a file: 523.25 Hz, 44.1 kHz stereo 16-bit", "queue", "file", str(made))
        check("file: heard through the conversion to 48 kHz mono, its pitch kept", heard_as(came["queue"], 523.25, -9.0, within=2.0, tonal=True), came)
        came = ask("said", "recorder", "say", "The quick brown fox jumps over the lazy dog.")
        voiced = came["recorder"]
        # A voice's vowels can be nearly tonal over a fifth of a second (0.45 in audio-2): not a tone is less than 0.8.
        check("say: a sentence heard, louder than -40 dB and not a tone", voiced.get("level", -200) > -40 and voiced.get("tonal", 1) < 0.8, came)
        # A change while it listens: the engine for three seconds, the tone changed after the first.
        hear("tone", "440", "-12")
        tool.stdin.write("engine 3\n")
        tool.stdin.flush()
        time.sleep(1.0)                              # a moment into the listening, not a wait for a condition
        result["rounds"].append(dict(name="changed while listening", hear=hear("tone", "880", "-6")))
        came = json.loads(tool.stdout.readline())
        result["rounds"].append(dict(name="tone 440 then 880, engine 3 s", came=came))
        check("a change while listening is heard: the middle of three seconds is 880 Hz", heard_as(came["engine"], 880, None, tonal=True), came)
        # Played: a tone of 660 Hz at -6 dB peak through AVAudioPlayer, kept as a file.
        hear("silence")
        before = set(recordings(home))
        came = ask("play 660", "play 660")
        check("AVAudioPlayer plays", came["play"].get("playing") is True, came)
        until(lambda: [path for path in recordings(home) if path not in before] and
              time.time() - [path for path in recordings(home) if path not in before][-1].stat().st_mtime > 1.5, 20)
        kept = [path for path in recordings(home) if path not in before]
        described = describe(kept[-1]) if kept else None
        result["played"] = described
        check("what was played is kept: a second of 660 Hz", bool(described) and described.get("sound")
              and abs((described.get("mainPitch") or 0) - 660) < 3 and 0.9 <= described["sound"]["toSecond"] - described["sound"]["fromSecond"] <= 1.2,
              described)
        # An interruption, as `interrupt` and `interrupt end --resume` set it, while an AVAudioPlayer, an AVAudioEngine, an
        # AVAudioRecorder and an AVPlayer run.
        interrupt(home, dict(interrupted=False))         # what an earlier probe left, gone before the probe looks
        before = set(recordings(home))
        tool.stdin.write("interruption\n")
        tool.stdin.flush()
        ready = json.loads(tool.stdout.readline())["interruption"]["ready"]
        result["rounds"].append(dict(name="interruption: ready", came=ready))
        check("an AVAudioPlayer, an AVAudioEngine, an AVAudioRecorder and an AVPlayer run, the session active",
              ready["playerPlays"] and ready["engineRuns"] and ready["recorderRecords"] and ready["sessionActive"]
              and ready.get("avPlayerRate") == 1 and ready.get("avPlayerStatus") == 2, ready)
        began_at = time.time()
        interrupt(home, parse(["interrupt"])[1])
        said = json.loads(tool.stdout.readline())["interruption"]
        began = said["began"]
        result["rounds"].append(dict(name="interruption: began", came=said))
        told = began["told"]
        check("interrupted: the player, the engine and the recorder stopped, the session inactive",
              not (began["playerPlays"] or began["engineRuns"] or began["recorderRecords"] or began["sessionActive"]), began)
        check("told AVAudioSessionInterruptionNotification began, reason 0, from the session, not on the main thread",
              any(line.startswith("interruption began, reason 0, options none, on the main thread 0, from the session 1") for line in told), told)
        check("the player's and the recorder's delegates told it began", "player's delegate: began" in told and "recorder's delegate: began" in told, told)
        check("the AVPlayer paused, and said its rate changed because the audio session was interrupted",
              began.get("avPlayerRate") == 0 and began.get("avPlayerStatus") == 0 and "AVPlayer's rate 0.0, reason AudioSessionInterrupted" in told,
              began)
        check("told iOS 27's AVAudioSessionDidBecomeInactiveNotification: the system, reason 0", "became inactive, source 2, reason 0" in told, told)
        check("asked to be active again before it ended, the app is refused with insufficient priority, and its session stays inactive",
              said.get("askedAgain") == REFUSAL, said.get("askedAgain"))
        ended_at = time.time()
        interrupt(home, parse(["interrupt", "end", "--resume"])[1])
        ended = json.loads(tool.stdout.readline())["interruption"]["ended"]
        result["rounds"].append(dict(name="interruption: ended", came=ended))
        told = ended["told"]
        check("told it ended, ShouldResume", any(line.startswith("interruption ended, reason none, options 1, on the main thread 0, from the session 1")
                                                 for line in told), told)
        check("the delegates told it ended, ShouldResume", "player's delegate: ended, options 1" in told and "recorder's delegate: ended, options 1" in told,
              told)
        check("told iOS 27's AVAudioSessionResumptionRecommendationNotification: resume", "resumption recommended 1" in told, told)
        resumed = json.loads(tool.stdout.readline())["interruption"]["resumed"]
        result["rounds"].append(dict(name="interruption: started again", came=resumed))
        check("started again by the app, all four run", resumed["playerPlays"] and resumed["engineRuns"] and resumed["recorderRecords"]
              and resumed["sessionActive"] and resumed.get("avPlayerRate") == 1, resumed)
        until(lambda: [path for path in recordings(home) if path not in before and path.stat().st_mtime > ended_at] and
              time.time() - max(path.stat().st_mtime for path in recordings(home)) > 1.5, 20)
        kept = [dict(describe(path), name=path.name, last=path.stat().st_mtime) for path in recordings(home) if path not in before]
        result["interrupted"] = kept
        check("the sound stopped when the interruption began and came again after it: the file played before ends meanwhile, "
              "and the next begins after it ended", len(kept) >= 2 and began_at < kept[0]["last"] < ended_at
              and all(each["last"] > ended_at for each in kept[1:]), kept)
        # Wired headphones, as `headphones wired` and `headphones off` set them.
        plug(home, None)                                 # what an earlier probe left, gone before the probe looks
        tool.stdin.write("route\n")
        tool.stdin.flush()
        ready = json.loads(tool.stdout.readline())["route"]["ready"]
        result["rounds"].append(dict(name="route: ready", came=ready))
        speaker = dict(outputs=[["Speaker"] * 3], inputs=[["MicrophoneBuiltIn"] * 3])
        headphones = dict(outputs=[["Headphones", "Headphones", "Wired Headphones"]], inputs=[["MicrophoneWired", "Headset Microphone", "Wired Microphone"]])
        check("the route is the runtime's own: the speaker and the built-in microphone, as their types name them", ready["route"] == speaker, ready)
        plug(home, dict(kind="wired"))
        plugged_in = json.loads(tool.stdout.readline())["route"]
        result["rounds"].append(dict(name="route: headphones in", came=plugged_in))
        check("with wired headphones in, the route is theirs and their microphone's, named as a phone names them",
              plugged_in["in"]["route"] == headphones, plugged_in)
        check("and in the category Playback only the headphones", plugged_in["read"]["Playback"]["route"] == dict(outputs=headphones["outputs"], inputs=[]),
              plugged_in)
        check("their microphone is among the inputs the app may choose, after the built-in one",
              plugged_in["in"]["available"] == speaker["inputs"] + headphones["inputs"], plugged_in)
        check("told the route changed: a new device, with the route before, from the session, not on the main thread",
              plugged_in["in"]["told"] == [dict(reason=1, onTheMainThread=False, fromTheSession=True, before=speaker)], plugged_in)
        plug(home, None)
        unplugged = json.loads(tool.stdout.readline())["route"]["out"]
        result["rounds"].append(dict(name="route: headphones out", came=unplugged))
        check("out again: the runtime's own route, and told the old device is gone, with the headphones' route before",
              unplugged["route"] == speaker and unplugged["available"] == speaker["inputs"]
              and unplugged["told"] == [dict(reason=2, onTheMainThread=False, fromTheSession=True, before=headphones)], unplugged)
        check("an AVPlayer and an AVAudioPlayer play on when the headphones come; when they go the AVPlayer is paused, its rate "
              "told with no reason of AVPlayer's, as a phone's server pauses it, and the AVAudioPlayer plays on", paused_by_route(ready, plugged_in, unplugged),
              dict(ready=ready.get("avPlayer"), plugged=plugged_in["in"].get("avPlayer"), unplugged=unplugged.get("avPlayer")))
        # Bluetooth headphones, as `headphones bluetooth` and `headphones off` set them, read in the categories, modes and
        # options that decide on a phone whether they are used: hands-free where the category records and allows it,
        # stereo where it only plays or allows that, otherwise not at all (Apple's documentation of the options).
        tool.stdin.write("bluetooth\n")
        tool.stdin.flush()
        ready = json.loads(tool.stdout.readline())["bluetooth"]["ready"]
        result["rounds"].append(dict(name="bluetooth: ready", came=ready))
        playback = dict(outputs=speaker["outputs"], inputs=[])
        stereo = [["BluetoothA2DPOutput", HEADPHONES_NAME, "02:00:00:00:00:01-tacl"]]
        hands_free = [["BluetoothHFP", HEADPHONES_NAME, "02:00:00:00:00:01-tsco"]]
        check("in Playback the runtime's own route, the speaker alone", ready["route"] == playback, ready)
        plug(home, dict(kind="bluetooth", name=HEADPHONES_NAME))
        plugged_in = json.loads(tool.stdout.readline())["bluetooth"]
        result["rounds"].append(dict(name="bluetooth: in", came=plugged_in))
        check("with Bluetooth headphones in, Playback plays to them in stereo, named as a phone names them, and the app is told "
              "a new device came, with the speaker's route before", plugged_in["in"]["route"] == dict(outputs=stereo, inputs=[])
              and plugged_in["in"]["told"] == [dict(reason=1, onTheMainThread=False, fromTheSession=True, before=playback)], plugged_in)
        wanted = {"Playback": (stereo, []), "Ambient": (stereo, []), "PlayAndRecord": (speaker["outputs"], speaker["inputs"]),
                  "PlayAndRecord A2DP": (stereo, speaker["inputs"]), "PlayAndRecord HFP": (hands_free, hands_free),
                  "PlayAndRecord HFP A2DP": (hands_free, hands_free), "PlayAndRecord VoiceChat": (hands_free, hands_free),
                  "Record HFP": ([], hands_free), "Record": ([], speaker["inputs"])}
        read = plugged_in["read"]
        wrong = {name: read.get(name, {}).get("route") for name, (outputs, inputs) in wanted.items()
                 if read.get(name, {}).get("route") != dict(outputs=outputs, inputs=inputs)}
        check("each category, mode and option has the route a phone gives it: hands-free where it records and allows it (the "
              "chat modes do by themselves), stereo where it only plays or allows that, the runtime's own route otherwise", not wrong, wrong)
        check("the hands-free microphone is among the inputs the app may choose where it is used, after the built-in one",
              read.get("PlayAndRecord HFP", {}).get("available") == speaker["inputs"] + hands_free
              and read.get("PlayAndRecord", {}).get("available") == speaker["inputs"], read)
        check("a category of the app's own is not told as a route change", plugged_in["toldMeanwhile"] == [], plugged_in)
        plug(home, None)
        unplugged = json.loads(tool.stdout.readline())["bluetooth"]["out"]
        result["rounds"].append(dict(name="bluetooth: out", came=unplugged))
        check("out again: the speaker, and told the old device is gone, with the headphones' route before", unplugged["route"] == playback
              and unplugged["told"] == [dict(reason=2, onTheMainThread=False, fromTheSession=True, before=dict(outputs=stereo, inputs=[]))],
              unplugged)
        check("Bluetooth too: the AVPlayer paused when they go and not when they come, the AVAudioPlayer never",
              paused_by_route(ready, plugged_in, unplugged),
              dict(ready=ready.get("avPlayer"), plugged=plugged_in["in"].get("avPlayer"), unplugged=unplugged.get("avPlayer")))
        tool.stdin.close()
        tool.wait(timeout=30)
        tool = None
        # An app opened with wired headphones in, which asks for its session at once: its route begins with them, and it
        # is told nothing of them, as on a phone.
        plug(home, dict(kind="wired"))
        opened = subprocess.run([str(built / "probe"), "opened"], env=environment, capture_output=True, text=True, timeout=120)
        plug(home, None)
        came = next((line["opened"] for line in (json.loads(each) for each in opened.stdout.splitlines() if each.startswith("{"))
                     if "opened" in line), {})
        result["rounds"].append(dict(name="opened with headphones in", came=came))
        check("an app opened with wired headphones in has their route from its first question, and is told nothing of them",
              came.get("atOnce") == came.get("later") == dict(outputs=headphones["outputs"], inputs=[]) and came.get("told") == [], came)
        # An app opened during an interruption, as one opened during a call: refused its session where it does not mix with
        # others, let in where it does, and let in once the interruption has ended.
        def refused():
            asked = subprocess.run([str(built / "probe"), "refused"], env=environment, capture_output=True, text=True, timeout=120)
            return next((line["refused"] for line in (json.loads(each) for each in asked.stdout.splitlines() if each.startswith("{"))
                         if "refused" in line), {})
        interrupt(home, parse(["interrupt"])[1])
        during = refused()
        interrupt(home, parse(["interrupt", "end"])[1])
        after = refused()
        result["rounds"].append(dict(name="opened during an interruption", came=during))
        result["rounds"].append(dict(name="the same once it ended", came=after))
        check("an app opened during an interruption is refused its session in Playback, both ways, with insufficient priority",
              during.get("playback") == during.get("playbackWithOptions") == REFUSAL, during)
        check("and let in where it mixes with others: Playback with MixWithOthers, and Ambient",
              all(during.get(way, {}).get("activated") is True and during[way].get("active") is True for way in ("playbackMixed", "ambient")), during)
        check("once the interruption has ended, the same app is let in every way",
              all(after.get(way, {}).get("activated") is True for way in ("playback", "playbackWithOptions", "playbackMixed", "ambient")), after)
        # An app that only plays: the session's category Playback, two tones at once.
        before = set(recordings(home))
        played_back = subprocess.run([str(built / "probe"), "playback", "1.5"], env=environment, capture_output=True, text=True, timeout=120)
        lines = [json.loads(line) for line in played_back.stdout.splitlines() if line.startswith("{")]
        playback = next((line["playback"] for line in lines if "playback" in line), {})
        result["rounds"].append(dict(name="category Playback", came=lines))
        check("with the category Playback, AVAudioPlayer plays and AVAudioEngine runs", playback.get("playerPlays") and playback.get("engineRuns"), lines)
        until(lambda: [path for path in recordings(home) if path not in before] and
              time.time() - max(path.stat().st_mtime for path in recordings(home)) > 1.5, 20)
        made = [path for path in recordings(home) if path not in before]
        kept = [describe(path) for path in made]
        if len(made) == 1:
            rate, samples = samples_of(made[0])
            middle = samples[len(samples) // 4:len(samples) // 4 + rate // 2]
            kept[0]["tones"] = {"523.25": level_at(middle, rate, 523.25), "784": level_at(middle, rate, 784.0)}
        result["playback"] = kept
        check("and both are kept: 1.5 s of sound with both tones in it", len(kept) == 1 and kept[0].get("sound")
              and 1.3 <= kept[0]["sound"]["toSecond"] - kept[0]["sound"]["fromSecond"] <= 2.0
              and all(level > -25 for level in kept[0]["tones"].values()), kept)
        # The device's volume and silent switch, as CoreSimulatorBridge writes them into the audio settings that the
        # runtime's AudioSession reads (SIMULATOR_AUDIO_SETTINGS_PATH): here a file of the probe's own, replaced in one
        # move as the bridge replaces it. In the category Ambient the switch silences the app; the volume plays it lower.
        audio_settings = out / "audiosettings.plist"
        hardware = dict(sim_input_device_uid="BuiltInMicrophoneDevice", sim_output_device_uid="BuiltInSpeakerDevice", sim_ringer_state=1,
                        sim_volume=60)

        def as_the_bridge(**changed):
            hardware.update(changed)
            (out / "audiosettings.new").write_bytes(plistlib.dumps(hardware, fmt=plistlib.FMT_XML))
            os.replace(out / "audiosettings.new", audio_settings)

        as_the_bridge()
        before = set(recordings(home))
        ambient = subprocess.Popen([str(built / "probe"), "playback", "7", "ambient"], text=True, stdout=subprocess.PIPE, stderr=errors,
                                   env=dict(environment, SIMULATOR_AUDIO_SETTINGS_PATH=str(audio_settings)))
        lines = []
        while not any("session" in line for line in lines):
            line = ambient.stdout.readline()
            if not line:
                break
            if line.startswith("{"):
                lines.append(json.loads(line))
        started = time.time()
        time.sleep(2)                                # two seconds of sound, then the switch on for two
        as_the_bridge(sim_ringer_state=0)
        time.sleep(2)
        as_the_bridge(sim_ringer_state=1, sim_volume=30)
        switched_off = time.time()
        rest, _ = ambient.communicate(timeout=60)
        lines += [json.loads(line) for line in rest.splitlines() if line.startswith("{")]
        playback = next((line["playback"] for line in lines if "playback" in line), {})
        result["rounds"].append(dict(name="category Ambient, the silent switch and the volume", came=lines))
        until(lambda: [path for path in recordings(home) if path not in before] and
              time.time() - max(path.stat().st_mtime for path in recordings(home)) > 1.5, 20)
        made = sorted((path for path in recordings(home) if path not in before), key=lambda path: path.stat().st_birthtime)
        kept = [dict(describe(path), began=round(path.stat().st_birthtime - started, 2)) for path in made]
        result["silentSwitch"] = kept
        check("the app reads the device's volume as it changes: 0.6, then 0.3", [each[1] for each in playback.get("volumes", [])] == [0.6, 0.3],
              playback)
        check("and key-value observing of outputVolume tells it once, from 0.6 to 0.3, not on the main thread",
              [each[1:] for each in playback.get("volumeTold", [])] == [[0.6, 0.3, 0]], playback)
        check("in the category Ambient the silent switch silences it: the kept sound ends when the switch goes on, and begins "
              "again when it goes off, while the player says it plays", playback.get("playerPlays") and len(kept) == 2 and kept[0].get("sound")
              and 1.5 <= kept[0]["sound"]["toSecond"] - kept[0]["sound"]["fromSecond"] <= 2.8 and kept[1]["began"] > switched_off - started - 0.5,
              kept)
        check("at a volume of 30 it plays 6 dB lower than at 60", len(kept) == 2 and kept[0].get("sound") and kept[1].get("sound")
              and abs(kept[0]["sound"]["level"] - kept[1]["sound"]["level"] - 6.02) < 0.5, kept)
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, TypeError, ValueError, KeyError, IndexError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        if tool:
            tool.stdin.close()
            try:
                tool.wait(timeout=30)
            except subprocess.TimeoutExpired:
                tool.kill()
        result["passed"] = "stopped" not in result and bool(result["checks"]) and all(each["passed"] for each in result["checks"])
        (out / "result.json").write_text(json.dumps(result, indent=1) + "\n")
        say(f"{sum(each['passed'] for each in result['checks'])} of {len(result['checks'])} checks passed; evidence/{label}/result.json")
    return result


# The journey in the device.

def fixture_app(fixture):
    app = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products/Debug-iphonesimulator").glob("*.app"))), None)
    assert app, f"build/{fixture} has no app; run `xctest_device.py build {fixture} experiments/audio/app` first"
    return app


def container(udid, bundle):
    found = xctest.simctl("get_app_container", udid, bundle, "data", limit=60)
    if found.returncode:
        raise RuntimeError(f"{bundle} is not installed in {udid}")
    return pathlib.Path(found.stdout.strip())


def said(udid, bundle):
    """What the app wrote last, or None."""
    try:
        return json.loads((container(udid, bundle) / "Documents/audio.json").read_text())
    except (OSError, ValueError, RuntimeError):
        return None


def watch(udid, bundle, test, limit):
    """Reads the app's audio.json until `test` holds of it, or the limit: what it read last and whether it held."""
    end, last = time.time() + limit, None
    while True:
        now = said(udid, bundle)
        if now:
            last = now
            if test(now):
                return last, True
        if time.time() > end:
            return last, False
        time.sleep(0.3)


def post(udid, name):
    done = xctest.simctl("spawn", udid, "notifyutil", "-p", name, limit=60)
    if done.returncode:
        raise RuntimeError(f"notifyutil in the device exited {done.returncode}: {(done.stderr or done.stdout).strip()[:300]}")


def end(result, out, udid, began):
    try:
        xctest.simctl("shutdown", udid, limit=300)
    except subprocess.TimeoutExpired:
        result["shutdown"] = "timed out"
    xctest.leave_empty(udid)
    result["secondsUp"] = round(time.time() - began, 1)
    result["stateAtTheEnd"] = xctest.device(DEVICE)[1]
    result.setdefault("passed", False)
    (out / "result.json").write_text(json.dumps(result, indent=1, default=str) + "\n")
    say(f"{DEVICE} is {result['stateAtTheEnd']} after {result['secondsUp']} s; {'passed' if result['passed'] else 'not passed'}; "
        f"evidence/{out.name}/result.json")


def unlink_library(udid):
    link = xctest.SIMULATORS / udid / "data/Library/attrapp/insert" / LIBRARY
    if link.is_symlink():
        link.unlink()


def ways(round_, test):
    """Whether each of the app's three ways of recording heard what `test` wants."""
    return {way: test((round_ or {}).get(way)) for way in ("recorder", "engine", "queue")}


def run(label, build_label, fixture):
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"audio-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/audio-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle, executable = info["CFBundleIdentifier"], info["CFBundleExecutable"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    home = folder(udid)
    keep(home, None)
    for old in recordings(home):
        old.unlink()
    unlink_library(udid)
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid), weights={},
                  steps=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        # alerts=allow: the home-screen process answers the permission questions as a user who allows them, after 10 s.
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"

        # The library first, so that the app has it from its first instant: without it, recording is the Mac's microphone.
        result["set"] = change(udid, ["hear", "tone", "440", "-12"], library=dylib)
        assert result["set"]["library"]["inApps"].startswith("those opened"), f"the home screen takes no libraries: {result['set']['library']}"
        (container(udid, bundle) / "Documents/audio.json").unlink(missing_ok=True)
        launched = xctest.simctl("launch", udid, bundle, limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        first, seen = watch(udid, bundle, lambda s: s.get("rounds", 0) >= 1 or s.get("permission") == "denied" or s.get("library") is False, 150)
        result["atLaunch"] = first
        say("at launch:", json.dumps(first)[:600])
        assert first and first.get("library") is True, f"the app has no library: {first}"
        result["permission"] = dict(app=first.get("permission"), alerts=[detail for step, detail in xctest.tool.said(out / "home.ndjson")
                                                                          if step in ("alert shown", "alert answered")])
        assert first.get("permission") == "granted", f"the microphone was not granted: {first.get('permission')}"
        xctest.simctl("io", udid, "screenshot", str(out / "first-round.png"), limit=60)

        # Longer than a round of three recordings: a file is heard round and round with a second of silence between,
        # and a two-second file's gap fell into the queue's recording (audio-3).
        made = tone_file(out / "tone-523.wav", 523.25, seconds=15.0)
        steps = [
            ("tone 440 -12 (at launch)", None, lambda c: heard_as(c, 440, -15.0, tonal=True)),
            ("noise -20", ["hear", "noise", "-20"], lambda c: heard_as(c, None, -20.0, tonal=False)),
            ("a file: 523.25 Hz, 44.1 kHz stereo", ["hear", "file", str(made)], lambda c: heard_as(c, 523.25, -9.0, within=2.0, tonal=True)),
            ("a sentence spoken", ["hear", "say", "The quick brown fox jumps over the lazy dog."],
             lambda c: isinstance(c, dict) and c.get("level", -200) > -40 and c.get("tonal", 1) < 0.8),
            ("silence", ["hear", "silence"], lambda c: isinstance(c, dict) and c.get("level", 0) <= -100),
        ]
        for index, (meaning, words, test) in enumerate(steps):
            started = time.time()
            entry = dict(meaning=meaning, words=words)
            if words:
                entry["set"] = change(udid, words, library=dylib)["hears"]
                rounds = (said(udid, bundle) or {}).get("rounds", 0)
                post(udid, f"{NOTIFY}.listen")
                now, _ = watch(udid, bundle, lambda s: s.get("rounds", 0) > rounds and s.get("state") == "idle", 60)
            else:
                now = first
            entry["heard"] = ways(now.get("round"), test)
            entry["seen"] = all(entry["heard"].values())
            entry["round"] = now.get("round")
            entry["seconds"] = round(time.time() - started, 1)
            result["steps"].append(entry)
            say(f"{meaning}: {entry['heard']} in {entry['seconds']} s; {json.dumps(now.get('round'))[:500]}")

        # A change while the app listens: six seconds with the engine, in windows of half a second.
        change(udid, ["hear", "tone", "440", "-12"], library=dylib)
        longs = (said(udid, bundle) or {}).get("longs", 0)
        post(udid, f"{NOTIFY}.long")
        _, listening = watch(udid, bundle, lambda s: s.get("state") == "listening long" and len(s.get("windows") or []) >= 3, 40)
        changed_at = time.time()
        change(udid, ["hear", "tone", "880", "-6"], library=dylib)
        now, done = watch(udid, bundle, lambda s: s.get("longs", 0) > longs and s.get("state") == "idle", 60)
        windows = now.get("windows") or []
        frequencies = [window.get("frequency") for window in windows]
        switched = next((i for i, f in enumerate(frequencies) if f and abs(f - 880) < 9), None)
        entry = dict(meaning="440 Hz, changed to 880 Hz while the engine listens", listening=listening, frequencies=frequencies,
                     levels=[window.get("level") for window in windows], changedAtUptime=now.get("changedAtUptime"),
                     seen=bool(done and switched and all(f and abs(f - 440) < 5 for f in frequencies[:switched - 1])
                               and all(f and abs(f - 880) < 9 for f in frequencies[switched + 1:])))
        if switched is not None and now.get("longStartedAt"):
            entry["switchedAfterSeconds"] = round(now["longStartedAt"] + switched * 0.5 - changed_at, 2)
        result["steps"].append(entry)
        say(f"changed while listening: {'seen' if entry['seen'] else 'NOT seen'}; {frequencies}")

        # What the app plays, kept: AVAudioPlayer with a second of 660 Hz at -6 dB.
        change(udid, ["hear", "silence"], library=dylib)
        kept_before = set(recordings(home))
        plays = (said(udid, bundle) or {}).get("plays", 0)
        post(udid, f"{NOTIFY}.play")
        now, _ = watch(udid, bundle, lambda s: s.get("plays", 0) > plays and s.get("state") == "idle", 60)
        until(lambda: [p for p in recordings(home) if p not in kept_before] and
              time.time() - [p for p in recordings(home) if p not in kept_before][-1].stat().st_mtime > 1.5, 30)
        described = change(udid, ["played", "--last"])["played"]
        new = [p for p in recordings(home) if p not in kept_before]
        last = described[-1] if described and new else {}
        sound = last.get("sound") or {}
        entry = dict(meaning="a second of 660 Hz played with AVAudioPlayer, kept and described", app=now.get("played"), described=last,
                     seen=bool(new) and abs((last.get("mainPitch") or 0) - 660) < 3 and 0.9 <= sound.get("toSecond", 0) - sound.get("fromSecond", 0) <= 1.3)
        if new:
            shutil.copyfile(new[-1], out / new[-1].name)
        result["steps"].append(entry)
        say(f"played: {'kept' if entry['seen'] else 'NOT kept'}; {json.dumps(last)[:400]}")

        # Music as a music app plays it, interrupted as a phone call interrupts it, and the interruption ended saying
        # to resume: `attrapp audio DEVICE interrupt`, then `interrupt end --resume`.
        def told(state):
            return (state.get("music") or {}).get("told") or []

        kept_before = set(recordings(home))
        post(udid, f"{NOTIFY}.music")
        watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True, 30)
        until(lambda: [p for p in recordings(home) if p not in kept_before], 20)
        time.sleep(1.5)                              # a moment of music before the call, not a wait for a condition
        began_at = time.time()
        interrupted_as = change(udid, ["interrupt"], library=dylib)["audio"]
        watch(udid, bundle, lambda s: any(line.startswith("began") for line in told(s)), 30)
        # The sound stops: the file being written is closed, and nothing is added to it.
        until(lambda: time.time() - max((p.stat().st_mtime for p in recordings(home) if p not in kept_before), default=time.time()) > 2.0, 20)
        ended_at = time.time()
        change(udid, ["interrupt", "end", "--resume"], library=dylib)
        watch(udid, bundle, lambda s: any(line.startswith("played again") for line in told(s)), 30)
        until(lambda: [p for p in recordings(home) if p not in kept_before and p.stat().st_birthtime > ended_at], 20)
        time.sleep(1.5)                              # and a moment after it
        post(udid, f"{NOTIFY}.quiet")
        quiet, _ = watch(udid, bundle, lambda s: "stopped" in told(s), 30)
        until(lambda: time.time() - max(p.stat().st_mtime for p in recordings(home) if p not in kept_before) > 1.5, 30)
        kept = [dict(describe(p), began=round(p.stat().st_birthtime - began_at, 2), last=round(p.stat().st_mtime - began_at, 2))
                for p in recordings(home) if p not in kept_before]
        lines = told(quiet)
        # Whether the player still says it plays when the app's own observer is told depends on which of the two
        # observers runs first: AVAudioPlayer pauses itself on the same notification (audio-6 false, audio-8 true).
        wanted = ["became inactive, source 2, reason 0", "ended, should resume true", "resumption recommended 1", "played again true"]
        stopped_meanwhile = [each for each in kept if 0 < each["last"] < ended_at - began_at]
        again = [each for each in kept if each["began"] > ended_at - began_at]
        entry = dict(meaning="music with AVAudioPlayer, interrupted and resumed as a phone call does it", interrupted=interrupted_as, told=lines,
                     kept=kept, endedAfterSeconds=round(ended_at - began_at, 2),
                     seen=any(line.startswith("began, reason 0, playing ") for line in lines) and all(line in lines for line in wanted)
                     and len(stopped_meanwhile) == 1 and len(again) == 1
                     and all(abs((each.get("mainPitch") or 0) - 523.25) < 3 for each in stopped_meanwhile + again))
        result["steps"].append(entry)
        say(f"interrupted and resumed: {'seen' if entry['seen'] else 'NOT seen'}; told {lines}; kept {json.dumps(kept)[:600]}")

        # The device's volume and its silent switch, posted in the device as SpringBoard posts them: CoreSimulatorBridge
        # writes them into the device's audio settings, the app's AudioSession reads them and sets the volume it is
        # played at, and the library plays it at that volume.
        def closed(before):
            return lambda: [p for p in recordings(home) if p not in before] and \
                time.time() - max(p.stat().st_mtime for p in recordings(home) if p not in before) > 1.5

        def sample_if_stalled(answered, name):
            # An app that stopped answering is sampled before the device goes down, so that where it stands is kept.
            if not answered:
                found = subprocess.run(["/usr/bin/pgrep", "-x", executable], capture_output=True, text=True, timeout=60).stdout.split()
                for pid in found[:1]:
                    subprocess.run(["/usr/bin/sample", pid, "2", "-file", str(out / f"sample-{name}.txt")], capture_output=True, timeout=120)
                say(f"the app did not answer at {name}; sampled: {found[:1]}")

        def level_between(path, start, stop):
            rate, samples = samples_of(path)
            born = path.stat().st_birthtime
            part = samples[max(int((start - born) * rate), 0):max(int((stop - born) * rate), 0)]
            return decibels(math.sqrt(sum(value * value for value in part) / len(part))) if part else None

        result["settingsAtBoot"] = settings(udid)
        kept_before = set(recordings(home))
        post(udid, f"{NOTIFY}.music")
        watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True and "volume read 0.60" in told(s), 30)
        until(lambda: [p for p in recordings(home) if p not in kept_before], 20)
        time.sleep(2.0)
        lowered_at = time.time()
        lowered = change(udid, ["volume", "30"], library=dylib)
        watch(udid, bundle, lambda s: "volume read 0.30" in told(s), 20)
        read_at = time.time()
        time.sleep(2.0)
        raised = change(udid, ["volume", "60"], library=dylib)
        watch(udid, bundle, lambda s: told(s).count("volume read 0.60") >= 2, 20)
        post(udid, f"{NOTIFY}.quiet")
        quiet, _ = watch(udid, bundle, lambda s: "stopped" in told(s), 30)
        until(closed(kept_before), 30)
        made = [p for p in recordings(home) if p not in kept_before]
        levels = dict(at60=level_between(made[0], lowered_at - 1.5, lowered_at - 0.2), at30=level_between(made[0], read_at + 0.3, read_at + 1.7)) \
            if len(made) == 1 else {}
        lines = told(quiet)
        entry = dict(meaning="the device's volume set to 30 and back to 60 while music plays", written=[lowered.get("written"), raised.get("written")],
                     settings=[lowered.get("volume"), raised.get("volume")], told=lines, levels=levels, files=[p.name for p in made],
                     kvo=[line for line in lines if line.startswith("volume told")],
                     seen=bool(lowered.get("written") and raised.get("written") and "volume read 0.30" in lines and levels.get("at60")
                               and levels.get("at30") and abs(levels["at60"] - levels["at30"] - 6.02) < 1.0
                               and [line for line in lines if line.startswith("volume told")] == ["volume told 0.30", "volume told 0.60"]))
        result["steps"].append(entry)
        say(f"volume 30 and back: {'seen' if entry['seen'] else 'NOT seen'}; written {entry['written']}; levels {levels}; told {lines}")

        kept_before = set(recordings(home))
        post(udid, f"{NOTIFY}.ambient")
        _, answered = watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True and
                            (s.get("music") or {}).get("category") == "AVAudioSessionCategoryAmbient", 30)
        sample_if_stalled(answered, "ambient")
        until(lambda: [p for p in recordings(home) if p not in kept_before], 20)
        time.sleep(1.5)
        silenced_at = time.time()
        silenced = change(udid, ["silent", "on"], library=dylib)
        until(lambda: time.time() - max((p.stat().st_mtime for p in recordings(home) if p not in kept_before), default=time.time()) > 2.0, 20)
        meanwhile = (said(udid, bundle) or {}).get("music") or {}
        heard_at = time.time()
        unsilenced = change(udid, ["silent", "off"], library=dylib)
        until(lambda: [p for p in recordings(home) if p not in kept_before and p.stat().st_birthtime > heard_at], 20)
        time.sleep(1.5)
        post(udid, f"{NOTIFY}.quiet")
        quiet, _ = watch(udid, bundle, lambda s: "stopped" in told(s), 30)
        until(closed(kept_before), 30)
        kept = [dict(describe(p), began=round(p.stat().st_birthtime - silenced_at, 2), last=round(p.stat().st_mtime - silenced_at, 2))
                for p in sorted((p for p in recordings(home) if p not in kept_before), key=lambda p: p.stat().st_birthtime)]
        entry = dict(meaning="the silent switch on and off while music plays in the category Ambient",
                     written=[silenced.get("written"), unsilenced.get("written")], settings=[silenced.get("silent"), unsilenced.get("silent")],
                     playingWhileSilent=meanwhile.get("playing"), category=meanwhile.get("category"), told=told(quiet), kept=kept,
                     onForSeconds=round(heard_at - silenced_at, 2),
                     seen=bool(silenced.get("written") and unsilenced.get("written") and meanwhile.get("playing") is True and len(kept) == 2
                               and kept[0]["last"] < heard_at - silenced_at and kept[1]["began"] > heard_at - silenced_at))
        result["steps"].append(entry)
        say(f"silent on and off: {'seen' if entry['seen'] else 'NOT seen'}; written {entry['written']}; kept {json.dumps(kept)[:500]}")

        # Music with AVPlayer, as a video or podcast app plays it, interrupted the same way. A phone's player pauses
        # itself and says why: its rate changed because the audio session was interrupted.
        kept_before = set(recordings(home))
        post(udid, f"{NOTIFY}.stream")
        _, answered = watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True and
                            (s.get("music") or {}).get("player") == "AVPlayer", 30)
        sample_if_stalled(answered, "stream")
        until(lambda: [p for p in recordings(home) if p not in kept_before], 20)
        time.sleep(1.5)                              # a moment of music before the call, not a wait for a condition
        began_at = time.time()
        change(udid, ["interrupt"], library=dylib)
        watch(udid, bundle, lambda s: any(line.startswith("began") for line in told(s)), 30)
        until(lambda: time.time() - max((p.stat().st_mtime for p in recordings(home) if p not in kept_before), default=time.time()) > 2.0, 20)
        ended_at = time.time()
        change(udid, ["interrupt", "end", "--resume"], library=dylib)
        watch(udid, bundle, lambda s: any(line.startswith("played again") for line in told(s)), 30)
        until(lambda: [p for p in recordings(home) if p not in kept_before and p.stat().st_birthtime > ended_at], 20)
        time.sleep(1.5)                              # and a moment after it
        post(udid, f"{NOTIFY}.quiet")
        quiet, _ = watch(udid, bundle, lambda s: "stopped" in told(s), 30)
        until(closed(kept_before), 30)
        kept = [dict(describe(p), began=round(p.stat().st_birthtime - began_at, 2), last=round(p.stat().st_mtime - began_at, 2))
                for p in sorted((p for p in recordings(home) if p not in kept_before), key=lambda p: p.stat().st_birthtime)]
        lines = told(quiet)
        wanted = ["rate 0.0, reason AudioSessionInterrupted", "ended, should resume true", "played again true"]
        stopped_meanwhile = [each for each in kept if 0 < each["last"] < ended_at - began_at]
        again = [each for each in kept if each["began"] > ended_at - began_at]
        entry = dict(meaning="music with AVPlayer, interrupted and resumed as a phone call does it", told=lines, kept=kept,
                     endedAfterSeconds=round(ended_at - began_at, 2),
                     seen=any(line.startswith("began, reason 0, playing ") for line in lines) and all(line in lines for line in wanted)
                     and len(stopped_meanwhile) == 1 and len(again) == 1
                     and all(abs((each.get("mainPitch") or 0) - 523.25) < 3 for each in stopped_meanwhile + again))
        result["steps"].append(entry)
        say(f"AVPlayer interrupted and resumed: {'seen' if entry['seen'] else 'NOT seen'}; told {lines}; kept {json.dumps(kept)[:500]}")

        # Wired headphones in and out while music plays, as `headphones on` and `headphones off` set them: the app is told
        # that the route changed each time, and pauses its music when they go, as music apps do.
        kept_before = set(recordings(home))
        post(udid, f"{NOTIFY}.music")
        _, answered = watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True and
                            (s.get("music") or {}).get("player") == "AVAudioPlayer", 30)
        sample_if_stalled(answered, "headphones")
        until(lambda: [p for p in recordings(home) if p not in kept_before], 20)
        time.sleep(1.0)                              # a moment of music first, not a wait for a condition
        plugged_in = change(udid, ["headphones", "wired"], library=dylib)
        watch(udid, bundle, lambda s: any(line.startswith("route changed, reason 1") for line in told(s)), 30)
        time.sleep(1.0)                              # a moment of music with them in
        unplugged_at = time.time()
        unplugged = change(udid, ["headphones", "off"], library=dylib)
        watch(udid, bundle, lambda s: "paused: the headphones went" in told(s), 30)
        until(closed(kept_before), 30)
        post(udid, f"{NOTIFY}.quiet")
        quiet, _ = watch(udid, bundle, lambda s: "stopped" in told(s), 30)
        kept = [dict(describe(p), began=round(p.stat().st_birthtime - unplugged_at, 2), last=round(p.stat().st_mtime - unplugged_at, 2))
                for p in sorted((p for p in recordings(home) if p not in kept_before), key=lambda p: p.stat().st_birthtime)]
        lines = told(quiet)
        wanted = ["route changed, reason 1, out Headphones, was Speaker", "route changed, reason 2, out Speaker, was Headphones",
                  "paused: the headphones went"]
        entry = dict(meaning="wired headphones in and out while music plays: the app told each time, and pausing when they went",
                     said=[plugged_in.get("headphones"), unplugged.get("headphones")], told=lines, kept=kept,
                     seen=plugged_in.get("headphones") == "wired" and unplugged.get("headphones") == "out" and all(line in lines for line in wanted)
                     and len(kept) == 1 and kept[0]["began"] < -1.0 and 0 < kept[0]["last"] < 1.5
                     and abs((kept[0].get("mainPitch") or 0) - 523.25) < 3)
        result["steps"].append(entry)
        say(f"headphones in and out: {'seen' if entry['seen'] else 'NOT seen'}; told {lines}; kept {json.dumps(kept)[:400]}")

        # The same with AVPlayer, as a video or podcast app plays: when they go, a phone's server pauses the player itself,
        # and AVPlayer says its rate changed with no reason (FigPlayer's StopForRouteChange), not when they come.
        kept_before = set(recordings(home))
        post(udid, f"{NOTIFY}.stream")
        _, answered = watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True and
                            (s.get("music") or {}).get("player") == "AVPlayer", 30)
        sample_if_stalled(answered, "stream on headphones")
        until(lambda: [p for p in recordings(home) if p not in kept_before], 20)
        time.sleep(1.0)                              # a moment of music first, not a wait for a condition
        plugged_in = change(udid, ["headphones", "wired"], library=dylib)
        watch(udid, bundle, lambda s: any(line.startswith("route changed, reason 1") for line in told(s)), 30)
        time.sleep(1.0)                              # a moment of music with them in
        unplugged_at = time.time()
        unplugged = change(udid, ["headphones", "off"], library=dylib)
        watch(udid, bundle, lambda s: "paused: the headphones went" in told(s), 30)
        until(closed(kept_before), 30)
        post(udid, f"{NOTIFY}.quiet")
        quiet, _ = watch(udid, bundle, lambda s: "stopped" in told(s), 30)
        kept = [dict(describe(p), began=round(p.stat().st_birthtime - unplugged_at, 2), last=round(p.stat().st_mtime - unplugged_at, 2))
                for p in sorted((p for p in recordings(home) if p not in kept_before), key=lambda p: p.stat().st_birthtime)]
        lines = told(quiet)
        came, went = "route changed, reason 1, out Headphones, was Speaker", "route changed, reason 2, out Speaker, was Headphones"
        paused = [at for at, line in enumerate(lines) if line == "rate 0.0, reason none"]
        entry = dict(meaning="wired headphones in and out while AVPlayer plays: paused by the server when they went, its rate told "
                             "with no reason, and not when they came",
                     said=[plugged_in.get("headphones"), unplugged.get("headphones")], told=lines, kept=kept,
                     seen=plugged_in.get("headphones") == "wired" and unplugged.get("headphones") == "out" and came in lines
                     and went in lines and "paused: the headphones went" in lines and len(paused) == 1 and paused[0] > lines.index(came)
                     and len(kept) == 1 and kept[0]["began"] < -1.0 and 0 < kept[0]["last"] < 1.5
                     and abs((kept[0].get("mainPitch") or 0) - 523.25) < 3)
        result["steps"].append(entry)
        say(f"AVPlayer on headphones in and out: {'seen' if entry['seen'] else 'NOT seen'}; told {lines}; kept {json.dumps(kept)[:400]}")

        # Bluetooth headphones in and out while a game's music plays in Ambient, which a phone plays to them in stereo:
        # told each time, and paused when they went.
        kept_before = set(recordings(home))
        post(udid, f"{NOTIFY}.ambient")
        _, answered = watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True and
                            (s.get("music") or {}).get("category") == "AVAudioSessionCategoryAmbient", 30)
        sample_if_stalled(answered, "bluetooth")
        until(lambda: [p for p in recordings(home) if p not in kept_before], 20)
        time.sleep(1.0)                              # a moment of music first, not a wait for a condition
        plugged_in = change(udid, ["headphones", "bluetooth"], library=dylib)
        watch(udid, bundle, lambda s: any(line.startswith("route changed, reason 1") for line in told(s)), 30)
        time.sleep(1.0)                              # a moment of music with them in
        unplugged_at = time.time()
        unplugged = change(udid, ["headphones", "off"], library=dylib)
        watch(udid, bundle, lambda s: "paused: the headphones went" in told(s), 30)
        until(closed(kept_before), 30)
        post(udid, f"{NOTIFY}.quiet")
        quiet, _ = watch(udid, bundle, lambda s: "stopped" in told(s), 30)
        kept = [dict(describe(p), began=round(p.stat().st_birthtime - unplugged_at, 2), last=round(p.stat().st_mtime - unplugged_at, 2))
                for p in sorted((p for p in recordings(home) if p not in kept_before), key=lambda p: p.stat().st_birthtime)]
        lines = told(quiet)
        wanted = ["route changed, reason 1, out BluetoothA2DPOutput, was Speaker", "route changed, reason 2, out Speaker, was BluetoothA2DPOutput",
                  "paused: the headphones went"]
        entry = dict(meaning="Bluetooth headphones in and out while music plays in Ambient: stereo, the app told each time, and pausing "
                             "when they went", said=[plugged_in.get("headphones"), unplugged.get("headphones")], told=lines, kept=kept,
                     seen=plugged_in.get("headphones") == f"Bluetooth, {HEADPHONES_NAME}" and unplugged.get("headphones") == "out"
                     and all(line in lines for line in wanted) and len(kept) == 1 and kept[0]["began"] < -1.0 and 0 < kept[0]["last"] < 1.5)
        result["steps"].append(entry)
        say(f"Bluetooth headphones in and out: {'seen' if entry['seen'] else 'NOT seen'}; told {lines}; kept {json.dumps(kept)[:400]}")
        # A ring, as an app that finds a phone for a watch rings it: in the background, behind another app, it turns the
        # device's volume up to full with MPVolumeView's slider, plays three seconds of 1318.5 Hz at -6 dB and puts the
        # volume back with the slider. On a phone the server lets the slider set the device's volume; here the library
        # does, through SpringBoard's state, which CoreSimulatorBridge writes into the device's audio settings. An app
        # behind another one is suspended within a second or two, on a phone and in the lab's device (T76): the app that
        # finds a phone is woken there by the watch's Bluetooth, and Ears begins a background task before it goes behind
        # the other app, as an app with something to finish does (.stay), which it ends once it has rung.
        post(udid, f"{NOTIFY}.stay")
        watch(udid, bundle, lambda state: (state.get("stay") or {}).get("began") is True, 20)
        other = xctest.simctl("install", udid, str(ROOT / "build/simctl-probe-sim-2/SimulacrumProbe.app"), limit=300)
        other = other if other.returncode else xctest.simctl("launch", udid, "dev.scratch.simulacrum.probe", limit=120)
        time.sleep(2.0)                              # a moment for Ears to be told it went to the background
        volume_before = (settings(udid) or {}).get("sim_volume")
        kept_before = set(recordings(home))
        rung_at = time.time()
        post(udid, f"{NOTIFY}.ring")
        written_volumes = []

        def ringing(state):
            written_volumes.append([round(time.time() - rung_at, 2), (settings(udid) or {}).get("sim_volume")])
            return "volumeAfter" in (state.get("ring") or {})
        last, _ = watch(udid, bundle, ringing, 40)
        until(closed(kept_before), 30)
        rang = (last or {}).get("ring") or {}
        stay = (said(udid, bundle) or {}).get("stay") or {}
        made = sorted((p for p in recordings(home) if p not in kept_before), key=lambda p: p.stat().st_birthtime)
        kept = [dict(describe(p), began=round(p.stat().st_birthtime - rung_at, 2), last=round(p.stat().st_mtime - rung_at, 2)) for p in made]
        at60 = next((entry["levels"]["at60"] for entry in result["steps"] if isinstance(entry.get("levels"), dict) and "at60" in entry["levels"]), None)
        loudest = level_between(made[0], rung_at + 1.2, rung_at + 2.4) if made else None
        expected = round(at60 + 20 * math.log10(0.5 / 0.25) + 20 * math.log10(1 / 0.6), 2) if at60 is not None else None
        volume_was = volume_before / 100 if isinstance(volume_before, (int, float)) else None
        entry = dict(meaning="a ring in the background: the volume turned up to full with MPVolumeView's slider, a tone played, the "
                             "volume put back, in a background task that the ring ends", other=other.returncode, volumeBefore=volume_before,
                     rang=rang, stay=stay, written=written_volumes, kept=kept, level=loudest, expected=expected,
                     seen=other.returncode == 0 and rang.get("applicationState") == "background" and rang.get("slider") is True
                     and stay.get("began") is True and stay.get("ended") == "rung"
                     and rang.get("activated") is True and rang.get("started") is True and rang.get("finished") is True
                     and volume_was is not None and abs((rang.get("kept") or -1) - volume_was) < 0.011
                     and abs((rang.get("volumeWhileRinging") or 0) - 1.0) < 0.011 and abs((rang.get("volumeAfter") or -1) - volume_was) < 0.011
                     and [100] == sorted({volume for _, volume in written_volumes} - {volume_before})
                     and written_volumes[-1][1] == volume_before
                     and len(kept) == 1 and abs((kept[0].get("mainPitch") or 0) - 1318.5) < 5
                     and loudest is not None and expected is not None and abs(loudest - expected) < 1.5)
        result["steps"].append(entry)
        say(f"a ring in the background: {'seen' if entry['seen'] else 'NOT seen'}; rang {json.dumps(rang)[:400]}; written "
            f"{written_volumes[:3]}…{written_volumes[-2:]}; level {loudest} where {expected} was expected; kept {json.dumps(kept)[:300]}")
        xctest.simctl("io", udid, "screenshot", str(out / "at-the-end.png"), limit=60)

        result["weights"]["withTheApp"] = xctest.weight(udid, before)
        result["audioSettings"] = (said(udid, bundle) or {}).get("environment")
        logged = xctest.simctl("spawn", udid, "log", "show", "--last", f"{int((time.time() - began) / 60) + 2}m", "--style", "compact",
                               "--predicate", f'process == "{executable}" OR process == "tccd"', limit=600)
        (out / "app-log.txt").write_text(logged.stdout[-20_000_000:])
        result["libraryInTheApp"] = f"attrapp-audio: in {bundle}" in logged.stdout
        result["passed"] = all(entry["seen"] for entry in result["steps"])
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        keep(home, None)
        (home / SESSION).unlink(missing_ok=True)
        end(result, out, udid, began)
    return result


def tests(label, build_label, fixture):
    """The fixture's UI tests with a tone of 440 Hz set to be heard, as `attrapp audio DEVICE hear tone 440` sets it, which
    also puts the library where the device's home-screen process puts it into the app XCTest opens. The tests read the
    app's own labels; nothing here hands the app anything."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"audio-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/audio-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    xctestrun = next(iter(sorted((ROOT / "build" / fixture / "DerivedData/Build/Products").glob("*.xctestrun"))), None)
    assert xctestrun, f"build/{fixture} has nothing built for testing"
    bundle = plistlib.loads((app / "Info.plist").read_bytes())["CFBundleIdentifier"]
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    home = folder(udid)
    keep(home, None)
    unlink_library(udid)
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid),
                  weights={}, tests=[])
    before, began = set(xctest.tool.processes()), time.time()
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
        result["weights"]["afterBoot"] = xctest.weight(udid, before)
        installed = xctest.simctl("install", udid, str(app), limit=300)
        assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        result["set"] = change(udid, ["hear", "tone", "440", "-12"], library=dylib)
        assert result["set"]["library"]["inApps"].startswith("those opened"), f"the home screen takes no libraries: {result['set']['library']}"
        watcher = xctest.Watch(udid, before, xctest.HEAVIEST["empty"])
        watcher.start()
        outcome = xctest.xcodebuild(out, "ui", xctestrun, udid, 420, watcher)
        watcher.stop()
        outcome["heaviestDuring"] = watcher.heaviest
        result["tests"].append(outcome)
        say(f"ui: {outcome['verdict']} in {outcome['seconds']} s; {[(case['test'].split()[-1], case['result']) for case in outcome['cases']]}; "
            f"heaviest {watcher.heaviest and watcher.heaviest['megabytesInTheDevice']} MB")
        if (out / "ui.xcresult").exists():
            subprocess.run(["/usr/bin/xcrun", "xcresulttool", "export", "attachments", "--path", str(out / "ui.xcresult"),
                            "--output-path", str(out / "attachments")], capture_output=True, timeout=300)
        result["permission"] = [detail for step, detail in xctest.tool.said(out / "home.ndjson") if step in ("alert shown", "alert answered")]
        result["appSaid"] = said(udid, bundle)
        result["passed"] = (outcome["verdict"] == "succeeded" and len(outcome["cases"]) == 2
                            and all(case["result"] == "passed" for case in outcome["cases"]))
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        keep(home, None)
        end(result, out, udid, began)
    return result


# What RunningBoard says when it leaves an app it calculated suspended running: its own rule for a process in a
# Simulator, where no audio server takes an assertion for an app that plays (the runtime's RunningBoard.framework).
SUSPEND_IGNORED = "Ignoring suspend because this process is simulated and has background audio capabilities"
LIBPROC = ctypes.CDLL("/usr/lib/libproc.dylib")


def decided(text, bundle):
    """What RunningBoard decided of the app of `bundle`, from the device's log as ndjson: [{at, state, role}] where its
    calculated state changed, and [{at, said}] where it suspended the task, macOS refused that, or it ignored the
    suspend for a process with background audio."""
    found, last = [], None
    for line in text.splitlines():
        try:
            entry = json.loads(line)
            at = datetime.datetime.strptime(entry.get("timestamp") or "", "%Y-%m-%d %H:%M:%S.%f%z").timestamp()
        except ValueError:
            continue
        message = entry.get("eventMessage") or ""
        calculated = re.search(r"Calculated state for app<" + re.escape(bundle) + r"[^>]*>: (\S+) \(role: (\w+)\)", message)
        if calculated:
            if calculated.groups() != last:
                found.append(dict(at=at, state=calculated[1], role=calculated[2]))
                last = calculated.groups()
        elif SUSPEND_IGNORED in message:
            found.append(dict(at=at, said="suspend ignored"))
        elif "Suspending task" in message:
            found.append(dict(at=at, said="suspending"))
        elif "pid_suspend() failed" in message:
            found.append(dict(at=at, said="pid_suspend refused"))
    return found


def byte_rate(path):
    """A WAV file's bytes a second, from its format chunk, or None."""
    head = pathlib.Path(path).read_bytes()[:512]
    at = head.find(b"fmt ")
    return struct.unpack_from("<I", head, at + 16)[0] if at >= 0 and len(head) >= at + 20 else None


def priority(pid):
    """The process's scheduling priority in the Mac's kernel (pti_priority): 31 for an app in front, 4 in the band
    RunningBoard gives one in the background; None once it is gone."""
    task = ctypes.create_string_buffer(96)
    return int.from_bytes(task.raw[92:96], "little", signed=True) if LIBPROC.proc_pidinfo(pid, 4, 0, task, 96) == 96 else None


def home_said(path):
    """What the device's home-screen process wrote into its record at PATH (xctest_device.boot_empty's), with Unix times."""
    found = []
    try:
        with open(path, "rb") as record:
            for line in record.read().decode(errors="replace").splitlines():
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("at"), (int, float)):
                    found.append(dict(entry, at=entry["at"] + 978307200))     # CFAbsoluteTime, from 2001
    except OSError:
        pass
    return found


def background(label, build_label, fixture):
    """An app with the audio background mode in the background, playing and then not (T74, T76), as on a phone: kept
    running while it plays by the audio server's assertion, which the library holds in CoreAudio's place, and frozen
    once it has stopped, which the lab's home-screen process carries out where RunningBoard in a Simulator does not
    (`audio-frozen-1` was before both)."""
    out = ROOT / "evidence" / label
    out.mkdir(parents=True)                          # a label is used once
    dylib = ROOT / "build" / f"audio-{build_label}" / LIBRARY
    assert dylib.exists(), f"build/audio-{build_label} has no {LIBRARY}; run `build` first"
    app = fixture_app(fixture)
    info = plistlib.loads((app / "Info.plist").read_bytes())
    bundle = info["CFBundleIdentifier"]
    assert "audio" in (info.get("UIBackgroundModes") or []), f"{app.name} has no audio background mode"
    udid, state = xctest.device(DEVICE)
    assert state == "Shutdown", f"{DEVICE} is {state}; shut it down first"
    home = folder(udid)
    keep(home, None)
    for old in recordings(home):
        old.unlink()
    unlink_library(udid)
    result = dict(label=label, library=str(dylib.relative_to(ROOT)), fixture=fixture, app=bundle, device=dict(name=DEVICE, udid=udid),
                  samples=[], marks={}, checks={})
    began = time.time()

    def sample(phase, pid):
        kept, cpu = (recordings(home) or [None])[-1], xctest.tool.processor_seconds(pid)
        entry = dict(phase=phase, at=round(time.time() - began, 2), priority=priority(pid), cpu=None if cpu is None else round(cpu, 3),
                     bytes=kept.stat().st_size if kept else 0)
        result["samples"].append(entry)
        return entry

    def watched(phase, pid, seconds):
        first = sample(phase, pid)
        end = time.time() + seconds
        while time.time() < end:
            time.sleep(0.5)
            last = sample(phase, pid)
        say(f"{phase}: {round(last['at'] - first['at'], 1)} s, the kept sound {first['bytes']} to {last['bytes']} bytes, processor "
            f"{first['cpu']} to {last['cpu']} s, priority {first['priority']} to {last['priority']}")
        return first, last

    def check(name, passed, detail):
        result["checks"][name] = dict(passed=bool(passed), detail=detail)
        say(f"{'ok' if passed else 'NOT'}: {name}; {json.dumps(detail, default=str)[:300]}")
    try:
        xctest.boot_empty(udid, list(xctest.TEST_JOBS), out, alerts="allow")
        for each in (app, ROOT / "build/simctl-probe-sim-2/SimulacrumProbe.app"):
            installed = xctest.simctl("install", udid, str(each), limit=300)
            assert installed.returncode == 0, f"install exited {installed.returncode}: {installed.stderr.strip()[:300]}"
        result["set"] = change(udid, ["hear", "tone", "440", "-12"], library=dylib)["hears"]
        (container(udid, bundle) / "Documents/audio.json").unlink(missing_ok=True)
        launched = xctest.simctl("launch", udid, bundle, "-music", "YES", limit=120)
        assert launched.returncode == 0, f"launch exited {launched.returncode}: {launched.stderr.strip()[:300]}"
        pid = result["pid"] = int(launched.stdout.strip().rsplit(" ", 1)[-1])
        now, playing = watch(udid, bundle, lambda s: (s.get("music") or {}).get("playing") is True, 90)
        assert playing, f"the app plays no music: {json.dumps(now)[:400]}"
        front = watched("playing in front", pid, 3)
        other = xctest.simctl("launch", udid, "dev.scratch.simulacrum.probe", limit=120)
        assert other.returncode == 0, f"the probe app's launch exited {other.returncode}: {other.stderr.strip()[:300]}"
        result["marks"]["background"] = round(time.time() - began, 2)
        behind = watched("playing in the background", pid, 40)
        result["marks"]["quiet"] = round(time.time() - began, 2)
        post(udid, f"{NOTIFY}.quiet")
        quiet = watched("quiet in the background", pid, 20)
        result["said"] = said(udid, bundle)
        shown = xctest.simctl("spawn", udid, "log", "show", "--start", time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(began - 2)),
                              "--style", "ndjson", "--predicate", f'process == "runningboardd" AND eventMessage CONTAINS "{bundle}"', limit=600)
        (out / "runningboard.ndjson").write_text(shown.stdout[-20_000_000:])
        result["runningboard"] = [dict(each, at=round(each["at"] - began, 2)) for each in decided(shown.stdout, bundle)]
        went, stopped_at = result["marks"]["background"], result["marks"]["quiet"]
        states = [each for each in result["runningboard"] if "state" in each]
        held = [line for line in shown.stdout.splitlines() if "attrapp audio: MediaPlayback" in line and "Acquiring assertion" in line]
        check("while it played in the background RunningBoard kept it running, as on a phone: the audio server's assertion, held "
              "by the library in CoreAudio's place",
              held and not any(each["state"].startswith("running-suspended") and went <= each["at"] < stopped_at for each in states),
              dict(assertions=len(held), states=[each for each in states if went - 1 <= each["at"] < stopped_at]))
        suspended = next((each["at"] for each in states if each["state"].startswith("running-suspended") and each["at"] >= stopped_at), None)
        result["home"] = [dict(each, at=round(each["at"] - began, 2)) for each in home_said(out / "home.ndjson")
                          if each.get("step") in ("frozen", "thawed") and (each.get("detail") or {}).get("pid") == pid]
        frozen = next((each["at"] for each in result["home"] if each["step"] == "frozen" and each["detail"].get("done")), None)
        check("once it had stopped RunningBoard calculated it suspended and the lab's home-screen process froze it, as a phone's "
              "RunningBoard does (in a Simulator RunningBoard skips a process with background audio)",
              suspended is not None and suspended - stopped_at < 8 and frozen is not None and frozen >= suspended - 0.5,
              dict(suspendedAfter=None if suspended is None else round(suspended - stopped_at, 2),
                   frozenAfter=None if frozen is None else round(frozen - stopped_at, 2), home=result["home"]))
        rate = byte_rate(recordings(home)[-1]) if recordings(home) else None
        grew = (behind[1]["bytes"] - behind[0]["bytes"]) / rate if rate else 0
        check("the app played on in the background, as on a phone: the kept sound grew with the time watched",
              grew >= 0.9 * (behind[1]["at"] - behind[0]["at"]), dict(seconds=round(grew, 1), watched=round(behind[1]["at"] - behind[0]["at"], 1)))
        # The audio server's assertion grants the role NonUserInteractive (the runtime's LifecyclePolicy, com.apple.mediaexperience),
        # where an app behind another with nothing to keep it running has none and the background's priority, 4 (audio-frozen-1).
        played = [each for each in states if each["at"] < stopped_at]
        check("while it played behind the other app RunningBoard gave it the role the audio server's assertion grants on a phone, "
              "NonUserInteractive",
              played and played[-1]["state"].startswith("running-active") and played[-1]["role"] == "NonUserInteractive",
              dict(last=played[-1] if played else None, priorityInFront=front[1]["priority"], priorityBehind=behind[1]["priority"]))
        stopped = (result["said"] or {}).get("music") or {}
        late = [each for each in result["samples"] if each["phase"] == "quiet in the background" and each["at"] >= stopped_at + 10]
        still = round((late[-1]["cpu"] or 0) - (late[0]["cpu"] or 0), 3) if len(late) > 1 else None
        check("after it stopped playing it stood frozen, as on a phone: in its last 10 s its processor time stood still, and its "
              "sound did not grow",
              stopped.get("playing") is False and still is not None and still <= 0.005 and quiet[1]["bytes"] - quiet[0]["bytes"] < (rate or 1) * 2,
              dict(playing=stopped.get("playing"), cpuInTheLast10Seconds=still, bytes=quiet[1]["bytes"] - quiet[0]["bytes"]))
        result["kept"] = [dict(describe(p), began=round(p.stat().st_birthtime - began, 2)) for p in recordings(home)]
        result["passed"] = all(each["passed"] for each in result["checks"].values())
    except (AssertionError, subprocess.SubprocessError, OSError, RuntimeError, ValueError) as error:
        result["stopped"] = f"{type(error).__name__}: {error}"
        say("stopped:", result["stopped"])
    finally:
        end(result, out, udid, began)
    return result


def main():
    arguments = sys.argv[1:]
    if arguments[:1] == ["build"] and len(arguments) == 2:
        raise SystemExit(build(arguments[1]))
    if arguments[:1] == ["set"] and len(arguments) >= 2:
        try:
            print(json.dumps(change(arguments[1], arguments[2:]), indent=1))
        except (ValueError, RuntimeError, OSError) as error:
            raise SystemExit(f"audio_device.py: {error}")
        return
    if arguments[:1] == ["describe"] and len(arguments) == 2:
        print(json.dumps(describe(arguments[1]), indent=1))
        return
    if arguments[:1] == ["probe"] and len(arguments) == 3:
        raise SystemExit(0 if probe(arguments[1], arguments[2])["passed"] else 1)
    if arguments[:1] == ["run"] and len(arguments) == 4:
        raise SystemExit(0 if run(*arguments[1:])["passed"] else 1)
    if arguments[:1] == ["tests"] and len(arguments) == 4:
        raise SystemExit(0 if tests(*arguments[1:])["passed"] else 1)
    if arguments[:1] == ["background"] and len(arguments) == 4:
        raise SystemExit(0 if background(*arguments[1:])["passed"] else 1)
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
