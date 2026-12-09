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
                                            and let it record three ways while the sound changes, and play. What the app
                                            said, what it played, pictures and the device's weight go to evidence/LABEL; the
                                            device is shut down again

Never without the library: a process in a device that records reaches the Mac's own audio server, so its microphone,
and the Mac asks on its own screen. The fixture and the probe both refuse to listen when the library is not in them.

What is heard is a file in the device, Library/attrapp/audio/hear.json under its data folder, written in one move; a
sound file it names is copied beside it. What the apps play is kept in the same folder as played-*.wav
(experiments/audio/attrapp-audio.m says how).
"""
import array
import cmath
import json
import math
import os
import pathlib
import plistlib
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
    tool = subprocess.run(CLANG + ["-framework", "AVFAudio", str(HERE / "audio" / "probe.m"), "-o", str(folder / "probe")],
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


WORDS = 'hear tone HZ [LEVEL] | hear noise [LEVEL] | hear silence | hear file PATH [LEVEL] [--once] | hear say "TEXT" [--voice NAME] | played [--last]'


def parse(words):
    """WHAT … as ("hear", what) with what to hear, ("played", only the last), or ("show", None)."""
    words = list(words)
    if not words:
        return ("show", None)
    verb = words.pop(0)
    if verb == "played":
        if words not in ([], ["--last"]):
            raise ValueError(f"played takes only --last, not {' '.join(words)!r}")
        return ("played", bool(words))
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
    now = held(home)
    result.update(hears=worded(now), set=now, folder=str(home), recordings=len(recordings(home)) if home.is_dir() else 0)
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
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
