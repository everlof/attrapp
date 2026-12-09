"""A microphone and a speaker for an app (experiments/audio_device.py, TODO T49): the words, the file of what is heard,
the sound files beside it, and what a kept recording is said to be.

No tool of the Mac's or the device's is run: subprocess.run is replaced by a recorder that stands in for `say`, the
device is found by a stand-in for `find`, xctest_device.simctl is a recorder, and the library's link into the device's
folder of libraries is a stand-in too. Files are written into a temporary folder.
"""
import array
import json
import math
import pathlib
import random
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import audio_device


def wav(path, samples, rate=48000, channels=2, floats=False, header_frames=None):
    """A WAV file of mono samples from -1 to 1, written to every channel; the header may undercount, as a growing one does."""
    if floats:
        values = array.array("f", (value for value in samples for _ in range(channels)))
    else:
        values = array.array("h", (int(max(min(value, 1), -1) * 32767) for value in samples for _ in range(channels)))
    if sys.byteorder != "little":
        values.byteswap()
    body, width = values.tobytes(), 4 if floats else 2
    counted = len(body) if header_frames is None else header_frames * channels * width
    header = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + counted, b"WAVE", b"fmt ", 16, 3 if floats else 1, channels, rate,
                         rate * channels * width, channels * width, width * 8, b"data", counted)
    pathlib.Path(path).write_bytes(header + body)
    return pathlib.Path(path)


def tone(frequency, seconds, peak=0.5, rate=48000):
    return [peak * math.sin(2 * math.pi * frequency * i / rate) for i in range(int(seconds * rate))]


class Words(unittest.TestCase):
    def test_each_kind_with_its_defaults(self):
        self.assertEqual(audio_device.parse(["hear", "tone", "440"]), ("hear", dict(kind="tone", frequency=440.0, level=-12.0)))
        self.assertEqual(audio_device.parse(["hear", "tone", "1000", "-3"]), ("hear", dict(kind="tone", frequency=1000.0, level=-3.0)))
        self.assertEqual(audio_device.parse(["hear", "noise"]), ("hear", dict(kind="noise", level=-20.0)))
        self.assertEqual(audio_device.parse(["hear", "noise", "-30"]), ("hear", dict(kind="noise", level=-30.0)))
        self.assertEqual(audio_device.parse(["hear", "silence"]), ("hear", dict(kind="silence")))
        self.assertEqual(audio_device.parse(["hear", "file", "voice.m4a"]),
                         ("hear", dict(kind="file", source="voice.m4a", level=0.0, loop=True, gap=audio_device.GAP)))
        self.assertEqual(audio_device.parse(["hear", "file", "voice.m4a", "6", "--once"]),
                         ("hear", dict(kind="file", source="voice.m4a", level=6.0, loop=False, gap=audio_device.GAP)))

    def test_say_takes_the_rest_as_its_words_and_may_name_a_voice(self):
        self.assertEqual(audio_device.parse(["hear", "say", "Hello there"]),
                         ("hear", dict(kind="file", text="Hello there", voice=None, level=0.0, loop=True, gap=audio_device.GAP)))
        self.assertEqual(audio_device.parse(["hear", "say", "Hello", "there", "--voice", "Samantha", "--once"]),
                         ("hear", dict(kind="file", text="Hello there", voice="Samantha", level=0.0, loop=False, gap=audio_device.GAP)))

    def test_played_and_nothing(self):
        self.assertEqual(audio_device.parse(["played"]), ("played", False))
        self.assertEqual(audio_device.parse(["played", "--last"]), ("played", True))
        self.assertEqual(audio_device.parse([]), ("show", None))

    def test_refuses_what_it_does_not_know(self):
        for words in (["hear"], ["hear", "tone"], ["hear", "tone", "x"], ["hear", "tone", "0"], ["hear", "tone", "24000"],
                      ["hear", "tone", "440", "3"], ["hear", "tone", "440", "-12", "more"], ["hear", "noise", "+1"], ["hear", "file"],
                      ["hear", "file", "a.wav", "41"], ["hear", "say"], ["hear", "say", "--voice"], ["hear", "music"], ["played", "--all"],
                      ["listen"], ["hear", "tone", "nan"]):
            with self.assertRaises(ValueError, msg=words):
                audio_device.parse(words)

    def test_what_is_set_in_words(self):
        self.assertEqual(audio_device.worded(None), "silence")
        self.assertEqual(audio_device.worded(dict(kind="tone", frequency=440.0, level=-12.0)), "a tone of 440 Hz, its peak at -12 dB")
        self.assertEqual(audio_device.worded(dict(kind="noise", level=-20.0)), "white noise at -20 dB RMS")
        self.assertEqual(audio_device.worded(dict(kind="file", text="Hi", file="heard-1.aiff", loop=False, level=0.0)), "the words 'Hi' spoken, once")


class Heard(unittest.TestCase):
    """What is heard, as files in the device's folder."""

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.home = pathlib.Path(self.scratch.name) / "audio"
        self.runs = []
        patcher = mock.patch.object(audio_device.subprocess, "run", side_effect=self.stand_in)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stand_in(self, command, **options):
        """`say -o FILE … -- TEXT` stood in for: the file is written and nothing is played. Anything else is a mistake."""
        self.runs.append(command)
        if command[:2] != [audio_device.SAY, "-o"]:
            raise AssertionError(f"a tool of the Mac's was run: {command}")
        pathlib.Path(command[2]).write_bytes(b"FORM....AIFF")
        return subprocess.CompletedProcess(command, 0, "", "")

    def test_a_sentence_is_spoken_into_a_file_by_say(self):
        _, hear = audio_device.parse(["hear", "say", "Good morning", "--voice", "Daniel"])
        placed = audio_device.placed(hear, self.home, 1000.5)
        self.assertEqual(self.runs, [[audio_device.SAY, "-o", str(self.home / "heard-1000500.aiff"), "-v", "Daniel", "--", "Good morning"]])
        self.assertEqual(placed, dict(kind="file", text="Good morning", voice="Daniel", level=0.0, loop=True, gap=audio_device.GAP, file="heard-1000500.aiff"))
        self.assertTrue((self.home / "heard-1000500.aiff").exists())

    def test_say_failing_is_said(self):
        failing = lambda command, **options: subprocess.CompletedProcess(command, 1, "", "no voice")
        with mock.patch.object(audio_device.subprocess, "run", side_effect=failing):
            with self.assertRaises(RuntimeError):
                audio_device.placed(audio_device.parse(["hear", "say", "Hi"])[1], self.home, 1000)

    def test_a_file_is_copied_beside_hear_json(self):
        source = wav(pathlib.Path(self.scratch.name) / "Voice Note.WAV", tone(440, 0.1))
        placed = audio_device.placed(audio_device.parse(["hear", "file", str(source), "-6"])[1], self.home, 2000)
        self.assertEqual(placed, dict(kind="file", level=-6.0, loop=True, gap=audio_device.GAP, was=str(source), file="heard-2000000.wav"))
        self.assertEqual((self.home / "heard-2000000.wav").read_bytes(), source.read_bytes())
        self.assertEqual(self.runs, [])
        with self.assertRaises(ValueError):
            audio_device.placed(audio_device.parse(["hear", "file", str(self.home / "missing.wav")])[1], self.home, 2001)

    def test_hear_json_is_written_whole_and_old_sounds_go(self):
        self.home.mkdir(parents=True)
        (self.home / "heard-1.aiff").write_text("old")
        (self.home / "heard-2.wav").write_text("new")
        audio_device.keep(self.home, dict(kind="file", file="heard-2.wav", level=0.0))
        self.assertEqual(json.loads((self.home / "hear.json").read_text()), dict(hear=dict(kind="file", file="heard-2.wav", level=0.0)))
        self.assertEqual(sorted(path.name for path in self.home.iterdir()), ["hear.json", "heard-2.wav"])
        self.assertEqual(audio_device.held(self.home), dict(kind="file", file="heard-2.wav", level=0.0))
        audio_device.keep(self.home, None)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertIsNone(audio_device.held(self.home))


class Described(unittest.TestCase):
    """What a kept recording is said to be: its length, level and main pitch."""

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.folder = pathlib.Path(self.scratch.name)

    def test_a_tone_then_silence(self):
        said = audio_device.describe(wav(self.folder / "played.wav", tone(660, 1.0) + [0.0] * 24000))
        self.assertEqual(said["seconds"], 1.5)
        self.assertAlmostEqual(said["mainPitch"], 660, delta=1)
        self.assertAlmostEqual(said["peak"], -6.0, delta=0.1)
        self.assertEqual(said["sound"]["fromSecond"], 0.0)
        self.assertAlmostEqual(said["sound"]["toSecond"], 1.0, delta=0.02)
        self.assertAlmostEqual(said["sound"]["level"], -9.0, delta=0.2)
        self.assertGreater(said["tonal"], 0.9)

    def test_noise_is_not_tonal_and_has_no_pitch_to_speak_of(self):
        random.seed(7)
        said = audio_device.describe(wav(self.folder / "noise.wav", [random.uniform(-0.3, 0.3) for _ in range(48000)], channels=1))
        self.assertLess(said["tonal"], 0.2)
        self.assertAlmostEqual(said["level"], 20 * math.log10(0.3 / math.sqrt(3)), delta=0.3)

    def test_a_voice_like_sound_has_its_fundamental_as_its_pitch(self):
        voice = [sum(0.08 * math.sin(2 * math.pi * 150 * k * i / 48000) for k in range(1, 9)) for i in range(48000)]
        said = audio_device.describe(wav(self.folder / "voice.wav", voice))
        self.assertLess(said["tonal"], 0.5)
        self.assertAlmostEqual(said["mainPitch"], 150, delta=3)

    def test_float_samples_and_a_header_that_lags_behind_the_file(self):
        said = audio_device.describe(wav(self.folder / "growing.wav", tone(440, 1.0), floats=True, header_frames=100))
        self.assertEqual(said["seconds"], 1.0)
        self.assertAlmostEqual(said["mainPitch"], 440, delta=1)

    def test_silence_has_no_sound(self):
        said = audio_device.describe(wav(self.folder / "quiet.wav", [0.0] * 4800))
        self.assertIsNone(said["sound"])
        self.assertEqual(said["level"], -200.0)

    def test_not_a_wav_file(self):
        (self.folder / "x.wav").write_bytes(b"not a wav file at all, not even close")
        with self.assertRaises(ValueError):
            audio_device.describe(self.folder / "x.wav")

    def test_what_the_probe_and_the_fixture_measure_is_checked_within_bounds(self):
        self.assertTrue(audio_device.heard_as(dict(frequency=441.0, level=-15.4, tonal=0.98), 440, -15.0, tonal=True))
        self.assertFalse(audio_device.heard_as(dict(frequency=450.0, level=-15.0, tonal=0.98), 440, -15.0))
        self.assertFalse(audio_device.heard_as(dict(frequency=440.0, level=-18.0, tonal=0.98), 440, -15.0))
        self.assertFalse(audio_device.heard_as(dict(level=-20.0, tonal=0.9), None, -20.0, tonal=False))
        self.assertFalse(audio_device.heard_as(dict(error="the input node has no format"), None, None))
        self.assertFalse(audio_device.heard_as(None, None, None))


class Device(unittest.TestCase):
    def setUp(self):
        self.calls, self.links = [], []
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        patcher = mock.patch.object(audio_device.xctest, "simctl", mock.Mock(side_effect=self.simctl))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(audio_device.subprocess, "run", side_effect=AssertionError("a tool of the Mac's was run"))
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, value in (("find", lambda device: ("UDID", "Booted")), ("folder", lambda udid: pathlib.Path(self.scratch.name) / udid),
                            ("in_apps", self.in_apps), ("linked", lambda udid: bool(self.links))):
            patcher = mock.patch.object(audio_device, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def simctl(self, *arguments, limit=300):
        self.calls.append(arguments)
        return subprocess.CompletedProcess([], 0, "", "")

    def in_apps(self, udid, library=None):
        self.links.append((udid, library))
        return dict(path=str(library or "attrapp-audio.dylib"), inApps="those opened from now on in this device")

    def home(self):
        return pathlib.Path(self.scratch.name) / "UDID"

    def test_setting_what_is_heard_writes_it_and_puts_the_library_into_apps(self):
        result = audio_device.change("UDID", ["hear", "tone", "880", "-6"])
        self.assertEqual(audio_device.held(self.home()), dict(kind="tone", frequency=880.0, level=-6.0))
        self.assertEqual(result["hears"], "a tone of 880 Hz, its peak at -6 dB")
        self.assertEqual(result["library"]["inApps"], "those opened from now on in this device")
        self.assertEqual(self.links, [("UDID", None)])
        self.assertEqual(self.calls, [])

    def test_silence_takes_the_file_away_and_still_puts_the_library_in(self):
        audio_device.change("UDID", ["hear", "noise"])
        result = audio_device.change("UDID", ["hear", "silence"])
        self.assertFalse((self.home() / "hear.json").exists())
        self.assertEqual(result["hears"], "silence")
        self.assertEqual(len(self.links), 2)

    def test_with_no_words_it_only_says(self):
        audio_device.change("UDID", ["hear", "tone", "440"])
        before = (self.home() / "hear.json").read_text()
        result = audio_device.change("UDID", [])
        self.assertEqual((self.home() / "hear.json").read_text(), before)
        self.assertEqual(result["libraryInApps"], True)
        self.assertNotIn("library", result)

    def test_played_describes_each_recording_or_the_last(self):
        self.home().mkdir(parents=True)
        first = wav(self.home() / "played-Ears-20261209-050000-1-1.wav", tone(440, 0.5))
        second = wav(self.home() / "played-Ears-20261209-050001-1-2.wav", tone(660, 0.5))
        import os
        os.utime(first, (1000, 1000))
        os.utime(second, (2000, 2000))
        result = audio_device.change("UDID", ["played"])
        self.assertEqual([each["file"] for each in result["played"]], [first.name, second.name])
        self.assertAlmostEqual(result["played"][0]["mainPitch"], 440, delta=1)
        last = audio_device.change("UDID", ["played", "--last"])["played"]
        self.assertEqual([each["file"] for each in last], [second.name])
        self.assertTrue(result["transcribed"].startswith("not done"))
        self.assertEqual(self.links, [])


class Command(unittest.TestCase):
    def test_attrapp_audio_hands_on_levels_and_the_words_that_begin_with_a_dash(self):
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import simulacrum
        for given in (["hear", "noise", "-20"], ["hear", "file", "song.m4a", "-6", "--once"], ["hear", "say", "Hello there", "--voice", "Daniel"],
                      ["played", "--last"]):
            self.assertEqual(simulacrum.arguments(["audio", "SIMULACRUM AUDIO", *given]).what, given)
        self.assertEqual(simulacrum.arguments(["audio", "SIMULACRUM AUDIO"]).what, [])


if __name__ == "__main__":
    unittest.main()
